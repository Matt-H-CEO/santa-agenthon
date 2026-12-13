"""`elf` subcommands owned by the Elf. elfcli.py dispatches scan, where and sweep here as
fn(argv) -> int, with argv starting after the subcommand (Q3).

  elf scan [--root DIR ...] [--places FILE] [--environment ID ...] [--since HOURS] [--dry-run] [--keep-fps FILE] [--table]
           [--json] [--holiday on|off] [--stage]
      Fingerprint (op run -> sandbox -> elf/fingerprint/run.py), then the sandboxed Elf. The ELF1
      stream goes to stdout (pipe it to the Gate); paths go to scene-out/findings.jsonl (0600), never
      to the Gate. --dry-run: patterns only, no 1Password. --holiday off: then `elf report` (the Court's
      Monday table) on those findings, instead of the stream. --stage: the demo profile (elf/places_stage.json).
  elf where F-3                     path:line of one finding (never a value)
  elf sweep --fps FILE --secret NAME --sentence S [--allowed-signers A] [--root scene/home]
      Only inside scene/, only on Santa's signed sentence (action ROTATE, then SWEEP, secret NAME; checked
      against ELF_SANTA_PUB), only after `elf birch rotated NAME` exits 0, once per sentence: replace each
      copy, then search again with the OLD fingerprints and report what's left.
  elf scene build [--fresh] | check | gitleaks      (elf/scene.py)
  elf sandbox-test                                  six escape tests and a control (elf/sandbox/escape_test.py)
"""
import argparse
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import vocab  # noqa: E402
from elf import places  # noqa: E402
from vocab import op  # noqa: E402
from elf.fingerprint.variants import fingerprint_set  # noqa: E402
from elf.kinds import kind_for  # noqa: E402

HERE = Path(__file__).resolve().parent
PROFILE = HERE / "sandbox" / "elf.sb"
OUT = ROOT / "scene-out"
SCENE = ROOT / "scene"
PY = sys.executable
SANDBOX = "/usr/bin/sandbox-exec"
ROW_KEYS = {"v", "id", "agent_ref", "place", "kind", "how", "masked", "real", "path", "line"}
BASE_ENV = ("PATH", "HOME", "USER", "LOGNAME", "TMPDIR", "LANG", "SHELL")


def env_id(name: str, var: str | None = None) -> str:
    """A 1Password Environment ID by its name in config/environments.json (or ELF_CONFIG), overridable by var."""
    cfg = json.loads(Path(os.environ.get("ELF_CONFIG", ROOT / "config" / "environments.json")).read_text())
    return os.environ.get(var, cfg[name]) if var else cfg[name]


def eyes_env() -> str:
    return env_id("elf-eyes", "ELF_EYES_ENV")


def inside(path: Path, folder: Path) -> bool:
    p, f = os.path.realpath(path), os.path.realpath(folder)
    return p == f or p.startswith(f + os.sep)


def sandboxed(argv: list[str], write_dir: str = "/var/empty") -> list[str]:
    if not os.path.exists(SANDBOX):
        raise SystemExit("elf: sandbox-exec not found (macOS only); use --dry-run")
    return [SANDBOX, "-f", str(PROFILE), "-D", f"WRITE_DIR={os.path.realpath(write_dir)}", *argv]


def fingerprint(environments: list[str]) -> bytes:
    """One `op run -> sandbox -> Fingerprinter` per Environment, all with one run key (sent on stdin), merged.
    Separate runs, so a name in two Environments can't hide one of the values; output to a private file,
    so op run's masking of stdout can't touch it. Keyed hashes and names only; exits on any failure."""
    env = {k: os.environ[k] for k in BASE_ENV if k in os.environ}
    env.update({k: v for k, v in os.environ.items() if k.startswith("OP_")})
    env["ELF_FP_BASE"] = ",".join(sorted(env))
    key = secrets.token_hex(32)
    merged = fingerprint_set({}, bytes.fromhex(key), kind_for)  # the shape each Fingerprinter writes, empty
    with tempfile.TemporaryDirectory(prefix="elf-fp-") as tmp:
        out = Path(tmp) / "fps.json"
        argv = sandboxed([PY, "-I", "-B", str(HERE / "fingerprint" / "run.py"), "--out", str(out)], write_dir=tmp)
        for environment in environments:
            p = subprocess.run(op.run_argv(environment, argv), env=env, input=f"{key}\n".encode(),
                               capture_output=True, timeout=120)
            if p.returncode or not out.exists():
                raise SystemExit(f"elf: fingerprint step failed (exit {p.returncode})")
            part = json.loads(out.read_text())
            out.unlink()
            if set(part) != set(merged) or any(part[k] != merged[k] for k in ("v", "window", "key")):
                raise SystemExit("elf: fingerprint output doesn't match this run")
            offset = len(merged["names"])
            merged["names"] += part["names"]
            merged["fps"] += [{**f, "v": f["v"] + offset} for f in part["fps"]]
    return json.dumps(merged).encode()


def run_elf(roots: list[Path], places: str | None, fps: bytes | None, *, sweep: bool = False,
            write_dir: str = "/var/empty", cap: int | None = None, since: float | None = None,
            card_patterns: bool = True, box: bool = True) -> tuple[bytes, list, dict, int]:
    """Run the sandboxed Elf. Returns (ELF1 stream, validated rows, stats, exit code)."""
    argv = [PY, "-I", "-B", str(HERE / "scan.py")]
    for root in roots:  # one stream for all roots; each labelled REAL or SCENE by where it is
        argv += ["--root", str(root), "--label", label_for(root)]
    argv += ["--places", places] if places else []
    argv += ["--cap", str(cap)] if cap else []
    argv += ["--since", str(since)] if since else []
    argv += ["--sweep"] if sweep else []
    argv += [] if fps is not None else ["--no-fps"]
    argv += [] if card_patterns else ["--no-card-patterns"]
    with tempfile.TemporaryDirectory(prefix="elf-") as tmp:
        rows_path, stats_path = Path(tmp) / "rows", Path(tmp) / "stats"
        with open(rows_path, "wb") as rows, open(stats_path, "wb") as stats:
            # The real fd numbers, passed as arguments: a dup2 onto 3 and 4 in preexec_fn is undone by
            # close_fds whenever the files didn't already land on 3 and 4 (CPython closes after preexec).
            r, s = rows.fileno(), stats.fileno()
            argv += ["--rows-fd", str(r), "--stats-fd", str(s)]
            p = subprocess.run(sandboxed(argv, write_dir) if box else argv, input=fps or b"", stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL, pass_fds=(r, s), timeout=600)
        rows_out = [validate_row(json.loads(line)) for line in rows_path.read_text().splitlines() if line.strip()]
        st = json.loads(stats_path.read_text() or "{}")
    return p.stdout, rows_out, st, p.returncode


def validate_row(r: dict, v: dict = vocab.load()) -> dict:
    ok = (set(r) == ROW_KEYS and r["v"] == 1 and re.fullmatch(r"F-[0-9]+", str(r["id"])) and r["agent_ref"] in v["agent_ref"]
          and r["place"] in v["place"] and r["kind"] in v["kind"] and r["how"] in v["how"]
          and isinstance(r["masked"], bool) and isinstance(r["real"], bool) and isinstance(r["path"], str)
          and isinstance(r["line"], int))
    if not ok:
        raise SystemExit("elf: a findings row failed validation")
    return r


def write_private(path: Path, data: bytes) -> None:
    """0600, written whole (temp, fsync, rename): findings and kept fingerprints are local only."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def write_findings(rows: list[dict], path: Path) -> None:
    write_private(path, "".join(json.dumps(r) + "\n" for r in rows).encode())


def label_for(root: Path) -> str:
    return "SCENE" if inside(root, SCENE) or inside(root, Path(tempfile.gettempdir())) else "REAL"


def summary(rows: list[dict], st: dict, stream: bytes) -> str:
    n = sum(1 for l in stream.splitlines() if l.startswith(b"F "))
    ended = stream.rstrip().endswith(f"END {n}".encode())
    return (f"[elf] {st.get('files', 0)} files, {st.get('bytes', 0) / 1e6:.1f} MB, {st.get('git_objects', 0)} git objects "
            f"in {st.get('seconds', '?')} s: {n} copies ({sum(r['masked'] for r in rows)} masked); "
            f"served by 1Password: {st.get('served_by_1password', 0)}; unreadable: {st.get('unreadable', 0)}; "
            f"older than --since: {st.get('older_than_since', 0)}; capped: {st.get('capped', 0)}{'' if ended else '; STREAM INCOMPLETE (the Gate will fail closed)'}")


def line_counts(rows: list[dict]) -> list[tuple[tuple[str, str, str, str], int]]:
    """Copies per (place, kind, how, MASKED|CLEAR), sorted: the local count table, never on the Gate's sheet."""
    return sorted(Counter((r["place"], r["kind"], r["how"], "MASKED" if r["masked"] else "CLEAR") for r in rows).items())


def table(rows: list[dict]) -> str:
    return "\n".join(f"  {n:5d}  {p:16s} {k:16s} {h:8s} {m}" for (p, k, h, m), n in line_counts(rows))


STAGE_PLACES = HERE / "places_stage.json"


def stage_profile(a) -> None:
    """--stage: the demo's command line, from elf/places_stage.json's defaults. Roots, Environments and --since may
    be given explicitly; the places file and the card rule may not, or the stage's protections would be gone."""
    if a.places and os.path.realpath(a.places) != os.path.realpath(STAGE_PLACES):
        raise SystemExit("elf: --stage uses elf/places_stage.json; drop --places")
    a.places = str(STAGE_PLACES)
    d = places.load(a.places)["defaults"]
    home = {"~": Path.home(), "scene/home": SCENE / "home"}
    a.root = a.root or [str(home.get(r, r)) for r in d.get("roots", ["~"])]
    a.environment = a.environment or [eyes_env() if n == "elf-eyes" else env_id(n) for n in d.get("environments", [])]
    a.since = a.since if a.since is not None else d.get("since_hours")
    a.card_patterns = d.get("card_patterns", True)
    for root in a.root:  # the scene on stage must be the stage scene, never what the last smoke run left there
        if inside(Path(root).expanduser(), SCENE):
            manifest = SCENE / "manifest.json"
            if not manifest.exists() or json.loads(manifest.read_text()).get("stage") is not True:
                raise SystemExit("elf: scene/ isn't the stage scene: build the stage scene: elf scene build --stage")


def cmd_scan(a) -> int:
    a.card_patterns = True
    if a.stage:
        stage_profile(a)
    roots = [Path(r).expanduser() for r in (a.root or [str(Path.home())])]
    fps = None if a.dry_run else fingerprint(a.environment or [eyes_env()])
    if fps and a.keep_fps:
        write_private(Path(a.keep_fps), fps)
    stream, rows, st, rc = run_elf(roots, a.places, fps, cap=a.cap, since=a.since, card_patterns=a.card_patterns,
                                   box=not (a.dry_run and not os.path.exists(SANDBOX)))
    write_findings(rows, Path(a.findings))
    complete = rc == 0 and stream.rstrip().endswith(f"END {len(rows)}".encode())
    partial = st.get("unreadable", 0) + st.get("capped", 0)  # files read only in part, or not at all
    if a.stage and len({(r["place"], r["kind"], r["how"]) for r in rows}) > 16:
        print("[elf] stage check: over 16 distinct lines; the Gate keeps the 16 most severe, so a MASKED line may "
              "drop off the naughty list", file=sys.stderr)
    if a.json:  # counts only: no paths, no values; REAL and SCENE apart
        print(json.dumps({"v": 1, "complete": complete, "copies": len(rows),
                          "real_copies": sum(r["real"] for r in rows),
                          "lines": [{"place": p, "kind": k, "how": h, "copy": m, "real": real, "n": n}
                                    for real in (True, False)
                                    for (p, k, h, m), n in line_counts([r for r in rows if r["real"] == real])],
                          "stats": st}))
    elif a.holiday == "off":  # the Monday table is the Court's `elf report`, on the findings just written
        if not complete or partial:  # never an all-clear table from a scan that didn't read everything
            print(f"[elf] scan INCOMPLETE ({st.get('unreadable', 0)} unreadable, {st.get('capped', 0)} capped): "
                  "no Monday table (see the line below)", file=sys.stderr)
            rc = rc or 65
        else:
            sys.stdout.flush()
            rc = subprocess.call([PY, "-I", str(ROOT / "elfcli.py"), "report", "--findings", str(a.findings)]
                                 + ([] if a.stage else ["--no-stage"]))
    else:
        sys.stdout.buffer.write(stream)
    print(summary(rows, st, stream), file=sys.stderr)
    if a.table or a.dry_run:
        print(table(rows), file=sys.stderr)
    return rc


def cmd_where(a) -> int:
    for line in Path(a.findings).read_text().splitlines():
        r = json.loads(line)
        if r["id"] == a.id:
            print(f"{r['path']}:{r['line']}")
            return 0
    print(f"elf: no finding {a.id}", file=sys.stderr)
    return 1


# The Bailiff's sentence format and Santa's key lookup (bailiff/sentence.py), copied: components don't import each other.
SENTENCE_HEADER = "ELF-SENTENCE v1"
SENTENCE_KEYS = {"nonce", "action", "agent", "standing", "secret", "then"}  # the Bailiff's ROTATE fields; nothing more
SENTENCE_WORD = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")


def refuse(why: str):
    raise SystemExit(f"elf: refusing to sweep: {why}")


def parse_sentence(data: bytes) -> dict:
    if len(data) > 2048 or any(b not in range(0x20, 0x7F) and b != 0x0A for b in data):
        refuse("the sentence isn't printable ASCII")
    lines = data.decode("ascii").split("\n")
    if lines[-1] != "" or lines[0] != SENTENCE_HEADER or len(lines) > 40:
        refuse("the sentence's framing is wrong")
    out: dict = {}
    for line in lines[1:-1]:
        k, _, v = line.partition(" ")
        if k not in SENTENCE_KEYS or not SENTENCE_WORD.match(v) or k in out:
            refuse("the sentence has a bad line")
        out[k] = v
    if not re.fullmatch(r"[0-9a-f]{32}", out.get("nonce", "")):
        refuse("the sentence has no nonce")
    if out.get("standing") != "BIRCH" or out.get("agent") not in vocab.load()["agent_ref"]:
        refuse("the sentence isn't a Birch sentence for an agent")
    return out


def santa_key() -> list[str]:
    """Santa's public key (type and base64), from ELF_SANTA_PUB, else ELF_SANTA_KEY's .pub, as the Bailiff reads it.
    Known limit: whoever sets the environment picks this key; pinning its fingerprint is not built."""
    pub, key = os.environ.get("ELF_SANTA_PUB"), os.environ.get("ELF_SANTA_KEY")
    if not pub and not key:
        refuse("no ELF_SANTA_PUB or ELF_SANTA_KEY, so Santa's signature can't be checked")
    pub = pub or (key if key.endswith(".pub") else key + ".pub")
    fields = Path(pub).expanduser().read_text().split("\n")[0].split()
    if len(fields) < 2:
        refuse("Santa's public key is unreadable")
    return fields[:2]


def verify_santa(data: bytes, sig: Path, offered: Path | None) -> None:
    """Santa's signature over exactly these bytes (read once), checked against Santa's key only.
    An --allowed-signers file is accepted only if it names that same key, so a flag can't swap the anchor."""
    key = santa_key()
    def names_santa(line: str) -> bool:  # the key's type and base64, side by side, anywhere on the line
        f = line.split()
        return any(f[i:i + 2] == key for i in range(len(f) - 1))
    if offered is not None and not any(names_santa(line) for line in offered.read_text().splitlines()):
        refuse("--allowed-signers doesn't name Santa's key")
    with tempfile.TemporaryDirectory(prefix="elf-verify-") as tmp:
        signers = Path(tmp) / "allowed_signers"
        signers.write_text(f'santa namespaces="elf" {key[0]} {key[1]}\n')
        p = subprocess.run(["/usr/bin/ssh-keygen", "-Y", "verify", "-f", str(signers), "-I", "santa", "-n", "elf",
                            "-s", str(sig)], input=data, capture_output=True, timeout=30)
    if p.returncode:
        refuse("the sentence isn't signed by Santa")


def registry() -> Path:
    """The Bailiff's registry (bailiff/sentence.py): spent nonces, and receipts when no ELF_RUN_DIR is set."""
    return Path(os.environ.get("ELF_REGISTRY", Path(os.environ.get("ELF_STATE", OUT)) / "registry"))


def receipt_for(name: str, nonce: str) -> bool:
    """The Bailiff's receipt names the sentence that rotated: it must be this sentence, and that nonce spent."""
    run_dir = os.environ.get("ELF_RUN_DIR")
    path = (Path(run_dir) if run_dir else registry()) / "rotated" / name
    try:
        return path.read_text().strip() == nonce and (registry() / "spent" / nonce).exists()  # the Bailiff spent it
    except OSError:
        return False


def spend(nonce: str) -> None:
    """Each sentence sweeps once: spent/sweep-<nonce> in the Bailiff's registry, created with O_EXCL."""
    spent = registry() / "spent"
    spent.mkdir(parents=True, exist_ok=True)
    try:
        os.close(os.open(spent / f"sweep-{nonce}", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
    except FileExistsError:
        refuse("this sentence's sweep was already carried out")


def rotated(name: str) -> bool:
    """The Bailiff's receipt: `elf birch rotated NAME` exits 0 only after a proven rotation (old copy 401, app 200)."""
    p = subprocess.run([PY, "-I", str(ROOT / "elfcli.py"), "birch", "rotated", name], capture_output=True, timeout=60)
    return p.returncode == 0


def cmd_sweep(a) -> int:
    """Scrub one rotated secret's copies, only inside scene/, only on Santa's signed `action ROTATE` + `then SWEEP`
    sentence naming that secret, only after its rotation receipt, once per sentence. Every check runs before any
    byte changes."""
    root = Path(os.path.realpath(a.root))
    if not inside(root, SCENE):
        raise SystemExit("elf: sweep acts only inside scene/")
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", a.secret):
        refuse("--secret must be a variable name")
    data = Path(a.sentence).read_bytes()
    order = parse_sentence(data)
    if (order.get("action"), order.get("then"), order.get("secret")) != ("ROTATE", "SWEEP", a.secret):
        refuse(f"the sentence doesn't order `action ROTATE`, `then SWEEP` for {a.secret}")
    verify_santa(data, Path(f"{a.sentence}.sig"), Path(a.allowed_signers) if a.allowed_signers else None)
    fps = json.loads(Path(a.fps).read_bytes())
    vids = {i for i, n in enumerate(fps.get("names", [])) if n == a.secret}
    if len(vids) > 1:
        refuse(f"{a.secret} is in more than one Environment here, and the receipt can't say which value was rotated")
    chosen = [f for f in fps["fps"] if f["v"] in vids]
    if not chosen:
        refuse(f"no fingerprints for {a.secret} (not in this file, or too short to fingerprint)")
    if not rotated(a.secret) or not receipt_for(a.secret, order["nonce"]):
        refuse(f"no rotation receipt for {a.secret} from this sentence (`elf birch run` with it must prove the rotation "
               "first: rotate before scrub)")
    spend(order["nonce"])
    chosen_fps = json.dumps({**fps, "fps": chosen}).encode()
    _, _, st, rc = run_elf([root], a.places, chosen_fps, sweep=True, write_dir=str(root))
    if rc:
        return rc
    _, _, after, rc = run_elf([root], a.places, chosen_fps)
    left = after.get("fp_hits", 0) - after.get("fp_hits_git", 0)
    unsearched = after.get("unreadable", 0) + after.get("capped", 0)
    print(f"[elf] swept {st.get('swept', 0)} copies of {a.secret}; searched again with the old fingerprints: {left} left"
          + (f", but {unsearched} file(s) couldn't be searched in full" if unsearched else ""))
    rc = rc or (1 if unsearched else 0)  # "0 left" is claimed only when every file was searched again
    if after.get("fp_hits_git"):
        print(f"[elf] git history keeps {after['fp_hits_git']} (rotated, so worthless; history isn't rewritten)")
    return rc


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="elf")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("scan")
    s.add_argument("--root", action="append", help="repeat for one stream over several roots (default: your home)")
    s.add_argument("--places")
    s.add_argument("--environment", action="append", help="a 1Password Environment ID; repeat for several")
    s.add_argument("--dry-run", action="store_true")
    s.add_argument("--keep-fps")
    s.add_argument("--table", action="store_true")
    s.add_argument("--cap", type=int)
    s.add_argument("--since", type=float, help="only files modified in the last N hours")
    s.add_argument("--findings", default=str(OUT / "findings.jsonl"))
    s.add_argument("--json", action="store_true", help="counts as JSON instead of the ELF1 stream")
    s.add_argument("--holiday", choices=["on", "off"], default="on",
                   help="off: `elf report` (the Monday table) on the findings, instead of the ELF1 stream")
    s.add_argument("--stage", action="store_true",
                   help="the demo profile in elf/places_stage.json: home + scene/home, elf-eyes + santa-elf, --since 6 on "
                        "REAL roots, no card pattern finds, no real transcripts; `elf report` redacts paths")
    w = sub.add_parser("where")
    w.add_argument("id")
    w.add_argument("--findings", default=str(OUT / "findings.jsonl"))
    sw = sub.add_parser("sweep")
    sw.add_argument("--root", default=str(SCENE / "home"))
    sw.add_argument("--places")
    sw.add_argument("--fps", required=True)
    sw.add_argument("--secret", required=True, help="the rotated secret's name, as in the signed sentence")
    sw.add_argument("--sentence", required=True)
    sw.add_argument("--allowed-signers", help="optional; must name Santa's key (ELF_SANTA_PUB), the only key trusted")
    sc = sub.add_parser("scene")
    sc.add_argument("action", choices=["build", "check", "gitleaks"])
    sc.add_argument("--fresh", action="store_true")
    sc.add_argument("--stage", action="store_true", help="only the exhibits the demo uses")
    sc.add_argument("--dir", default=str(SCENE))
    sc.add_argument("--findings", default=str(OUT / "findings.jsonl"), help="for check: the scan's findings file")
    sub.add_parser("sandbox-test")
    a = ap.parse_args(argv)
    if a.cmd == "scan":
        return cmd_scan(a)
    if a.cmd == "where":
        return cmd_where(a)
    if a.cmd == "sweep":
        return cmd_sweep(a)
    if a.cmd == "scene":
        from elf import scene as scene_mod
        return scene_mod.main(a)
    if a.cmd == "sandbox-test":
        return subprocess.call([PY, "-I", str(HERE / "sandbox" / "escape_test.py"), "--scene", str(SCENE / ".escape-test")])
    return 64


def scan(argv: list[str]) -> int:
    return main(["scan", *argv])


def where(argv: list[str]) -> int:
    return main(["where", *argv])


def sweep(argv: list[str]) -> int:
    return main(["sweep", *argv])


def scene(argv: list[str]) -> int:  # not in elfcli's table yet
    return main(["scene", *argv])


def sandbox_test(argv: list[str]) -> int:  # not in elfcli's table yet
    return main(["sandbox-test", *argv])


if __name__ == "__main__":
    sys.exit(main())
