"""`elf direct`: the terminal director. One real step per Enter, in the demo's 90-second order.

Each step runs `elf step <beat>`, which holds the real commands. It appends START/END events
to the run's events.jsonl and shows the real output. A step that does not finish prints one plain "Skipped:" line;
The reason (exit code, not built yet, timeout) goes to events.jsonl and director.log, never the screen. Nothing is faked:
no step prints a result it did not get.
Until the 1:45 merge the run uses scripts/fake-op (ELF_OP); --real leaves ELF_OP alone. Stage redaction is `elf step`'s job.
Each step runs once per run, so a signature or a rotation can never be repeated by a stray Enter.
"""
import argparse
import codecs
import json
import os
import signal
import select
import subprocess
import sys
import termios
import tty
import threading
import time
from dataclasses import dataclass, replace
from pathlib import Path

from court.stage import redact_text
from vocab import events, op

ROOT = Path(__file__).resolve().parent.parent
LABELS = {"REAL": "(real, on this laptop)", "SCENE": "(planted for the demo)"}


@dataclass(frozen=True)
class Step:
    id: str            # the `elf step` beat name (unless `manual`)
    when: str          # demo time slot
    title: str
    label: str         # REAL or SCENE, as the demo plan says
    caption: str       # what the room sees, from the demo plan
    manual: str = ""   # set for a step only a person can do; otherwise it is the beat `elf step <id>`
    on_ok: str = ""    # holiday-mode display line printed only after the real step exited 0
    own: bool = False  # a director-only command (not an `elf step` beat)


OK, SKIP, FAIL = "ok", "skip", "fail"
STEPS = (
    Step("mission", "0:00", "ELF ON THE SHELL", "REAL",
         "Mission: Santa's Security Elf. Your coding agents keep copies of your secrets. The Elf finds them."),
    Step("scan", "0:10", "The Elf searches this laptop", "REAL", "Grok gets the counts, never the secrets."),
    Step("mischief1", "0:18", "Mischief #1: Secrets in Santa's shell history", "REAL",
         "The Elf counts them here. Grok only hears the count."),
    Step("mischief2", "0:30", "Mischief #2: A transcript 1Password already cleaned", "SCENE",
         "The secret was masked before it was written down."),
    Step("mischief3", "0:38", "Mischief #3: A coding agent on this laptop", "SCENE",
         "Our demo API token, in its own tool log. Same agent, second offense."),
    Step("birch", "0:38", "Birch: Whipped with sticks (as is tradition)", "SCENE",
         "Santa signs with his key in 1Password. The token is rotated.",
         on_ok='The leaked copy now gets "401: naughty list".'),
    Step("coal", "0:48", "Coal: Krampus writes the rule", "SCENE",
         "Grok picks the rule from a fixed list; the evidence tests it."),
    Step("pardon", "1:02", "The pardon: The agent tries to pardon itself", "SCENE",
         "1Password asks Santa and names the app that asked."),
    Step("activity", "1:09", "1Password's receipts", "REAL",
         "Every signature and the refused pardon, with the app that asked.",
         manual="Open the Activity tab in 1Password, then press Enter."),
    Step("monday", "1:16", "Monday: Same tool, no costumes", "REAL", "Plain findings, each with its fix."),
    Step("clerk", "1:20", "The Clerk: Grok Bot publishes the naughty list", "REAL", "Counts only.", own=True),
    Step("qr", "1:23", "The docket", "REAL", "Scan the QR code."),
)


class NoSheet(Exception):
    """This run has no naughty list (the scan did not complete), so there is nothing to post."""


def mouth_environment() -> str:
    """The elf-mouth Environment ID: ELF_MOUTH_ENV, else config/environments.json (never hard-coded here)."""
    if os.environ.get("ELF_MOUTH_ENV"):
        return os.environ["ELF_MOUTH_ENV"]
    return json.loads(Path(os.environ.get("ELF_CONFIG", ROOT / "config" / "environments.json")).read_text())["elf-mouth"]


def is_live(real: bool, unattended: bool) -> bool:
    """A beat that publishes goes live only with --real, and never in an unattended (gate) run."""
    return real and not unattended


def argv_for(step: Step, unattended: bool, run_dir: Path | None = None, real: bool = False) -> list[str]:
    """The command for a step: `elf step <beat>` carries the real commands.

    The director-only `clerk` step posts THIS run's own sheet.txt: live through `op run` with --real, and a
    fixture (the request shown, nothing sent) otherwise."""
    if step.id == "clerk":
        sheet = (run_dir or Path()) / "sheet.txt"
        if not sheet.exists():
            raise NoSheet
        post = [sys.executable, "-m", "court.clerk.post", "--sheet", str(sheet)]
        # Live only with --real and never unattended: a gate run must not republish the public page.
        return op.run_argv(mouth_environment(), [*post, "--live"], real=True) if is_live(real, unattended) else post
    return [sys.executable, str(ROOT / "elfcli.py"), "step", step.id, "--label", step.label,
            *(["--unattended"] if unattended else [])]


def flush_stdin() -> None:
    """Ignore Enter presses made while a step was running."""
    try:
        termios.tcflush(sys.stdin.fileno(), termios.TCIFLUSH)
    except (termios.error, ValueError, OSError):
        pass


def log(run_dir: Path, step: Step, phase: str, text: str) -> None:
    events.append(run_dir, src="director", step=step.id, phase=phase, type="step",
                  text=redact_text(text)[:900], label=step.label)


def kill_group(p: subprocess.Popen) -> None:
    """Kill the step and everything it started (op run, sandbox-exec, grok), so no orphan holds the pipe."""
    try:
        os.killpg(p.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


SIGN = "Waiting for Santa's signature in 1Password"
WAIT_LABELS = {"scan": "Krampus is reading the naughty list", "coal": "Krampus is drafting the rule",
               "clerk": "Posting to the docket", "pardon": "Waiting for the pardon request in the other app",
               "mischief1": SIGN, "mischief3": SIGN, "birch": SIGN}
QUIET_SECONDS = 2.0  # a beat that has printed nothing this long gets its wait label, then one dot a second


def wait_label(step_id: str) -> str:
    return WAIT_LABELS.get(step_id, "Working")


class Waiter:
    """Shows that a quiet beat is alive: after QUIET_SECONDS without output, its label and one dot per quiet second on
    one line, ended with " (Ns)" when the beat prints again or exits. It owns the screen writes while a beat runs (all
    child output goes through write), so a dot line can never swallow an output line or the next prompt."""

    def __init__(self, label: str | None, out=None, clock=time.monotonic):
        self.label, self.clock, self.lock = label, clock, threading.Lock()
        self.out = out or sys.stdout
        self.last = clock()
        self.at_line_start = True
        self.dots = 0

    def _put(self, text: str) -> None:
        if text:
            self.out.write(text)
            self.out.flush()
            self.at_line_start = text.endswith("\n")

    def _end_dots(self) -> None:
        if self.dots:
            self._put(f" ({int(self.clock() - self.last)}s)\n")
            self.dots = 0

    def write(self, text: str) -> None:  # the child's own output
        with self.lock:
            self._end_dots()
            self._put(text)
            self.last = self.clock()

    def tick(self) -> None:  # called about every 200 ms while the beat runs
        if not self.label:
            return
        with self.lock:
            quiet = int(self.clock() - self.last)
            if quiet < QUIET_SECONDS:
                return
            if not self.dots:
                self._put(("" if self.at_line_start else "\n") + self.label)
            if quiet > self.dots:
                self._put("." * (quiet - self.dots))
                self.dots = quiet

    def finish(self) -> None:
        with self.lock:
            self._end_dots()
            if not self.at_line_start:  # the next thing printed (a countdown, a header) starts on its own line
                self._put("\n")


def run_child(argv: list[str], env: dict, timeout: int, log_path: Path | None = None, label: str | None = None) -> tuple[int, str]:
    """Run a step. Its stdout goes to the screen through a Waiter (dots when quiet, if a label is given). Its stderr (the
    details) goes, redacted, to the run's director.log and not to the screen. Returns (exit code, why if none)."""
    try:
        p = subprocess.Popen(argv, env={**env, "PYTHONUNBUFFERED": "1"}, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             cwd=ROOT, start_new_session=True)
    except OSError as e:
        return -2, f"could not start: {type(e).__name__}"
    waiter = Waiter(label)
    done = threading.Event()

    def pump_out() -> None:
        decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        while chunk := os.read(p.stdout.fileno(), 4096):
            waiter.write(decoder.decode(chunk))
        waiter.write(decoder.decode(b"", final=True))

    def pump_err() -> None:
        with (log_path.open("a") if log_path else open(os.devnull, "w")) as f:  # opened once, append-only
            for line in iter(p.stderr.readline, b""):
                f.write("    " + redact_text(line.decode("utf-8", "replace").rstrip()) + "\n")
                f.flush()

    def ticker() -> None:
        while not done.wait(0.2):
            waiter.tick()

    threads = [threading.Thread(target=f, daemon=True) for f in (pump_out, pump_err) + ((ticker,) if label else ())]
    for t in threads:
        t.start()
    try:
        return p.wait(timeout), ""
    except subprocess.TimeoutExpired:
        return -1, f"timed out after {timeout}s"
    finally:  # also runs on Ctrl-C: nothing the step started outlives it
        if p.poll() is None:
            kill_group(p)
        p.wait()
        done.set()  # stop the dots first, so none appear after the beat has ended
        for t in threads[:2]:
            t.join(5)
        waiter.finish()  # ends a dot line with its seconds before anything else is printed


ACTIVITY_HOLD = 8  # seconds the Activity panel stays up in --auto mode


def make_key_reader():
    """(read_key(timeout), restore): single keys without Enter when stdin is a terminal; otherwise just a timed wait."""
    if sys.stdin.isatty():
        saved = termios.tcgetattr(sys.stdin)
        tty.setcbreak(sys.stdin.fileno())  # Ctrl-C still raises KeyboardInterrupt

        def read_key(timeout: float):
            fd = sys.stdin.fileno()  # raw reads: a buffered wrapper could swallow keys that arrive together
            ready, _, _ = select.select([fd], [], [], timeout)
            return os.read(fd, 1).decode("utf-8", "replace") if ready else None
        return read_key, lambda: termios.tcsetattr(sys.stdin, termios.TCSADRAIN, saved)

    def wait_only(timeout: float):
        time.sleep(timeout)
        return None
    return wait_only, lambda: None


def countdown(text, seconds: int, read_key, out=None) -> None:
    """Show "<text> in N..." once a second. Enter skips it; p pauses and p again resumes. Clears its line when done."""
    out, remaining, paused = out or sys.stdout, seconds, False
    while remaining > 0:
        out.write(f"\r{text} in {remaining}..." + ("  (paused: press p)" if paused else "") + "   ")
        out.flush()
        key = read_key(0.2 if paused else 1.0)
        if key in ("\n", "\r"):
            break
        if key in ("p", "P"):
            paused = not paused
        elif key is None and not paused:  # only a real second ticks it down; a stray key does nothing
            remaining -= 1
    out.write("\r" + " " * 70 + "\r")
    out.flush()


def note(run_dir: Path, step: Step, text: str) -> None:
    """The details of a skipped or failed beat go to the run's director.log, never to the screen."""
    with (run_dir / "director.log").open("a") as f:
        f.write(f"{events.now()} {step.id}: {redact_text(text)}\n")


def not_finished(run_dir: Path, step: Step, outcome: str, why: str) -> str:
    """One plain line on screen; the reason is in the event record and director.log. outcome is SKIP or FAIL."""
    print(f"\nSkipped: {step.title} didn't finish.", flush=True)
    log(run_dir, step, "END", f"{'SKIPPED' if outcome == SKIP else 'FAILED'}: {why}")
    note(run_dir, step, why)
    return outcome


STEP_TIMEOUT_S = {"scan": 600, "pardon": 300}  # pardon: longer than the 180 s the beat itself waits in steps.py  # the scan beat waits on live Grok drafts; on slow wifi one call can take minutes (safety-2, 15:06)


def run_step(run_dir: Path, step: Step, env: dict, timeout: int | None = None, unattended: bool = False,
             strict: bool = False, real: bool = False, hold=None) -> str:
    """Run one step: OK, SKIP (not built yet, or manual, when unattended) or FAIL. Never prints a result it did not get."""
    log(run_dir, step, "START", f"{step.title}: {step.caption}")
    label = "" if step.id == "mission" else f"  {LABELS[step.label]}"  # the title card has no label
    print(f"\n{step.title}{label}\n{step.caption}", flush=True)
    if step.manual:
        if unattended:
            return not_finished(run_dir, step, SKIP, "a manual step (unattended)")
        if hold:  # --auto: keep the panel up for a few seconds, then carry on without a key press
            print(f"    {step.manual.split(', then')[0]}.", flush=True)
            hold(ACTIVITY_HOLD)
        else:
            input(f"    {step.manual}")
        log(run_dir, step, "END", "manual step done by hand")
        return OK
    timeout = timeout or STEP_TIMEOUT_S.get(step.id, 180)  # an explicit timeout wins; otherwise scan gets 10 minutes
    try:
        code, why = run_child(argv_for(step, unattended, run_dir=run_dir, real=real), env, timeout, run_dir / "director.log",
                              None if unattended else wait_label(step.id))
    except (OSError, KeyError, ValueError) as e:  # e.g. config/environments.json missing or malformed
        return not_finished(run_dir, step, FAIL, f"{type(e).__name__} reading the setup ({e})")
    except NoSheet:
        return not_finished(run_dir, step, SKIP if unattended and not strict else FAIL, "this run has no naughty list (sheet.txt missing)")
    except KeyboardInterrupt:
        log(run_dir, step, "END", "FAILED: interrupted")
        raise
    if code == 0 and step.id == "clerk" and not is_live(real, unattended):
        return not_finished(run_dir, step, SKIP, "fixture only, nothing was posted (use --real, interactive, to publish this run's list)")
    if code == 0:
        log(run_dir, step, "END", "ok")
        if step.on_ok:
            print(f"\n{step.on_ok}", flush=True)
        return OK
    if code == 3 and not strict:  # `elf step` exit 3: the step skipped itself (e.g. no cached Grok answer)
        return not_finished(run_dir, step, SKIP, "the step skipped itself (exit 3)")
    if code == 69 and unattended and not strict:
        return not_finished(run_dir, step, SKIP, "not built yet")
    return not_finished(run_dir, step, FAIL, why or ("not built yet" if code == 69 else f"exit {code}"))


def direct_main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        prog="elf direct", description="The terminal director: one real step per Enter.",
        epilog="Open `elf court` in another terminal to watch the run. Stage redaction is `elf step`'s job: check the "
               "screen with a stage check. Without --real the run uses fake-op fixtures. The details of a skipped "
               "or failed beat are in the run's director.log and events.jsonl, not on the screen.")
    ap.add_argument("--list", action="store_true", help="show the steps and exit")
    ap.add_argument("--start", default="mission", help="step id to start from")
    ap.add_argument("--real", action="store_true", help="leave ELF_OP alone (after the 1:45 merge)")
    ap.add_argument("--label", action="append", default=[], metavar="STEP=REAL|SCENE",
                    help="override a step's label, e.g. mischief3=REAL once the 1:30 scan found it")
    ap.add_argument("--unattended", action="store_true",
                    help="no key presses; pass --unattended to `elf step`; stop at the first failure (exit 69 = SKIP)")
    ap.add_argument("--strict", action="store_true",
                    help="with --unattended: a beat that is not built yet (exit 69) is a failure, not a skip (use at the gates)")
    ap.add_argument("--auto", nargs="?", const=4, type=int, metavar="SECONDS",
                    help="start each beat SECONDS (default 4) after the last one finishes, with a countdown; Enter skips it, "
                         "p pauses and resumes; the first beat still waits for Enter. Ignored with --unattended")
    ap.add_argument("--run-name")
    a = ap.parse_args(argv)
    ids = [s.id for s in STEPS]
    if a.list:
        for s in STEPS:
            print(f"{s.when:>5}  {s.id:<9} {s.label:<5} {s.title}")
        return 0
    if a.start not in ids:
        print(f"elf direct: Unknown step {a.start!r}; one of {', '.join(ids)}", file=sys.stderr)
        return 64
    labels = {}
    for item in a.label:
        step_id, _, label = item.partition("=")
        if step_id not in ids or label not in ("REAL", "SCENE"):
            print(f"elf direct: Option --label wants STEP=REAL|SCENE with a known step, got {item!r}", file=sys.stderr)
            return 64
        labels[step_id] = label
    steps = [replace(s, label=labels.get(s.id, s.label)) for s in STEPS[ids.index(a.start):]]
    run_dir = events.new_run(a.run_name)
    env = {**os.environ, "ELF_RUN_DIR": str(run_dir)}
    if not a.real:
        env["ELF_OP"] = str(ROOT / "scripts" / "fake-op")
    (run_dir / "director.log").write_text(f"{events.now()} run {run_dir.name} ({'real op' if a.real else 'fake-op fixtures'})\n")
    if a.unattended:
        results = []  # (step, OK or SKIP)
        try:
            for step in steps:
                result = run_step(run_dir, step, env, unattended=True, strict=a.strict, real=a.real)
                if result == FAIL:
                    print(f"\nelf direct: Stopped at the first failure ({step.id}).")
                    return 1
                results.append((step, result))
        except KeyboardInterrupt:
            print("\nelf direct: Stopped.")
            return 130
        beats = sum(1 for st, r in results if r == OK and not st.manual)
        print(f"\nelf direct: {sum(r == OK for _, r in results)} ok, {sum(r == SKIP for _, r in results)} skipped, "
              f"0 failed; {beats} of {sum(not st.manual for st in steps)} beats really ran.")
        return 0 if beats else 69  # nothing really ran: a wrapper that checks $? must not see success
    print("Press Enter to start. The steps then follow on their own (p pauses)." if a.auto else "Press Enter for each step.")
    read_key, restore = None, (lambda: None)  # keys without Enter start after the first Enter (--auto)
    try:
        for i, step in enumerate(steps):
            if a.auto and i:
                countdown(f"next: {step.title}", a.auto, read_key)
            else:
                input()
                if a.auto:  # the first beat: keys without Enter start after it
                    read_key, restore = make_key_reader()
            run_step(run_dir, step, env, real=a.real, hold=(lambda n: countdown("Holding for the panel", n, read_key)) if a.auto else None)
            flush_stdin()
    except (KeyboardInterrupt, EOFError):
        print("\nelf direct: Stopped.")
        return 130
    finally:
        restore()
    print("\nThe end.")
    return 0


if __name__ == "__main__":
    sys.exit(direct_main())
