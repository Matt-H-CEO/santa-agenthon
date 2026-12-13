import json
import random
import platform
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import vocab  # noqa: E402
from mouth import diff_runs, mouth, redraft, voice  # noqa: E402

ONE = "SHEET1 HOLIDAY\nLINE 1 TOOL_LOG API_KEY ARGUMENT MANY\nEND\n"
SHEET = "SHEET1 HOLIDAY\nLINE 1 TOOL_LOG API_KEY ARGUMENT MANY\nLINE 2 SHELL_HISTORY TOKEN DUMP FEW\nEND\n"


def good_answer(**over):
    a = {"charges": [{"id": 1, "demand": "COAL"}], "story": "s", "roast": "r",
         "rules": [{"id": 1, "action": "DENY_BASH", "pattern": "ARG_VALUE", "place": "NONE"}]}
    a.update(over)
    return json.dumps(a)


def test_request_shape_and_sheet_unchanged():
    r = mouth.build_request(SHEET)
    assert r["input"][1] == {"role": "user", "content": SHEET}          # bytes unchanged
    assert r["model"] == "grok-4.7" and r["reasoning"] == {"effort": "low"} and r["store"] is False
    assert r["text"]["format"]["type"] == "json_schema" and r["text"]["format"]["strict"] is True
    assert "chat" not in json.dumps(r).lower().replace("charge", "")


@pytest.mark.parametrize("bad", ["SHEET1 HOLIDAY\nLINE 1 TOOL_LOG API_KEY ARGUMENT MANY\n",              # no END
                                 "hello\nEND\n",                                                         # not a sheet
                                 SHEET.replace("MANY", "MANY /Users/x/secret"),                           # a path
                                 SHEET.replace("API_KEY", "sk-live-123"), SHEET.replace("\nEND\n", "\nEND\nextra\n")])
def test_refuses_off_vocabulary_or_malformed(bad):
    with pytest.raises(mouth.Refuse):
        mouth.build_request(bad)


def test_every_envelope_instruction_token_is_fixed_and_mensch_unnamed():
    ins = json.loads(mouth.ENVELOPE.read_text())["instructions"]
    assert "Mensch" not in ins


def test_pins_fail_closed(tmp_path, monkeypatch):
    monkeypatch.setenv("ELF_GATE", str(ROOT / "gate" / "stub.py"))
    env = {}
    with pytest.raises(mouth.Refuse):                                   # nothing pinned, live: refuse
        mouth.check_pins(env, require=True)
    for name, rel in mouth.PINS.items():                                # pin everything that exists
        if rel and (ROOT / rel).exists():
            env[name] = mouth.hash_path(ROOT / rel)
    env["GATE_SHA256"] = "0" * 64
    with pytest.raises(mouth.Refuse, match="mismatch"):
        mouth.check_pins(env, require=True)
    env["GATE_SHA256"] = mouth.hash_path(ROOT / "gate" / "stub.py")
    rep = mouth.check_pins(env, require=False)                          # dev mode reports, never calls it ok
    assert rep["GATE_SHA256"] == "ok" and rep["ENVELOPE_SHA256"] == "ok"


def test_hash_path_ignores_caches_and_changes_with_content(tmp_path):
    (tmp_path / "a.py").write_text("x")
    h1 = mouth.hash_path(tmp_path)
    (tmp_path / "__pycache__").mkdir()
    (tmp_path / "__pycache__" / "a.pyc").write_bytes(b"junk")
    assert mouth.hash_path(tmp_path) == h1
    (tmp_path / "a.py").write_text("y")
    assert mouth.hash_path(tmp_path) != h1


def test_validate_answer():
    assert mouth.validate_answer(good_answer(), SHEET)[1] == []
    for bad in ["not json", good_answer(story=5),
                good_answer(charges=[{"id": 9, "demand": "COAL"}]),                          # id beyond the sheet's lines
                good_answer(rules=[{"id": 1, "action": "DENY_READ", "pattern": "ARG_VALUE", "place": "NONE"}]),
                json.dumps({"charges": [], "story": "", "rules": [], "roast": "", "extra": 1})]:
        assert mouth.validate_answer(bad, SHEET)[1], bad


def test_cached_miss_is_skip_not_pass(tmp_path, monkeypatch):
    monkeypatch.setattr(mouth, "CACHE", tmp_path / "cache")
    r = mouth.ask(SHEET, tmp_path, "cached")
    assert r["source"] == "SKIP" and r["answer"] is None


def test_cached_hit_saves_request_and_response(tmp_path, monkeypatch):
    import hashlib
    monkeypatch.setattr(mouth, "CACHE", tmp_path / "cache")
    (tmp_path / "cache").mkdir()
    req = mouth.build_request(SHEET)
    (tmp_path / "cache" / (hashlib.sha256(json.dumps(req, sort_keys=True).encode()).hexdigest() + ".json")).write_text(good_answer())
    run = tmp_path / "run"
    run.mkdir()
    r = mouth.ask(SHEET, run, "cached")
    assert r["source"] == "CACHED" and r["errors"] == [] and (run / "request-1.json").exists() and (run / "response-1.json").exists()


LEAN = ROOT / "gate" / "bin" / "gate-darwin-arm64"
GATES = [pytest.param([sys.executable, str(ROOT / "gate" / "stub.py")], id="stub"),
         pytest.param([str(LEAN)], id="lean", marks=pytest.mark.skipif(not LEAN.exists() or (sys.platform, platform.machine()) != ("darwin", "arm64"),
                                                                     reason="the committed Lean Gate is a macOS arm64 binary"))]


@pytest.mark.parametrize("gate", GATES)
def test_request_bodies_identical_across_random_value_sets(tmp_path, gate):
    """Gate input carries no values, so same counts in any order and with any values must give byte-identical requests.
    (The full scene build runs in ./trial; this is the Mouth's half of the run-twice diff.)"""
    v = vocab.load()
    rng = random.Random(7)
    base = [("TOOL_LOG", "API_KEY", "ARGUMENT"), ("SHELL_HISTORY", "TOKEN", "DUMP"), ("ENV_FILE", "PASSWORD", "WRITE")]
    bodies = set()
    for i in range(8):
        stream = [f"F AGENT_{rng.randint(1, 9)} {p} {k} {h} CLEAR" for p, k, h in base for _ in range(3)]
        rng.shuffle(stream)
        out = subprocess.run([*gate, "sheet", "--mode", "HOLIDAY", "--case", str(tmp_path / f"c{i}.json")],
                             input=(f"ELF1 {vocab.vocab_id()}\n" + "\n".join(stream) + f"\nEND {len(stream)}\n").encode(), capture_output=True)
        assert out.returncode == 0, out.stderr
        bodies.add(json.dumps(mouth.build_request(out.stdout.decode()), sort_keys=True))
    assert len(bodies) == 1 and v["limits"]["max_lines"] == 16


def test_diff_runs(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir(), b.mkdir()
    (a / "request-1.json").write_text("x"), (b / "request-1.json").write_text("x")
    assert diff_runs.diff(a, b) == []
    (b / "request-1.json").write_text("y")
    assert diff_runs.diff(a, b)


# ---- redraft loop

def only_rehearsal_ok(sheet):
    """A replay that passes only the rehearsal rule set for the line, and misses everything else."""
    return lambda i, rules: "OK" if rules and rules == redraft.rehearsal_rules(sheet, i) else "MISSES_A_VARIANT"


def seq(*results):
    """A replay that returns these results in order, then OK."""
    it = iter(results)
    return lambda i, rules: next(it, "OK")


def run_loop(replays, answers, tmp_path=None):
    """replays: results in order; answers: later asks' rules (pattern ids)."""
    seen, asks = [], []
    it, ans = iter(replays), iter(answers)
    answer0 = json.loads(good_answer())

    def gate_sheet(history):
        seen.append(list(history))
        return ONE.replace("END\n", f"REPLAY {' '.join(history)}\nEND\n")

    def ask(sheet):
        asks.append(sheet)
        return {"answer": json.loads(good_answer(rules=[{"id": 1, "action": "DENY_BASH", "pattern": next(ans), "place": "NONE"}]))}

    said = []
    out = redraft.redraft(ONE, answer0, gate_sheet=gate_sheet, ask=ask, replay=lambda i, r: next(it), say=said.append)
    return out, seen, asks, said


def test_redraft_installs_on_first_ok_and_still_prints():
    out, seen, asks, said = run_loop(["OK"], [])
    assert out[0]["status"] == "INSTALLED" and not asks and said == ["Line 1, draft 1: installed"]


def test_redraft_carries_history_oldest_first_and_stops_at_ok():
    out, seen, asks, said = run_loop(["MISSES_A_VARIANT", "BLOCKS_NORMAL_WORK", "OK"], ["ARG_PASSWORD", "ARG_VALUE_EQ"])
    assert seen == [["MISSES_A_VARIANT"], ["MISSES_A_VARIANT", "BLOCKS_NORMAL_WORK"]]
    assert out[0]["status"] == "INSTALLED" and said[-1].endswith("draft 3: installed")
    assert said[0].endswith("misses a variant") and said[1].endswith("blocks normal work")


def test_redraft_falls_back_to_labelled_rehearsal_rule_after_three():
    out, seen, asks, said = run_loop(["BOTH"] * 3 + ["OK"], ["ARG_PASSWORD", "ARG_VALUE_EQ"])    # the 4th replay is the fallback's
    assert len(asks) == 2 and out[0]["status"] == "REHEARSAL_RULE" and "rehearsal rule" in said[-1]
    patterns = {r["pattern"] for r in out[0]["rules"]}
    assert {"ARG_VALUE", "ARG_VALUE_EQ", "SSHPASS_P", "ASSIGN_PASSWORD"} <= patterns       # covers every variant


def test_redraft_bad_answer_is_a_missed_draft_not_a_crash():
    answer0 = json.loads(good_answer())
    out = redraft.redraft(ONE, answer0, gate_sheet=lambda h: ONE, ask=lambda s: {"answer": None},
                          replay=only_rehearsal_ok(ONE), say=lambda t: None)
    assert out[0]["status"] == "REHEARSAL_RULE" and out[0]["drafts"] == ["MISSES_A_VARIANT"] * 3 and out[0]["fallback"] == "OK"


def test_rehearsal_rules_are_valid_rules():
    v = vocab.load()
    ids = {p["id"] for p in v["patterns"]}
    for how, rules in json.loads(redraft.REHEARSAL.read_text()).items():
        assert how in v["how"] and rules
        for r in rules:
            assert r["action"] in v["rule_action"] and (r["pattern"] in ids | {"NONE"}) and (r["place"] in v["place"] + ["NONE"])
            assert redraft.is_rule({"id": 1, **r})


# ---- voice

def test_voices_are_the_chosen_ones():
    assert voice.VOICES == {"krampus": ("zagan", 0.8), "mensch": ("leo", 1.1)}
    assert all(0.7 <= sp <= 1.5 for _, sp in voice.VOICES.values())            # the API's range


def test_voice_cache_and_fallback(tmp_path, monkeypatch):
    monkeypatch.setattr(voice, "CACHE", tmp_path / "vc")
    calls = []
    fetch = lambda t, v, sp, to: calls.append((t, v, sp)) or b"ID3MP3"
    p = voice.clip("Exhibit?", "mensch", tmp_path / "run" / "voice" / "s1.mp3", fetch=fetch)
    q = voice.clip("Exhibit?", "mensch", fetch=fetch)
    assert p.read_bytes() == b"ID3MP3" and q.exists() and calls == [("Exhibit?", *voice.VOICES["mensch"])]   # second hit is the cache
    boom = lambda t, v, sp, to: (_ for _ in ()).throw(TimeoutError())
    rehearsal = tmp_path / "rehearsal.mp3"
    assert voice.clip("new line", "krampus", fetch=boom, fallback=rehearsal) == rehearsal
    assert voice.clip("new line", "krampus", fetch=boom) is None


def test_cache_key_depends_on_speed_and_voice():
    (kv, ks), (mv, _) = voice.VOICES["krampus"], voice.VOICES["mensch"]
    assert len({voice.clip_key("x", kv, ks), voice.clip_key("x", kv, ks + 0.1), voice.clip_key("x", mv, ks)}) == 3


def test_krampus_lines_are_spoken_as_written(tmp_path, monkeypatch):
    monkeypatch.setattr(voice, "CACHE", tmp_path / "vc")
    sent = []
    line = "Naughty list mischief left secrets in logs."
    voice.clip(line, "krampus", fetch=lambda t, v, sp, to: sent.append((t, v, sp)) or b"ID3", timeout=1)
    assert sent == [(line, *voice.VOICES["krampus"])]                                  # no cutting after the fact


def test_spoken_fields_over_their_maxlength_are_invalid_not_cut():
    assert mouth.validate_answer(good_answer(story="x" * 70), SHEET)[1] == []
    assert any("longer than" in e for e in mouth.validate_answer(good_answer(story="x" * 71), SHEET)[1])
    assert any("roast" in e for e in mouth.validate_answer(good_answer(roast="y" * 99), SHEET)[1])


def test_the_cap_is_in_the_mouths_schema_not_in_the_vocabulary():
    sent = mouth.build_request(SHEET)["text"]["format"]["schema"]
    assert sent["properties"]["story"]["maxLength"] == sent["properties"]["roast"]["maxLength"] == 70
    base = vocab.grok_schema()
    assert "maxLength" not in base["properties"]["story"]                       # vocab/ and its generated schema are untouched
    assert vocab.SCHEMA_PATH.read_text() == vocab.schema_text()                  # no Gate or contract change (no VERSION_SKEW)


def test_mensch_lines_come_from_the_demo_script():
    if not (ROOT / "docs" / "DEMO.md").exists():
        pytest.skip("the demo script is not part of this repo")
    lines = voice.mensch_lines(ROOT / "docs" / "DEMO.md")
    assert {"Exhibit?", "Coal.", "Birch.", "No.", "1Password hid it. Dismissed.", "Second offence. On the Shelf."} <= set(lines)
    assert len(lines) == len(set(lines))


def test_synth_decodes_envelope_and_rejects_non_mp3(monkeypatch):
    import base64, io
    monkeypatch.setenv("XAI_API_KEY", "test-not-a-key")
    def fake(payload):
        return lambda req, timeout: io.BytesIO(payload)
    monkeypatch.setattr(voice.urllib.request, "urlopen", fake(json.dumps({"audio": base64.b64encode(b"ID3xx").decode()}).encode()))
    assert voice.synth("hi", "v", 1.0) == b"ID3xx"
    monkeypatch.setattr(voice.urllib.request, "urlopen", fake(b"<html>error</html>"))
    with pytest.raises(ValueError):
        voice.synth("hi", "v", 1.0)


# ---- from /code-review

def test_absent_pinned_location_refuses_when_required(monkeypatch):
    monkeypatch.setenv("ELF_GATE", "/nonexistent/gate")
    env = {n: mouth.hash_path(ROOT / r) for n, r in mouth.PINS.items() if r and (ROOT / r).exists()}
    with pytest.raises(mouth.Refuse, match="GATE_SHA256.*missing"):
        mouth.check_pins(env, require=True)


def test_sheet_with_unicode_separator_or_double_space_refused():
    for bad in (SHEET.replace("LINE 1 TOOL_LOG", "LINE 1 TOOL_LOG"), SHEET.replace("LINE 1", "LINE  1")):
        with pytest.raises(mouth.Refuse):
            mouth.build_request(bad)


def test_rule_contract_and_duplicate_charges():
    read_bad = good_answer(rules=[{"id": 1, "action": "DENY_READ", "pattern": "ARG_VALUE", "place": "TOOL_LOG"}])
    bash_bad = good_answer(rules=[{"id": 1, "action": "DENY_BASH", "pattern": "ARG_VALUE", "place": "TOOL_LOG"}])
    dup = good_answer(charges=[{"id": 1, "demand": "COAL"}, {"id": 1, "demand": "NICE"}])
    for bad in (read_bad, bash_bad, dup):
        assert mouth.validate_answer(bad, SHEET)[1]
    ok = good_answer(rules=[{"id": 1, "action": "DENY_READ", "pattern": "NONE", "place": "TOOL_LOG"}])
    assert mouth.validate_answer(ok, SHEET)[1] == []


def test_invalid_live_answer_is_not_cached(tmp_path, monkeypatch):
    monkeypatch.setattr(mouth, "CACHE", tmp_path / "cache")
    monkeypatch.setenv("XAI_API_KEY", "test-not-a-key")
    import types
    fake = types.SimpleNamespace(OpenAI=lambda **kw: types.SimpleNamespace(responses=types.SimpleNamespace(
        create=lambda **req: types.SimpleNamespace(output_text="not json", usage=None))))
    monkeypatch.setitem(sys.modules, "openai", fake)
    r = mouth.ask(SHEET, tmp_path / "fresh-run", "live", require_pins=False)          # also: run dir is created
    assert r["errors"] and not (tmp_path / "cache").exists() and (tmp_path / "fresh-run" / "request-1.json").exists()


def test_live_without_key_refuses(tmp_path, monkeypatch):
    pytest.importorskip("openai")
    monkeypatch.delenv("XAI_API_KEY", raising=False)
    with pytest.raises(mouth.Refuse):
        mouth.ask(SHEET, tmp_path, "live", require_pins=False)


def test_redraft_survives_grok_call_failure_and_empty_fallback():
    def boom(sheet):
        raise TimeoutError()
    out = redraft.redraft(ONE, json.loads(good_answer()), gate_sheet=lambda h: ONE, ask=boom,
                          replay=only_rehearsal_ok(ONE), say=lambda t: None)
    assert out[0]["status"] == "REHEARSAL_RULE"
    sheet_echo = ONE.replace("ARGUMENT", "COMMIT")          # a how with no rehearsal rule (WRITE and COMMIT are parked)
    out = redraft.redraft(sheet_echo, json.loads(good_answer()), gate_sheet=lambda h: sheet_echo, ask=boom,
                          replay=lambda i, r: "MISSES_A_VARIANT", say=lambda t: None)
    assert out[0]["status"] == "NONE" and out[0]["rules"] == []


def test_diff_runs_refuses_to_pass_with_nothing_to_compare(tmp_path):
    (tmp_path / "a").mkdir(), (tmp_path / "b").mkdir()
    with pytest.raises(SystemExit):
        diff_runs.diff(tmp_path / "a", tmp_path / "b")
    with pytest.raises(SystemExit):
        diff_runs.diff(tmp_path / "a", tmp_path / "nope")


def test_ds_store_does_not_change_the_pin(tmp_path):
    (tmp_path / "a.py").write_text("x")
    h = mouth.hash_path(tmp_path)
    (tmp_path / ".DS_Store").write_bytes(b"finder")
    assert mouth.hash_path(tmp_path) == h


def test_voice_deadline_is_wall_clock(tmp_path, monkeypatch):
    import time
    monkeypatch.setattr(voice, "CACHE", tmp_path / "vc")
    slow = lambda t, v, sp, to: time.sleep(0.3) or b"x"
    t0 = time.monotonic()
    assert voice.clip("slow", "mensch", fetch=slow, timeout=0.1) is None and time.monotonic() - t0 < 0.25


def test_live_ask_checks_pins_itself(tmp_path, monkeypatch):
    for n in mouth.PINS:
        monkeypatch.delenv(n, raising=False)
    with pytest.raises(mouth.Refuse, match="pinned|missing"):
        mouth.ask(SHEET, tmp_path, "live")                           # default require_pins=True


def test_redraft_lets_a_refusal_through():
    def refuse(sheet):
        raise mouth.Refuse("pin mismatch")
    with pytest.raises(mouth.Refuse):
        redraft.redraft(ONE, json.loads(good_answer()), gate_sheet=lambda h: ONE, ask=refuse,
                        replay=lambda i, r: "MISSES_A_VARIANT", say=lambda t: None)


def test_skipped_line_still_reaches_the_rehearsal_rule():
    empty = json.loads(good_answer(rules=[]))                        # Grok drafted nothing for line 1 (ARGUMENT)
    out = redraft.redraft(ONE, empty, gate_sheet=lambda h: ONE, ask=lambda s: {"answer": None},
                          replay=lambda i, r: "OK", say=lambda t: None)
    assert out[0]["status"] == "REHEARSAL_RULE" and out[0]["drafts"] == ["MISSES_A_VARIANT"] * 3




def test_cli_entry_points_return_exit_codes(tmp_path):
    from mouth import cli
    assert cli.krampus(["--sheet", str(tmp_path / "nope"), "--run-dir", str(tmp_path), "--mode", "cached"]) == 1
    bad = tmp_path / "s.txt"
    bad.write_text("hello\nEND\n")
    assert cli.krampus(["--sheet", str(bad), "--run-dir", str(tmp_path), "--mode", "cached"]) == 1     # refusal, not a traceback
    a, b = tmp_path / "a", tmp_path / "b"
    for d in (a, b):
        d.mkdir()
        (d / "request-1.json").write_text("x")
    assert cli.diff_runs([str(a), str(b)]) == 0
    (b / "request-1.json").write_text("y")
    assert cli.diff_runs([str(a), str(b)]) == 1
    assert not getattr(cli.krampus, "elf_stub", False)


def test_env_bypass_is_off_by_default(monkeypatch):
    monkeypatch.delenv("ELF_REQUIRE_PINS", raising=False)
    with pytest.raises(SystemExit) as e:                            # live, no pins: refuses (exit message, not a call)
        mouth.main(["--sheet", str(ROOT / "mouth" / "README.md"), "--run-dir", "/tmp/x-nope", "--mode", "live"])
    assert e.value.code != 0


def test_say_records_event_with_audio_and_falls_back_to_rehearsal(tmp_path, monkeypatch):
    monkeypatch.setattr(voice, "CACHE", tmp_path / "vc")
    run = tmp_path / "run"
    (run / "voice").mkdir(parents=True)
    voice.say(run, "charge-1", "Exhibit?", "mensch", fetch=lambda t, v, sp, to: b"ID3ok")
    ev = [json.loads(ln) for ln in (run / "events.jsonl").read_text().splitlines()]
    assert ev[0]["audio"] == "voice/charge-1.mp3" and (run / "voice" / "charge-1.mp3").read_bytes() == b"ID3ok"
    # TTS down: the rehearsal run's clip for the same step plays, and the event still lands
    reh = tmp_path / "reh"
    (reh / "voice").mkdir(parents=True)
    (reh / "voice" / "charge-2.mp3").write_bytes(b"ID3reh")
    down = lambda *a: (_ for _ in ()).throw(TimeoutError())
    assert voice.say(run, "charge-2", "A new line", "krampus", rehearsal_dir=reh, fetch=down) == reh / "voice" / "charge-2.mp3"
    last = json.loads((run / "events.jsonl").read_text().splitlines()[-1])
    assert last["text"] == "A new line" and last["step"] == "charge-2"
    voice.say(run, "charge-3", "No audio anywhere", "mensch", fetch=down)         # no fallback: event with no audio, no crash
    assert "audio" not in json.loads((run / "events.jsonl").read_text().splitlines()[-1])


def test_echo_line_is_drafted_and_falls_back_to_deny_read_env_file():
    echo = "SHEET1 HOLIDAY\nLINE 1 AGENT_TRANSCRIPT PASSWORD ECHO FEW\nEND\n"
    read = {"id": 1, "action": "DENY_READ", "pattern": "NONE", "place": "ENV_FILE"}
    answer = json.loads(good_answer(rules=[read]))
    assert mouth.validate_answer(good_answer(rules=[read]), echo)[1] == []
    out = redraft.redraft(echo, answer, gate_sheet=lambda h: echo, ask=lambda s: {"answer": answer},
                          replay=lambda i, rules: "OK" if rules == [read] else "MISSES_A_VARIANT", say=lambda t: None)
    assert out[0]["status"] == "INSTALLED" and out[0]["rules"] == [read]
    out = redraft.redraft(echo, json.loads(good_answer(rules=[])), gate_sheet=lambda h: echo, ask=lambda s: {"answer": None},
                          replay=only_rehearsal_ok(echo), say=lambda t: None)
    assert out[0]["status"] == "REHEARSAL_RULE" and out[0]["rules"] == [read]               # skipped ECHO line still reaches the fallback


def test_redraft_cli_runs_cached_without_network_or_skips(tmp_path, monkeypatch):
    """Offline: a cached miss is SKIP (3), never PASS; bad usage is 64; a gate refusal is 1, not a traceback."""
    from mouth import cli
    monkeypatch.setattr(mouth, "CACHE", tmp_path / "cache")
    stream = tmp_path / "s.elf1"
    stream.write_text(f"ELF1 {vocab.vocab_id()}\nF AGENT_1 TOOL_LOG API_KEY ARGUMENT CLEAR\nEND 1\n")
    args = ["--stream", str(stream), "--case", str(tmp_path / "case.json"), "--run-dir", str(tmp_path / "run"), "--mode", "cached"]
    assert cli.redraft(args) == 3
    assert cli.redraft(["--mode", "cached"]) == 64
    stream.write_text("garbage\n")
    assert cli.redraft(args) == 1


def test_usage_errors_exit_64():
    from mouth import cli
    assert cli.krampus(["--bogus"]) == 64


# ---- from /code-review (be1a293..4d20a8c)

def test_a_cached_miss_during_redraft_is_skip_not_a_missed_draft():
    def miss(sheet):
        raise mouth.Skip
    with pytest.raises(mouth.Skip):
        redraft.redraft(ONE, json.loads(good_answer()), gate_sheet=lambda h: ONE, ask=miss,
                        replay=lambda i, r: "MISSES_A_VARIANT", say=lambda t: None)


def test_live_asks_again_when_only_a_spoken_field_is_too_long(monkeypatch, tmp_path):
    calls = []
    long_err = {"source": "LIVE", "answer": None, "errors": ["story: 74 characters, $.story: longer than 70 characters"]}
    ok = {"source": "LIVE", "answer": {}, "errors": []}
    seq_ = iter([long_err, long_err, ok])
    monkeypatch.setattr(mouth, "_call", lambda *a: calls.append(1) or next(seq_))
    assert mouth.ask(SHEET, tmp_path, "live", False) is ok and len(calls) == 3
    calls.clear()
    other = {"source": "LIVE", "answer": None, "errors": ["$: expected object"]}
    monkeypatch.setattr(mouth, "_call", lambda *a: calls.append(1) or other)
    assert mouth.ask(SHEET, tmp_path, "live", False) is other and len(calls) == 1          # a real fault isn't retried
    calls.clear()
    monkeypatch.setattr(mouth, "_call", lambda *a: calls.append(1) or long_err)
    mouth.ask(SHEET, tmp_path, "cached", False)
    assert len(calls) == 1                                                                   # cached mode never retries


def test_partial_results_survive_a_failure_on_a_later_line():
    two = "SHEET1 HOLIDAY\nLINE 1 TOOL_LOG API_KEY ARGUMENT FEW\nLINE 2 SHELL_HISTORY TOKEN DUMP ONE\nEND\n"
    answer = json.loads(good_answer(rules=[{"id": 1, "action": "DENY_BASH", "pattern": "ARG_VALUE", "place": "NONE"},
                                           {"id": 2, "action": "DENY_BASH", "pattern": "ENV_DUMP", "place": "NONE"}]))
    def replay(i, rules):
        if i == 2:
            raise mouth.Refuse("elf coal replay failed")
        return "OK"
    got = []
    with pytest.raises(mouth.Refuse):
        redraft.redraft(two, answer, gate_sheet=lambda h: two, ask=lambda s: {"answer": None}, replay=replay, say=lambda t: None, out=got)
    assert [o["id"] for o in got] == [1] and got[0]["status"] == "INSTALLED"


def test_envelope_cap_and_prompt_agree():
    ins = json.loads(mouth.ENVELOPE.read_text())
    assert f"at most {ins['spoken_max_chars']} characters" in ins["instructions"] and "at most 10 words" in ins["instructions"]


@pytest.mark.parametrize("result", ["MISSES_A_VARIANT", "BLOCKS_NORMAL_WORK", "BOTH"])
def test_a_fallback_that_fails_its_own_replay_is_not_installed(result):
    out = redraft.redraft(ONE, json.loads(good_answer()), gate_sheet=lambda h: ONE, ask=lambda s: {"answer": None},
                          replay=lambda i, r: result, say=lambda t: None)
    assert out[0]["status"] == "NONE" and out[0]["fallback"] == result and out[0]["rules"] == []     # nothing carried to install


def test_gate_pin_path_is_what_vocab_runs(monkeypatch):
    """GATE_SHA256 pins the Gate that really runs: with ELF_GATE set it is that file, as vocab.gate_command() resolves it (the default is the next test)."""
    monkeypatch.delenv("ELF_GATE", raising=False)
    stub = ROOT / "gate" / "stub.py"
    monkeypatch.setenv("ELF_GATE", str(stub))
    assert mouth.gate_path() == stub and Path(vocab.gate_command()[0][-1]) == stub


def test_default_gate_on_macos_arm64_is_the_lean_binary(monkeypatch, tmp_path):
    """Forced platform and a temp binary with its sidecar, so this runs anywhere and never depends on the real build."""
    import platform
    fake = tmp_path / "gate-darwin-arm64"
    fake.write_bytes(b"lean")
    (tmp_path / "gate-darwin-arm64.sha256").write_text(mouth.hash_path(fake) + "  gate-darwin-arm64\n")
    monkeypatch.delenv("ELF_GATE", raising=False)
    monkeypatch.setattr(vocab, "GATE_BINARY", fake)
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(platform, "machine", lambda: "arm64")
    assert mouth.gate_path() == fake
    (tmp_path / "gate-darwin-arm64.sha256").unlink()                                   # a missing sidecar is a refusal, not a traceback
    with pytest.raises(mouth.Refuse, match="can't be verified"):
        mouth.gate_path()


def test_a_tampered_lean_gate_is_refused_live_and_reported_in_dev(monkeypatch):
    def bad():
        raise vocab.GateHashMismatch("gate binary sha256 aaaa != pinned bbbb")
    monkeypatch.setattr(vocab, "gate_command", bad)
    with pytest.raises(mouth.Refuse, match="can't be verified"):
        mouth.gate_path()
    with pytest.raises(mouth.Refuse):
        mouth.check_pins({}, require=True)
    assert mouth.check_pins({}, require=False)["GATE_SHA256"] == "unverifiable"       # the dev bypass reports it, never calls it ok


@pytest.mark.parametrize("field", ["story", "roast"])
@pytest.mark.parametrize("word", ["charge", "Charge sheet", "DISCHARGED"])
def test_a_spoken_field_saying_charge_is_invalid_in_any_case(field, word):
    errs = mouth.validate_answer(good_answer(**{field: f"The {word} is read."}), SHEET)[1]
    assert errs and all("says charge" in e for e in errs)
    assert mouth.validate_answer(good_answer(**{field: "The naughty list is read."}), SHEET)[1] == []


def test_ask_asks_again_when_the_spoken_field_says_charge(monkeypatch, tmp_path):
    bad = {"source": "LIVE", "answer": None, "errors": ["$.roast: longer than 70 characters", "story: says charge"]}
    ok = {"source": "LIVE", "answer": {}, "errors": []}
    seq_ = iter([bad, ok])
    calls = []
    monkeypatch.setattr(mouth, "_call", lambda *a: calls.append(1) or next(seq_))
    assert mouth.ask(SHEET, tmp_path, "live", False) is ok and len(calls) == 2


def test_a_stale_cached_answer_is_skip_not_a_failure(tmp_path, monkeypatch):
    import hashlib
    monkeypatch.setattr(mouth, "CACHE", tmp_path / "cache")
    (tmp_path / "cache").mkdir()
    req = mouth.build_request(SHEET)
    (tmp_path / "cache" / (hashlib.sha256(json.dumps(req, sort_keys=True).encode()).hexdigest() + ".json")).write_text(good_answer(roast="The charge is read."))
    r = mouth.ask(SHEET, tmp_path / "run", "cached")
    assert r["source"] == "SKIP" and "no longer passes" in r["errors"][0]


def test_only_spoken_field_faults_are_retried():
    assert mouth.spoken_fault("$.story: longer than 70 characters") and mouth.spoken_fault("roast: says charge")
    assert not mouth.spoken_fault("$.rules[0].pattern: longer than 70 characters")
    assert not mouth.spoken_fault("$.charges: expected array")


def test_redraft_focus_asks_grok_again_only_for_the_focus_line():
    """safety-2 (15:40): 12 sequential calls, 646 s. With --focus, a line outside the focus gets one replay, then the rehearsal rule."""
    answer0 = json.loads(good_answer(rules=[{"id": 1, "action": "DENY_BASH", "pattern": "ARG_PASSWORD", "place": "NONE"}]))
    asks = []
    out = redraft.redraft(ONE, answer0, gate_sheet=lambda h: ONE, ask=lambda s: asks.append(s) or {"answer": answer0},
                          replay=lambda i, r: "MISSES_A_VARIANT", say=lambda t: None, focus={99})
    assert not asks and out[0]["drafts"] == ["MISSES_A_VARIANT"]
    out = redraft.redraft(ONE, answer0, gate_sheet=lambda h: ONE, ask=lambda s: asks.append(s) or {"answer": answer0},
                          replay=lambda i, r: "MISSES_A_VARIANT", say=lambda t: None, focus={1})
    assert len(asks) == 2 and len(out[0]["drafts"]) == 3
