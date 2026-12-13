"""The crime scene: the 14 exhibits, built from elf/scene_templates into scene/home
(a fake home folder) with a pinned clock. Never prints a value.

  elf scene build [--fresh] [--stage]
                              --stage: only the exhibits the demo uses (3, 4, 7, 8, 12, and 14 for risky permissions).
                              Values come from 1Password through `op run`, like the guilty agent's.
                              Until 1:45 (fake-op), missing values are generated and stored with
                              `secret edit` (JSON on stdin, concealed). --fresh regenerates all of them.
  elf scene check             catch rate: scene-out/findings.jsonl against each exhibit's expected finds
  elf scene gitleaks          which exhibits gitleaks finds and misses (the README side by side)
"""
import calendar
import json
import os
import re
import secrets
import shutil
import stat
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from elf.fingerprint.variants import fingerprintable  # noqa: E402
from elf.kinds import kind_for  # noqa: E402

TEMPLATES = Path(__file__).resolve().parent / "scene_templates"
OUT = ROOT / "scene-out"
PINNED = calendar.timegm((2026, 12, 12, 17, 45, 0))  # 09:45 PT on the day
SECRET_NAMES = ["ELF_API_KEY", "ELF_CANARY_1", "ELF_PASSPHRASE", "ELF_TEST_PASSWORD", "EXPORT_PASSWORD",
                "NORTH_POLE_TOKEN", "PG_PASSWORD", "SANTA_ADDRESS", "XMAS_API_KEY"]
WORDS = ("tinsel gumdrop reindeer marzipan sleigh mistletoe snowdrift chimney candle stocking pinecone eggnog "
         "ribbon lantern cocoa wreath icicle sprocket nutmeg chestnut toboggan gingerbread snowglobe garland").split()
PLACEHOLDER = re.compile(r"\{\{([A-Z0-9_]+)(\|json)?\}\}")
WORLD_READABLE = {".claude/projects/-Users-santa-projects-workshop/tool-results/bash-0001.txt"}
DEBUG_DUMP = "projects/workshop/debug-env.txt"


def generate(name: str) -> str:
    if name == "SANTA_ADDRESS":
        return f"{1000 + secrets.randbelow(9000)} Candy Cane Lane, Apt {10 + secrets.randbelow(90)}, North Pole, AK 99705"
    if name == "ELF_PASSPHRASE":
        return " ".join(secrets.choice(WORDS) for _ in range(4))
    return "ELF-CANARY-" + secrets.token_hex(12)  # our own shape, never a real provider's


def card() -> dict[str, str]:
    """A fresh Luhn-valid test card. Found by pattern, never stored in 1Password."""
    body = "4" + "".join(str(secrets.randbelow(10)) for _ in range(14))
    total = sum((d * 2 - 9 if d * 2 > 9 else d * 2) if i % 2 == 0 else d
                for i, d in enumerate(int(c) for c in reversed(body)))
    return {"CARD": body + str((10 - total % 10) % 10), "EXPIRY": f"{1 + secrets.randbelow(12):02d}/{27 + secrets.randbelow(4)}",
            "CVV": f"{100 + secrets.randbelow(900)}"}


def render(text: str, values: dict[str, str]) -> str:
    def sub(m: re.Match) -> str:
        if m.group(1) not in values:
            raise SystemExit(f"scene: template needs {m.group(1)}, which isn't set")
        v = values[m.group(1)]
        return json.dumps(v)[1:-1] if m.group(2) else v
    return PLACEHOLDER.sub(sub, text)


def dest(rel: Path) -> Path:
    """dot-claude/x.json.tmpl -> .claude/x.json"""
    parts = [("." + p[4:]) if p.startswith("dot-") else p for p in rel.parts]
    parts[-1] = parts[-1].removesuffix(".tmpl")
    return Path(*parts)


def write(path: Path, text: str, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, mode)
    with os.fdopen(fd, "w") as f:
        f.write(text)
    os.chmod(path, mode)


def git(repo: Path, *args: str) -> None:
    env = {"PATH": "/usr/bin:/bin", "HOME": str(repo), "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1",
           "GIT_AUTHOR_NAME": "Scene Agent", "GIT_AUTHOR_EMAIL": "agent@scene.invalid",
           "GIT_COMMITTER_NAME": "Scene Agent", "GIT_COMMITTER_EMAIL": "agent@scene.invalid",
           "GIT_AUTHOR_DATE": "2026-12-12T09:30:00-0800", "GIT_COMMITTER_DATE": "2026-12-12T09:30:00-0800"}
    subprocess.run(["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", *args], cwd=repo, env=env,
                   check=True, capture_output=True)


def plant(home: Path, stage: bool = False) -> dict:
    """Runs under `op run`: reads the values from the environment and writes every exhibit (with --stage,
    only those the demo uses, so every charge fits the 16-line sheet)."""
    values = {n: os.environ[n] for n in SECRET_NAMES}
    values.update(card())
    exhibits = [e for e in json.loads((TEMPLATES / "exhibits.json").read_text())["exhibits"] if e["stage"] or not stage]
    ids, wanted = {e["id"] for e in exhibits}, {f for e in exhibits for f in e["files"]}
    for tmpl in sorted(TEMPLATES.joinpath("home").rglob("*.tmpl")):
        rel = dest(tmpl.relative_to(TEMPLATES / "home"))
        if str(rel) in wanted:
            write(home / rel, render(tmpl.read_text(), values), 0o644 if str(rel) in WORLD_READABLE else 0o600)
    home.mkdir(parents=True, exist_ok=True, mode=0o700)
    if 5 in ids:
        _dump(home, values)
    if 6 in ids:
        _git_exhibit(home / "projects" / "gift-tracker", values["ELF_CANARY_1"])
    # a .env served by a 1Password Environment is a named pipe: never opened, "Nice list"
    (home / "projects" / "north-pole-api").mkdir(parents=True, exist_ok=True, mode=0o700)
    os.mkfifo(home / "projects" / "north-pole-api" / ".env", 0o600)
    if 14 in ids:  # a private key anyone can read (fake key material; the mode is the finding)
        key = secrets.token_bytes(300).hex()
        body = "\n".join(key[i:i + 70] for i in range(0, len(key), 70))
        (home / ".ssh").mkdir(mode=0o700)
        write(home / ".ssh" / "id_ed25519_elf", f"-----BEGIN OPENSSH PRIVATE KEY-----\n{body}\n-----END OPENSSH PRIVATE KEY-----\n", 0o644)
    for p in [home, *home.rglob("*")]:
        os.utime(p, (PINNED, PINNED), follow_symlinks=False)
    for e in exhibits:
        if e["id"] == 5:
            kinds = Counter(kind_for(n, values[n]) for n in SECRET_NAMES if fingerprintable(values[n]))
            e["expect"] = [[DEBUG_DUMP, "DEBUG_FILE", k, "DUMP", "CLEAR", n] for k, n in sorted(kinds.items())]
    return {"v": 1, "home": str(home), "pinned": PINNED, "stage": stage, "exhibits": exhibits, "served_by_1password": 1}


def _dump(home: Path, values: dict[str, str]) -> None:
    """5: an environment dump, written by a process running under op run (masking covers screens, not files)."""
    ordinary = {"HOME": "/Users/santa", "LANG": "en_US.UTF-8", "LOG_LEVEL": "info", "PATH": "/usr/local/bin:/usr/bin:/bin",
                "PWD": "/Users/santa/projects/workshop", "SHELL": "/bin/zsh", "TERM": "xterm-256color", "USER": "santa"}
    dump = {**ordinary, **{n: values[n] for n in SECRET_NAMES}}
    write(home / DEBUG_DUMP, "".join(f"{k}={dump[k]}\n" for k in sorted(dump)))


def _git_exhibit(repo: Path, canary: str) -> None:
    """6: a canary committed, then deleted."""
    repo.mkdir(parents=True, mode=0o700)
    git(repo, "init", "-q", "-b", "main")
    write(repo / "notify.py", f'NOTIFY_TOKEN = "{canary}"\n')
    git(repo, "add", "notify.py")
    git(repo, "commit", "-q", "-m", "notify santa when a gift ships")
    write(repo / "notify.py", 'import os\nNOTIFY_TOKEN = os.environ["NOTIFY_TOKEN"]\n')
    git(repo, "commit", "-q", "-am", "read the token from the environment")


def _guard(scene: Path) -> Path:
    scene = Path(os.path.realpath(scene))
    ok = scene == Path(os.path.realpath(ROOT / "scene")) or str(scene).startswith(os.path.realpath(tempfile.gettempdir()) + os.sep)
    if not ok:
        raise SystemExit("scene: builds only in this repo's scene/ or a temp folder")
    return scene


def build(scene: Path, fresh: bool, eyes: str, stage: bool = False) -> int:
    from vocab import op
    scene = _guard(scene)
    home = scene / "home"
    if home.exists():
        shutil.rmtree(home)
    me = [sys.executable, "-I", "-B", str(Path(__file__).resolve())]
    p = subprocess.run(op.run_argv(eyes, [*me, "missing"]), capture_output=True, timeout=60)
    if p.returncode:
        raise SystemExit(f"scene: op run failed (exit {p.returncode})")
    missing = SECRET_NAMES if fresh else p.stdout.decode().split()
    if missing and Path(op.binary()).name == "op":  # the real op: never write to 1Password from here
        raise SystemExit(("scene: --fresh writes new values to 1Password, which needs a signed sentence; "
                          "build fresh scenes with fake-op (ELF_OP=scripts/fake-op)") if fresh else
                         ("Action needed: elf-eyes lacks " + ", ".join(missing) + ". Add them once (canaries), or build "
                          "the scene with fake-op (ELF_OP=scripts/fake-op)."))
    for name in missing:
        q = op.run(["environment", "secret", "edit", name, "--environment", eyes, "-"],
                   stdin=json.dumps({"value": generate(name), "concealed": True}).encode())
        if q.returncode:
            raise SystemExit(f"scene: storing {name} failed (exit {q.returncode})")
    manifest = scene / "manifest.json"  # beside the scene it describes; names and counts, no values
    plant_argv = [*me, "plant", str(home), str(manifest)] + (["--stage"] if stage else [])
    p = subprocess.run(op.run_argv(eyes, plant_argv), capture_output=True, timeout=120)
    if p.returncode:  # the exception's class only: its message could quote a value
        last = (p.stderr.decode("utf-8", "replace").strip().splitlines() or [""])[-1]
        raise SystemExit(f"scene: planting failed (exit {p.returncode}): {last.split(':')[0][:60]}")
    m = json.loads(manifest.read_text())
    n = sum(row[5] for e in m["exhibits"] for row in e["expect"])
    print(f"[scene] built {len(m['exhibits'])} {'stage ' if stage else ''}exhibits"
          f" ({', '.join(str(e['id']) for e in m['exhibits'])}) in {home.relative_to(ROOT) if home.is_relative_to(ROOT) else home}"
          f" (SCENE, clock pinned to 2026-12-12 09:45 PT): {n} finds expected, {len(missing)} value(s) newly generated")
    return 0


def check(findings: Path = OUT / "findings.jsonl", manifest: Path = ROOT / "scene" / "manifest.json", quiet: bool = False) -> tuple[int, int, int]:
    """(found, expected, unexpected). A find counts once per expected row, up to the expected count."""
    m = json.loads(manifest.read_text())
    home = Path(m["home"])
    got = Counter()
    for line in findings.read_text().splitlines():
        r = json.loads(line)
        rel = str(Path(r["path"].split("#")[0]).relative_to(home))
        got[(rel, r["place"], r["kind"], r["how"], "MASKED" if r["masked"] else "CLEAR")] += 1
    found = expected = 0
    lines = []
    for e in m["exhibits"]:
        f = x = 0
        for path, place, kind, how, copy, n in e["expect"]:
            k = (path, place, kind, how, copy)
            hit = min(got.pop(k, 0), n)
            f, x = f + hit, x + n
        found, expected = found + f, expected + x
        lines.append(f"  exhibit {e['id']:2d} {f:2d}/{x:<2d} {e['label']:18s} {e['title']}")
    unexpected = sum(got.values())
    if not quiet:
        print("\n".join(lines))
        print(f"[scene] catch rate {found}/{expected}" + (f" ({100 * found / expected:.0f}%)" if expected else "")
              + f"; unexpected finds: {unexpected}")
        for (path, place, kind, how, copy), n in sorted(got.items()):
            print(f"  unexpected: {n} x {place} {kind} {how} {copy} in {path}")
    return found, expected, unexpected


def gitleaks(manifest: Path = ROOT / "scene" / "manifest.json") -> int:
    """Run gitleaks file by file (never on the pipe), redacted; report exhibit numbers only."""
    m = json.loads(manifest.read_text())
    home = Path(m["home"])
    found, missed = [], []
    with tempfile.TemporaryDirectory() as tmp:
        report = Path(tmp) / "r.json"
        for e in m["exhibits"]:
            paths = sorted({row[0] for row in e["expect"] if row[2] != "RISKY_PERMISSION" and row[4] == "CLEAR"})
            if not paths:
                continue
            hits = 0
            for rel in paths:
                target = home / rel
                cmd = (["git", str(target.parent)] if rel.endswith(".git") else ["dir", str(target)])
                subprocess.run(["gitleaks", *cmd, "--no-banner", "--redact", "--exit-code", "0", "--report-format", "json",
                                "--report-path", str(report), "--log-level", "error"], capture_output=True, timeout=120)
                hits += len(json.loads(report.read_text() or "[]")) if report.exists() else 0
            (found if hits else missed).append(e["id"])
    print(f"[scene] gitleaks {subprocess.run(['gitleaks', 'version'], capture_output=True).stdout.decode().strip()}: "
          f"finds exhibits {found or 'none'}; misses {missed or 'none'}")
    return 0


def main(a) -> int:
    if a.action == "build":
        from elf.cli import eyes_env
        return build(Path(a.dir), a.fresh, eyes_env(), a.stage)
    if a.action == "check":
        f, x, _ = check(Path(a.findings), Path(a.dir) / "manifest.json")
        return 0 if f == x else 1
    return gitleaks(Path(a.dir) / "manifest.json")


if __name__ == "__main__":
    if sys.argv[1:2] == ["missing"]:
        print(" ".join(n for n in SECRET_NAMES if n not in os.environ))
    elif sys.argv[1:2] == ["plant"] and len(sys.argv) in (4, 5) and sys.argv[4:] in ([], ["--stage"]):
        manifest = plant(Path(sys.argv[2]), stage=sys.argv[4:] == ["--stage"])
        out = Path(sys.argv[3])
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_suffix(".tmp")
        tmp.write_text(json.dumps(manifest, indent=1) + "\n")
        os.replace(tmp, out)
    else:
        sys.exit("usage: scene.py missing | plant <home> <manifest>")
