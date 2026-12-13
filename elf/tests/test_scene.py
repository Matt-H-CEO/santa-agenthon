"""End to end on a throwaway scene (fake-op, sandboxed): every exhibit found, the sweep needs Santa's
signature and leaves zero copies, and changing every value leaves the charge sheet byte-identical.
Builds in a temp folder, never in scene/. Prints counts only."""
import hashlib
import json
import os
import re
import secrets
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from elf import cli, scene  # noqa: E402

pytestmark = pytest.mark.skipif(not os.path.exists(cli.SANDBOX), reason="macOS sandbox-exec only")


def build(tmp: Path, fresh: bool = False) -> Path:
    d = tmp / "scene"
    scene.build(d, fresh, cli.eyes_env())
    return d


def scan(d: Path, out: Path, *extra: str) -> tuple[bytes, Path]:
    fps = out / "fps.json"
    findings = out / "findings.jsonl"
    argv = ["scan", "--root", str(d / "home"), "--keep-fps", str(fps), "--findings", str(findings), *extra]
    p = subprocess.run([sys.executable, "-I", str(ROOT / "elf" / "cli.py"), *argv], capture_output=True, timeout=120)
    assert p.returncode == 0
    return p.stdout, findings


def sheet(stream: bytes, case: Path) -> bytes:
    p = subprocess.run([sys.executable, "-I", str(ROOT / "gate" / "stub.py"), "sheet", "--mode", "HOLIDAY",
                        "--case", str(case)], input=stream, capture_output=True)
    assert p.returncode == 0
    return p.stdout


def test_every_exhibit_found(tmp_path):
    d = build(tmp_path)
    stream, findings = scan(d, tmp_path)
    found, expected, unexpected = scene.check(findings, d / "manifest.json", quiet=True)
    assert (found, unexpected) == (expected, 0) and expected >= 30
    assert stream.splitlines()[-1] == f"END {expected}".encode()


def test_changing_every_value_leaves_the_sheet_identical(tmp_path):
    sheets = []
    for i in range(2):
        out = tmp_path / str(i)
        out.mkdir()
        d = build(out, fresh=True)
        stream, _ = scan(d, out)
        sheets.append(sheet(stream, out / "case.json"))
    assert sheets[0] == sheets[1] and sheets[0].startswith(b"SHEET1 HOLIDAY\n")


def _keypair(tmp: Path, name: str) -> Path:
    """A throwaway local key (no 1Password agent: SSH_AUTH_SOCK unset)."""
    key = tmp / name
    subprocess.run(["/usr/bin/ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key)], check=True,
                   env={"PATH": "/usr/bin:/bin"})
    return key


def _sentence(secret: str = "NORTH_POLE_TOKEN", then: str | None = "SWEEP") -> bytes:
    """The Bailiff's format (bailiff/sentence.py)."""
    lines = ["ELF-SENTENCE v1", f"nonce {secrets.token_hex(16)}", "agent AGENT_1", "standing BIRCH", "action ROTATE",
             f"secret {secret}"] + ([f"then {then}"] if then else [])
    return ("\n".join(lines) + "\n").encode()


def _sign(tmp: Path, text: bytes, key: Path) -> Path:
    path = tmp / f"sentence-{secrets.token_hex(4)}.txt"
    path.write_bytes(text)
    subprocess.run(["/usr/bin/ssh-keygen", "-Y", "sign", "-n", "elf", "-f", str(key), str(path)], check=True,
                   env={"PATH": "/usr/bin:/bin"}, capture_output=True)
    return path


def _signers(tmp: Path, key: Path, name: str) -> Path:
    path = tmp / name
    path.write_text('santa namespaces="elf" ' + Path(f"{key}.pub").read_text())
    return path


def _tree(home: Path) -> str:
    """One digest of every regular file's path, mode and bytes (compared, never shown)."""
    h = hashlib.sha256()
    for f in sorted(home.rglob("*")):
        st = os.lstat(f)
        if stat.S_ISREG(st.st_mode):
            h.update(f"{f.relative_to(home)}:{st.st_mode}".encode() + f.read_bytes())
    return h.hexdigest()


@pytest.fixture
def sweep_scene(tmp_path, monkeypatch):
    d = build(tmp_path)
    _, findings = scan(d, tmp_path)
    santa = _keypair(tmp_path, "santa")
    monkeypatch.setenv("ELF_SANTA_PUB", f"{santa}.pub")  # Santa's key: the sweep's one trust anchor
    monkeypatch.setenv("ELF_STATE", str(tmp_path / "state"))  # spent nonces and receipts stay in the test
    monkeypatch.delenv("ELF_RUN_DIR", raising=False)
    monkeypatch.setattr(cli, "SCENE", d)  # this test's scene is the only place a sweep may act
    return d, findings, santa


def _receipt(tmp: Path, sentence: Path, secret: str = "NORTH_POLE_TOKEN") -> None:
    """What the Bailiff's proven Birch leaves (bailiff/birch.py): the receipt naming the sentence, its nonce spent."""
    nonce = cli.parse_sentence(sentence.read_bytes())["nonce"]
    reg = tmp / "state" / "registry"
    (reg / "rotated").mkdir(parents=True, exist_ok=True)
    (reg / "spent").mkdir(parents=True, exist_ok=True)
    (reg / "rotated" / secret).write_text(nonce + "\n")
    (reg / "spent" / nonce).touch()


def _sweep(d: Path, tmp: Path, sentence: Path, secret: str = "NORTH_POLE_TOKEN", allowed: Path | None = None) -> int:
    argv = ["sweep", "--root", str(d / "home"), "--fps", str(tmp / "fps.json"), "--sentence", str(sentence),
            "--secret", secret] + (["--allowed-signers", str(allowed)] if allowed else [])
    return cli.main(argv)


def test_sweep_without_rotation_receipt_is_refused_and_changes_nothing(sweep_scene, tmp_path):
    d, _, santa = sweep_scene
    before = _tree(d / "home")
    with pytest.raises(SystemExit, match="no rotation receipt"):  # the real `elf birch rotated`: no receipt here
        _sweep(d, tmp_path, _sign(tmp_path, _sentence(), santa))
    assert _tree(d / "home") == before


def test_sweep_refusals_change_nothing(sweep_scene, tmp_path, monkeypatch):
    d, _, santa = sweep_scene
    before = _tree(d / "home")
    monkeypatch.setattr(cli, "rotated", lambda name: True)  # so only the sentence checks can refuse
    monkeypatch.setattr(cli, "receipt_for", lambda name, nonce: True)
    good = _sign(tmp_path, _sentence(), santa)
    tampered = tmp_path / "tampered.txt"
    tampered.write_bytes(_sentence())
    shutil.copy(f"{good}.sig", f"{tampered}.sig")
    agent = _keypair(tmp_path, "agent")
    self_signed = _sign(tmp_path, _sentence(), agent)
    own_signers = _signers(tmp_path, agent, "agent_signers")
    cases = [
        (tampered, {}, "isn't signed by Santa"),
        (self_signed, {}, "isn't signed by Santa"),  # an agent signs its own SWEEP
        (self_signed, {"allowed": own_signers}, "doesn't name Santa's key"),  # ...and brings its own anchor
        (_sign(tmp_path, _sentence(then=None), santa), {}, "then SWEEP"),  # a rotation-only sentence
        (_sign(tmp_path, _sentence(secret="ELF_TEST_PASSWORD"), santa), {}, "then SWEEP"),  # signed for another secret
        (_sign(tmp_path, _sentence(secret="PIN_CODE"), santa), {"secret": "PIN_CODE"}, "no fingerprints"),
        (_sign(tmp_path, _sentence().replace(b"standing BIRCH", b"standing NICE"), santa), {}, "isn't a Birch sentence"),
        (_sign(tmp_path, _sentence() + b"rule ARG_VALUE\n", santa), {}, "bad line"),
    ]
    for sentence, kw, why in cases:
        with pytest.raises(SystemExit, match=why):
            _sweep(d, tmp_path, sentence, **kw)
    assert _tree(d / "home") == before


def test_sweep_needs_the_receipt_of_this_sentence(sweep_scene, tmp_path):
    d, _, santa = sweep_scene
    before = _tree(d / "home")
    earlier = _sign(tmp_path, _sentence(), santa)
    _receipt(tmp_path, earlier)  # an earlier rotation's receipt...
    with pytest.raises(SystemExit, match="no rotation receipt"):
        _sweep(d, tmp_path, _sign(tmp_path, _sentence(), santa))  # ...doesn't license a new sentence's sweep
    assert _tree(d / "home") == before


def test_sweep_refuses_a_name_in_two_environments(sweep_scene, tmp_path):
    d, _, santa = sweep_scene
    fps = json.loads((tmp_path / "fps.json").read_text())
    i = fps["names"].index("NORTH_POLE_TOKEN")
    fps["names"].append("NORTH_POLE_TOKEN")
    fps["fps"] += [{**f, "v": len(fps["names"]) - 1} for f in fps["fps"] if f["v"] == i]
    (tmp_path / "fps.json").write_text(json.dumps(fps))
    sentence = _sign(tmp_path, _sentence(), santa)
    _receipt(tmp_path, sentence)
    with pytest.raises(SystemExit, match="more than one Environment"):
        _sweep(d, tmp_path, sentence)


def test_sweep_after_receipt_leaves_zero_and_acts_once(sweep_scene, tmp_path, capsys):
    d, findings, santa = sweep_scene
    n_before = len(findings.read_text().splitlines())
    santa_signers = _signers(tmp_path, santa, "santa_signers")
    sentence = _sign(tmp_path, _sentence(), santa)
    _receipt(tmp_path, sentence)  # the Bailiff's real `elf birch rotated` then finds it too
    assert _sweep(d, tmp_path, sentence, allowed=santa_signers) == 0
    out = capsys.readouterr().out
    m = re.search(r"swept (\d+) copies of NORTH_POLE_TOKEN; .*: (\d+) left", out)
    assert m and (m.group(1), m.group(2)) == ("2", "0") and "git history" not in out  # tool log + dump
    with pytest.raises(SystemExit, match="already carried out"):
        _sweep(d, tmp_path, sentence)
    after = tmp_path / "after"
    after.mkdir()
    _, findings = scan(d, after)
    assert len(findings.read_text().splitlines()) == n_before - 2  # every other secret's copies untouched


def test_sweep_refuses_outside_scene():
    with pytest.raises(SystemExit, match="only inside scene/"):
        cli.main(["sweep", "--root", str(ROOT / "elf"), "--fps", "x", "--secret", "X", "--sentence", "s"])


def test_findings_rows_hold_paths_never_values(tmp_path):
    d = build(tmp_path)
    _, findings = scan(d, tmp_path)
    rows = [json.loads(l) for l in findings.read_text().splitlines()]
    assert rows and all(set(r) == cli.ROW_KEYS for r in rows)
    assert oct(findings.stat().st_mode & 0o777) == "0o600"


def test_workers_give_the_same_stream_as_one_process(tmp_path):
    d = build(tmp_path)
    fps = subprocess.run([sys.executable, "-I", str(ROOT / "elf" / "cli.py"), "scan", "--root", str(d / "home"),
                          "--keep-fps", str(tmp_path / "fps.json"), "--findings", str(tmp_path / "f.jsonl")],
                         capture_output=True).returncode
    assert fps == 0
    streams = []
    for jobs in ("1", "8"):
        p = subprocess.run(cli.sandboxed([sys.executable, "-I", "-B", str(ROOT / "elf" / "scan.py"), "--root",
                                          str(d / "home"), "--jobs", jobs]),
                           stdin=open(tmp_path / "fps.json", "rb"), capture_output=True)
        assert p.returncode == 0
        streams.append(p.stdout)
    assert streams[0] == streams[1]


def test_every_template_belongs_to_exactly_one_exhibit():
    exhibits = json.loads((scene.TEMPLATES / "exhibits.json").read_text())["exhibits"]
    listed = [f for e in exhibits for f in e["files"]]
    rendered = sorted(str(scene.dest(t.relative_to(scene.TEMPLATES / "home")))
                      for t in (scene.TEMPLATES / "home").rglob("*.tmpl"))
    assert sorted(listed) == rendered and len(set(listed)) == len(listed)
    assert sorted(e["id"] for e in exhibits if e["stage"]) == [3, 4, 7, 8, 12, 14]  # 14: risky permissions


def test_stage_scene_fits_the_sheet_keeps_charge_2_and_has_one_defendant(tmp_path):
    d = tmp_path / "scene"
    scene.build(d, False, cli.eyes_env(), stage=True)
    stream, findings = scan(d, tmp_path, "--places", str(ROOT / "elf" / "places_stage.json"))
    found, expected, unexpected = scene.check(findings, d / "manifest.json", quiet=True)
    assert (found, expected, unexpected) == (8, 8, 0)
    sheet_lines = sheet(stream, tmp_path / "case.json").decode().splitlines()
    assert len([l for l in sheet_lines if l.startswith("LINE ")]) <= 16
    assert any(l.endswith("AGENT_TRANSCRIPT DB_URL ECHO MASKED") for l in sheet_lines)  # Mischief #2 stays on
    assert any(" RISKY_PERMISSION " in l for l in sheet_lines)  # exhibit 14: both halves of the mission
    rows = [json.loads(l) for l in findings.read_text().splitlines()]
    charge1 = {r["agent_ref"] for r in rows if r["place"] in ("SHELL_HISTORY", "SHELL_SESSION")}
    charge3 = {r["agent_ref"] for r in rows if r["place"] == "TOOL_LOG" and r["kind"] == "TOKEN"}
    assert charge1 == charge3 == {"AGENT_1"}  # one defendant
    masked_agents = {r["agent_ref"] for r in rows if r["masked"]}
    assert masked_agents == {"AGENT_2"}
    assert all(r["masked"] for r in rows if r["agent_ref"] in masked_agents)  # Mischief #2's agent: MASKED only, so NICE


def test_stage_profile_has_one_defendant_and_a_masked_only_agent():
    """AGENT_2 can only ever be an agent transcript, and those are left out on REAL roots: so on stage AGENT_2 is
    The scene's masked transcript alone (Mischief #2: NICE), and every other place is AGENT_1, the one defendant."""
    from elf import places
    base, stage = places.load(), places.load(ROOT / "elf" / "places_stage.json")
    key = lambda r: r.get("glob") or r.get("git")  # noqa: E731
    assert [(key(r), r["place"]) for r in base["rules"]] == [(key(r), r["place"]) for r in stage["rules"]]
    agent_2 = {key(r) for r in stage["rules"] if r["agent"] == "AGENT_2"}
    assert agent_2 == {".claude/projects/**/*.jsonl", ".grok/sessions/**/*"}
    assert all(r.get("real") is False for r in stage["rules"] if r["agent"] == "AGENT_2")
    assert {r["agent"] for r in stage["rules"] if r["agent"] != "AGENT_2"} == {"AGENT_1"}
    assert stage["defaults"] == {"roots": ["~", "scene/home"], "environments": ["elf-eyes", "santa-elf"],
                                 "since_hours": 6, "card_patterns": False}


def test_fingerprints_survive_masking_and_name_clashes(isolated_fake_op):
    """A concealed "1" would be masked inside stdout hex; a name in two Environments must keep both values."""
    fx = isolated_fake_op / "fixtures" / "fake-op.json"
    d = json.loads(fx.read_text())
    eyes, other = cli.eyes_env(), cli.env_id("santa-elf")
    d["environments"][eyes]["DEBUG_FLAG"] = {"value": "1", "concealed": True}
    d["environments"][eyes]["GATE_SHA256"] = {"value": "ab" * 32, "concealed": True}  # a public pin, never a secret
    for env in (eyes, other):
        d["environments"][env]["CLASH_TOKEN"] = {"value": scene.generate("CLASH_TOKEN"), "concealed": True}
    fx.write_text(json.dumps(d))
    fps = json.loads(cli.fingerprint([eyes, other]))
    vids = [i for i, n in enumerate(fps["names"]) if n == "CLASH_TOKEN"]
    assert len(vids) == 2 and all(any(f["v"] == v for f in fps["fps"]) for v in vids)
    assert "DEBUG_FLAG" in fps["names"] and len(bytes.fromhex(fps["key"])) == 32
    from elf.fingerprint import PIN_NAMES
    assert not PIN_NAMES & set(fps["names"])


def test_stage_scan_rules(tmp_path):
    """No pattern-only card find under --stage; --since never skips a SCENE root (its clock is pinned);
    overlapping roots count once."""
    d = build(tmp_path)
    scan(d, tmp_path)
    fps = (tmp_path / "fps.json").read_bytes()
    home = d / "home"
    _, rows, _, _ = cli.run_elf([home], None, fps)
    _, staged, _, _ = cli.run_elf([home], None, fps, card_patterns=False, since=0.01)
    _, twice, _, _ = cli.run_elf([home, home], None, fps)
    assert any(r["kind"].startswith("CARD_") for r in rows)
    assert not any(r["kind"].startswith("CARD_") for r in staged)
    assert len(staged) == len(rows) - sum(r["kind"].startswith("CARD_") for r in rows)  # nothing else dropped
    assert len(twice) == len(rows)


def test_holiday_off_hands_the_findings_to_elf_report(tmp_path):
    d = build(tmp_path)
    stream, findings = scan(d, tmp_path, "--holiday", "off")
    assert b"ELF1" not in stream and stream.strip()  # the Court's Monday table, not the Gate's stream
    assert findings.read_text().strip()
    bad = tmp_path / "bad-places.json"
    bad.write_text('{"v": 1, "rules": [{"glob": "/etc/*", "place": "OTHER", "agent": "AGENT_1"}]}')
    p = subprocess.run([sys.executable, "-I", str(ROOT / "elf" / "cli.py"), "scan", "--root", str(d / "home"), "--places",
                        str(bad), "--holiday", "off", "--findings", str(tmp_path / "f2.jsonl")], capture_output=True)
    assert p.returncode != 0 and b"Summary" not in p.stdout and b"INCOMPLETE" in p.stderr  # never an all-clear

def test_stage_refuses_a_scene_that_isnt_the_stage_scene(tmp_path, monkeypatch):
    """What `make smoke` or `elf try` leaves in scene/ must never reach the stage (Mischief #2 would be COAL)."""
    d = build(tmp_path)  # the full 14-exhibit scene
    monkeypatch.setattr(cli, "SCENE", d)
    argv = ["scan", "--stage", "--root", str(d / "home"), "--findings", str(tmp_path / "f.jsonl")]
    with pytest.raises(SystemExit, match="build the stage scene"):
        cli.main(argv)
    scene.build(d, False, cli.eyes_env(), stage=True)
    assert cli.main(argv) == 0


def test_stage_keeps_its_protections(monkeypatch):
    import argparse
    monkeypatch.setenv("ELF_EYES_ENV", "eyes-override-id")
    a = argparse.Namespace(places=None, root=["/nonexistent-real-root"], environment=None, since=None)
    cli.stage_profile(a)
    assert a.environment[0] == "eyes-override-id" and a.card_patterns is False and a.since == 6
    assert os.path.realpath(a.places) == os.path.realpath(ROOT / "elf" / "places_stage.json")
    other = argparse.Namespace(places=str(ROOT / "elf" / "places.json"), root=["/x"], environment=None, since=None)
    with pytest.raises(SystemExit, match="drop --places"):
        cli.stage_profile(other)


def test_holiday_off_refuses_a_partial_scan(tmp_path):
    d = build(tmp_path)
    p = subprocess.run([sys.executable, "-I", str(ROOT / "elf" / "cli.py"), "scan", "--root", str(d / "home"),
                        "--holiday", "off", "--cap", "64", "--findings", str(tmp_path / "f.jsonl")],
                       capture_output=True, timeout=120)  # every file and the git history are capped
    assert p.returncode == 65 and b"INCOMPLETE" in p.stderr and not p.stdout.strip()
