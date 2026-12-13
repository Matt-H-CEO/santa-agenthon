import base64
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from court import try_  # noqa: E402


def test_forms_cover_raw_json_url_and_base64_alignments():
    v = 'ELF-CANARY-ab"cd/ef'
    f = try_.forms(v)
    assert v in f and 'ELF-CANARY-ab\\"cd/ef' in f and "ELF-CANARY-ab%22cd%2Fef" in f


def test_base64_found_at_every_alignment_with_trailing_data():
    for v in ("ELF-CANARY-0123456789abcdef01234567", "ELF-CANARY-abcdef"):
        f = try_.forms(v)
        for pre in ("", "x", "xy", "xyz"):
            for post in ("", "q", "qr", "qrs"):
                enc = base64.b64encode((pre + v + post).encode()).decode()
                assert any(m in enc for m in f), (v, pre, post)


def test_masked_copy_does_not_match_and_counts_are_exact(tmp_path):
    canary = "ELF-CANARY-0123456789abcdef01234567"
    try_.build_scene(tmp_path, canary)
    rows = try_.scan(tmp_path, canary)
    per_file = Counter(Path(r["path"]).name for r in rows if not r["masked"])
    assert all(r["masked"] for r in rows if r["path"].endswith("masked.log"))
    assert per_file == {"tool.log": 3, "transcript.jsonl": 12, "zsh_history": 2, "debug.log": 1, ".mcp.json": 1}
    assert sum(r["masked"] for r in rows) == 4


def test_elf1_stream_is_strict_and_try_runs_end_to_end(capsys, monkeypatch):
    monkeypatch.delenv("ELF_GATE", raising=False)
    assert try_.elf1([]).endswith(b"END 0\n")
    assert try_.try_main([]) == 0
    out = capsys.readouterr().out
    assert "TRY:" in out and "SHEET1 HOLIDAY" in out
    assert ("SHA-256 matches the pin" in out) or ("not the proven Gate" in out)  # Lean binary, or the stub elsewhere
    assert "ELF-CANARY" not in out


def test_a_missing_gate_still_shows_the_scan_and_says_so_plainly(capsys, tmp_path, monkeypatch):
    monkeypatch.setattr(try_.vocab, "gate_command", lambda: ([str(tmp_path / "no-such-gate")], "LEAN"))
    assert try_.try_main([]) == 1
    cap = capsys.readouterr()
    assert "PLACE" in cap.out and "SHEET1" not in cap.out and "TRY: done" not in cap.out
    assert "Gate is not part of this install" in cap.err


def test_the_naughty_list_has_lines_and_matches_what_the_scan_found(tmp_path, monkeypatch):
    canary = "ELF-CANARY-0123456789abcdef01234567"
    try_.build_scene(tmp_path, canary)
    rows = try_.scan(tmp_path, canary)
    monkeypatch.delenv("ELF_GATE", raising=False)
    cmd, _ = try_.vocab.gate_command()
    if not Path(cmd[-1]).exists():
        pytest.skip("no Gate in this checkout")
    p = subprocess.run(cmd + ["sheet", "--mode", "HOLIDAY", "--case", str(tmp_path / "case.json")],
                       input=try_.elf1(rows), capture_output=True, check=True, timeout=30)
    sheet = p.stdout.decode()
    assert try_.check_sheet(sheet, rows) is None  # non-empty, and band by band, not just which kinds
    assert try_.sheet_bands(sheet) == try_.expected_bands(rows)
    case = json.loads((tmp_path / "case.json").read_text())
    assert case["status"] == "OK" and case["unreadable"] == 0
    assert {(l["place"], l["kind"], l["how"]): l["band"] for l in case["lines"]} == try_.sheet_bands(sheet)


def test_an_empty_or_wrong_naughty_list_is_never_shown_as_a_result(capsys, tmp_path, monkeypatch):
    gate = tmp_path / "empty_gate.py"
    gate.write_text("import sys\nsys.stdin.buffer.read()\nprint('SHEET1 HOLIDAY\\nEND')\n")
    monkeypatch.setattr(try_.vocab, "gate_command", lambda: ([sys.executable, "-I", str(gate)], "PY"))
    monkeypatch.delenv("ELF_GATE", raising=False)
    assert try_.try_main([]) == 1
    cap = capsys.readouterr()
    assert "empty naughty list" in cap.err and "TRY: done" not in cap.out


@pytest.mark.parametrize("sheet,words", [
    ("SHEET1 HOLIDAY\nLINE 1 TOOL_LOG CANARY WRITE FEW\nEND\n", "missing"),            # drops the other kinds
    ("SHEET1 HOLIDAY\n" + "\n".join(f"LINE {i} {p} CANARY {h} THOUSANDS" for i, (p, h) in enumerate(
        [("TOOL_LOG", "WRITE"), ("AGENT_TRANSCRIPT", "ECHO"), ("SHELL_HISTORY", "ARGUMENT"), ("AGENT_CONFIG", "WRITE"),
         ("DEBUG_FILE", "DUMP")], 1)) + "\nEND\n", "wrong band"),                          # right kinds, wrong bands
])
def test_a_wrong_naughty_list_names_what_differs(sheet, words, tmp_path):
    canary = "ELF-CANARY-0123456789abcdef01234567"
    try_.build_scene(tmp_path, canary)
    problem = try_.check_sheet(sheet, try_.scan(tmp_path, canary))
    assert problem and words in problem


def test_a_malformed_naughty_list_fails_closed():
    rows = [{"place": "TOOL_LOG", "kind": "CANARY", "how": "WRITE", "masked": False}]
    for bad in ("LINE 1 AGENT_1 TOOL_LOG CANARY WRITE FEW\nEND\n", "SHEET1 HOLIDAY\nLINE 1 TOOL_LOG CANARY WRITE ONE\n"):
        assert "malformed" in try_.check_sheet(bad, rows)


def test_the_try_scene_stays_under_the_16_line_cap(tmp_path):
    # expected_bands has no 16-line cap (VOCAB section 4): it is only valid while the fixed scene has <= 16 kinds.
    canary = "ELF-CANARY-0123456789abcdef01234567"
    try_.build_scene(tmp_path, canary)
    assert len(try_.expected_bands(try_.scan(tmp_path, canary))) <= 16
