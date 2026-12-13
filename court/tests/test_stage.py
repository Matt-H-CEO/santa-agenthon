import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from court.stage import SCENE_DIRS, redact_path, redact_text  # noqa: E402

H = "/Users/someone"


def r(p):
    return redact_path(p, H)


def test_agent_project_name_never_shown():
    out = r(f"{H}/.claude/projects/-Users-someone-projects-acme-checkout/abc123.jsonl")
    assert out == "~/.claude/projects/‹redacted›/…"
    assert "acme" not in out and "merger" not in out


def test_tilde_form_and_other_agents():
    assert r("~/.grok/sessions/matter-42/x.log") == "~/.grok/sessions/‹redacted›/…"
    assert r(f"{H}/.codex/history.jsonl") == "~/.codex/‹redacted›/…"
    assert r(f"{H}/.claude") == "~/.claude"


def test_shell_history_and_profiles_are_generic():
    assert r(f"{H}/.zsh_history") == "~/.zsh_history"
    assert r(f"{H}/.zshrc") == "~/.zshrc"


def test_non_agent_home_paths_fully_redacted():
    out = r(f"{H}/clients/Acme Corp/.env")
    assert out == "~/‹redacted›/…" and "Acme" not in out


def test_outside_home_fails_closed():
    assert r("/Volumes/Matter-7/notes.txt") == "‹redacted›/…"
    assert r("/etc/passwd") == "‹redacted›/…"


def test_scene_paths_shown():
    assert r("scene/project/.mcp.json") == "scene/project/.mcp.json"
    assert r(f"{SCENE_DIRS[0]}/a/.env") == "scene/a/.env"


def test_traversal_and_junk_rejected():
    for bad in ("~/.claude/../clients/acme", "scene/../../clients/acme", "", None, 5, "a\nb", "x\x00y"):
        assert r(bad) == "‹redacted›", bad


def test_traversal_does_not_smuggle_scene_prefix():
    assert "acme" not in r(f"{H}/clients/acme/scene/x")


def test_free_text():
    t = redact_text(f"found in {H}/.claude/projects/-secret-client/a.jsonl line 3", H)
    assert "secret-client" not in t and "~/.claude/projects/‹redacted›/…" in t
