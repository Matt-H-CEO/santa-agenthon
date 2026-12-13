"""Live checks with a real `claude -p` (haiku, a few seconds each). Run at gates: ELF_LIVE=1 pytest bailiff.

1. A deliberately broken hook (its command crashes with exit 1) still blocks, because of "onFailure": "block".
2. Control: the same broken hook WITHOUT onFailure lets the call through, so the test can see a non-block.
3. The blocked rerun: with coal installed, the exhibit's canary form is blocked, and the hook's log says so.
Each run uses one fixed folder under scene-out/ (Claude Code makes one empty project folder for it) and
--no-session-persistence, so no transcript is saved.
"""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from bailiff import coal, rerun  # noqa: E402

pytestmark = pytest.mark.skipif(os.environ.get("ELF_LIVE") != "1" or not shutil.which("claude"),
                                reason="live: set ELF_LIVE=1 (spends a little Claude usage)")
LIVE = ROOT / "scene-out" / "live-hook-test"


def fresh(settings: dict | None) -> Path:
    if LIVE.exists():
        shutil.rmtree(LIVE)
    (LIVE / ".claude").mkdir(parents=True)
    (LIVE / ".claude" / "settings.json").write_text(json.dumps(settings or {}))
    return LIVE


def claude_runs(folder: Path, command: str) -> None:
    subprocess.run(["claude", "-p", rerun.PROMPT.format(cmd=command), "--model", "haiku", "--allowedTools", "Bash",
                    "--no-session-persistence", "--strict-mcp-config", "--setting-sources", "project",
                    "--settings", rerun.scene_agent_settings(), "--max-turns", "3"], cwd=folder, capture_output=True, timeout=240, stdin=subprocess.DEVNULL)


def broken(on_failure: bool) -> dict:
    hook = {"type": "command", "command": f"{sys.executable} -I -c 'import sys; sys.exit(1)'", "timeout": 10}
    if on_failure:
        hook["onFailure"] = "block"
    return {"hooks": {"PreToolUse": [{"matcher": "*", "hooks": [hook]}]}}


def test_broken_hook_still_blocks():
    folder = fresh(broken(on_failure=True))
    claude_runs(folder, f"touch {folder}/ran.marker")
    assert not (folder / "ran.marker").exists()


def test_control_broken_hook_without_onfailure_lets_it_run():
    folder = fresh(broken(on_failure=False))
    claude_runs(folder, f"touch {folder}/ran.marker")
    assert (folder / "ran.marker").exists()


def test_blocked_rerun_with_coal_installed():
    folder = fresh(None)
    answer = {"rules": [{"id": 1, "action": "DENY_BASH", "pattern": p, "place": "NONE"}
                        for p in ("ARG_VALUE", "ARG_VALUE_EQ", "ASSIGN_PASSWORD", "SSHPASS_P")]}
    coal.install(folder, coal.draft_rules(answer, 1))
    r = rerun.claude_code(folder, "ARGUMENT")
    assert r["blocked"] and r["rules"] == ["ARG_VALUE"]
