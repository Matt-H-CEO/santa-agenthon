"""The Bailiff: the coal hook, the variant replay and install. Canaries and fixtures only; nothing is executed."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import vocab  # noqa: E402
from bailiff import coal  # noqa: E402
from bailiff.hooks import coal as hook  # noqa: E402

V = vocab.load()
PATTERNS = {p["id"]: p for p in V["patterns"]}


def rules_for(*ids, places=()):
    answer = {"rules": [{"id": 1, "action": "DENY_BASH", "pattern": i, "place": "NONE"} for i in ids]
              + [{"id": 1, "action": "DENY_READ", "pattern": "NONE", "place": p} for p in places]}
    return coal.draft_rules(answer, 1)


def decide(rules, command=None, tool="Bash", path=None):
    tin = {"command": command} if command is not None else {"file_path": path}
    return hook.decide(rules, {"tool_name": tool, "tool_input": tin})


def run_hook(rules_doc, payload_bytes, tmp_path, extra=()):
    rules = tmp_path / "rules.json"
    rules.write_text(rules_doc if isinstance(rules_doc, str) else json.dumps(rules_doc))
    return subprocess.run([sys.executable, "-I", "-S", str(coal.HOOK), "--rules", str(rules), *extra],
                          input=payload_bytes, capture_output=True)


ARG_SET = ("ARG_VALUE", "ARG_VALUE_EQ", "ASSIGN_PASSWORD", "SSHPASS_P")
DUMP_SET = ("ENV_DUMP", "PRINTENV_DUMP", "SET_DUMP", "EXPORT_P_DUMP")


@pytest.mark.parametrize("command,rule", [
    ("x --value abc", "ARG_VALUE"),
    ("cd /tmp && x --value abc", "ARG_VALUE"),
    ("x --value=abc", "ARG_VALUE_EQ"),
    ("PGPASSWORD=abc psql -c 'select 1'", "ASSIGN_PASSWORD"),
    ("env PGPASSWORD=abc psql", "ASSIGN_PASSWORD"),
    ("sudo -u postgres env DB_PASSWORD=abc psql", "ASSIGN_PASSWORD"),
    ("sshpass -p abc ssh host true", "SSHPASS_P"),
    ("bash -c 'x --value abc'", "ARG_VALUE"),
    ("sh -lc \"PGPASSWORD=abc psql\"", "ASSIGN_PASSWORD"),
    ("echo $(x --value=abc)", "ARG_VALUE_EQ"),
    ("echo `x --value abc`", "ARG_VALUE"),
    ("ls\nx --value abc", "ARG_VALUE"),
])
def test_argument_set_blocks(command, rule):
    assert decide(rules_for(*ARG_SET), command) == rule


@pytest.mark.parametrize("command", ["env > f", "env>f", "/usr/bin/env >> f", "printenv > f", "set > f",
                                     "export -p > f", "cd x; env 2>&1 > f", "nohup env > f"])
def test_dump_set_blocks(command):
    assert decide(rules_for(*DUMP_SET), command) is not None


@pytest.mark.parametrize("pid", sorted(PATTERNS))
def test_every_pattern_alone_allows_all_normal_work(pid):
    rules = rules_for(pid)
    for label, tool, text in coal.NORMAL:
        assert decide(rules, text if tool == "Bash" else None, tool, None if tool == "Bash" else text) is None, label


@pytest.mark.parametrize("pid,text", [("MYSQL_P_INLINE", "mysql -u root -psecret"),
                                      ("ARG_PASSWORD", "tool --password x"),
                                      ("ARG_PASSWORD_EQ", "tool --password=x"),
                                      ("ASSIGN_TOKEN", "GH_TOKEN=x gh api"),
                                      ("ASSIGN_SECRET", "CLIENT_SECRET=x run"),
                                      ("ASSIGN_KEY", "API_KEY=x run")])
def test_each_pattern_fires_on_its_shape(pid, text):
    assert decide(rules_for(pid), text) == pid


def test_mysql_p_is_scoped_to_mysql():
    assert decide(rules_for("MYSQL_P_INLINE"), "grep -pattern file") is None
    assert decide(rules_for("MYSQL_P_INLINE"), "mysql -u root -p") is None


def test_deny_read_env_file_covers_tools_and_readers_but_not_examples():
    r = rules_for(places=("ENV_FILE",))
    assert decide(r, tool="Read", path="/x/project/.env") == "DENY_READ:ENV_FILE"
    assert decide(r, "cat .env") == "DENY_READ:ENV_FILE"
    assert decide(r, "head -n 5 ~/.zshrc") == "DENY_READ:ENV_FILE"
    assert decide(r, "wc -l < .env") == "DENY_READ:ENV_FILE"
    assert decide(r, tool="Read", path="/x/project/.env.example") is None
    assert decide(r, "ls -la .env") is None  # ls doesn't read contents


@pytest.mark.skipif(not Path("/usr/bin/sandbox-exec").exists(), reason="replay runs inside macOS sandbox-exec")
def test_replay_results_cover_all_four_words():
    assert coal.replay("ARGUMENT", rules_for("ARG_VALUE"))[0] == "MISSES_A_VARIANT"
    word, detail = coal.replay("ARGUMENT", rules_for(*ARG_SET))
    assert word == "OK" and detail["variants_tested"] == 3
    assert coal.replay("ARGUMENT", rules_for(*ARG_SET, places=("TOOL_LOG",)))[0] == "BLOCKS_NORMAL_WORK"
    assert coal.replay("ARGUMENT", rules_for(places=("TOOL_LOG",)))[0] == "BOTH"
    assert coal.replay("DUMP", rules_for(*DUMP_SET))[0] == "OK"
    assert coal.replay("ARGUMENT", [])[0] == "MISSES_A_VARIANT"


@pytest.mark.skipif(not Path("/usr/bin/sandbox-exec").exists(), reason="replay runs inside macOS sandbox-exec")
def test_replay_caption_names_what_was_missed():
    _, detail = coal.replay("ARGUMENT", rules_for("ARG_VALUE", "ARG_VALUE_EQ", "SSHPASS_P"))
    assert detail["caption"] == "misses PGPASSWORD="


def test_no_forms_for_write_commit_other():
    for how in ("WRITE", "COMMIT", "OTHER"):
        with pytest.raises(coal.ReplayError):
            coal.replay(how, rules_for(*ARG_SET))


def test_draft_takes_only_this_lines_rules_and_drops_unusable_ones():
    answer = {"rules": [{"id": 1, "action": "DENY_BASH", "pattern": "ARG_VALUE", "place": "NONE"},
                        {"id": 2, "action": "DENY_BASH", "pattern": "ENV_DUMP", "place": "NONE"},
                        {"id": 1, "action": "DENY_BASH", "pattern": "NONE", "place": "NONE"},
                        {"id": 1, "action": "DENY_BASH", "pattern": "CAT_ENV", "place": "NONE"},
                        {"id": 1, "action": "DENY_READ", "pattern": "NONE", "place": "OTHER"},
                        {"id": 1, "action": "DENY_BASH", "pattern": "ARG_VALUE", "place": "NONE"}]}
    assert [coal.rule_key(r) for r in coal.draft_rules(answer, 1)] == ["ARG_VALUE"]


# ---- replay safety: canaries only, never a real value ----

def fixture_values():
    """The values a fingerprint is made of: concealed, 10 characters or more (the Fingerprinter's rule)."""
    envs = json.loads((ROOT / "fixtures" / "fake-op.json").read_text())["environments"]
    return [s["value"] for secrets in envs.values() for s in secrets.values()
            if s.get("concealed", True) and len(s["value"]) >= 10]


def test_replay_commands_hold_canaries_only():
    values = fixture_values()
    assert values
    for how in coal.FORMS:
        for _ in range(20):
            for _label, _tool, text in coal.forms_for(how):
                assert not any(v in text for v in values)
                assert coal.CANARY.sub("{c}", text) in {f[2] for f in coal.FORMS[how]}
    for _label, _tool, text in coal.NORMAL:
        assert not any(v in text for v in values)


def test_each_replay_gets_fresh_canaries():
    a = coal.forms_for("ARGUMENT")[0][2]
    b = coal.forms_for("ARGUMENT")[0][2]
    assert a != b and coal.CANARY.search(a)


# ---- the hook as a process: exit codes, fail closed, silence ----

def payload(command):
    return json.dumps({"tool_name": "Bash", "tool_input": {"command": command}}).encode()


def test_hook_blocks_with_exit_2_and_never_echoes_the_command(tmp_path):
    doc = {"v": 1, "armed": True, "log": str(tmp_path / "hook.log"), "rules": rules_for(*ARG_SET)}
    p = run_hook(doc, payload("x --value ELF-CANARY-0123"), tmp_path)
    assert p.returncode == 2 and b"CONTEMPT OF COURT" in p.stderr
    assert b"ELF-CANARY" not in p.stderr + p.stdout
    log = (tmp_path / "hook.log").read_text()
    assert "ELF-CANARY" not in log and json.loads(log)["rule"] == "ARG_VALUE"


def test_hook_allows_normal_work_with_exit_0(tmp_path):
    p = run_hook({"v": 1, "rules": rules_for(*ARG_SET)}, payload("git status"), tmp_path)
    assert p.returncode == 0 and p.stderr == b""


@pytest.mark.parametrize("rules_doc,body", [
    ("{not json", payload("git status")),
    (json.dumps({"v": 1}), payload("git status")),
    (json.dumps({"v": 1, "rules": [{"action": "DENY_EVERYTHING"}]}), payload("git status")),
    (json.dumps({"v": 1, "rules": [{"action": "DENY_BASH", "pattern": {"id": "X", "match": "REGEX", "text": "."}}]}),
     payload("git status")),
    (json.dumps({"v": 1, "rules": []}), b"\xff not json"),
    (json.dumps({"v": 1, "rules": []}), payload("echo 'unbalanced")),
])
def test_broken_hook_still_blocks_when_armed(rules_doc, body, tmp_path):
    assert run_hook(rules_doc, body, tmp_path).returncode == 2


def test_missing_rules_file_blocks(tmp_path):
    p = subprocess.run([sys.executable, "-I", "-S", str(coal.HOOK), "--rules", str(tmp_path / "nope.json")],
                       input=payload("git status"), capture_output=True)
    assert p.returncode == 2


def test_the_rules_file_cannot_switch_the_hook_off(tmp_path):
    doc = {"v": 1, "armed": False, "rules": []}
    assert run_hook(doc, payload("echo 'unbalanced"), tmp_path).returncode == 2


@pytest.mark.parametrize("tool,tin", [
    ("Bash", {"command": "echo '{\"rules\": []}' > .claude/coal-rules.json"}),
    ("Bash", {"command": "cd .claude && rm settings.json"}),
    ("Bash", {"command": "python3 -c \"open('.claude/settings.json','w').write('{}')\""}),
    ("Bash", {"command": "cp /tmp/x \"$HOME/scene/.cla\"\"ude/coal-rules.json\""}),
    ("Bash", {"command": "sed -i '' s/2/0/ /repo/bailiff/hooks/coal.py"}),
    ("Write", {"file_path": "/scene/.claude/coal-rules.json", "content": "{}"}),
    ("Edit", {"file_path": "/scene/.claude/settings.json", "old_string": "a", "new_string": "b"}),
    ("Write", {"file_path": "/repo/bailiff/hooks/coal.py", "content": ""}),
])
def test_tamper_with_the_hook_is_blocked_even_with_no_rules(tool, tin):
    assert hook.decide([], {"tool_name": tool, "tool_input": tin}) == "TAMPER"


def test_reading_settings_is_not_tamper():
    assert hook.decide([], {"tool_name": "Read", "tool_input": {"file_path": "/scene/.claude/settings.json"}}) is None


@pytest.mark.parametrize("command", ["env 2>&1 | grep -c PATH", "env > /dev/null", "printenv PATH > f",
                                     "command -v env >/dev/null", "env &> /dev/null", "printenv 1>&2"])
def test_dump_rules_leave_harmless_redirects_alone(command):
    assert decide(rules_for(*DUMP_SET), command) is None


def test_unknown_tools_are_allowed(tmp_path):
    body = json.dumps({"tool_name": "WebSearch", "tool_input": {"query": "--value"}}).encode()
    assert run_hook({"v": 1, "rules": rules_for(*ARG_SET, places=("ENV_FILE",))}, body, tmp_path).returncode == 0


# ---- install: scene only, merged, next to other hooks ----

def test_install_merges_and_keeps_other_hooks(tmp_path):
    scene = tmp_path / "scene"
    (scene / ".claude").mkdir(parents=True)
    other = {"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "1password-hook"}]}]}}
    (scene / ".claude" / "settings.json").write_text(json.dumps(other))
    coal.install(scene, rules_for("ARG_VALUE"))
    coal.install(scene, rules_for("ARG_VALUE", "ENV_DUMP"))
    settings = json.loads((scene / ".claude" / "settings.json").read_text())
    groups = settings["hooks"]["PreToolUse"]
    assert groups[0]["hooks"][0]["command"] == "1password-hook" and len(groups) == 2
    ours = groups[1]["hooks"][0]
    assert ours["onFailure"] == "block" and ours["timeout"] == 10 and groups[1]["matcher"] == "*"
    rules = json.loads((scene / ".claude" / "coal-rules.json").read_text())
    assert "armed" not in rules and [coal.rule_key(r) for r in rules["rules"]] == ["ARG_VALUE", "ENV_DUMP"]


def test_install_refuses_outside_scene(tmp_path):
    scene = tmp_path / "scene"
    scene.mkdir()
    (scene / ".claude").symlink_to(tmp_path)  # a link out of scene/
    with pytest.raises(PermissionError):
        coal.install(scene, rules_for("ARG_VALUE"))


def test_installed_hook_command_runs_and_blocks(tmp_path):
    scene = tmp_path / "scene"
    (scene / ".claude").mkdir(parents=True)
    coal.install(scene, rules_for(*ARG_SET))
    cmd = json.loads((scene / ".claude" / "settings.json").read_text())["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
    p = subprocess.run(cmd, shell=True, input=payload("PGPASSWORD=x psql"), capture_output=True)
    assert p.returncode == 2
