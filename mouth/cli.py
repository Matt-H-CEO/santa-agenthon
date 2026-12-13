"""The Mouth entry points for the `elf` dispatcher (elfcli.py): fn(argv) -> exit code.

  elf krampus --sheet <file> --run-dir <dir> --mode live|cached     one Grok call on a charge sheet
  elf redraft --stream <elf1> --case <case.json> --run-dir <dir> --mode live|cached
                                                                     The redraft loop: Grok drafts, `elf coal replay` tests, up to 3 drafts a line
  elf diff-runs <runA> <runB>                                       exit 0 only if the requests to Grok are byte-identical
"""
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

import vocab
from mouth import diff_runs as _diff_runs
from mouth import mouth as _mouth
from mouth import redraft as _redraft

ROOT = Path(__file__).resolve().parent.parent


OK, REFUSED, SKIP, USAGE, DATA = 0, 1, 3, 64, 65       # exit codes (same meanings as bailiff and the dispatcher)


def _usage(code) -> int:
    """argparse exits 2 on a usage error; ours is 64. Other codes pass through."""
    return USAGE if code == 2 else (code or OK)


def _code(run, argv: list[str]) -> int:
    try:
        run(argv)
    except SystemExit as e:
        if e.code is None or isinstance(e.code, int):
            return _usage(e.code)
        print(e.code, file=sys.stderr)          # sys.exit("message") means a refusal or usage error
        return REFUSED
    return OK


def krampus(argv: list[str]) -> int:
    return _code(_mouth.main, argv)


def diff_runs(argv: list[str]) -> int:
    return _code(_diff_runs.main, argv)


def _gate_sheet(gate: list[str], case: Path, stream: bytes, history: tuple[str, ...]) -> str:
    cmd = gate + ["sheet", "--mode", "HOLIDAY", "--case", str(case)] + (["--replay", ",".join(history)] if history else [])
    p = subprocess.run(cmd, input=stream, capture_output=True)
    if p.returncode != 0:
        raise _mouth.Refuse(f"the Gate refused the stream (exit {p.returncode}); no sheet")
    return p.stdout.decode()


def _replay(run_dir: Path, case: Path, line_id: int, k: int, rules: list[dict]) -> str:
    """`elf coal replay` on this rule set; its first stdout word is the result."""
    f = run_dir / f"draft-{line_id}-{k}.json"
    f.write_text(json.dumps({"rules": rules}) + "\n")
    p = subprocess.run([sys.executable, "-I", str(ROOT / "elfcli.py"), "coal", "replay", "--case", str(case), "--line", str(line_id),
                        "--answer", str(f), "--draft", str(k)], capture_output=True, env={**os.environ, "ELF_RUN_DIR": str(run_dir)})
    word = p.stdout.decode().split("\n")[0].strip()
    if p.returncode != 0 or word not in vocab.load()["replay_result"]:
        raise _mouth.Refuse(f"elf coal replay failed for line {line_id} (exit {p.returncode})")
    return word


def redraft(argv: list[str]) -> int:
    """Exit 0: every drafted line installed (own draft or labelled rehearsal rule). 1: a line got no rule, or a refusal. 3: SKIP (cached miss).
    64: usage. 65: Grok's first answer was invalid. Writes redraft.json and draft-<line>-<k>.json in --run-dir."""
    ap = argparse.ArgumentParser(prog="elf redraft")
    ap.add_argument("--stream", type=Path, required=True)
    ap.add_argument("--case", type=Path, required=True)
    ap.add_argument("--run-dir", type=Path, required=True)
    ap.add_argument("--mode", choices=["live", "cached"], required=True)
    ap.add_argument("--focus", type=int, action="append", help="redraft only this line live (repeatable); others get one replay")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return _usage(e.code)
    require = os.environ.get("ELF_REQUIRE_PINS") != "0"
    sheets: dict[tuple[str, ...], str] = {}       # one Gate run per distinct replay history
    drafts: dict[int, int] = {}                    # draft number per line, for file names and `--draft`
    out: list[dict] = []

    def gate_sheet(history: list[str]) -> str:
        if tuple(history) not in sheets:
            sheets[tuple(history)] = _gate_sheet(vocab.gate_command()[0], a.case, stream, tuple(history))
        return sheets[tuple(history)]

    last: list[int] = []                           # the line most recently replayed: the next ask is its next draft

    def ask(sheet: str) -> dict:
        if a.mode == "live":
            what = (f"Krampus is reading the naughty list... (draft {drafts[last[-1]] + 1}, line {last[-1]})" if last
                    else "Krampus is reading the naughty list... (draft 1)")
            print(what, file=sys.stderr, flush=True)
        r = _mouth.ask(sheet, a.run_dir, a.mode, require)
        if r["source"] == "SKIP":
            raise _mouth.Skip
        return r

    def replay(line_id: int, rules: list[dict]) -> str:
        drafts[line_id] = drafts.get(line_id, 0) + 1
        last.append(line_id)
        return _replay(a.run_dir, a.case, line_id, drafts[line_id], rules)

    try:
        stream = a.stream.read_bytes()
        a.run_dir.mkdir(parents=True, exist_ok=True)
        sheet0 = gate_sheet([])
        first = ask(sheet0)
        if first["errors"]:
            print(f"elf redraft: Grok's first answer is invalid: {first['errors'][0]}", file=sys.stderr)
            return DATA
        _redraft.redraft(sheet0, first["answer"], gate_sheet=gate_sheet, ask=ask, replay=replay, run_dir=a.run_dir, out=out,
                          focus=set(a.focus) if a.focus else None)
    except _mouth.Skip:
        print("elf redraft: SKIP (no cached answer for this exact request; run make smoke LIVE=1)")
        return SKIP
    except (_mouth.Refuse, vocab.GateHashMismatch, OSError) as e:
        print(f"elf redraft: refusing: {e}", file=sys.stderr)
        return REFUSED
    finally:
        if out:                                    # also keeps the lines that finished before a failure
            (a.run_dir / "redraft.json").write_text(json.dumps(out, indent=1) + "\n")
    print(json.dumps([{k: o[k] for k in ("id", "status", "drafts", "fallback")} for o in out]))
    return OK if all(o["status"] != "NONE" for o in out) else REFUSED
