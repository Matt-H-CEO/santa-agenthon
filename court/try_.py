"""`elf try`: a throwaway scene with fresh canaries, scanned and put on the naughty list in under a minute.

No 1Password, Grok or sandbox. The matcher here is a plain standard-library substring check of
fresh canaries in the forms agents write (raw, JSON, URL, base64 at three alignments), so it is labelled
TRY and never claims the proven Gate: it says which Gate ran. Nothing is read outside the temp folder.
"""
import argparse
import base64
import json
import os
import secrets
import subprocess
import sys
import tempfile
import time
import urllib.parse
from collections import defaultdict
from pathlib import Path

import vocab
from court.clerk.post import parse_sheet
from court.report import report

MASK = "***"
ROOT = Path(__file__).resolve().parent.parent
# (file, place, how, copies, how the canary is written)
EXHIBITS = [
    ("tool.log", "TOOL_LOG", "WRITE", 3, "{v}"),
    ("transcript.jsonl", "AGENT_TRANSCRIPT", "ECHO", 12, "{j}"),
    ("zsh_history", "SHELL_HISTORY", "ARGUMENT", 2, "curl --value {v}"),
    ("debug.log", "DEBUG_FILE", "DUMP", 1, "API_KEY={u}"),
    (".mcp.json", "AGENT_CONFIG", "WRITE", 1, '"env": {{"KEY": "{j}"}}'),
    ("masked.log", "AGENT_TRANSCRIPT", "ECHO", 4, MASK),  # 1Password-style masked copy: no match
]


def forms(v: str) -> set[str]:
    """The ways one value shows up in agent files."""
    out = {v, json.dumps(v)[1:-1], urllib.parse.quote(v, safe="")}
    for k, front in enumerate((0, 2, 3)):  # alignment k: the value starts k bytes into a base64 group
        b = base64.b64encode(b"\0" * k + v.encode()).decode().rstrip("=")
        back = 1 if (k + len(v.encode())) % 3 else 0  # the last char is only partly the value's bits
        out.add(b[front: len(b) - back])  # keep only characters fully determined by the value
    return {f for f in out if len(f) >= 8}  # keep in step with the Elf's Fingerprinter forms (elf/fingerprint/)


def build_scene(root: Path, canary: str) -> None:
    for name, _place, _how, copies, tmpl in EXHIBITS:
        line = tmpl.format(v=canary, j=json.dumps(canary)[1:-1], u=urllib.parse.quote(canary, safe=""))
        (root / name).write_text("\n".join(f"{i} {line}" for i in range(copies)) + "\n")


def scan(root: Path, canary: str) -> list[dict]:
    """One finding per matching line, in vocabulary words plus a local path and line."""
    fs, rows = forms(canary), []
    for name, place, how, _c, _t in EXHIBITS:
        for n, line in enumerate((root / name).read_text().splitlines(), 1):
            masked = MASK in line
            if masked or any(f in line for f in fs):
                rows.append({"v": 1, "id": f"F-{len(rows) + 1}", "agent_ref": "AGENT_1", "place": place,
                             "kind": "CANARY", "how": how, "masked": masked, "real": False,
                             "path": str(root / name), "line": n})
    return rows


def elf1(rows: list[dict]) -> bytes:
    lines = [f"ELF1 {vocab.vocab_id()}"] + [
        f"F {r['agent_ref']} {r['place']} {r['kind']} {r['how']} {'MASKED' if r['masked'] else 'CLEAR'}"
        for r in rows] + [f"END {len(rows)}"]
    return ("\n".join(lines) + "\n").encode()


def sheet_bands(sheet: str) -> dict[tuple, str]:
    """{(place, kind, how): band} for a naughty list, parsed by the Clerk's strict SHEET1 parser (ValueError if malformed)."""
    return {(l["place"], l["kind"], l["how"]): l["band"] for l in parse_sheet(sheet)[1]}


def expected_bands(rows: list[dict]) -> dict[tuple, str]:
    """What the Gate must say for these rows: one band per (place, kind, how), from the vocabulary's thresholds."""
    counts = defaultdict(lambda: [0, 0])  # [clear copies, masked copies]
    for r in rows:
        counts[(r["place"], r["kind"], r["how"])][bool(r["masked"])] += 1
    return {t: vocab.band_for(clear, masked) for t, (clear, masked) in counts.items()}


def check_sheet(sheet: str, rows: list[dict]) -> str | None:
    """None if the Gate's naughty list says exactly what the scan found, band by band; else why not."""
    want = expected_bands(rows)
    try:
        got = sheet_bands(sheet)
    except ValueError as e:
        return f"the Gate's naughty list is malformed ({e})"
    if not got:
        return f"the Gate returned an empty naughty list for {len(rows)} copies found"
    if got != want:
        missing, extra = sorted(set(want) - set(got)), sorted(set(got) - set(want))
        wrong = sorted(t for t in set(want) & set(got) if want[t] != got[t])
        return f"the naughty list differs from the scan (missing {missing}, extra {extra}, wrong band {wrong})"
    return None


def gate_label(kind: str) -> str:
    if os.environ.get("ELF_GATE"):
        return f"Gate {kind} from ELF_GATE (its hash is not checked here)"
    return {"LEAN": "Gate: The compiled Lean binary, its SHA-256 matches the pin committed with it",
            "STUB": "Gate STUB: The Python stand-in (no compiled Gate for this platform), not the proven Gate"}.get(
        kind, f"Gate {kind}")


def try_main(argv=None) -> int:
    argparse.ArgumentParser(prog="elf try", description="Throwaway scene, scan and naughty list.").parse_args(argv)
    t0 = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="elf-try-") as tmp:
        root = Path(tmp)
        canary = "ELF-CANARY-" + secrets.token_hex(12)
        build_scene(root, canary)
        rows = scan(root, canary)
        if not rows:
            print("TRY: The scan found nothing in its own scene; this is a bug in try", file=sys.stderr)
            return 1
        try:
            cmd, kind = vocab.gate_command()
        except vocab.GateHashMismatch as e:
            print(f"TRY: Refusing to run: {e}", file=sys.stderr)
            return 65
        label = gate_label(kind)
        sheet = None
        if Path(cmd[-1]).exists():
            try:
                p = subprocess.run(cmd + ["sheet", "--mode", "HOLIDAY", "--case", str(root / "case.json")],
                                   input=elf1(rows), capture_output=True, timeout=30)
            except (subprocess.TimeoutExpired, OSError) as e:
                print(f"TRY: The Gate did not run ({type(e).__name__}); no sheet", file=sys.stderr)
                return 1
            if p.returncode != 0:
                print(f"TRY: The Gate refused the scan (exit {p.returncode}); no sheet\n"
                      + p.stderr.decode(errors="replace")[:500], file=sys.stderr)
                return 65
            sheet = p.stdout.decode()
            problem = check_sheet(sheet, rows)
            if problem:
                print(f"TRY: {problem[:1].upper() + problem[1:]}; not showing a result that does not match.", file=sys.stderr)
                return 1
        print("TRY: A throwaway scene with fresh canaries. No 1Password, Grok or sandbox.")
        print(f"TRY: {label}\n")
        if sheet is not None:
            print("EVERYTHING GROK WOULD RECEIVE:\n" + sheet)
        text = report.render_text(rows, stage=True)
        print(text[: text.index("Where each one is")].rstrip().replace("masked by 1Password", "masked (planted, as 1Password would)"))
        print(f"\nExample Finding: {rows[0]['place']} {rows[0]['kind']} {rows[0]['how']}\n  fix: {report.fix_line(rows[0])}")
        print("\nKrampus is silent in try: It needs a Grok key, and try sends nothing anywhere.")
        if sheet is None:
            print("\nTRY: The Gate is not part of this install, so there is no naughty list to show. "
                  "That is a packaging bug, not a result.", file=sys.stderr)
            return 1
        print(f"TRY: Done in {time.monotonic() - t0:.1f}s; the scene is deleted.")
    return 0

