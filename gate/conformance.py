#!/usr/bin/env python3
"""Run a gate binary over vocab/conformance and compare it with expected.json and with the stub.

  conformance.py [<gate binary> [<corpus folder>]]
      default binary: ELF_GATE, else gate/bin/gate-darwin-arm64; default corpus: vocab/conformance

Prints one line per case and exits 1 on any difference. Test data only (the corpus); never
reads scene/ or a real agent folder.
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

GATE_DIR = Path(__file__).resolve().parent
ROOT = GATE_DIR.parent
CONF = ROOT / "vocab" / "conformance"
STUB = [sys.executable, "-I", str(GATE_DIR / "stub.py")]
COMMITTED = GATE_DIR / "bin" / "gate-darwin-arm64"


def gate_command(path: str | None = None) -> list[str]:
    path = path or os.environ.get("ELF_GATE") or str(COMMITTED)
    return [sys.executable, "-I", path] if path.endswith(".py") else [path]


def run_sheet(cmd: list[str], stream: bytes, args: list[str], workdir: Path):
    """(exit code, stdout, case-file bytes or None) for one `gate sheet` run."""
    case = workdir / "case.json"
    case.unlink(missing_ok=True)
    p = subprocess.run(cmd + ["sheet", *args, "--case", str(case)], input=stream, capture_output=True)
    return p.returncode, p.stdout, (case.read_bytes() if case.exists() else None)


def sentences(cmd: list[str], case_bytes: bytes, agents, work: Path) -> dict:
    """{agent: standing} from `gate sentence`, with an empty record."""
    case = work / "kept.json"
    case.write_bytes(case_bytes)
    return {a: subprocess.run(cmd + ["sentence", a, "--case", str(case), "--record", str(work / "no-record")],
                              capture_output=True).stdout.decode().strip() for a in agents}


def matches(want: dict, got, cmd: list[str], work: Path) -> bool:
    """One run against an expected.json entry. Optional keys: unreadable with lines, agent_refs,
    overflow_lines and sentences (agent -> standing with an empty record)."""
    code, out, case_bytes = got
    case = json.loads(case_bytes) if case_bytes else {}
    ok = code == want["exit"] and case.get("status") == want["status"]
    if "unreadable" in want:
        ok = ok and case.get("unreadable") == want["unreadable"]
        ok = ok and [[l["place"], l["kind"], l["how"], l["band"]] for l in case.get("lines", [])] == want["lines"]
    if "agent_refs" in want:
        ok = ok and [l["agent_refs"] for l in case.get("lines", [])] == want["agent_refs"]
    if "overflow_lines" in want:
        ok = ok and [[l["place"], l["kind"], l["how"], l["band"]] for l in case.get("overflow_lines", [])] == want["overflow_lines"]
    if "sentences" in want:
        ok = ok and sentences(cmd, case_bytes, want["sentences"], work) == want["sentences"]
    if want["exit"]:
        ok = ok and out == b""
    return ok


def check(cmd: list[str], corpus: Path = CONF) -> int:
    """Every case in <corpus>/expected.json, for `cmd` and for the stub; the two must also agree byte for byte."""
    expected = json.loads((corpus / "expected.json").read_text())
    failures = 0
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        for name, want in sorted(expected.items()):
            stream = (corpus / name).read_bytes()
            got = run_sheet(cmd, stream, ["--mode", "HOLIDAY"], work)
            ref = run_sheet(STUB, stream, ["--mode", "HOLIDAY"], work)
            ok = matches(want, got, cmd, work) and matches(want, ref, STUB, work)
            same = got == ref
            print(f"  {'PASS' if ok and same else 'FAIL'}  {name}  exit {got[0]}"
                  f"{'' if same else '  (differs from the stub)'}")
            failures += not (ok and same)
    return failures


if __name__ == "__main__":
    corpus = Path(sys.argv[2]) if len(sys.argv) > 2 else CONF
    sys.exit(1 if check(gate_command(sys.argv[1] if len(sys.argv) > 1 else None), corpus) else 0)
