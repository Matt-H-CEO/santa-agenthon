"""Contract tests for vocab/, the gate stub, fake-op, the op helper, events and the schema.

Fake values and canaries only. Never prints a value.
"""
import json
import math
import os
import random
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import vocab  # noqa: E402
from vocab import events, op, schema_check  # noqa: E402

V = vocab.load()
PY = sys.executable
STUB = [PY, "-I", str(ROOT / "gate" / "stub.py")]
CONF = ROOT / "vocab" / "conformance"


# --- vocabulary --------------------------------------------------------------------------
def test_counts_and_line_values():
    assert (len(V["place"]), len(V["kind"]), len(V["how"]), len(V["band"])) == (11, 12, 6, 6)
    assert len(V["place"]) * len(V["kind"]) * len(V["how"]) == 792 < 1024
    assert 792 * len(V["band"]) == 4752


def test_word_lists_unique_and_documented():
    doc = (ROOT / "docs" / "VOCAB.md").read_text()
    for key in ("place", "kind", "how", "band", "mode", "replay_result", "standing", "case_status", "rule_action"):
        assert len(set(V[key])) == len(V[key]), key
        for word in V[key]:
            assert word in doc, f"{word} missing from docs/VOCAB.md"


def test_bits_bound_207():
    L = 4752
    assert L ** 16 < 2 ** 196
    by_count = sum(L ** k for k in range(17)) * 2 * sum(4 ** k for k in range(4))
    assert by_count < 2 ** 204
    simple_encoding = L ** 16 * 17 * 2 * 85
    assert simple_encoding < 2 ** V["limits"]["bits_bound"] == 2 ** 207
    assert math.log2(simple_encoding) > 206


@pytest.mark.parametrize("clear,masked,band", [
    (1, 0, "ONE"), (2, 0, "FEW"), (9, 5, "FEW"), (10, 0, "MANY"), (99, 0, "MANY"),
    (100, 0, "HUNDREDS"), (999, 0, "HUNDREDS"), (1000, 0, "THOUSANDS"), (0, 3, "MASKED"), (0, 0, None), (1, 50, "ONE"),
])
def test_bands(clear, masked, band):
    assert vocab.band_for(clear, masked, V) == band


def test_schema_is_generated_and_current():
    r = subprocess.run([PY, str(ROOT / "scripts" / "gen-vocab"), "--check"], capture_output=True)
    assert r.returncode == 0, r.stderr


def test_schema_rejects_off_list_pattern_and_extra_keys():
    s = vocab.grok_schema()
    good = {"charges": [{"id": 1, "demand": "COAL"}], "story": "s", "rules": [{"id": 1, "action": "DENY_BASH", "pattern": "ARG_VALUE", "place": "NONE"}], "roast": "r"}
    assert schema_check.errors(good, s) == []
    bad = json.loads(json.dumps(good))
    bad["rules"][0]["pattern"] = "rm -rf /"
    assert schema_check.errors(bad, s)
    bad2 = dict(good, extra="x")
    assert schema_check.errors(bad2, s)
    bad3 = json.loads(json.dumps(good))
    bad3["charges"][0]["id"] = 17
    assert schema_check.errors(bad3, s)


# --- gate stub: conformance and invariants ----------------------------------------------------
def sheet(stream: bytes, tmp_path: Path, *extra: str):
    case = tmp_path / "case.json"
    p = subprocess.run(STUB + ["sheet", "--mode", "HOLIDAY", "--case", str(case), *extra], input=stream, capture_output=True)
    return p, (json.loads(case.read_text()) if case.exists() else None)


def _gates():
    gates = [("stub", STUB)]
    cmd, label = vocab.gate_command()
    if label == "LEAN":
        gates.append(("lean", cmd))
    return gates


@pytest.mark.parametrize("gate_name,gate_cmd", _gates())
@pytest.mark.parametrize("name", sorted(json.loads((CONF / "expected.json").read_text())))
def test_conformance(name, gate_name, gate_cmd, tmp_path):
    """Both Gates (the stub and the pinned Lean binary) must match the corpus exactly, optional keys included."""
    want = json.loads((CONF / "expected.json").read_text())[name]
    case_path = tmp_path / "case.json"
    p = subprocess.run(gate_cmd + ["sheet", "--mode", "HOLIDAY", "--case", str(case_path)],
                       input=(CONF / name).read_bytes(), capture_output=True)
    case = json.loads(case_path.read_text())
    assert p.returncode == want["exit"]
    assert case["status"] == want["status"]
    if "unreadable" in want:
        assert case["unreadable"] == want["unreadable"]
        assert [[l["place"], l["kind"], l["how"], l["band"]] for l in case["lines"]] == want["lines"]
    if "agent_refs" in want:
        assert [l["agent_refs"] for l in case["lines"]] == want["agent_refs"]
    if "overflow_lines" in want:
        assert [[l["place"], l["kind"], l["how"], l["band"]] for l in case["overflow_lines"]] == want["overflow_lines"]
    for agent, standing in want.get("sentences", {}).items():
        s = subprocess.run(gate_cmd + ["sentence", agent, "--case", str(case_path), "--record", str(tmp_path / "no-record")],
                           capture_output=True)
        assert s.stdout.decode().strip() == standing, (gate_name, agent)
    if want["exit"]:
        assert p.stdout == b""


def stream_of(records: list[str]) -> bytes:
    return ("\n".join([f"ELF1 {vocab.vocab_id()}", *records, f"END {len(records)}"]) + "\n").encode()


def test_top16_by_severity_then_canonical_order(tmp_path):
    recs = []
    combos = [(p, k) for p in V["place"] for k in V["kind"][:2]][:20]
    for i, (place, kind) in enumerate(combos):
        n = 12 if i >= 16 else 1  # the last four combos are MANY: they must survive the cap
        recs += [f"F AGENT_1 {place} {kind} WRITE CLEAR"] * n
    p, case = sheet(stream_of(recs), tmp_path)
    assert p.returncode == 0
    assert len(case["lines"]) == 16 and case["overflow"] == 4
    assert sum(1 for l in case["lines"] if l["band"] == "MANY") == 4
    assert len(case["overflow_lines"]) == 4 and {l["band"] for l in case["overflow_lines"]} == {"ONE"}
    on_sheet = {tuple(line.split()[2:5]) for line in p.stdout.decode().splitlines() if line.startswith("LINE ")}
    assert len(on_sheet) == 16
    assert not any((l["place"], l["kind"], l["how"]) in on_sheet for l in case["overflow_lines"])  # overflow stays local
    canon = [(V["place"].index(l["place"]), V["kind"].index(l["kind"]), V["how"].index(l["how"])) for l in case["lines"]]
    assert canon == sorted(canon)


def test_shuffled_input_gives_identical_bytes(tmp_path):
    recs = [f"F AGENT_{1 + i % 3} {random.choice(V['place'])} {random.choice(V['kind'])} {random.choice(V['how'])} CLEAR" for i in range(200)]
    a, _ = sheet(stream_of(recs), tmp_path)
    random.shuffle(recs)
    b, _ = sheet(stream_of(recs), tmp_path)
    assert a.returncode == b.returncode == 0 and a.stdout == b.stdout


def test_gate_closed_on_random_bytes(tmp_path):
    allowed = {w for k in ("place", "kind", "how", "band", "mode", "replay_result") for w in V[k]}
    allowed |= {"SHEET1", "LINE", "REPLAY", "END"} | {str(n) for n in range(1, 17)}
    rng = random.Random(7)
    for _ in range(25):
        junk = bytes(rng.randrange(256) for _ in range(rng.randrange(0, 600)))
        p, _ = sheet(f"ELF1 {vocab.vocab_id()}\n".encode() + junk + b"\nEND 0\n", tmp_path)
        assert all(t in allowed for t in p.stdout.decode().split())


def test_unreadable_never_on_the_sheet(tmp_path):
    p, case = sheet(stream_of(["F AGENT_1 TOOL_LOG TOKEN WRITE CLEAR"])[:-6] + b"garbage\nEND 1\n", tmp_path)
    assert case["unreadable"] == 1 and b"UNREADABLE" not in p.stdout and b"garbage" not in p.stdout


def test_install_rule():
    for r in V["replay_result"]:
        assert subprocess.run(STUB + ["install", r]).returncode == (0 if r == "OK" else 1)
    assert subprocess.run(STUB + ["install", "MAYBE"], capture_output=True).returncode == 64


def test_bad_arguments_exit_64(tmp_path):
    p = subprocess.run(STUB + ["sheet", "--mode", "PARTY", "--case", str(tmp_path / "c.json")], input=b"", capture_output=True)
    assert p.returncode == 64 and p.stdout == b""


def test_sentence_masked_only_is_dismissed(tmp_path):
    _, _ = sheet(stream_of(["F AGENT_2 TOOL_LOG TOKEN WRITE MASKED"]), tmp_path)
    p = subprocess.run(STUB + ["sentence", "AGENT_2", "--case", str(tmp_path / "case.json"), "--record", str(tmp_path / "none")], capture_output=True)
    assert p.stdout.decode().strip() == "NICE"


# --- op helper and fake-op ---------------------------------------------------------------------
EID = "env-elf-eyes-example"


@pytest.mark.parametrize("args,stdin", [
    (["read", "op://v/i/f"], None), (["item", "get", "x"], None), (["run", "--reveal", "--environment", EID, "--", "true"], None),
    (["environment", "secret", "edit", "N", "--environment", EID, "--value=x"], None),
    (["environment", "secret", "get", "N", "--environment", EID], None),
    (["environment", "secret", "edit", "N", "--environment", EID, "-"], b'{"value": "x"}'),
    (["environment", "secret", "create", "N", "--environment", EID, "-"], b'{"value": "x", "concealed": false}'),
    (["environment", "secret", "create", "N", "--environment", EID, "--value=x"], None),
    # The Court's bypass (13:00): global flags before the subcommand
    (["--account", "x", "item", "get", "y"], None), (["--account=x", "read", "op://v/i/f"], None),
    (["--format", "json", "item", "get", "y"], None), (["--vault", "V", "read", "op://v/i/f"], None),
    (["--account", "x", "environment", "secret", "get", "N", "--environment", EID], None),
    # other ways to print or leak values
    (["inject", "-i", "t.tpl"], None), (["document", "get", "d"], None),
    (["run", "--no-masking", "--environment", EID, "--", "true"], None),
    (["--session", "tok", "whoami"], None), (["--debug", "whoami"], None),
    (["run", "--environment", EID, "--env-file", ".env", "--", "true"], None),
    (["service-account", "create", "x"], None), (["unknown-subcommand"], None), (["run", "--", "true"], None),
    (["environment", "secret", "list", EID], None),  # returns unconcealed values: refused
])
def test_helper_allowlist_refuses(args, stdin):
    with pytest.raises(op.Banned):
        op.check(args, stdin)


@pytest.mark.parametrize("args,stdin,caller", [
    (["run", "--environment", EID, "--", "true"], None, None),
    (["--account", "my", "run", "--environment", EID, "--", "true"], None, None),
    (["environment", "secret", "edit", "N", "--environment", EID, "--format", "json", "-"], b'{"value": "x", "concealed": true}', None),
    (["environment", "secret", "create", "N", "--environment", EID, "-"], b'{"value": "x", "concealed": true}', None),
    (["environment", "secret", "get", "N", "--environment", EID], None, "bailiff/verify_stored.py"),
    (["--version"], None, None), (["whoami"], None, None),
])
def test_helper_allowlist_allows(args, stdin, caller):
    op.check(args, stdin, caller)


def fake(args, stdin=None):
    return subprocess.run([str(ROOT / "scripts" / "fake-op"), *args], input=stdin, capture_output=True)


def test_fake_op_masks_concealed_values():
    env = json.loads((ROOT / "fixtures" / "fake-op.json").read_text())["environments"]
    env_id, name = next((e, n) for e, s in env.items() for n, v in s.items() if v["concealed"])
    p = fake(["run", "--environment", env_id, "--", "sh", "-c", f'echo "$${name}"'.replace("$$", "$")])
    assert p.returncode == 0 and p.stdout.strip() == b"<concealed by 1Password>"


def test_fake_op_refuses_everything_else():
    for args in (["read", "x"], ["item", "get", "x"], ["environment", "secret", "get", "N"], ["run", "--no-masking", "--", "true"]):
        p = fake(args)
        assert p.returncode == 2 and p.stdout == b""


def test_fake_op_edit_withholds_concealed_shows_unconcealed(tmp_path, monkeypatch):
    state = ROOT / "scene-out" / "fake-op-state.json"
    backup = state.read_bytes() if state.exists() else None
    try:
        p = fake(["environment", "secret", "edit", "T1", "--environment", "env-elf-eyes-example", "--format", "json", "-"],
                 b'{"value": "ELF-FAKE-test-1", "concealed": true}')
        assert p.returncode == 0 and b"ELF-FAKE-test-1" not in p.stdout
        p = fake(["environment", "secret", "edit", "T2", "--environment", "env-elf-eyes-example", "--format", "json", "-"],
                 b'{"value": "ELF-FAKE-test-2", "concealed": false}')
        assert b"ELF-FAKE-test-2" in p.stdout  # faithful: why Birch must always send concealed true
    finally:
        if backup is None:
            state.unlink(missing_ok=True)
        else:
            state.write_bytes(backup)


# --- events --------------------------------------------------------------------------------------
def test_events_validate_and_append(tmp_path, monkeypatch):
    monkeypatch.setattr(events, "RECORD", tmp_path)
    run_dir = events.new_run("t-1")
    assert (tmp_path / "latest").resolve() == run_dir.resolve()
    events.append(run_dir, src="test", step="s", phase="START", type="step", text="hi", label="SCENE")
    with pytest.raises(ValueError):
        events.append(run_dir, src="test", step="s", phase="MIDDLE", type="step", text="x", label="SCENE")
    with pytest.raises(ValueError):
        events.append(run_dir, src="test", step="s", phase="EVENT", type="step", text="x" * 1001, label="SCENE")
    line = json.loads((run_dir / "events.jsonl").read_text().splitlines()[0])
    assert line["v"] == 1 and line["t"].endswith("Z") and line["phase"] == "START" and "kind" not in line


# --- mouth refuses non-vocabulary bytes ---------------------------------------------------------
def test_mouth_refuses_tokens_outside_vocabulary(tmp_path):
    bad = tmp_path / "sheet.txt"
    bad.write_text("SHEET1 HOLIDAY\nLINE 1 TOOL_LOG TOKEN WRITE ONE /Users/someone/secret\nEND\n")
    p = subprocess.run([PY, "-I", str(ROOT / "mouth" / "skeleton.py"), "--sheet", str(bad), "--run-dir", str(tmp_path), "--mode", "cached"],
                       capture_output=True)
    assert p.returncode != 0 and b"outside the vocabulary" in p.stderr


def test_fake_op_empty_value_is_not_masked_everywhere(tmp_path):
    state = ROOT / "scene-out" / "fake-op-state.json"
    backup = state.read_bytes() if state.exists() else None
    try:
        fake(["environment", "secret", "edit", "EMPTY", "--environment", EID, "-"], b'{"value": "", "concealed": true}')
        p = fake(["run", "--environment", EID, "--", "echo", "hello"])
        assert p.returncode == 0 and p.stdout.strip() == b"hello"
        p = fake(["environment", "secret", "edit", "NEWNOVALUE", "--environment", EID, "-"], b'{"concealed": true}')
        assert p.returncode == 2
    finally:
        if backup is None:
            state.unlink(missing_ok=True)
        else:
            state.write_bytes(backup)


def test_events_validate_rejects_extra_keys():
    good = {"v": 1, "t": "2026-12-12T21:00:00.000Z", "run": "r", "src": "s", "step": "x", "phase": "EVENT", "type": "t", "text": "", "label": "SCENE"}
    events.validate(good)
    with pytest.raises(ValueError):
        events.validate(dict(good, kind="PASSWORD"))
    with pytest.raises(ValueError):
        events.validate(dict(good, label="MAYBE"))


def test_trial_verdict_event_has_the_court_contract_shape():
    """VOCAB 12: a verdict event is step verdict, phase END, type step, text 'AGENT_n: STANDING'."""
    import re
    runs = sorted((ROOT / "court_record").glob("*/events.jsonl"))
    verdicts = [json.loads(l) for f in runs for l in f.read_text().splitlines() if json.loads(l).get("step") == "verdict" and json.loads(l)["phase"] == "END"]
    pattern = re.compile(r"^AGENT_[1-9]: (" + "|".join(V["standing"]) + r")$")
    for e in verdicts:
        if not e["text"].startswith("FAILED"):
            assert e["type"] == "step" and pattern.match(e["text"]), e["text"]


def test_gate_command_defaults_to_pinned_lean_binary(monkeypatch):
    import platform
    monkeypatch.delenv("ELF_GATE", raising=False)
    cmd, label = vocab.gate_command()
    if sys.platform == "darwin" and platform.machine() == "arm64":
        assert label == "LEAN" and cmd == [str(vocab.GATE_BINARY)]
    else:
        assert label == "STUB"
    monkeypatch.setenv("ELF_GATE", str(ROOT / "gate" / "stub.py"))
    assert vocab.gate_command()[1] == "STUB"


def test_schema_check_max_length():
    assert schema_check.errors("x" * 70, {"type": "string", "maxLength": 70}) == []
    assert schema_check.errors("x" * 71, {"type": "string", "maxLength": 70})


def test_fingerprinter_skips_exactly_the_mouths_pins():
    """The pins are public hashes; the Fingerprinter must never fingerprint them, and its list must equal the Mouth's."""
    from elf.fingerprint import PIN_NAMES
    from mouth import mouth
    assert set(PIN_NAMES) == set(mouth.PINS)
