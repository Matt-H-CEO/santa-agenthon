"""The Court's entry point: `elf report` (Monday table). The dispatcher calls main(argv)."""
import argparse
import sys
from pathlib import Path

import vocab
from court.report import report

ROOT = Path(__file__).resolve().parent.parent


def try_main(argv=None) -> int:
    from court.try_ import try_main as run
    return run(argv)


def direct_main(argv=None) -> int:
    from court.direct import direct_main as run
    return run(argv)


def court_main(argv=None) -> int:
    from court.court import court_main as run
    return run(argv)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="elf report", description="Monday report from the local findings file.")
    ap.add_argument("--findings", default=str(ROOT / "scene-out" / "findings.jsonl"))
    ap.add_argument("--format", choices=("text", "json"), default="text")
    ap.add_argument("--no-stage", action="store_true", help="show paths unredacted (never on stage)")
    a = ap.parse_args(argv)
    try:
        rows = report.load_findings(a.findings, vocab.load())
    except (OSError, ValueError, TypeError, KeyError) as e:
        print(f"elf report: {type(e).__name__}: {e}", file=sys.stderr)
        return 65
    render = report.render_json if a.format == "json" else report.render_text
    print(render(rows, not a.no_stage))
    return 0


if __name__ == "__main__":
    sys.exit(main())
