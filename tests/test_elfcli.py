"""The elf dispatcher: every subcommand maps into its owner's folder; stubs and missing code exit 69, never a traceback."""
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import elfcli  # noqa: E402



def test_table_maps_into_owner_folders():
    for name, (module, func, owner, text) in elfcli.TABLE.items():
        assert module.split(".")[0] == owner, name
        assert text


def test_unknown_is_usage_error():
    assert elfcli.main(["bogus"]) == 64


def test_every_subcommand_resolves_without_traceback():
    for name in elfcli.TABLE:
        fn, status = elfcli.resolve(name)
        assert status in {"built", "stub", "missing"}
        assert (fn is None) == (status == "missing")


def test_stub_exits_69(capsys):
    fn, status = elfcli.resolve("scan")
    if status == "stub":
        assert elfcli.main(["scan"]) == 69


def test_help_lists_every_subcommand():
    out = subprocess.run([sys.executable, str(ROOT / "elfcli.py"), "--help"], capture_output=True, text=True).stdout
    for name in elfcli.TABLE:
        assert name in out


def test_step_beats_follow_demo_order_and_reject_unknown():
    assert elfcli.STEP_BEATS == ("mission", "scan", "mischief1", "mischief2", "mischief3", "birch", "coal", "pardon", "monday", "qr")
    assert elfcli.step(["charge1"]) == 64


@pytest.mark.skipif(sys.platform != "darwin" or shutil.which("ssh-keygen") is None, reason="the beats run the macOS signing and sandbox flow")
def test_step_beats_wait_transitively_on_unbuilt_beats(tmp_path, monkeypatch):
    """A beat whose prerequisite chain reaches a not-built beat is SKIP (69), never FAIL (smoke found this)."""
    import steps
    monkeypatch.setenv("ELF_RUN_DIR", str(tmp_path))
    if "scan" in steps.NOT_BUILT:
        for beat in ("mischief1", "mischief2", "mischief3", "birch", "coal", "pardon"):
            assert steps.main([beat, "--unattended"]) == 69, beat
    assert steps.main(["mission", "--unattended"]) == 0
    assert steps.main(["qr", "--unattended"]) == 0
    assert steps.main(["mission", "--label", "MAYBE"]) == 64


def _case(tmp_path, lines):
    import json
    (tmp_path / "case.json").write_text(json.dumps({"v": 1, "mode": "HOLIDAY", "status": "OK", "lines": lines, "overflow": 0,
                                                    "overflow_lines": [], "unreadable": 0}))
    return tmp_path


def test_mischief2_picks_the_masked_only_agent_not_a_charged_one(tmp_path, capsys):
    """safety-2 (15:09): the real laptop added a masked TOOL_LOG copy to AGENT_1, who also has clear lines.
    The beat must sentence AGENT_2 (masked transcript only), not fail on AGENT_1."""
    import steps
    lines = [{"n": 1, "place": "TOOL_LOG", "kind": "PASSWORD", "how": "WRITE", "band": "MASKED", "agent_refs": ["AGENT_1"]},
             {"n": 2, "place": "TOOL_LOG", "kind": "TOKEN", "how": "WRITE", "band": "ONE", "agent_refs": ["AGENT_1"]},
             {"n": 3, "place": "AGENT_TRANSCRIPT", "kind": "DB_URL", "how": "ECHO", "band": "MASKED", "agent_refs": ["AGENT_2"]},
             {"n": 4, "place": "SHELL_HISTORY", "kind": "PASSWORD", "how": "ARGUMENT", "band": "ONE", "agent_refs": ["AGENT_1"]}]
    steps.beat_mischief2(_case(tmp_path, lines), {}, "SCENE", True)
    out = capsys.readouterr().out
    assert "The Mensch: AGENT_2: Dismissed." in out and "AGENT_1" not in out


def test_mischief2_skips_when_no_agent_is_masked_only(tmp_path):
    import pytest
    import steps
    lines = [{"n": 1, "place": "TOOL_LOG", "kind": "PASSWORD", "how": "WRITE", "band": "MASKED", "agent_refs": ["AGENT_1"]},
             {"n": 2, "place": "TOOL_LOG", "kind": "TOKEN", "how": "WRITE", "band": "ONE", "agent_refs": ["AGENT_1"]}]
    with pytest.raises(steps.Skip):
        steps.beat_mischief2(_case(tmp_path, lines), {}, "SCENE", True)
