"""`elf`: the one command.

A fixed table maps each subcommand to `<package>.cli:<function>`. Each function takes the
arguments after the subcommand and returns an exit code: `fn(argv: list[str]) -> int`.
Each package implements its functions in its own cli.py; a new subcommand needs an entry
in this table. A module or function that doesn't exist yet
answers "not built yet" with exit 69, never a traceback.

Installed as `elf` and `elf-on-the-shell` (pyproject.toml).
"""
import importlib
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

EX_USAGE, EX_UNAVAILABLE = 64, 69

# subcommand: (module, function, package, one-line help)
TABLE: dict[str, tuple[str, str, str, str]] = {
    "scan":              ("elf.cli", "scan", "elf", "find copies of your secrets (--holiday off, --stage, --dry-run, --root, --places)"),
    "where":             ("elf.cli", "where", "elf", "print path:line for a finding id (never a value)"),
    "sweep":             ("elf.cli", "sweep", "elf", "scrub copies inside scene/ after a signed sentence, then re-scan"),
    "scene":             ("elf.cli", "scene", "elf", "build the scene: scene build [--stage] (planted canaries, SCENE labels)"),
    "sandbox-test":      ("elf.cli", "sandbox_test", "elf", "the sandbox escape tests: six escapes must be blocked, one control allowed"),
    "krampus":           ("mouth.cli", "krampus", "mouth", "one Grok call on the summary (the naughty list, in holiday mode)"),
    "diff-runs":         ("mouth.cli", "diff_runs", "mouth", "diff two runs' requests to Grok (must be empty)"),
    "redraft":           ("mouth.cli", "redraft", "mouth", "Grok drafts rules, elf coal replay tests them, up to 3 drafts a line"),
    "coal":              ("bailiff.cli", "coal", "bailiff", "replay-check Grok's rule draft and install it on OK"),
    "birch":             ("bailiff.cli", "birch", "bailiff", "signed rotation in 1Password, then the 401"),
    "pardon":            ("bailiff.cli", "pardon", "bailiff", "the pardon request that 1Password must approve"),
    "northpole":         ("bailiff.cli", "northpole", "bailiff", "run the North Pole API under op run"),
    "report":            ("court.cli", "main", "court", "the Monday table from the local findings file"),
    "court":             ("court.cli", "court_main", "court", "the terminal courtroom (holiday mode)"),
    "try":               ("court.cli", "try_main", "court", "throwaway scene, scan and summary; no 1Password, Grok, Lean or sandbox"),
    "direct":            ("court.cli", "direct_main", "court", "the director: one key press, one real step (calls elf step <beat>)"),
    "step":              ("elfcli", "step", "elfcli", "run one demo beat end to end: elf step <beat>"),
    "trial":             ("elfcli", "trial", "elfcli", "the walking skeleton end to end (./trial)"),
    "unhook":            ("elfcli", "unhook", "elfcli", "restore hook settings from git (scripts/unhook)"),
    "gate":              ("elfcli", "gate", "elfcli", "run the Gate (ELF_GATE: the Gate's binary, else gate/stub.py)"),
}


def trial(argv: list[str]) -> int:
    return subprocess.call([sys.executable, "-I", str(ROOT / "scripts" / "trial.py"), *argv])


def unhook(argv: list[str]) -> int:
    return subprocess.call([str(ROOT / "scripts" / "unhook"), *argv])


def gate(argv: list[str]) -> int:
    import vocab
    cmd, _label = vocab.gate_command()
    return subprocess.call(cmd + argv)


from steps import BEATS as STEP_BEATS  # DEMO order


def step(argv: list[str]) -> int:
    """elf step <beat>: the glue for one demo beat (steps.py)."""
    import steps
    return steps.main(argv)


def resolve(name: str):
    """Return (function or None, status) for a subcommand: built, stub or missing."""
    module, func, _owner, _help = TABLE[name]
    if module == "elfcli":
        return globals()[func], "built"
    try:
        mod = importlib.import_module(module)
    except ModuleNotFoundError as e:
        if e.name and module.startswith(e.name):
            return None, "missing"
        raise
    fn = getattr(mod, func, None)
    if fn is None:
        return None, "missing"
    return fn, ("stub" if getattr(fn, "elf_stub", False) else "built")


def usage(out=sys.stdout) -> None:
    print("usage: elf <command> [args]\n", file=out)
    for name, (module, func, owner, text) in TABLE.items():
        _, status = resolve(name)
        print(f"  {name:18s} {text}   [{status}]", file=out)


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if not argv or argv[0] in ("-h", "--help", "help"):
        usage()
        return 0
    name, rest = argv[0], argv[1:]
    if name not in TABLE:
        print(f"elf: unknown command {name!r} (elf --help)", file=sys.stderr)
        return EX_USAGE
    fn, status = resolve(name)
    if fn is None:
        module, func, owner, _ = TABLE[name]
        print(f"elf {name}: not built yet ({module.replace('.', '/')}.py:{func})", file=sys.stderr)
        return EX_UNAVAILABLE
    return int(fn(rest) or 0)


if __name__ == "__main__":
    sys.exit(main())
