import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from court import direct  # noqa: E402
from vocab import events  # noqa: E402


@pytest.fixture
def run_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(events, "RECORD", tmp_path)
    return events.new_run("t")


def evs(run_dir):
    return [json.loads(l) for l in (run_dir / "events.jsonl").read_text().splitlines()]


def step(**kw):
    return direct.Step("scan", "0:00", "A step", "SCENE", "caption", **kw)


def fake(monkeypatch, code=0, err="", sleep=0):
    body = f"import sys,time;time.sleep({sleep});sys.stderr.write({err!r});sys.exit({code})"
    monkeypatch.setattr(direct, "argv_for", lambda step, unattended, **k: [sys.executable, "-c", body])


def test_success_writes_start_and_end_events(run_dir, monkeypatch, capsys):
    fake(monkeypatch)
    assert direct.run_step(run_dir, step(), {}) == direct.OK
    e = evs(run_dir)
    assert [x["phase"] for x in e] == ["START", "END"] and e[1]["text"] == "ok" and e[0]["label"] == "SCENE"
    assert "FAILED" not in capsys.readouterr().out


def test_failure_says_so_plainly_and_is_logged(run_dir, monkeypatch, capsys):
    fake(monkeypatch, code=2, err="boom")
    assert direct.run_step(run_dir, step(), {}) == direct.FAIL
    cap = capsys.readouterr()
    assert "Skipped: A step didn't finish." in cap.out and "Exit" not in cap.out and "boom" not in cap.out + cap.err
    assert "boom" in (run_dir / "director.log").read_text()  # the details go to the run log, not the screen
    assert evs(run_dir)[-1]["text"] == "FAILED: exit 2"


def test_exit_69_is_not_built_yet(run_dir, monkeypatch, capsys):
    fake(monkeypatch, code=69)
    assert direct.run_step(run_dir, step(), {}) == direct.FAIL
    assert "Skipped: A step didn't finish." in capsys.readouterr().out
    assert "not built yet" in evs(run_dir)[-1]["text"]


def test_timeout_is_a_plain_failure(run_dir, monkeypatch, capsys):
    fake(monkeypatch, sleep=5)
    assert direct.run_step(run_dir, step(), {}, timeout=1) == direct.FAIL
    assert "Skipped: A step didn't finish." in capsys.readouterr().out
    assert "timed out" in evs(run_dir)[-1]["text"]


def test_failed_step_error_text_is_redacted(run_dir, monkeypatch, capsys):
    fake(monkeypatch, code=1, err="read /Users/me/.claude/projects/-acme-billing/a.jsonl")
    direct.run_step(run_dir, step(), {})
    cap = capsys.readouterr()
    assert "acme" not in cap.out + cap.err + (run_dir / "events.jsonl").read_text() + (run_dir / "director.log").read_text()
    assert "‹redacted›" in (run_dir / "director.log").read_text()


def test_manual_steps_have_no_command(run_dir, monkeypatch):
    monkeypatch.setattr("builtins.input", lambda *_: "")
    assert direct.run_step(run_dir, next(s for s in direct.STEPS if s.manual), {}) == direct.OK


def two_steps(monkeypatch, codes):
    """Two beats; the child exits with codes[beat id]. Returns the list of argv_for calls."""
    monkeypatch.setattr(direct, "STEPS", (direct.Step("one", "0:00", "One", "REAL", "c"),
                                          direct.Step("two", "0:10", "Two", "REAL", "c")))
    calls = []

    def argv_for(step, unattended, **k):
        calls.append((step.id, unattended))
        return [sys.executable, "-c", f"import sys;sys.exit({codes[step.id]})"]
    monkeypatch.setattr(direct, "argv_for", argv_for)
    return calls


def test_whole_run_continues_past_a_failure_and_never_fakes(run_dir, monkeypatch, capsys):
    calls = two_steps(monkeypatch, {"one": 69, "two": 0})
    monkeypatch.setattr("builtins.input", lambda *_: "")
    assert direct.direct_main(["--start", "one", "--run-name", "w"]) == 0
    out = capsys.readouterr().out
    assert out.count("Skipped:") == 1 and calls == [("one", False), ("two", False)]
    assert "Press Enter for each step." in out and "The end." in out
    assert "elf court" not in out and "stage check" not in out  # those notes are in --help


def test_unattended_skips_69_stops_at_the_first_failure_and_never_asks(run_dir, monkeypatch, capsys):
    monkeypatch.setattr("builtins.input", lambda *_: pytest.fail("a key press was asked for"))
    calls = two_steps(monkeypatch, {"one": 69, "two": 0})
    assert direct.direct_main(["--unattended", "--start", "one", "--run-name", "u1"]) == 0  # "two" really ran
    assert calls == [("one", True), ("two", True)] and "1 ok, 1 skipped, 0 failed" in capsys.readouterr().out
    calls2 = two_steps(monkeypatch, {"one": 2, "two": 0})
    assert direct.direct_main(["--unattended", "--start", "one", "--run-name", "u2"]) == 1
    assert calls2 == [("one", True)]  # stopped; the second beat never ran


def test_beat_argv_matches_the_elf_step_usage():
    argv = direct.argv_for(direct.Step("mischief3", "0:38", "t", "REAL", "c"), unattended=True)
    assert argv[1].endswith("elfcli.py") and argv[2:] == ["step", "mischief3", "--label", "REAL", "--unattended"]
    assert "--unattended" not in direct.argv_for(direct.Step("scan", "0:10", "t", "REAL", "c"), unattended=False)


def test_unknown_start_step_is_a_usage_error():
    assert direct.direct_main(["--start", "nope"]) == 64


def test_steps_follow_demo_order_and_name_every_beat():
    ids = [s.id for s in direct.STEPS]
    assert ids[0] == "mission" and ids.index("mischief1") < ids.index("mischief3") < ids.index("birch") < ids.index("pardon") < ids.index("monday")
    assert ids[-1] == "qr" and "activity" in ids and ids.index("activity") == ids.index("pardon") + 1


def test_stderr_goes_to_the_run_log_not_the_screen(run_dir, monkeypatch, capsys):
    fake(monkeypatch, err="asking 1Password to sign\n")  # stderr details go to the run log
    assert direct.run_step(run_dir, step(), {}) == direct.OK
    assert "asking 1Password to sign" in (run_dir / "director.log").read_text()
    assert "asking 1Password to sign" not in capsys.readouterr().err


def test_interrupt_closes_the_step_in_the_record(run_dir, monkeypatch):
    def boom(*a, **k):
        raise KeyboardInterrupt
    monkeypatch.setattr(direct, "run_child", boom)
    with pytest.raises(KeyboardInterrupt):
        direct.run_step(run_dir, step(), {})
    assert evs(run_dir)[-1]["text"] == "FAILED: interrupted"


def test_strict_makes_not_built_a_failure(run_dir, monkeypatch):
    monkeypatch.setattr("builtins.input", lambda *_: pytest.fail("asked"))
    two_steps(monkeypatch, {"one": 69, "two": 0})
    assert direct.direct_main(["--unattended", "--strict", "--start", "one", "--run-name", "s1"]) == 1


def test_unattended_skips_manual_steps_without_asking_and_reports_beats_that_ran(run_dir, monkeypatch, capsys):
    monkeypatch.setattr("builtins.input", lambda *_: pytest.fail("asked"))
    monkeypatch.setattr(direct, "STEPS", (direct.Step("activity", "0", "A", "REAL", "c", manual="x"),
                                          direct.Step("one", "0", "One", "REAL", "c")))
    monkeypatch.setattr(direct, "argv_for", lambda s, u, **k: [sys.executable, "-c", "pass"])
    assert direct.direct_main(["--unattended", "--start", "activity", "--run-name", "m1"]) == 0
    assert "1 of 1 beats really ran" in capsys.readouterr().out


def test_every_beat_step_is_known_to_elf_step():
    import elfcli
    assert [s.id for s in direct.STEPS if not s.manual and not s.own] == list(elfcli.STEP_BEATS)  # same names, same order


def test_timeout_kills_the_whole_process_group(run_dir, monkeypatch, tmp_path):
    marker = tmp_path / "grandchild-alive"
    body = ("import subprocess,sys,time;"
            f"subprocess.Popen([sys.executable,'-c','import time;time.sleep(3);open({str(marker)!r},\'w\').close()']);"
            "time.sleep(30)")
    monkeypatch.setattr(direct, "argv_for", lambda step, unattended, **k: [sys.executable, "-c", body])
    assert direct.run_step(run_dir, step(), {}, timeout=1) == direct.FAIL
    import time
    time.sleep(4)
    assert not marker.exists()  # the grandchild was killed with its parent


def test_label_override_reaches_elf_step_and_bad_labels_are_rejected(run_dir, monkeypatch, capsys):
    seen = []
    monkeypatch.setattr(direct, "argv_for", lambda step, u, **k: seen.append((step.id, step.label)) or
                        [sys.executable, "-c", "pass"])
    monkeypatch.setattr("builtins.input", lambda *_: "")
    assert direct.direct_main(["--unattended", "--start", "mischief3", "--label", "mischief3=REAL", "--run-name", "l1"]) == 0
    assert ("mischief3", "REAL") in seen and ("coal", "SCENE") in seen
    assert direct.direct_main(["--label", "mischief9=REAL"]) == 64
    assert direct.direct_main(["--label", "mischief3=MAYBE"]) == 64


def test_unattended_exits_69_when_no_beat_really_ran(run_dir, monkeypatch):
    two_steps(monkeypatch, {"one": 69, "two": 69})
    assert direct.direct_main(["--unattended", "--start", "one", "--run-name", "n1"]) == 69


def test_birch_result_line_prints_only_after_a_successful_step(run_dir, monkeypatch, capsys):
    birch = next(s for s in direct.STEPS if s.id == "birch")
    assert "Whipped with sticks (as is tradition)" in birch.title
    fake(monkeypatch, code=0)
    assert direct.run_step(run_dir, birch, {}) == direct.OK
    assert 'The leaked copy now gets "401: naughty list".' in capsys.readouterr().out
    fake(monkeypatch, code=2)
    assert direct.run_step(run_dir, birch, {}) == direct.FAIL
    assert "password is changed" not in capsys.readouterr().out


def clerk_step():
    return next(s for s in direct.STEPS if s.id == "clerk")


def test_clerk_step_is_director_only_and_sits_before_the_qr():
    ids = [s.id for s in direct.STEPS]
    assert clerk_step().own and ids.index("monday") < ids.index("clerk") < ids.index("qr")


def test_clerk_posts_this_runs_own_sheet_fixture_by_default_live_through_op_run_with_real(tmp_path, monkeypatch):
    (tmp_path / "sheet.txt").write_text("SHEET1 HOLIDAY\nEND\n")
    monkeypatch.setenv("ELF_MOUTH_ENV", "env-id-for-test")
    fixture = direct.argv_for(clerk_step(), False, run_dir=tmp_path, real=False)
    assert "--live" not in fixture and str(tmp_path / "sheet.txt") in fixture and "op" not in fixture[0]
    live = direct.argv_for(clerk_step(), False, run_dir=tmp_path, real=True)
    assert live[:5] == ["op", "run", "--environment", "env-id-for-test", "--"] and "--live" in live
    assert str(tmp_path / "sheet.txt") in live


def test_clerk_without_a_sheet_skips_unattended_and_fails_plainly_otherwise(run_dir, capsys):
    assert direct.run_step(run_dir, clerk_step(), {}, unattended=True) == direct.SKIP
    assert direct.run_step(run_dir, clerk_step(), {}) == direct.FAIL
    assert "Skipped: The Clerk: Grok Bot publishes the naughty list didn't finish." in capsys.readouterr().out


def test_clerk_fixture_run_posts_nothing_and_says_so(run_dir, capfd):
    (run_dir / "sheet.txt").write_text("SHEET1 HOLIDAY\nLINE 1 TOOL_LOG CANARY WRITE ONE\nEND\n")
    assert direct.run_step(run_dir, clerk_step(), direct.os.environ.copy()) == direct.SKIP  # not a post: not "ok"
    out = capfd.readouterr().out
    assert "FIXTURE (nothing sent)" in out and "Skipped: The Clerk" in out
    assert "nothing was posted" in evs(run_dir)[-1]["text"]


def test_clerk_never_goes_live_unattended_even_with_real(tmp_path, monkeypatch):
    (tmp_path / "sheet.txt").write_text("SHEET1 HOLIDAY\nEND\n")
    monkeypatch.setenv("ELF_MOUTH_ENV", "env-id-for-test")
    assert "--live" not in direct.argv_for(clerk_step(), True, run_dir=tmp_path, real=True)


def test_clerk_with_a_broken_setup_fails_plainly_not_with_a_traceback(run_dir, monkeypatch, capsys):
    (run_dir / "sheet.txt").write_text("SHEET1 HOLIDAY\nEND\n")
    monkeypatch.delenv("ELF_MOUTH_ENV", raising=False)
    monkeypatch.setattr(direct, "ROOT", run_dir)  # no config/environments.json there
    assert direct.run_step(run_dir, clerk_step(), {}, real=True) == direct.FAIL
    assert "Skipped: The Clerk" in capsys.readouterr().out


def test_exit_3_is_the_step_skipping_itself_not_a_failure(run_dir, monkeypatch, capsys):
    fake(monkeypatch, code=3)
    assert direct.run_step(run_dir, step(), {}) == direct.SKIP
    assert direct.run_step(run_dir, step(), {}, unattended=True) == direct.SKIP
    assert "Skipped: A step didn't finish." in capsys.readouterr().out  # a skip is the one plain line too
    assert direct.run_step(run_dir, step(), {}, unattended=True, strict=True) == direct.FAIL  # the gates are strict


def test_headers_show_the_honest_label_and_no_time_slot(run_dir, monkeypatch, capsys):
    fake(monkeypatch)
    real = direct.Step("scan", "0:10", "The Elf searches this laptop", "REAL", "Grok gets the counts, never the secrets.")
    planted = direct.Step("mischief2", "0:30", "Mischief #2: A transcript 1Password already cleaned", "SCENE", "c")
    direct.run_step(run_dir, real, {})
    direct.run_step(run_dir, planted, {})
    out = capsys.readouterr().out
    assert "The Elf searches this laptop  (real, on this laptop)\nGrok gets the counts, never the secrets." in out
    assert "Mischief #2: A transcript 1Password already cleaned  (planted for the demo)" in out
    assert "0:10" not in out and "===" not in out and "[REAL]" not in out


def test_the_audience_wording_is_exactly_as_scripted():
    want = {
        "mission": ("ELF ON THE SHELL", "Mission: Santa's Security Elf. Your coding agents keep copies of your secrets. The Elf finds them."),
        "scan": ("The Elf searches this laptop", "Grok gets the counts, never the secrets."),
        "mischief1": ("Mischief #1: Secrets in Santa's shell history", "The Elf counts them here. Grok only hears the count."),
        "mischief2": ("Mischief #2: A transcript 1Password already cleaned", "The secret was masked before it was written down."),
        "mischief3": ("Mischief #3: A coding agent on this laptop", "Our demo API token, in its own tool log. Same agent, second offense."),
        "birch": ("Birch: Whipped with sticks (as is tradition)", "Santa signs with his key in 1Password. The token is rotated."),
        "coal": ("Coal: Krampus writes the rule", "Grok picks the rule from a fixed list; the evidence tests it."),
        "pardon": ("The pardon: The agent tries to pardon itself", "1Password asks Santa and names the app that asked."),
        "activity": ("1Password's receipts", "Every signature and the refused pardon, with the app that asked."),
        "monday": ("Monday: Same tool, no costumes", "Plain findings, each with its fix."),
        "clerk": ("The Clerk: Grok Bot publishes the naughty list", "Counts only."),
        "qr": ("The docket", "Scan the QR code."),
    }
    assert {s.id: (s.title, s.caption) for s in direct.STEPS} == want
    assert next(s for s in direct.STEPS if s.id == "birch").on_ok == 'The leaked copy now gets "401: naughty list".'


def test_the_mission_title_card_has_no_label(run_dir, monkeypatch, capsys):
    fake(monkeypatch)
    direct.run_step(run_dir, direct.STEPS[0], {})
    assert capsys.readouterr().out.startswith("\nELF ON THE SHELL\nMission:")


def test_help_carries_the_notes_that_left_the_start_screen(capsys):
    with pytest.raises(SystemExit):
        direct.direct_main(["--help"])
    out = capsys.readouterr().out
    assert "elf court" in out and "stage check" in out and "director.log" in out


def test_a_quiet_beat_shows_its_label_and_about_five_dots_then_the_seconds(run_dir, monkeypatch, capsys):
    fake(monkeypatch, sleep=5)
    scan = direct.Step("scan", "0", "The Elf searches this laptop", "REAL", "c")
    assert direct.run_step(run_dir, scan, {}) == direct.OK
    out = capsys.readouterr().out
    import re
    assert re.search(r"Krampus is reading the naughty list\.{4,6} \(5s\)\n", out), out
    log = run_dir / "director.log"
    assert not log.exists() or "..." not in log.read_text()  # dots never go in the run log


def test_dots_never_swallow_a_line_and_are_off_when_unattended(run_dir, monkeypatch, capsys):
    body = "import time,sys;print('first');time.sleep(3);print('second')"
    monkeypatch.setattr(direct, "argv_for", lambda step, unattended, **k: [sys.executable, "-c", body])
    coal = direct.Step("coal", "0", "Coal: Krampus writes the rule", "SCENE", "c")
    direct.run_step(run_dir, coal, {})
    out = capsys.readouterr().out
    assert "first\nKrampus is drafting the rule" in out and "s)\nsecond\n" in out
    direct.run_step(run_dir, coal, {}, unattended=True)
    assert "Krampus is drafting" not in capsys.readouterr().out


def test_other_beats_say_working_and_signature_beats_name_1password():
    assert direct.wait_label("monday") == "Working" and direct.wait_label("clerk") == "Posting to the docket"
    assert direct.wait_label("birch") == direct.wait_label("mischief1") == "Waiting for Santa's signature in 1Password"


def test_countdown_enter_skips_p_pauses_and_resumes():
    import io
    keys = iter([None, "p", None, None, "p", None, None])  # tick, pause, (frozen), (frozen), resume, tick, tick
    out = io.StringIO()
    direct.countdown("next: X", 3, lambda timeout: next(keys, None), out)
    text = out.getvalue()
    assert "next: X in 3..." in text and "(paused: press p)" in text and text.endswith("\r")  # the line is cleared
    skipped = io.StringIO()
    enter = iter(["\n"])
    direct.countdown("next: X", 9, lambda timeout: next(enter), skipped)
    assert "in 9..." in skipped.getvalue() and "in 8..." not in skipped.getvalue()


def test_auto_runs_beats_on_their_own_and_holds_the_activity_panel(run_dir, monkeypatch, capsys):
    monkeypatch.setattr(direct, "STEPS", (direct.Step("one", "0", "One", "REAL", "c"),
                                          direct.Step("activity", "0", "Receipts", "REAL", "c", manual="Open the Activity tab, then press Enter."),
                                          direct.Step("two", "0", "Two", "REAL", "c")))
    monkeypatch.setattr(direct, "argv_for", lambda step, unattended, **k: [sys.executable, "-c", "print('ran', %r)" % step.id])
    monkeypatch.setattr(direct, "ACTIVITY_HOLD", 1)
    asked = []
    monkeypatch.setattr("builtins.input", lambda *_: asked.append("enter") or "")  # only the first beat asks
    assert direct.direct_main(["--start", "one", "--run-name", "auto1", "--auto", "1"]) == 0
    out = capsys.readouterr().out
    assert asked == ["enter"] and "Press Enter to start." in out
    assert "ran one" in out and "ran two" in out and "The end." in out
    assert "Open the Activity tab." in out  # no 'press Enter': it holds, then carries on


def test_auto_is_ignored_when_unattended(run_dir, monkeypatch, capsys):
    monkeypatch.setattr(direct, "STEPS", (direct.Step("one", "0", "One", "REAL", "c"), direct.Step("two", "0", "Two", "REAL", "c")))
    monkeypatch.setattr(direct, "argv_for", lambda step, unattended, **k: [sys.executable, "-c", "pass"])
    monkeypatch.setattr("builtins.input", lambda *_: pytest.fail("a key press was asked for"))
    assert direct.direct_main(["--unattended", "--auto", "5", "--start", "one", "--run-name", "auto2"]) == 0


def test_a_stray_key_does_not_shorten_the_countdown():
    import io
    keys = iter(["x", "x", None, None])
    out = io.StringIO()
    direct.countdown("next: X", 2, lambda timeout: next(keys, None), out)
    assert out.getvalue().count("in 2...") == 3  # two stray keys and one tick still show "in 2"; then "in 1"


def test_scan_step_waits_ten_minutes_by_default(run_dir, monkeypatch):
    """safety-2 (15:09): the live Grok redraft outlived the old 180 s limit."""
    seen = {}
    monkeypatch.setattr(direct, "run_child", lambda argv, env, timeout, *a, **k: (seen.setdefault("t", timeout), (0, ""))[1])
    direct.run_step(run_dir, step(), {})
    assert seen["t"] == 600
