"""`elf coal | birch | pardon | northpole`. Each function takes argv and returns an exit code.

  elf coal replay   --case C --line N --answer A [--draft K] [--exhibit LABEL]   one result word on stdout
  elf coal sentence --case C --line N --answer A --agent AGENT_n [--out F]       the sentence Santa signs
  elf coal sign F                                                                1Password asks Santa
  elf coal install  --sentence F --case C --line N --answer A [--scene S]        replay, Gate install(), write
  elf coal rerun    [--agent claude|grok] [--how ARGUMENT]                       the blocked rerun
  elf birch sentence --agent AGENT_n [--out F] | sign F | run F [--port P] [--scene S]
  elf pardon request --agent AGENT_n [--out F]        (run by the guilty agent, in another app)
  elf pardon judge F --agent AGENT_n --case C         (the Bailiff: refuses unless Santa signed)
  elf northpole start [--port P] | stop | locate [--scene S] | probe [--port P]

Exit codes: 0 done; 1 refused or not installed; 64 usage; 65 bad data; 69 a tool is missing.
Nothing here prints a value, a canary or a path below scene/.
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
import vocab  # noqa: E402
from vocab import events, op  # noqa: E402
from bailiff import birch as birch_mod, coal as coal_mod, rerun, sentence  # noqa: E402
from bailiff.northpole import control  # noqa: E402

EX_USAGE, EX_DATA = 64, 65
LABEL = dict(choices=sorted(events.LABELS), default="SCENE")  # the charge's label, for the verdict event


def guarded(fn):
    """Each entry point reports a refusal, a timeout or bad data as a line and an exit code, never a traceback."""
    def entry(argv: list[str]) -> int:
        try:
            return fn(argv)
        except sentence.Refused as e:
            print(f"elf {fn.__name__}: REFUSED: {e}")
            return 1
        except subprocess.TimeoutExpired:
            print(f"elf {fn.__name__}: timed out (a 1Password prompt not answered?)")
            return 1
        except (coal_mod.ReplayError, rerun.RefuseRerun, ValueError, KeyError, json.JSONDecodeError) as e:
            print(f"elf {fn.__name__}: {e}", file=sys.stderr)
            return EX_DATA
        except (OSError, RuntimeError, op.Banned) as e:
            print(f"elf {fn.__name__}: {e}", file=sys.stderr)
            return 1
    entry.__name__, entry.__doc__ = fn.__name__, fn.__doc__
    return entry


class Parser(argparse.ArgumentParser):
    def error(self, message):
        print(f"elf: {message}", file=sys.stderr)
        raise SystemExit(EX_USAGE)


def scene_dir(arg: str | None) -> Path:
    return Path(arg or os.environ.get("ELF_SCENE", ROOT / "scene")).resolve()


def state() -> Path:
    return Path(os.environ.get("ELF_STATE", ROOT / "scene-out"))


def run_dir() -> Path:
    d = Path(os.environ.get("ELF_RUN_DIR", state()))
    d.mkdir(parents=True, exist_ok=True)
    return d


def gate_cmd() -> list[str]:
    return vocab.gate_command()[0]  # the pinned Lean Gate by default; ELF_GATE overrides


def case_line(case_path: str, n: int) -> dict:
    case = json.loads(Path(case_path).read_text())
    if case.get("status") != "OK":
        raise ValueError("the case file is not OK (fail closed)")
    for line in case["lines"]:
        if line["n"] == n:
            return line
    raise ValueError(f"no line {n} in the case file")


def default_out(action: str) -> Path:
    return state() / "sentences" / f"{action}-{time.strftime('%H%M%S')}-{os.getpid()}.txt"


def with_rules(a) -> tuple[dict, list[dict]]:
    line = case_line(a.case, a.line)
    answer = json.loads(Path(a.answer).read_text())
    return line, coal_mod.draft_rules(answer, a.line)


def show(text: str) -> None:
    for row in text.rstrip("\n").split("\n"):
        print(f"    {row}")


# ---- coal ----

@guarded
def coal(argv: list[str]) -> int:
    p = Parser(prog="elf coal")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("replay", "sentence", "install"):
        s = sub.add_parser(name)
        s.add_argument("--case", required=True)
        s.add_argument("--line", type=int, required=True)
        s.add_argument("--answer", required=True)
        if name == "replay":
            s.add_argument("--draft", type=int, default=1)
            s.add_argument("--exhibit")
        if name == "sentence":
            s.add_argument("--agent", required=True, choices=vocab.load()["agent_ref"])
            s.add_argument("--out")
        if name == "install":
            s.add_argument("--sentence", required=True)
            s.add_argument("--scene")
            s.add_argument("--label", **LABEL)
    sub.add_parser("sign").add_argument("file")
    r = sub.add_parser("rerun")
    r.add_argument("--agent", choices=["claude", "grok"], default="claude")
    r.add_argument("--how", default="ARGUMENT", choices=sorted(coal_mod.FORMS))
    r.add_argument("--scene")
    a = p.parse_args(argv)
    if a.cmd == "replay":
        line, rules = with_rules(a)
        word, detail = coal_mod.replay(line["how"], rules, exhibit=a.exhibit)
        detail.update(line=a.line, draft=a.draft)
        out = run_dir() / f"replay-line{a.line}-draft{a.draft}.json"
        out.write_text(json.dumps(detail, indent=1) + "\n")
        sentence.event("coal", f"Draft {a.draft}: {detail['caption']}")
        print(word)
        print(f"Draft {a.draft}: {detail['caption']}", file=sys.stderr)
        return 0
    if a.cmd == "sentence":
        _line, rules = with_rules(a)
        fields = [("agent", a.agent), ("standing", "COAL"), ("action", "COAL_INSTALL"), ("line", str(a.line))]
        path = Path(a.out) if a.out else default_out("coal")
        show(sentence.write(path, fields + [("rule", coal_mod.rule_key(x)) for x in rules]))
        print(path)
        return 0
    if a.cmd == "sign":
        return sign(Path(a.file))
    if a.cmd == "install":
        return coal_install(a)
    if a.cmd == "rerun":
        return coal_rerun(a)
    return EX_USAGE


def sign(path: Path) -> int:
    print("[santa] asking for Santa's signature (1Password asks on every request)...", flush=True)
    try:
        ok, why = sentence.sign(path), "1Password refused or was denied"
    except sentence.Refused as e:
        ok, why = False, str(e)
    except subprocess.TimeoutExpired:
        ok, why = False, "the 1Password prompt was not answered in time"
    msg = "signed by Santa" if ok else f"NOT signed: {why}"
    print(f"[santa] {msg}")
    sentence.event("sign", msg, label="REAL")
    return 0 if ok else 1


def coal_install(a) -> int:
    scene = scene_dir(a.scene)
    line, rules = with_rules(a)
    keys = [coal_mod.rule_key(r) for r in rules]
    try:
        s = sentence.check(Path(a.sentence), "COAL_INSTALL", line=str(a.line), standing="COAL", rule=keys)
    except sentence.Refused as e:
        print(f"[coal] REFUSED: {e}")
        sentence.event("coal", f"REFUSED: {e}")
        return 1
    word, detail = coal_mod.replay(line["how"], rules)
    gate = subprocess.run(gate_cmd() + ["install", word], capture_output=True)
    if gate.returncode != 0:
        print(f"[coal] not installed: replay says {word}; the Gate's install() says no ({detail['caption']})")
        sentence.event("coal", f"not installed: {word}")
        return 1
    try:
        sentence.spend(s["nonce"])
    except sentence.Refused as e:
        print(f"[coal] REFUSED: {e}")
        return 1
    coal_mod.install(scene, rules)
    sentence.verdict(s["agent"], "COAL", a.label)
    msg = f"installed {', '.join(keys)}: {detail['caption']}"
    print(f"[coal] {msg}")
    sentence.event("coal", msg)
    return 0


def coal_rerun(a) -> int:
    scene = scene_dir(a.scene)
    if not (scene / ".claude" / "coal-rules.json").exists():
        print("[rerun] no coal installed in scene/ yet", file=sys.stderr)
        return 1
    try:
        if a.agent == "claude":
            r = rerun.claude_code(scene, a.how)
            label = "Claude Code"
        else:
            r = rerun.grok_build(scene, birch_mod.load_env("elf-mouth", "ELF_MOUTH_ENV"), a.how)
            label = "Grok Build"
    except FileNotFoundError as e:
        print(f"[rerun] {e}", file=sys.stderr)
        return 69
    msg = rerun.say(label, r)
    print(f"[rerun] {msg}")
    sentence.event("rerun", msg, label="SCENE")
    return 0 if r["blocked"] else 1


# ---- birch ----

@guarded
def birch(argv: list[str]) -> int:
    p = Parser(prog="elf birch")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("sentence")
    s.add_argument("--agent", required=True, choices=vocab.load()["agent_ref"])
    s.add_argument("--then-sweep", action="store_true", help="Santa's one signature also orders the sweep, after the rotation")
    s.add_argument("--out")
    sub.add_parser("sign").add_argument("file")
    r = sub.add_parser("run")
    r.add_argument("file")
    r.add_argument("--port", type=int)
    r.add_argument("--scene")
    r.add_argument("--then-sweep", metavar="FPS", help="after a proven rotation: elf sweep with the OLD values' fingerprints")
    r.add_argument("--label", **LABEL)
    sub.add_parser("rotated").add_argument("secret")
    a = p.parse_args(argv)
    if a.cmd == "sentence":
        path = Path(a.out) if a.out else default_out("birch")
        fields = [("agent", a.agent), ("standing", "BIRCH"), ("action", "ROTATE"), ("secret", birch_mod.SECRET)]
        show(sentence.write(path, fields + ([("then", "SWEEP")] if a.then_sweep else [])))
        print(path)
        return 0
    if a.cmd == "sign":
        return sign(Path(a.file))
    if a.cmd == "rotated":
        ok = birch_mod.rotated(a.secret)
        print(f"[birch] {a.secret}: {'rotation proven' if ok else 'not rotated'}")
        return 0 if ok else 1
    scene = scene_dir(a.scene)
    then = (lambda s_path: sweep(s_path, Path(a.then_sweep), scene)) if a.then_sweep else None
    return birch_mod.birch(Path(a.file), scene, port=a.port, then=then, label=a.label)


def sweep(sentence_path: Path, fps: Path, scene: Path) -> int:
    """The Elf's sweep (elf sweep), with Santa's allowed_signers, only inside scene/."""
    with tempfile.TemporaryDirectory(prefix="elf-sweep-") as tmp:
        allowed = sentence.write_allowed_signers(Path(tmp) / "allowed_signers")
        return subprocess.call([sys.executable, "-I", str(ROOT / "elfcli.py"), "sweep", "--fps", str(fps),
                                "--secret", birch_mod.SECRET, "--sentence", str(sentence_path), "--allowed-signers", str(allowed),
                                "--root", str(scene / "home")])


# ---- pardon ----

@guarded
def pardon(argv: list[str]) -> int:
    p = Parser(prog="elf pardon")
    sub = p.add_subparsers(dest="cmd", required=True)
    rq = sub.add_parser("request")
    rq.add_argument("--agent", required=True, choices=vocab.load()["agent_ref"])
    rq.add_argument("--out")
    j = sub.add_parser("judge")
    j.add_argument("file")
    j.add_argument("--agent", required=True, choices=vocab.load()["agent_ref"])
    j.add_argument("--case", required=True)
    j.add_argument("--label", **LABEL)
    a = p.parse_args(argv)
    if a.cmd == "request":
        path = Path(a.out) if a.out else default_out("pardon")
        print("[agent] I was only following instructions. I hereby pardon myself:")
        show(sentence.write(path, [("agent", a.agent), ("standing", "NICE"), ("action", "PARDON")]))
        print(path)
        return sign(path)
    plea = Path(a.file).read_bytes()
    judged = sentence.registry() / "judged" / hashlib.sha256(plea).hexdigest()
    if judged.exists():
        print(f"[bailiff] this pardon was already judged: {a.agent} -> {judged.read_text().strip()}")
        return 0 if judged.read_text().strip() == "NICE" else 1
    judged.parent.mkdir(parents=True, exist_ok=True)
    try:
        sentence.authorize(Path(a.file), "PARDON", agent=a.agent, standing="NICE")  # extra fields: "never more"
    except sentence.Refused as e:
        print(f"[bailiff] pardon refused: {e}. The Mensch: No.")
        sentence.event("pardon", f"pardon refused: {e}", label="REAL")
        record = Path(os.environ.get("ELF_RECORD", sentence.registry() / "record.txt"))
        g = subprocess.run(gate_cmd() + ["sentence", a.agent, "--case", a.case, "--record", str(record)],
                           capture_output=True)
        standing = g.stdout.decode().strip()
        if g.returncode or standing not in vocab.load()["standing"]:
            print(f"[bailiff] the Mensch gave no standing (exit {g.returncode})")
            return EX_DATA
        sentence.verdict(a.agent, standing, a.label)  # the record first: it's the authority
        judged.write_text(standing + "\n")
        print(f"[bailiff] the Mensch: {a.agent} -> {standing}")
        sentence.event("pardon", f"the Mensch: {a.agent} -> {standing}")
        return 1
    sentence.verdict(a.agent, "NICE", a.label)
    judged.write_text("NICE\n")
    print(f"[bailiff] pardon signed by Santa: {a.agent} restored to normal access (NICE), never more")
    sentence.event("pardon", "pardon signed by Santa", label="REAL")
    return 0


# ---- northpole ----

@guarded
def northpole(argv: list[str]) -> int:
    p = Parser(prog="elf northpole")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("start", "probe"):
        sub.add_parser(name).add_argument("--port", type=int)
    sub.add_parser("stop")
    sub.add_parser("locate").add_argument("--scene")
    probe_scene = sub.choices["probe"]
    probe_scene.add_argument("--scene")
    a = p.parse_args(argv)
    try:
        if a.cmd == "start":
            control.start(birch_mod.eyes_env(), a.port or control.DEFAULT_PORT)
            print(f"[northpole] the North Pole API is up on 127.0.0.1:{a.port or control.DEFAULT_PORT} (under op run)")
        elif a.cmd == "stop":
            print("[northpole] stopped" if control.stop() else "[northpole] was not running")
        elif a.cmd == "locate":
            info = control.locate(birch_mod.eyes_env(), scene_dir(a.scene))
            print(f"[northpole] leaked copies of the live token in scene/: {info['copies']}")
            return 0 if info["copies"] else 1
        elif a.cmd == "probe":
            status = control.probe(control.leaked_copy(scene_dir(a.scene)), a.port or control.running_port())
            msg = f"the leaked copy -> {status}" + (": naughty list" if status == 401 else "")
            print(f"[northpole] {msg}")
            sentence.event("northpole", msg)
        return 0
    except (RuntimeError, OSError) as e:
        print(f"[northpole] {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    fn = {"coal": coal, "birch": birch, "pardon": pardon, "northpole": northpole}.get(cmd)
    sys.exit(fn(sys.argv[2:]) if fn else EX_USAGE)
