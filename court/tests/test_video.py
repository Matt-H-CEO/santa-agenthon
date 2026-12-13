import importlib.util
import json
from pathlib import Path

import pytest

VIDEO = Path(__file__).resolve().parents[1] / "video"


def load_video_module(name: str):
    spec = importlib.util.spec_from_file_location(name, VIDEO / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


cap = load_video_module("captions")


def test_captions_are_in_order_without_overlap_and_fit_two_lines():
    caps = cap.load()
    assert [c["start"] for c in caps] == sorted(c["start"] for c in caps)
    assert all(len(cap.wrap(c["text"])) <= 2 for c in caps)


def test_at_most_eight_rows_and_the_opening_is_exact():
    caps = cap.load()
    assert len(caps) <= 8
    assert caps[0]["text"] == "Your AI assistant kept your password. Watch it stop working."


def test_hook_lands_within_20_seconds_and_the_qr_is_in_the_last_5():
    caps = cap.load()
    ids = [c["id"] for c in caps]
    by_id = dict(zip(ids, caps))
    assert by_id["rotate"]["end"] <= 20
    assert by_id["sign"]["end"] - by_id["sign"]["start"] >= 3  # the signing prompt is held
    assert "401: naughty list" in by_id["rotate"]["text"]
    assert ids.index("mission") > ids.index("rotate")  # the mission name comes after the hook
    assert ids[-1] == "clerk" and caps[-1]["end"] - caps[-1]["start"] <= 5 and "QR" in caps[-1]["text"]


def test_grok_picks_the_rule_from_a_fixed_list():
    text = " ".join(c["text"] for c in cap.load())
    assert "Grok picks the rule from a fixed list; the evidence tests it." in text and "writes the rule" not in text


def test_every_required_tool_is_named_where_used():
    text = " ".join(c["tool"] + " " + c["text"] for c in cap.load())
    for needle in ("op run", "SSH agent", "Activity tab", "op environment secret edit", "Grok Bot Clerk", "docket"):
        assert needle in text, needle


def test_srt_format_and_shift():
    out = cap.srt(cap.load(shift=2))
    assert out.startswith("1\n00:00:02,000 --> 00:00:06,000\n")
    assert cap.stamp(3725.5) == "01:02:05,500"


def test_overlap_and_long_captions_rejected(tmp_path):
    p = tmp_path / "c.tsv"
    p.write_text("id\tstart\tend\ttool\ttext\tcondition\na\t0:00\t0:10\t-\tx\t\nb\t0:05\t0:12\t-\ty\t\n")
    with pytest.raises(ValueError):
        cap.load(p)
    with pytest.raises(ValueError):
        cap.wrap("word " * 60)


def test_ffmpeg_command_is_one_command_with_a_window_per_caption():
    caps = cap.load()
    cmd = cap.ffmpeg_cmd("in.mov", "out.mp4", caps, [Path(f"{c['id']}.png") for c in caps])
    assert cmd[0] == "ffmpeg" and cmd.count("-filter_complex") == 1
    graph = cmd[cmd.index("-filter_complex") + 1]
    assert graph.count("overlay=") == len(caps) and "between(t,0.000,4.000)" in graph
    assert cmd[-1] == "out.mp4" and "0:a?" in cmd


def test_the_three_spoken_lines_are_exactly_as_scripted():
    texts = {c["id"]: c["text"] for c in cap.load()}
    assert texts["open"] == "Your AI assistant kept your password. Watch it stop working."
    assert texts["sign"] == "1Password asks Santa to sign. Nothing runs without it."
    assert texts["rotate"] == 'Birch: Whipped with sticks (as is tradition). The leaked copy now gets "401: naughty list".'


def test_narrator_never_speaks_over_a_character_row(tmp_path):
    narrate = load_video_module("narrate")
    caps = cap.load()
    said = []
    ids = narrate.render(caps, "ara", 1.0, folder=tmp_path, synth=lambda text, voice, speed, timeout: said.append((text, voice, speed)) or b"ID3x")
    assert {c["id"] for c in caps if c["who"] in cap.SILENT_WHO} == {"rule", "pardon"}
    assert "rule" not in ids and "pardon" not in ids and set(ids) == {"open", "leak", "sign", "rotate", "mission", "clerk"}
    assert all(v == "ara" and s == 1.0 for _, v, s in said)
    assert sorted(t for t, _, _ in said) == sorted(c["text"] for c in caps if c["id"] in ids)  # the captions' text and nothing else (rendered three at a time, so in any order)


def test_clips_are_placed_at_their_caption_start_in_the_one_ffmpeg_command(tmp_path):
    narrate = load_video_module("narrate")
    caps = cap.load()
    narrate.render(caps, "ara", 1.0, folder=tmp_path, synth=lambda *a: b"ID3x")
    clips = cap.narration_clips(caps, tmp_path)
    assert [p.stem for p, _ in clips] == ["open", "leak", "sign", "rotate", "mission", "clerk"]
    cmd = cap.ffmpeg_cmd("in.mov", "out.mp4", caps, [Path(f"{c['id']}.png") for c in caps], clips, recorded_audio=True)
    graph = cmd[cmd.index("-filter_complex") + 1]
    assert "adelay=9000|9000" in graph and "adelay=0|0" in graph and "amix=inputs=7" in graph  # recording + 6 clips
    assert cmd.count("-filter_complex") == 1 and "[aout]" in cmd


def test_a_recording_without_audio_is_mixed_over_silence_for_the_whole_video(tmp_path):
    narrate = load_video_module("narrate")
    caps = cap.load()
    narrate.render(caps, "ara", 1.0, folder=tmp_path, synth=lambda *a: b"ID3x")
    cmd = cap.ffmpeg_cmd("in.mov", "out.mp4", caps, [Path(f"{c['id']}.png") for c in caps],
                         cap.narration_clips(caps, tmp_path), recorded_audio=False)
    graph = cmd[cmd.index("-filter_complex") + 1]
    assert "anullsrc" in " ".join(cmd) and "-shortest" in cmd and "[0:a]" not in graph and "amix=inputs=7" in graph


def test_stale_narration_is_refused_so_voice_and_captions_never_disagree(tmp_path):
    narrate = load_video_module("narrate")
    caps = cap.load()
    narrate.render(caps, "ara", 1.0, folder=tmp_path, synth=lambda *a: b"ID3x")
    caps[0]["text"] = "Reworded after the narration was rendered."
    with pytest.raises(ValueError, match="stale"):
        cap.narration_clips(caps, tmp_path)


def test_report_flags_missing_stale_and_over_length_clips(tmp_path, monkeypatch):
    narrate = load_video_module("narrate")
    caps = cap.load()
    narrate.render(caps, "ara", 1.0, folder=tmp_path, synth=lambda *a: b"ID3x")
    monkeypatch.setattr(narrate, "duration", lambda p: 99.0 if p.stem == "sign" else 1.0)
    rows = {r["id"]: r for r in narrate.report(caps, tmp_path)}
    assert rows["sign"]["state"] == "OVER" and rows["sign"]["over"] > 80 and rows["open"]["state"] == "ok"
    (tmp_path / "leak.mp3").unlink()
    assert narrate.report(caps, tmp_path)[1]["state"] == "MISSING"
    caps[0]["text"] = "changed words"
    assert {r["id"]: r for r in narrate.report(caps, tmp_path)}["open"]["state"] == "STALE"


def test_cutaways_are_two_to_four_seconds_and_missing_files_are_skipped_with_a_warning(tmp_path):
    L = load_video_module("layers")
    (tmp_path / "approval.png").write_bytes(b"x")
    tsv = tmp_path / "c.tsv"
    tsv.write_text("id\tstart\tend\tfile\napproval\t0:09\t0:12\tapproval.png\nchat\t1:20\t1:23\tchat.png\n")
    good, warn = L.load_cutaways(tsv, tmp_path)
    assert [g["id"] for g in good] == ["approval"] and "chat.png" in warn[0] and "skipped" in warn[0]
    tsv.write_text("id\tstart\tend\tfile\nlong\t0:09\t0:20\tapproval.png\n")
    with pytest.raises(ValueError):
        L.load_cutaways(tsv, tmp_path)


def test_the_video_stays_under_two_minutes_including_the_end_card():
    L = load_video_module("layers")
    caps = cap.load()
    assert L.check_total(caps, []) <= 120
    with pytest.raises(ValueError):
        L.check_total([{"end": 125.0}], [])
    assert L.end_window(120.0) == (115.0, 120.0)


def test_name_cards_and_the_only_public_address():
    L = load_video_module("layers")
    assert L.WHO_CARDS["KRAMPUS"] == "KRAMPUS · Grok, sees only counts"
    assert L.WHO_CARDS["THE MENSCH"] == "THE MENSCH · the judge, fixed rules"
    assert L.WHO_CARDS["SANTA"] == "SANTA · approves in 1Password"
    assert L.WHO_CARDS["THE CLERK"] == "THE CLERK · Grok Bot, publishes the counts"
    assert L.DOCKET_URL == "https://elf-on-the-shell-the-docket-ofrg.pages.grok.bot/"
    assert "cursor.com" not in L.DOCKET_URL + L.REPO_LINE  # the Bot's editor link never goes on a card or a QR


def test_layers_are_drawn_before_the_captions_so_captions_stay_readable(tmp_path):
    caps = cap.load()
    layers = [{"path": tmp_path / "c.png", "start": 9, "end": 12, "x": "0", "y": "0", "full": True, "video": False},
              {"path": tmp_path / "b.png", "start": 0, "end": 4, "x": "W-w", "y": "0", "full": False}]
    cmd = cap.ffmpeg_cmd("in.mov", "out.mp4", caps, [Path(f"{c['id']}.png") for c in caps], layers=layers)
    graph = cmd[cmd.index("-filter_complex") + 1]
    assert graph.count("overlay=") == len(caps) + 2
    assert graph.index("between(t,9.000,12.000)") < graph.index("between(t,0.000,4.000)", graph.index("[v1]"))  # layer 1 first
    assert "scale=1920:1080" in graph  # the full-frame cutaway is scaled to the recording


def test_the_end_card_line_fits_in_three_lines_and_is_the_scripted_text():
    import textwrap
    text = (VIDEO / "endcard.txt").read_text()
    assert len(textwrap.wrap(text, 72)) <= 3  # layers.endcard_png draws at most 3 lines
    assert text == ("What surprised us: In one day of building this, our own coding agents printed secrets into their "
                    "transcripts at least 74 times. 1Password's op run had masked 72. The Elf found the other 2, both fake test values.")


def test_trim_speed_and_output_size_are_in_the_one_command_with_overlays_at_full_resolution():
    caps = cap.load()
    cmd = cap.ffmpeg_cmd("in.mov", "out.mp4", caps, [Path(f"{c['id']}.png") for c in caps],
                         trim=(12.0, 252.0), speed=2.0, out_width=1920, fps=30)
    assert cmd[:7] == ["ffmpeg", "-y", "-ss", "12.000", "-to", "252.000", "-i"]
    graph = cmd[cmd.index("-filter_complex") + 1]
    assert "setpts=PTS/2.0000" in graph and "atempo=2.0000" in graph
    assert "setpts=PTS/2.0000,fps=30[bv]" in graph  # frames are dropped before any overlay
    assert graph.index("overlay=") < graph.index("scale=1920:-2")  # the shrink comes after drawing
    assert cmd.count("-filter_complex") == 1 and ["-map", "[ba]"] == cmd[cmd.index("-map", cmd.index("-map") + 1):][:2]


def test_atempo_chains_beyond_2x_and_trim_parsing():
    assert cap.atempo(4.0) == "atempo=2.0,atempo=2.0000"
    assert cap.parse_trim("0:12-2:05") == (12.0, 125.0) and cap.parse_trim(None) is None
    with pytest.raises(ValueError):
        cap.parse_trim("30-10")


def test_the_end_card_follows_the_real_output_length_not_the_tsv(tmp_path):
    L = load_video_module("layers")
    caps = cap.load()
    assert L.check_total(caps, [], 118.0) == 118.0 and L.end_window(118.0) == (113.0, 118.0)
    with pytest.raises(ValueError, match="trim"):
        L.check_total(caps, [], 278.0)  # an uncut safety recording is too long for the 2:00 cap


def test_beat_times_print_ids_and_seconds_only(tmp_path):
    ev = tmp_path / "events.jsonl"
    rows = [("director", "scan", "START", "2026-12-12T23:00:10.000Z", "SECRET-ish text"),
            ("elf", "scan", "EVENT", "2026-12-12T23:00:11.000Z", "not a director event"),
            ("director", "scan", "END", "2026-12-12T23:00:25.500Z", "more text")]
    ev.write_text("\n".join(json.dumps({"v": 1, "t": t, "run": "r", "src": s, "step": st, "phase": ph, "type": "step",
                                       "text": tx, "label": "REAL"}) for s, st, ph, t, tx in rows))
    assert cap.beat_times(ev, offset=3.0) == [("scan", "START", 3.0), ("scan", "END", 18.5)]


def test_speed_and_trim_are_validated_with_a_clear_message(capsys, tmp_path):
    with pytest.raises(SystemExit):
        cap.main(["build", "in.mov", "out.mp4", "--speed", "0"])
    assert "--speed" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        cap.main(["beats"])
    assert "events.jsonl" in capsys.readouterr().err


def test_beat_times_start_at_the_earliest_event_whatever_the_file_order(tmp_path):
    ev = tmp_path / "events.jsonl"
    rows = [("scan", "END", "2026-12-12T23:00:25.000Z"), ("scan", "START", "2026-12-12T23:00:10.000Z")]
    ev.write_text("\n".join(json.dumps({"v": 1, "t": t, "run": "r", "src": "director", "step": s, "phase": p,
                                       "type": "step", "text": "x", "label": "REAL"}) for s, p, t in rows))
    assert cap.beat_times(ev) == [("scan", "END", 15.0), ("scan", "START", 0.0)]


def test_no_internal_names_in_captions_cards_or_the_director_s_on_screen_text():
    """Plain English for judges: never Gate, Bailiff, sheet, band, mode, sentence or a file path on screen."""
    import re
    direct = load_video_module("layers")  # name cards live here
    banned = re.compile(r"\b(gate|bailiff|sheet|band|mode|sentence)\b|[/~]\w+/", re.I)
    texts = [c["text"] for c in cap.load()] + list(direct.WHO_CARDS.values()) + [(VIDEO / "endcard.txt").read_text()]
    import importlib
    import sys
    sys.path.insert(0, str(VIDEO.parents[1]))
    d = importlib.import_module("court.direct")
    texts += [s.title + " " + s.caption + " " + s.on_ok + " " + s.manual for s in d.STEPS] + list(d.WAIT_LABELS.values())
    bad = [t for t in texts if banned.search(t)]
    assert not bad, bad
