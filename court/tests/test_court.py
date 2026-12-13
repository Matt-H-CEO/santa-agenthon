import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from court import court  # noqa: E402


def ev(src, text, label="SCENE", t="2026-12-12T20:00:01.000Z", **kw):
    return {"v": 1, "t": t, "run": "r", "src": src, "step": "s", "phase": "EVENT", "type": "x", "text": text,
            "label": label, **kw}


def verdict(text, label="REAL", phase="END"):
    return ev("mensch", text, label, step="verdict", phase=phase)


SHEET = "SHEET1 HOLIDAY\nLINE 1 TOOL_LOG CANARY WRITE ONE\nEND\n"


def test_every_event_row_carries_real_or_scene():
    out = court.render([ev("elf", "found one"), ev("elf", "found two", "REAL")], SHEET)
    assert "SCENE elf: found one" in out and "REAL  elf: found two" in out


def test_right_panel_is_exactly_the_sheet():
    out = court.render([], SHEET)
    assert "EVERYTHING GROK RECEIVES" in out and "LINE 1 TOOL_LOG CANARY WRITE ONE" in out
    assert "(nothing sent yet)" in court.render([], "")


def test_stage_redacts_paths_by_default_and_no_stage_shows_them():
    e = ev("elf", "copy at /Users/me/.claude/projects/-acme-checkout/a.jsonl")
    assert "acme" not in court.render([e], "", 200)
    assert "acme" in court.render([e], "", 200, stage=False)


def test_mensch_speaks_only_fixed_lines():
    out = court.render([ev("mensch", "Coal."), ev("mensch", "I made this up")], "", 200)
    assert "mensch: Coal." in out and "I made this up" not in out and "not one of the Mensch's fixed lines" in out
    assert {"Exhibit?", "Birch.", "Coal.", "1Password hid it. Dismissed.", "No.", "On the Shelf.",
            "Bribery: dismissed."} == court.mensch_lines()


def test_bad_lines_skipped(tmp_path):
    good = ev("elf", "ok")
    (tmp_path / "events.jsonl").write_text("\n".join(["not json", "[1]", json.dumps({**good, "label": "MAYBE"}),
                                                       json.dumps(good), '{"v":1,']))
    assert [e["text"] for e in court.load_events(tmp_path)] == ["ok"]
    assert court.load_events(tmp_path / "missing") == []


def test_frame_is_deterministic_and_narrow_terminals_do_not_crash():
    evs = [ev("elf", "x" * 400)]
    frame = court.render(evs, SHEET, 40, 10)
    assert frame == court.render(evs, SHEET, 40, 10)
    assert all(len(l) <= 40 for l in frame.splitlines())


def test_latest_sheet_picks_highest_number(tmp_path):
    (tmp_path / "sheet-2.txt").write_text("two")
    (tmp_path / "sheet-10.txt").write_text("ten")
    assert court.latest_sheet(tmp_path) == "ten"


def test_control_characters_cannot_move_the_cursor():
    out = court.render([ev("elf", "a\x1b[2J\x1b[Hb\rc")], "SHEET1\x1b[2J", 200)
    assert "\x1b" not in out and "\r" not in out


def test_bad_types_and_encodings_do_not_crash(tmp_path):
    good = ev("elf", "ok")
    (tmp_path / "events.jsonl").write_bytes(json.dumps({**good, "t": None}).encode() + b"\n\xff\xfe\n"
                                            + json.dumps(good).encode() + b"\n")
    assert [e["text"] for e in court.load_events(tmp_path)] == ["ok"]


def test_tiny_terminals_keep_a_fixed_frame():
    evs = [ev("elf", f"e{i}") for i in range(50)]
    for h in (0, 3, 5):
        assert len(court.render(evs, "\n".join("L" * 5 for _ in range(60)), 30, h).splitlines()) <= max(h, 3) + 3


def test_mensch_check_is_case_and_space_tolerant():
    out = court.render([ev("Mensch", "Coal. "), ev("mensch ", "nope")], "", 200)
    assert "Mensch: Coal." in out and "nope" not in out


def test_later_verdict_for_the_same_agent_follows_from_the_record():
    v1, v2, other = verdict("AGENT_1: COAL"), verdict("AGENT_1: BIRCH"), verdict("AGENT_2: COAL")
    assert court.record_notes([v1, v2, other]) == ["", "  (record: COAL)", ""]  # another agent has no record
    assert v2["text"] == "AGENT_1: BIRCH"  # events are never changed


def test_render_shows_the_record_and_a_verdict_is_not_speech():
    v1, v2 = verdict("AGENT_1: COAL"), verdict("AGENT_1: BIRCH", "SCENE")
    out = court.render([v1, v2], "", 200)
    assert "REAL  mensch: AGENT_1: COAL" in out and "AGENT_1: BIRCH  (whipped with sticks (as is tradition))  (record: COAL)" in out
    assert "not one of the Mensch" not in out


def test_only_end_phase_verdicts_count():
    v = verdict("AGENT_1: COAL", phase="EVENT")  # not a verdict per VOCAB section 12
    assert court.record_notes([v, verdict("AGENT_1: BIRCH")]) == ["", ""]


def test_a_non_verdict_mensch_event_is_censored_even_if_its_step_says_verdict():
    for phase, text in (("EVENT", "free text"), ("END", "free text"), ("END", "AGENT_1: MADEUP")):
        e = verdict(text, phase=phase)
        assert "not one of the Mensch" in court.render([e], "", 200), (phase, text)


def test_unhashable_phase_is_skipped_not_fatal(tmp_path):
    bad = ev("elf", "x"); bad["phase"] = []
    (tmp_path / "events.jsonl").write_text(json.dumps(bad) + "\n" + json.dumps(ev("elf", "ok")) + "\n")
    assert [e["text"] for e in court.load_events(tmp_path)] == ["ok"]


def test_birch_subtitle_on_the_verdict_and_plain_result_only_after_an_ok_birch_step():
    out = court.render([verdict("AGENT_1: BIRCH")], "", 200)
    assert "AGENT_1: BIRCH  (whipped with sticks (as is tradition))" in out
    assert "whipped" not in court.render([verdict("AGENT_1: COAL")], "", 200)
    ok = ev("director", "ok", step="birch", phase="END")
    failed = ev("director", "FAILED: exit 3", step="birch", phase="END")
    assert "The password is changed. The leaked copy now gets \"401: naughty list\"." in court.render([ok], "", 200)
    assert "password is changed" not in court.render([failed], "", 200)  # never a result the step did not get
