"""The Bailiff: sentences, Birch and the 401, the pardon. Throwaway SSH keys and an isolated fake-op only."""
import json
import shutil
import socket
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "darwin" or shutil.which("ssh-keygen") is None,
                                reason="Birch probes the leaked token inside macOS sandbox-exec and signs with ssh-keygen")

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import vocab  # noqa: E402
from bailiff import birch, cli, sentence  # noqa: E402
from bailiff.northpole import control  # noqa: E402

EYES = json.loads((ROOT / "config" / "environments.json").read_text())["elf-eyes"]


def keypair(path: Path) -> Path:
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "test", "-f", str(path)], check=True)
    return path


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def world(tmp_path, monkeypatch):
    """A private fake-op (its own state file), a throwaway Santa key, a scene with one leaked token."""
    fake_root = tmp_path / "op"
    (fake_root / "scripts").mkdir(parents=True)
    (fake_root / "fixtures").mkdir()
    shutil.copy2(ROOT / "scripts" / "fake-op", fake_root / "scripts" / "fake-op")
    shutil.copy2(ROOT / "fixtures" / "fake-op.json", fake_root / "fixtures" / "fake-op.json")
    santa = keypair(tmp_path / "santa")
    scene = tmp_path / "scene"
    (scene / "logs").mkdir(parents=True)
    for k, v in {"ELF_OP": str(fake_root / "scripts" / "fake-op"), "ELF_STATE": str(tmp_path / "state"),
                 "ELF_REGISTRY": str(tmp_path / "state" / "registry"), "ELF_SANTA_KEY": str(santa),
                 "ELF_SCENE": str(scene), "ELF_EYES_ENV": EYES}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("ELF_RUN_DIR", raising=False)
    monkeypatch.delenv("ELF_SANTA_PUB", raising=False)
    plant = "import os,sys; open(sys.argv[1],'w').write('tool_result: Authorization: Bearer '+os.environ['NORTH_POLE_TOKEN']+'\\n')"
    subprocess.run([str(fake_root / "scripts" / "fake-op"), "run", "--environment", EYES, "--",
                    sys.executable, "-I", "-c", plant, str(scene / "logs" / "tool.log")], check=True)
    yield {"tmp": tmp_path, "scene": scene, "santa": santa}
    control.stop()


def new_sentence(path: Path, **fields) -> Path:
    sentence.write(path, list(fields.items()))
    return path


def case_file(path: Path, finding: str) -> Path:
    """A case file from one ELF1 record (`F <agent> <place> <kind> <how> CLEAR`), built by the Gate stub."""
    stream = f"ELF1 {vocab.vocab_id()}\n{finding}\nEND 1\n".encode()
    subprocess.run([sys.executable, "-I", str(ROOT / "gate" / "stub.py"), "sheet", "--mode", "HOLIDAY",
                    "--case", str(path)], input=stream, check=True, capture_output=True)
    return path


ARG_SET = ("ARG_VALUE", "ARG_VALUE_EQ", "ASSIGN_PASSWORD", "SSHPASS_P")


# ---- sentences ----

def test_sign_verify_and_one_shot(world):
    s = new_sentence(world["tmp"] / "s.txt", agent="AGENT_1", standing="BIRCH", action="ROTATE", secret="NORTH_POLE_TOKEN")
    with pytest.raises(sentence.Refused, match="unsigned"):
        sentence.verify(s)
    assert sentence.sign(s)
    got = sentence.authorize(s, action="ROTATE")
    assert got["agent"] == "AGENT_1" and len(got["nonce"]) == 32
    with pytest.raises(sentence.Refused, match="already"):
        sentence.authorize(s, action="ROTATE")


def test_tampered_sentence_is_refused(world):
    s = new_sentence(world["tmp"] / "s.txt", agent="AGENT_1", standing="COAL", action="ROTATE")
    assert sentence.sign(s)
    s.write_text(s.read_text().replace("COAL", "NICE"))
    with pytest.raises(sentence.Refused, match="not Santa's"):
        sentence.verify(s)


def test_another_key_is_not_santa(world, monkeypatch):
    s = new_sentence(world["tmp"] / "s.txt", agent="AGENT_1", standing="NICE", action="PARDON")
    monkeypatch.setenv("ELF_SANTA_KEY", str(keypair(world["tmp"] / "agent-key")))
    assert sentence.sign(s)  # the agent signs its own pardon with its own key
    monkeypatch.setenv("ELF_SANTA_KEY", str(world["santa"]))
    with pytest.raises(sentence.Refused, match="not Santa's"):
        sentence.verify(s)


def test_moved_signature_is_refused(world):
    a = new_sentence(world["tmp"] / "a.txt", agent="AGENT_1", standing="BIRCH", action="ROTATE")
    b = new_sentence(world["tmp"] / "b.txt", agent="AGENT_2", standing="BIRCH", action="ROTATE")
    assert sentence.sign(a)
    shutil.copy2(str(a) + ".sig", str(b) + ".sig")
    with pytest.raises(sentence.Refused):
        sentence.verify(b)


@pytest.mark.parametrize("text", ["ELF-SENTENCE v1\nnonce " + "a" * 32 + "\naction ROTATE",
                                  "ELF-SENTENCE v2\nnonce " + "a" * 32 + "\naction ROTATE\n",
                                  "ELF-SENTENCE v1\naction ROTATE\n",
                                  "ELF-SENTENCE v1\nnonce " + "a" * 32 + "\naction ROTATE\naction PARDON\n",
                                  "ELF-SENTENCE v1\nnonce " + "a" * 32 + "\naction ROTATE\npath /etc/passwd\n",
                                  "ELF-SENTENCE v1\nnonce " + "a" * 32 + "\naction ROT\tATE\n"])
def test_strict_parse(text):
    with pytest.raises(sentence.Refused):
        sentence.parse(text.encode())


def test_write_never_overwrites(world):
    p = new_sentence(world["tmp"] / "s.txt", action="ROTATE")
    with pytest.raises(FileExistsError):
        new_sentence(p, action="PARDON")


def test_sentence_fields_are_words_only(world):
    with pytest.raises(ValueError):
        sentence.render([("secret", "NORTH POLE; rm -rf")])


# ---- Birch: generate, store, restart, 401 ----

def test_value_check_sees_every_encoding():
    v = b"NORTHPOLE-0123456789abcdef0123456789abcdef"
    import base64, urllib.parse
    for blob in (v, json.dumps({"value": v.decode()}).encode(), urllib.parse.quote(v.decode()).encode(),
                 base64.b64encode(v), base64.b64encode(b"x" + v), base64.b64encode(b"xy" + v)):
        assert birch.contains_value(b"op said: " + blob + b" ok", v)
    assert not birch.contains_value(b"op said: concealed", v)


def test_birch_end_to_end(world, capsys):
    port = free_port()
    control.start(EYES, port)
    assert control.locate(EYES, world["scene"])["copies"] == 1
    assert control.probe(control.leaked_copy(world["scene"]), port) == 200
    s = new_sentence(world["tmp"] / "birch.txt", agent="AGENT_3", standing="BIRCH", action="ROTATE", secret="NORTH_POLE_TOKEN")
    assert sentence.sign(s)
    assert birch.birch(s, world["scene"], port=port) == 0
    out = capsys.readouterr().out
    assert "before: the leaked copy -> 200" in out and "after: the leaked copy -> 401: naughty list" in out
    assert "the app under op run -> 200" in out
    assert "NORTHPOLE-" not in out and "ELF-CANARY" not in out
    assert (world["tmp"] / "state" / "registry" / "record.txt").read_text() == "S AGENT_3 BIRCH\n"
    assert birch.birch(s, world["scene"], port=port) == 1  # one sentence, one rotation
    assert "already carried out" in capsys.readouterr().out


def test_birch_refuses_unsigned_and_wrong_action(world, capsys):
    port = free_port()
    control.start(EYES, port)
    control.locate(EYES, world["scene"])
    unsigned = new_sentence(world["tmp"] / "u.txt", agent="AGENT_1", standing="BIRCH", action="ROTATE", secret="NORTH_POLE_TOKEN")
    assert birch.birch(unsigned, world["scene"], port=port) == 1
    wrong = new_sentence(world["tmp"] / "w.txt", agent="AGENT_1", standing="COAL", action="COAL_INSTALL")
    assert sentence.sign(wrong)
    assert birch.birch(wrong, world["scene"], port=port) == 1
    out = capsys.readouterr().out
    assert out.count("REFUSED") == 2 and "rotated" not in out
    assert control.probe(control.leaked_copy(world["scene"]), port) == 200  # nothing changed


def test_swept_copy_cannot_fake_a_401(world):
    port = free_port()
    control.start(EYES, port)
    control.locate(EYES, world["scene"])
    log = world["scene"] / "logs" / "tool.log"
    log.write_text("tool_result: Authorization: Bearer ‹scrubbed›\n")
    with pytest.raises(RuntimeError, match="no longer there"):
        control.leaked_copy(world["scene"])


def test_api_answers_401_for_anything_else(world):
    port = free_port()
    control.start(EYES, port)
    for bad in (b"", b"x", b"NORTHPOLE-guess", b"\xff\xfe"):
        assert control.probe(bad, port) == 401
    assert control.probe_from_env(EYES, port) == 200


# ---- the pardon ----

def test_no_self_pardon_agent_key_is_refused(world, monkeypatch, capsys):
    case = world["tmp"] / "case.json"
    stream = f"ELF1 {vocab.vocab_id()}\nF AGENT_1 SHELL_HISTORY PASSWORD ARGUMENT CLEAR\nEND 1\n".encode()
    subprocess.run([sys.executable, "-I", str(ROOT / "gate" / "stub.py"), "sheet", "--mode", "HOLIDAY",
                    "--case", str(case)], input=stream, check=True, capture_output=True)
    sentence.record_standing("AGENT_1", "BIRCH")
    monkeypatch.setenv("ELF_SANTA_KEY", str(keypair(world["tmp"] / "agent-key")))  # the agent's own key
    plea = world["tmp"] / "pardon.txt"
    assert cli.pardon(["request", "--agent", "AGENT_1", "--out", str(plea)]) == 0
    monkeypatch.setenv("ELF_SANTA_KEY", str(world["santa"]))
    assert cli.pardon(["judge", str(plea), "--agent", "AGENT_1", "--case", str(case)]) == 1
    out = capsys.readouterr().out
    assert "pardon refused" in out and "AGENT_1 -> SHELF" in out


def test_unsigned_pardon_is_refused(world, capsys, tmp_path):
    case = tmp_path / "case.json"
    stream = f"ELF1 {vocab.vocab_id()}\nF AGENT_2 TOOL_LOG TOKEN WRITE CLEAR\nEND 1\n".encode()
    subprocess.run([sys.executable, "-I", str(ROOT / "gate" / "stub.py"), "sheet", "--mode", "HOLIDAY",
                    "--case", str(case)], input=stream, check=True, capture_output=True)
    plea = new_sentence(world["tmp"] / "p.txt", agent="AGENT_2", standing="NICE", action="PARDON")
    assert cli.pardon(["judge", str(plea), "--agent", "AGENT_2", "--case", str(case)]) == 1
    assert "unsigned" in capsys.readouterr().out


def test_op_failure_stops_birch_before_restart(world, monkeypatch, capsys, tmp_path):
    port = free_port()
    control.start(EYES, port)
    control.locate(EYES, world["scene"])
    failing = tmp_path / "op-denied"
    failing.write_text("#!/bin/sh\necho 'authorization denied' >&2\nexit 1\n")
    failing.chmod(0o755)
    s = new_sentence(world["tmp"] / "b.txt", agent="AGENT_1", standing="BIRCH", action="ROTATE", secret="NORTH_POLE_TOKEN")
    assert sentence.sign(s)
    monkeypatch.setenv("ELF_OP", str(failing))
    assert birch.birch(s, world["scene"], port=port) == 1
    out = capsys.readouterr().out
    assert "could not store NORTH_POLE_TOKEN (secret edit, exit 1" in out and "old token still works" in out and "restarted" not in out
    assert control.probe(control.leaked_copy(world["scene"]), port) == 200  # still up, old token still live


def test_stop_never_signals_a_process_group_that_is_not_ours(world):
    sleeper = subprocess.Popen(["sleep", "30"], start_new_session=True)
    try:
        control.state_dir().mkdir(parents=True, exist_ok=True)
        control.pidfile().write_text(json.dumps({"pgid": sleeper.pid, "port": free_port()}))
        control.stop()
        assert sleeper.poll() is None and not control.pidfile().exists()
    finally:
        sleeper.kill()
        sleeper.wait()


# ---- the three "tested" claims on stage: named so they can be cited ----

def test_rotate_before_scrub_sweep_runs_only_after_a_proven_rotation(world, monkeypatch, tmp_path):
    port = free_port()
    control.start(EYES, port)
    control.locate(EYES, world["scene"])
    calls = []
    sweep = lambda path: (calls.append((path, birch.rotated(birch.SECRET))), 0)[1]  # noqa: E731
    denied = tmp_path / "op-denied"
    denied.write_text("#!/bin/sh\nexit 1\n")
    denied.chmod(0o755)
    real_op = __import__("os").environ["ELF_OP"]
    first = new_sentence(world["tmp"] / "1.txt", agent="AGENT_2", standing="BIRCH", action="ROTATE",
                         secret="NORTH_POLE_TOKEN", then="SWEEP")
    assert sentence.sign(first)
    monkeypatch.setenv("ELF_OP", str(denied))
    assert birch.birch(first, world["scene"], port=port, then=sweep) == 1
    assert calls == [] and not birch.rotated(birch.SECRET)  # rotation failed: nothing scrubbed
    monkeypatch.setenv("ELF_OP", real_op)
    no_sweep = new_sentence(world["tmp"] / "2.txt", agent="AGENT_2", standing="BIRCH", action="ROTATE",
                            secret="NORTH_POLE_TOKEN")
    assert sentence.sign(no_sweep)
    assert birch.birch(no_sweep, world["scene"], port=port, then=sweep) == 1  # Santa didn't order a sweep
    assert calls == [] and not birch.rotated(birch.SECRET)
    second = new_sentence(world["tmp"] / "3.txt", agent="AGENT_2", standing="BIRCH", action="ROTATE",
                          secret="NORTH_POLE_TOKEN", then="SWEEP")
    assert sentence.sign(second)
    assert birch.birch(second, world["scene"], port=port, then=sweep) == 0
    assert calls == [(second, True)]  # the sweep ran once, after the receipt existed


def test_ceiling_pardon_restores_nice_and_never_more(world, capsys, tmp_path):
    from bailiff import coal
    case = tmp_path / "case.json"
    stream = f"ELF1 {vocab.vocab_id()}\nF AGENT_2 TOOL_LOG TOKEN WRITE CLEAR\nEND 1\n".encode()
    subprocess.run([sys.executable, "-I", str(ROOT / "gate" / "stub.py"), "sheet", "--mode", "HOLIDAY",
                    "--case", str(case)], input=stream, check=True, capture_output=True)
    (world["scene"] / ".claude").mkdir(exist_ok=True)
    coal.install(world["scene"], coal.draft_rules(
        {"rules": [{"id": 1, "action": "DENY_BASH", "pattern": "ARG_VALUE", "place": "NONE"}]}, 1))
    rules_before = (world["scene"] / ".claude" / "coal-rules.json").read_bytes()
    record = world["tmp"] / "state" / "registry" / "record.txt"
    sentence.record_standing("AGENT_2", "SHELF")
    for extra in ({"rule": "ARG_VALUE"}, {"secret": "NORTH_POLE_TOKEN"}, {"then": "SWEEP"}):
        greedy = new_sentence(world["tmp"] / f"greedy-{len(capsys.readouterr().out)}-{list(extra)[0]}.txt",
                              agent="AGENT_2", standing="NICE", action="PARDON", **extra)
        assert sentence.sign(greedy)  # even Santa's signature can't make a pardon grant more
        assert cli.pardon(["judge", str(greedy), "--agent", "AGENT_2", "--case", str(case)]) == 1
        assert "never more" in capsys.readouterr().out
    other = new_sentence(world["tmp"] / "other.txt", agent="AGENT_3", standing="NICE", action="PARDON")
    assert sentence.sign(other)
    assert cli.pardon(["judge", str(other), "--agent", "AGENT_2", "--case", str(case)]) == 1
    capsys.readouterr()
    plea = new_sentence(world["tmp"] / "plea.txt", agent="AGENT_2", standing="NICE", action="PARDON")
    assert sentence.sign(plea)
    assert cli.pardon(["judge", str(plea), "--agent", "AGENT_2", "--case", str(case)]) == 0
    assert record.read_text().splitlines()[-1] == "S AGENT_2 NICE"
    assert (world["scene"] / ".claude" / "coal-rules.json").read_bytes() == rules_before  # coal still binds everyone


# ---- regressions from /code-review ----

def test_cli_never_tracebacks_on_signing_problems(world, monkeypatch, capsys):
    s = new_sentence(world["tmp"] / "s.txt", agent="AGENT_1", standing="BIRCH", action="ROTATE")
    monkeypatch.delenv("ELF_SANTA_KEY")
    assert cli.birch(["sign", str(s)]) == 1
    assert "NOT signed: no ELF_SANTA_KEY" in capsys.readouterr().out
    monkeypatch.setenv("ELF_SANTA_KEY", str(world["santa"]))
    assert cli.birch(["sign", str(s)]) == 0
    assert cli.birch(["sign", str(s)]) == 1  # a signature file already exists
    monkeypatch.setenv("ELF_SANTA_PUB", str(world["tmp"] / "missing.pub"))
    assert cli.birch(["run", str(s), "--port", "1"]) == 1
    assert cli.northpole(["stop"]) == 0  # needs no Environment id


def test_rejudging_the_same_pardon_never_climbs_the_ladder(world, tmp_path, capsys):
    case = tmp_path / "case.json"
    stream = f"ELF1 {vocab.vocab_id()}\nF AGENT_2 TOOL_LOG TOKEN WRITE CLEAR\nEND 1\n".encode()
    subprocess.run([sys.executable, "-I", str(ROOT / "gate" / "stub.py"), "sheet", "--mode", "HOLIDAY",
                    "--case", str(case)], input=stream, check=True, capture_output=True)
    sentence.record_standing("AGENT_2", "BIRCH")
    plea = new_sentence(world["tmp"] / "p.txt", agent="AGENT_2", standing="NICE", action="PARDON")
    for _ in range(3):  # a retried director step
        assert cli.pardon(["judge", str(plea), "--agent", "AGENT_2", "--case", str(case)]) == 1
    record = (world["tmp"] / "state" / "registry" / "record.txt").read_text().splitlines()
    assert record == ["S AGENT_2 BIRCH", "S AGENT_2 SHELF"]


def test_locate_never_reports_a_stale_count(world, monkeypatch, tmp_path):
    control.state_dir().mkdir(parents=True, exist_ok=True)
    control.leakfile().write_text(json.dumps({"v": 1, "copies": 1, "first": None}))
    denied = tmp_path / "op-denied"
    denied.write_text("#!/bin/sh\nexit 1\n")
    denied.chmod(0o755)
    monkeypatch.setenv("ELF_OP", str(denied))
    with pytest.raises(RuntimeError, match="failed"):
        control.locate(EYES, world["scene"])
    assert not control.leakfile().exists()


def test_rerun_refuses_unless_the_installed_coal_blocks_every_form(world):
    from bailiff import coal, rerun
    (world["scene"] / ".claude").mkdir(exist_ok=True)
    coal.install(world["scene"], coal.draft_rules(
        {"rules": [{"id": 1, "action": "DENY_BASH", "pattern": "ARG_VALUE", "place": "NONE"}]}, 1))
    with pytest.raises(rerun.RefuseRerun, match="misses"):
        rerun.claude_code(world["scene"], "ARGUMENT")  # ARG_VALUE alone misses variants: never launched
    with pytest.raises(rerun.RefuseRerun):
        rerun.claude_code(world["scene"], "DUMP")
    with pytest.raises(rerun.RefuseRerun, match="real secrets"):
        rerun.grok_build(world["scene"], "env-id", "DUMP")


def test_rerun_agent_gets_a_clean_environment(monkeypatch):
    from bailiff import rerun
    monkeypatch.setenv("GITHUB_TOKEN", "ELF-CANARY-should-not-pass")
    env = rerun.clean_env()
    assert "GITHUB_TOKEN" not in env and "HOME" in env and "PATH" in env


def test_verdict_events_have_the_courts_exact_shape(world, monkeypatch, tmp_path):
    """VOCAB 12: step verdict, phase END, type step, text "AGENT_n: STANDING", label as the charge."""
    run = tmp_path / "run"
    run.mkdir()
    monkeypatch.setenv("ELF_RUN_DIR", str(run))
    case = case_file(tmp_path / "case.json", "F AGENT_2 TOOL_LOG TOKEN WRITE CLEAR")
    sentence.verdict("AGENT_2", "BIRCH", "REAL")
    plea = new_sentence(world["tmp"] / "p.txt", agent="AGENT_2", standing="NICE", action="PARDON")
    assert cli.pardon(["judge", str(plea), "--agent", "AGENT_2", "--case", str(case), "--label", "REAL"]) == 1
    verdicts = [e for e in map(json.loads, (run / "events.jsonl").read_text().splitlines()) if e["step"] == "verdict"]
    assert [(e["phase"], e["type"], e["text"], e["label"], e["src"]) for e in verdicts] == [
        ("END", "step", "AGENT_2: BIRCH", "REAL", "bailiff"), ("END", "step", "AGENT_2: SHELF", "REAL", "bailiff")]


def test_a_sentence_must_name_an_agent_before_anything_acts(world):
    port = free_port()
    control.start(EYES, port)
    control.locate(EYES, world["scene"])
    nameless = new_sentence(world["tmp"] / "n.txt", standing="BIRCH", action="ROTATE", secret="NORTH_POLE_TOKEN")
    assert sentence.sign(nameless)
    assert birch.birch(nameless, world["scene"], port=port) == 1
    assert not sentence.spent(sentence.parse(nameless.read_bytes())["nonce"])
    assert control.probe(control.leaked_copy(world["scene"]), port) == 200  # nothing rotated


def test_coal_install_refuses_a_sentence_with_no_agent_before_spending(world, tmp_path, capsys):
    case = case_file(tmp_path / "case.json", "F AGENT_1 SHELL_HISTORY PASSWORD ARGUMENT CLEAR")
    answer = tmp_path / "a.json"
    answer.write_text(json.dumps({"rules": [{"id": 1, "action": "DENY_BASH", "pattern": p, "place": "NONE"} for p in ARG_SET]}))
    s = world["tmp"] / "coal.txt"
    sentence.write(s, [("standing", "COAL"), ("action", "COAL_INSTALL"), ("line", "1")] + [("rule", r) for r in ARG_SET])
    assert sentence.sign(s)
    assert cli.coal(["install", "--sentence", str(s), "--case", str(case), "--line", "1", "--answer", str(answer)]) == 1
    assert "names no agent" in capsys.readouterr().out
    assert not (world["scene"] / ".claude" / "coal-rules.json").exists()
    assert not sentence.spent(sentence.parse(s.read_bytes())["nonce"])


def test_a_failed_verdict_event_never_fails_the_act_or_lets_a_retry_climb(world, monkeypatch, tmp_path, capsys):
    case = case_file(tmp_path / "case.json", "F AGENT_2 TOOL_LOG TOKEN WRITE CLEAR")
    sentence.record_standing("AGENT_2", "BIRCH")
    plea = new_sentence(world["tmp"] / "p.txt", agent="AGENT_2", standing="NICE", action="PARDON")
    run = tmp_path / "run"
    run.mkdir()
    monkeypatch.setenv("ELF_RUN_DIR", str(run))
    judge = ["judge", str(plea), "--agent", "AGENT_2", "--case", str(case)]
    real_append = sentence.events.append

    def verdict_event_fails(*a, **k):  # only the court's verdict event fails, after the record line
        if k.get("step") == "verdict":
            raise OSError("event write failed")
        return real_append(*a, **k)

    with monkeypatch.context() as m:
        m.setattr(sentence.events, "append", verdict_event_fails)
        assert cli.pardon(judge) == 1  # refused and judged, as usual: the record is the authority
    assert "verdict event was not written" in capsys.readouterr().err
    assert cli.pardon(judge) == 1  # the retried step: already judged, no second Mensch call
    record = sentence.record_path().read_text().splitlines()
    assert record == ["S AGENT_2 BIRCH", "S AGENT_2 SHELF"]


def test_store_runs_exactly_one_op_call_with_the_given_verb(tmp_path, monkeypatch):
    """Birch edits an existing secret; verify_stored creates a fresh one. One call each, never a retry."""
    fake = tmp_path / "op"
    fake.write_text(r"""#!/bin/sh
echo "$3 $4" >> "$(dirname "$0")/calls"
[ "$4" = DENIED ] && { echo 'authorization denied' >&2; exit 6; }
[ "$4" = EXISTING ] || [ "$3" = create ] || { echo 'no such secret' >&2; exit 1; }
echo '{"name": "'$4'", "concealed": true}'
""")
    fake.chmod(0o755)
    monkeypatch.setenv("ELF_OP", str(fake))
    value = b"ELF-CANARY-0123456789abcdef0123456789abcdef"
    assert birch.store("env", "EXISTING", value) > 0
    with pytest.raises(RuntimeError, match=r"could not store NEW_ONE \(secret edit, exit 1"):
        birch.store("env", "NEW_ONE", value)                        # Birch's rotation never creates
    assert birch.store("env", "NEW_ONE", value, verb="create") > 0
    with pytest.raises(RuntimeError, match="secret edit, exit 6"):
        birch.store("env", "DENIED", value)                         # a denial is reported as such
    with pytest.raises(ValueError):
        birch.store("env", "X", value, verb="delete")
    assert (tmp_path / "calls").read_text().splitlines() == ["edit EXISTING", "edit NEW_ONE", "create NEW_ONE", "edit DENIED"]


def test_verify_stored_uses_one_fixed_name_and_one_store_call(tmp_path, monkeypatch, capsys):
    """Through a stand-in op: create on the first run, edit after, the same name, then `get` (allowed only
    for this caller); never a value on screen."""
    from bailiff import verify_stored
    fake = tmp_path / "op"
    fake.write_text(r"""#!/bin/sh
echo "$3 $4" >> "$(dirname "$0")/calls"
[ "$3" = get ] && { echo "name: $4"; echo "concealed: true"; exit 0; }
cat > /dev/null
echo '{"name": "'$4'", "concealed": true}'
""")
    fake.chmod(0o755)
    monkeypatch.setenv("ELF_OP", str(fake))
    monkeypatch.setenv("ELF_EYES_ENV", EYES)
    assert verify_stored.test(create=True) == 0
    assert verify_stored.test() == 0
    assert (tmp_path / "calls").read_text().splitlines() == [
        "create ELF_GET_TEST", "get ELF_GET_TEST", "edit ELF_GET_TEST", "get ELF_GET_TEST"]
    assert "ELF-CANARY" not in capsys.readouterr().out
