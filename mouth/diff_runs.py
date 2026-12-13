"""diff-runs: do two runs send Grok the same bytes? (The run-twice diff is a test, and we call it one.)

  python -m mouth.diff_runs court_record/<runA> court_record/<runB>
Compares request-N.json of both runs byte for byte; exit 0 when identical, 1 when not.
It prints which files differ, never their content.
"""
import hashlib
import sys
from pathlib import Path


def digests(run: Path) -> dict[str, str]:
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest()[:12] for p in sorted(run.glob("request-*.json"))}


def diff(a: Path, b: Path) -> list[str]:
    da, db = digests(a), digests(b)
    if not da or not db:
        raise SystemExit(f"diff_runs: nothing to compare ({a.name}: {len(da)} requests, {b.name}: {len(db)})")
    return [f"{n}: {da.get(n, 'missing')} vs {db.get(n, 'missing')}" for n in sorted(set(da) | set(db)) if da.get(n) != db.get(n)]


def main(argv: list[str] | None = None) -> None:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 2:
        sys.exit("usage: diff_runs RUN_A RUN_B")
    d = diff(Path(argv[0]), Path(argv[1]))
    print("\n".join(d) if d else "identical request bytes")
    sys.exit(1 if d else 0)


if __name__ == "__main__":
    main()
