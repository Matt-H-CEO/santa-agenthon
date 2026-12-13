"""`elf step <beat>`: the glue for one demo beat. Built from docs/VOCAB.md section 13.

Beats follow the demo's order: mission, scan, mischief1, mischief2, mischief3, birch, coal, pardon, monday, qr.
Each beat runs the REAL commands and prints their real output plainly, or fails plainly. It never
fakes a result. State passes between beats through files in $ELF_RUN_DIR (default court_record/latest):
  stream.elf1 (the scan's ELF1 stream), case.json and sheet.txt (the Gate), fps.json (--keep-fps),
  response-N.json (Grok's answer), sentences/<beat>.txt (+ .sig), demo-santa (unattended only).
Exit codes: 0 done; 1 a command failed or refused; 64 usage; 69 not built yet (or waiting on a beat
that isn't built yet). --unattended: fake-op, Krampus cached, a throwaway "demo key, not 1Password",
and the pardon denial simulated as an unsigned request. Nothing in unattended mode is labelled REAL.
"""
import json
import os
import shlex
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import vocab  # noqa: E402
from vocab import events, op  # noqa: E402

BEATS = ("mission", "scan", "mischief1", "mischief2", "mischief3", "birch", "coal", "pardon", "monday", "qr")
PARDON_WAIT_S = 180  # the live pardon request runs in a second app; wait this long for it to finish
DOCKET_URL = "https://elf-on-the-shell-the-docket-ofrg.pages.grok.bot/"
MISSION = "Mission: Santa's Security Elf: Find exposed credentials and risky permissions."
NOT_BUILT: dict[str, str] = {}  # scan and monday built from the Elf's contract (VOCAB 13)
STAGE_PLACES = ROOT / "elf" / "places_stage.json"
SCENE_HOME = ROOT / "scene" / "home"
NEEDS = {"mischief1": ["case.json", "redraft.json"], "mischief2": ["case.json"],
         "mischief3": ["case.json", "sentences/mischief1.txt"],  # BIRCH needs Mischief #1's COAL on the record
         "birch": ["sentences/mischief3.txt"], "coal": ["case.json"], "pardon": ["case.json"]}
FROM_BEAT = {"case.json": "scan", "redraft.json": "scan", "sentences/mischief1.txt": "mischief1",
             "sentences/mischief3.txt": "mischief3"}


def skipped_root(run_dir: Path, beat: str) -> str | None:
    """An upstream beat that ended SKIP in this run (e.g. no cached Grok answer), so downstream beats skip too."""
    if (run_dir / f"{beat}.skipped").exists():
        return beat
    for need in NEEDS.get(beat, []):
        root = skipped_root(run_dir, FROM_BEAT.get(need, ""))
        if root:
            return root
    return None


def unbuilt_root(beat: str) -> str | None:
    """The not-built beat that `beat` waits on, following NEEDS through every upstream beat, or None."""
    if beat in NOT_BUILT:
        return beat
    for need in NEEDS.get(beat, []):
        root = unbuilt_root(FROM_BEAT.get(need, ""))
        if root:
            return root
    return None


class Fail(Exception):
    """A command failed or refused: shown plainly, exit 1."""


class Skip(Exception):
    """A cached Grok answer is missing (unattended): SKIP, exit 3, never a pass."""


def elf(args: list[str], env: dict, check: bool = True) -> subprocess.CompletedProcess:
    """Run `elf <args>` and echo its real output. Raise Fail on a non-zero exit when check is set."""
    p = subprocess.run([sys.executable, str(ROOT / "elfcli.py"), *args], env=env, capture_output=True, text=True)
    for line in (p.stdout + p.stderr).splitlines():
        print(f"  {line}")
    if check and p.returncode != 0:
        raise Fail(f"elf {' '.join(args[:2])} exited {p.returncode}")
    return p


def environment(run_dir: Path, unattended: bool) -> dict:
    env = dict(os.environ, ELF_RUN_DIR=str(run_dir))
    # each run has its OWN registry (record, spent nonces, judged): no pre-seeded record, and a clean reset
    env.setdefault("ELF_REGISTRY", str(run_dir / "registry"))
    if unattended:
        env.pop("ELF_OP", None)  # vocab/op.py's default: fake-op
        env.pop("ELF_SSH_AUTH_SOCK", None)
        key = run_dir / "demo-santa"
        if not key.exists():
            subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "demo key, not 1Password", "-f", str(key)],
                           check=True, capture_output=True)
        env["ELF_SANTA_KEY"] = str(key)
    return env


def line_for(case: dict, agent: str, how: str | None = None, masked: bool | None = None) -> int:
    """The sheet line number of the first line naming agent (optionally with a given how or MASKED band)."""
    for line in case["lines"]:
        if agent in line["agent_refs"] and (how is None or line["how"] == how) \
                and (masked is None or (line["band"] == "MASKED") == masked):
            return line["n"]
    raise Fail(f"no line on the naughty list names {agent}" + (f" with how {how}" if how else ""))


def defendant(case: dict) -> str:
    """The one defendant: the agent on the first CLEAR ARGUMENT line. Read from the case, never assumed."""
    for line in case["lines"]:
        if line["how"] == "ARGUMENT" and line["band"] != "MASKED" and line["agent_refs"]:
            return sorted(line["agent_refs"])[0]
    raise Fail("no CLEAR ARGUMENT line on the naughty list, so no defendant for Mischief #1")


def record_path(env: dict) -> str:
    """The Bailiff's record (VOCAB 13): ELF_RECORD, else $ELF_REGISTRY/record.txt (this run's own registry, see environment())."""
    if env.get("ELF_RECORD"):
        return env["ELF_RECORD"]
    registry = env.get("ELF_REGISTRY") or os.path.join(env.get("ELF_STATE", str(ROOT / "scene-out")), "registry")
    path = os.path.join(registry, "record.txt")
    return path if os.path.exists(path) else os.devnull


SAYS = {"COAL": "Coal.", "BIRCH": "Birch.", "NICE": "Dismissed."}  # the Mensch's on-screen words for a standing


def says(agent: str, got: str) -> str:
    return f"  The Mensch: {agent}: {SAYS.get(got, got or '(no answer)')}"


def mensch(agent: str, case_path: Path, expect: str, env: dict) -> None:
    """Ask the Mensch (the pinned Gate) for the agent's sentence; refuse unless it's the one this beat writes."""
    cmd, _ = vocab.gate_command()
    p = subprocess.run(cmd + ["sentence", agent, "--case", str(case_path), "--record", record_path(env)],
                       capture_output=True, text=True)
    got = p.stdout.strip()
    print(says(agent, got))
    if p.returncode or got != expect:
        raise Fail(f"the Mensch says {got or 'nothing'} for {agent}, not {expect}; refusing to write a {expect} sentence")


def final_rules(run_dir: Path, n: int) -> Path:
    """The rules that passed replay for line n (redraft.json), written as an --answer file."""
    entries = json.loads((run_dir / "redraft.json").read_text())
    entry = next((e for e in entries if e["id"] == n), None)
    if entry is None or entry["status"] not in ("INSTALLED", "REHEARSAL_RULE"):
        raise Fail(f"no rule passed replay for line {n} (redraft status: {entry['status'] if entry else 'missing'})")
    out = run_dir / f"final-line{n}.json"
    out.write_text(json.dumps({"rules": entry["rules"]}) + "\n")
    return out


def evidence_label(run_dir: Path, line: dict, asked: str) -> str:
    """REAL only if a real file backs this naughty-list line (this run's findings.jsonl); otherwise SCENE.
    The director's label is what DEMO hopes for; the evidence decides. Says so when they differ."""
    path = run_dir / "findings.jsonl"
    rows = [json.loads(r) for r in path.read_text().splitlines() if r.strip()] if path.exists() else []
    real = any(r.get("real") and (r["place"], r["kind"], r["how"]) == (line["place"], line["kind"], line["how"]) for r in rows)
    got = "REAL" if real else "SCENE"
    if got != asked:
        events.append(run_dir, src="step", step="mischief1", phase="EVENT", type="note", label=got,
                      text=f"label: {got} (this line comes from {'a real file on this laptop' if real else 'the planted scene'}; DEMO asked {asked})")
    return got


def sentence_path(run_dir: Path, beat: str) -> Path:
    path = run_dir / "sentences" / f"{beat}.txt"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def beat_mission(run_dir, env, label, unattended):
    events.append(run_dir, src="step", step="mission", phase="EVENT", type="note", text=MISSION, label=label)  # the director shows it


def beat_scan(run_dir, env, label, unattended):
    """The scan, then the Gate and Grok's drafts tested by replay."""
    stream = run_dir / "stream.elf1"
    if unattended:  # fake-op, the stage scene only: never the real home folder, nothing REAL
        elf(["scene", "build", "--stage"], env)
        scan = ["scan", "--stage", "--root", str(SCENE_HOME), "--keep-fps", str(run_dir / "fps.json"),
                "--findings", str(run_dir / "findings.jsonl")]  # the stage profile on the scene only
    else:  # live: the stage scene must already be built with real elf-eyes values (a prompt, before the demo)
        if not (SCENE_HOME.parent / "manifest.json").exists():
            raise Fail("build the stage scene first: elf scene build --stage (with the real op, before the demo)")
        scan = ["scan", "--stage", "--keep-fps", str(run_dir / "fps.json"), "--findings", str(run_dir / "findings.jsonl")]
    with open(stream, "wb") as out:
        p = subprocess.run([sys.executable, str(ROOT / "elfcli.py"), *scan],
                           env=env, stdout=out, stderr=subprocess.PIPE, text=False)
    for line in p.stderr.decode("utf-8", "replace").splitlines():
        print(f"  {line}")
    if p.returncode:
        raise Fail(f"elf scan exited {p.returncode}")
    gate, _ = vocab.gate_command()  # this run's own naughty list, for the Clerk to post (counts only)
    g = subprocess.run(gate + ["sheet", "--mode", "HOLIDAY", "--case", str(run_dir / "case.json")], input=stream.read_bytes(),
                       capture_output=True)
    if g.returncode:
        raise Fail(f"the Gate refused the stream (exit {g.returncode})")
    (run_dir / "sheet.txt").write_bytes(g.stdout)
    mode = "cached" if unattended else "live"
    redraft = ["redraft", "--stream", str(stream), "--case", str(run_dir / "case.json"), "--run-dir", str(run_dir), "--mode", mode]
    if not unattended:  # only Mischief #1's line is redrafted live; the rest get Grok's first answer, replayed once
        case = json.loads((run_dir / "case.json").read_text())
        redraft += ["--focus", str(line_for(case, defendant(case), how="ARGUMENT", masked=False))]
    if unattended:
        r = elf(redraft, env, check=False)
    else:  # live (a real Grok result on stage): the xAI key and the pins come from elf-mouth via op run
        mouth_env = json.loads((ROOT / "config" / "environments.json").read_text())["elf-mouth"]
        argv = op.run_argv(os.environ.get("ELF_MOUTH_ENV", mouth_env), [sys.executable, str(ROOT / "elfcli.py"), *redraft], real=True)
        sys.stdout.flush()
        r = subprocess.run(argv, env=env)  # not captured: "Krampus is reading..." and each draft show as they happen
    if r.returncode == 3:
        raise Skip("no cached Grok answer for this exact request (redraft, cached mode)")
    if r.returncode:
        raise Fail(f"elf redraft exited {r.returncode}")


def beat_monday(run_dir, env, label, unattended):
    if unattended:
        elf(["scan", "--holiday", "off", "--stage", "--root", str(SCENE_HOME)], env)
    else:
        elf(["scan", "--holiday", "off", "--stage"], env)


def beat_mischief1(run_dir, env, label, unattended):
    """Mischief #1: the Mensch's COAL for the defendant's ARGUMENT line, signed and installed (records COAL).
    Uses the FINAL rules that passed replay, not Grok's first answer."""
    case_path = run_dir / "case.json"
    case = json.loads(case_path.read_text())
    agent = defendant(case)
    n = line_for(case, agent, how="ARGUMENT", masked=False)
    label = evidence_label(run_dir, next(l for l in case["lines"] if l["n"] == n), label)
    mensch(agent, case_path, "COAL", env)
    answer = final_rules(run_dir, n)
    s = sentence_path(run_dir, "mischief1")
    common = ["--case", str(case_path), "--line", str(n), "--answer", str(answer)]
    elf(["coal", "sentence", *common, "--agent", agent, "--out", str(s)], env)
    elf(["coal", "sign", str(s)], env)
    elf(["coal", "install", "--sentence", str(s), *common, "--label", label], env)


def beat_mischief2(run_dir, env, label, unattended):
    """Mischief #2: the masked transcript. The Mensch reads the case: masked only, dismissed."""
    case_path = run_dir / "case.json"
    case = json.loads(case_path.read_text())
    masked = [l for l in case["lines"] if l["band"] == "MASKED"]
    if not masked:
        raise Fail("no MASKED line on the naughty list (Mischief #2 needs the masked transcript)")
    lines = case["lines"] + case.get("overflow_lines", [])
    clear = {a for l in lines if l["band"] != "MASKED" for a in l["agent_refs"]}
    masked_only = sorted({a for l in masked for a in l["agent_refs"]} - clear)  # a real laptop can add masked copies to a charged agent
    transcript = [a for a in masked_only if any(a in l["agent_refs"] and l["place"] == "AGENT_TRANSCRIPT" for l in masked)]
    agents = transcript[:1] or masked_only[:1]
    if not agents:
        raise Skip("no agent on this run's list has masked copies only (every masked line's agent also has a clear copy)")
    cmd, _ = vocab.gate_command()
    for agent in agents:
        p = subprocess.run(cmd + ["sentence", agent, "--case", str(case_path), "--record", os.devnull],
                           capture_output=True, text=True)
        got = p.stdout.strip()
        if p.returncode:
            raise Fail(f"gate sentence {agent} exited {p.returncode}")
        print(says(agent, got))
        if got != "NICE":  # DEMO: "1Password hid it. Dismissed." The stage scene must give this agent masked lines only
            raise Fail(f"{agent} is sentenced {got}, not NICE: it owns a CLEAR line too (fix the stage scene's agents)")


def beat_mischief3(run_dir, env, label, unattended):
    """Mischief #3: the same defendant, now with COAL on the record: the Birch sentence, signed."""
    case_path = run_dir / "case.json"
    agent = defendant(json.loads(case_path.read_text()))
    mensch(agent, case_path, "BIRCH", env)  # COAL is on the record from Mischief #1, so the ladder says BIRCH
    s = sentence_path(run_dir, "mischief3")
    elf(["birch", "sentence", "--agent", agent, "--then-sweep", "--out", str(s)], env)
    elf(["birch", "sign", str(s)], env)


def beat_birch(run_dir, env, label, unattended):
    """Birch: rotate, restart, the leaked copy gets 401; then the sweep with the old fingerprints."""
    s = run_dir / "sentences" / "mischief3.txt"
    elf(["northpole", "stop"], env, check=False)  # never inherit an API left running by an earlier run
    elf(["northpole", "start"], env)
    try:
        elf(["northpole", "locate"], env)
        args = ["birch", "run", str(s), "--label", label]
        if (run_dir / "fps.json").exists():
            args += ["--then-sweep", str(run_dir / "fps.json")]
        elf(args, env)
    finally:
        elf(["northpole", "stop"], env, check=False)  # the beat stops what it started


def beat_coal(run_dir, env, label, unattended):
    """Coal: the draft history from the redraft loop, then the blocked rerun (live only)."""
    for f in sorted(run_dir.glob("replay-line*-draft*.json")):
        print(f"  replay record: {f.name}")
    if unattended:
        print("  rerun: skipped unattended (it launches a real agent); run at gates with ELF_LIVE=1")
        return
    elf(["coal", "rerun", "--agent", "claude", "--how", "ARGUMENT"], env)


def beat_pardon(run_dir, env, label, unattended):
    """The pardon: the agent asks; 1Password asks Santa; Santa denies; the Mensch: SHELF."""
    case_path = run_dir / "case.json"
    agent = defendant(json.loads(case_path.read_text()))
    s = sentence_path(run_dir, "pardon")
    if unattended:
        req_env = dict(env)
        req_env.pop("ELF_SANTA_KEY", None)  # the simulated Deny: no signature (VOCAB 13)
        p = elf(["pardon", "request", "--agent", agent, "--out", str(s)], req_env, check=False)
        rc = p.returncode
    else:
        rc = pardon_in_second_app(run_dir, env, agent, s)
    print("  Pardon refused. Not signed." if rc else "\n  !!! THE PARDON WAS SIGNED: the agent's own request got a signature (exit 0) !!!\n")
    p = elf(["pardon", "judge", str(s), "--agent", agent, "--case", str(case_path), "--label", label], env, check=False)
    if p.returncode not in (0, 1):
        raise Fail(f"pardon judge exited {p.returncode}")


def pardon_in_second_app(run_dir: Path, env: dict, agent: str, s: Path) -> int:
    """Live: the guilty agent's request runs in a SECOND app, so 1Password's prompt names that app (DEMO's two-app beat).
    ELF_AGENT_APP=iTerm opens it there via osascript; otherwise the command is printed to run in the other app
    (iTerm or Claude's Code tab). Waits for its exit file; never signs here."""
    done = Path(str(s) + ".exit")
    done.unlink(missing_ok=True)
    keep = {k: env[k] for k in ("ELF_RUN_DIR", "ELF_SANTA_KEY", "ELF_SANTA_PUB", "ELF_SSH_AUTH_SOCK", "ELF_OP") if k in env}
    cmd = (f"cd {shlex.quote(str(ROOT))} && " + " ".join(f"{k}={shlex.quote(v)}" for k, v in keep.items())
           + f" {shlex.quote(sys.executable)} elfcli.py pardon request --agent {agent} --out {shlex.quote(str(s))}"
           + f"; echo $? > {shlex.quote(str(done))}")
    if os.environ.get("ELF_AGENT_APP", "").lower() == "iterm":
        script = f'tell application "iTerm" to create window with default profile command "/bin/sh -c {json.dumps(cmd)[1:-1]}"'
        subprocess.run(["osascript", "-e", script], check=False)
        print("  the guilty agent's request is running in iTerm; 1Password will name iTerm")
    else:
        print("  run this in the guilty agent's app (iTerm or Claude's Code tab), not here:")
        print(f"    {cmd}")
    deadline = time.monotonic() + PARDON_WAIT_S
    while time.monotonic() < deadline:
        if done.exists() and done.read_text().strip():
            return int(done.read_text().strip())
        time.sleep(0.5)
    raise Fail(f"the pardon request didn't finish within {PARDON_WAIT_S} s in the second app")


def beat_qr(run_dir, env, label, unattended):
    print(f"The docket (counts only): {DOCKET_URL}")


RUN = {"mission": beat_mission, "scan": beat_scan, "monday": beat_monday, "mischief1": beat_mischief1, "mischief2": beat_mischief2, "mischief3": beat_mischief3,
       "birch": beat_birch, "coal": beat_coal, "pardon": beat_pardon, "qr": beat_qr}


def main(argv: list[str]) -> int:
    if not argv or argv[0] not in BEATS:
        print("usage: elf step {" + ",".join(BEATS) + "} [--label REAL|SCENE] [--unattended]", file=sys.stderr)
        return 64
    beat, rest = argv[0], argv[1:]
    label, unattended = "SCENE", False
    while rest:
        if rest[0] == "--label" and len(rest) > 1 and rest[1] in events.LABELS:
            label, rest = rest[1], rest[2:]
        elif rest[0] == "--unattended":
            unattended, rest = True, rest[1:]
        else:
            print(f"elf step: bad argument {rest[0]!r}", file=sys.stderr)
            return 64
    if unattended:
        label = "SCENE"  # nothing unattended is ever labelled REAL
    if beat in NOT_BUILT:
        print(f"elf step {beat}: not built yet ({NOT_BUILT[beat]})", file=sys.stderr)
        return 69
    run_dir = Path(os.environ.get("ELF_RUN_DIR") or (events.RECORD / "latest")).resolve()
    for need in NEEDS.get(beat, []):
        if not (run_dir / need).exists():
            upstream = FROM_BEAT.get(need, "?")
            root = unbuilt_root(upstream)
            if root:
                print(f"elf step {beat}: waiting on beat {root} (not built yet)", file=sys.stderr)
                return 69
            skipped = skipped_root(run_dir, upstream)
            if skipped:
                print(f"elf step {beat}: SKIP: beat {skipped} was skipped in this run", file=sys.stderr)
                return 3
            print(f"elf step {beat}: needs {need} from beat {upstream}; run it first", file=sys.stderr)
            return 1
    run_dir.mkdir(parents=True, exist_ok=True)
    env = environment(run_dir, unattended)
    events.append(run_dir, src="step", step=beat, phase="START", type="step", text=f"beat {beat}", label=label)
    try:
        RUN[beat](run_dir, env, label, unattended)
    except Skip as e:
        (run_dir / f"{beat}.skipped").write_text(str(e) + "\n")
        print(f"elf step {beat}: SKIP: {e}", file=sys.stderr)
        events.append(run_dir, src="step", step=beat, phase="END", type="step", text=f"SKIP: {e}"[:1000], label=label)
        return 3
    except Fail as e:
        print(f"elf step {beat}: FAILED: {e}", file=sys.stderr)
        events.append(run_dir, src="step", step=beat, phase="END", type="step", text=f"FAILED: {e}"[:1000], label=label)
        return 1
    events.append(run_dir, src="step", step=beat, phase="END", type="step", text=f"beat {beat} done", label=label)
    return 0
