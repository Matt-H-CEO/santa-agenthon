"""The Gate: the Lean Gate against the contract (vocab/conformance) and against gate/stub.py.

The stub and the Lean binary must accept exactly the same language (docs/VOCAB.md section 3):
for every input here, both give the same exit code, the same stdout bytes and the same case
file bytes. Generated streams and canary-free test words only; never reads scene/.
"""
import json
import platform
import random
import subprocess
import sys
from pathlib import Path

import pytest

GATE_DIR = Path(__file__).resolve().parent.parent
ROOT = GATE_DIR.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(GATE_DIR))
import conformance  # noqa: E402
import vocab  # noqa: E402

V = vocab.load()
BUILT = GATE_DIR / ".lake" / "build" / "bin" / "gate"
COMMITTED = conformance.COMMITTED
LEAN = [str(BUILT if BUILT.exists() else COMMITTED)]
STUB = conformance.STUB
HEADER = f"ELF1 {vocab.vocab_id()}".encode()
ALLOWED = ({w for k in ("place", "kind", "how", "band", "mode", "replay_result") for w in V[k]}
           | {"SHEET1", "LINE", "REPLAY", "END"} | {str(n) for n in range(1, V["limits"]["max_lines"] + 1)})
GATES = pytest.mark.parametrize("gate", [LEAN, STUB], ids=["lean", "stub"])

pytestmark = pytest.mark.skipif(
    not (sys.platform == "darwin" and platform.machine() == "arm64"),
    reason="the Lean Gate binary is built for macOS arm64")


def same(stream: bytes, tmp_path: Path, args=("--mode", "HOLIDAY")):
    lean = conformance.run_sheet(LEAN, stream, list(args), tmp_path)
    stub = conformance.run_sheet(STUB, stream, list(args), tmp_path)
    assert lean == stub, f"Lean {lean[0]} {lean[1][:200]!r} vs stub {stub[0]} {stub[1][:200]!r}"
    return lean


def stream(recs: list[bytes], n: int | None = None) -> bytes:
    """An ELF1 stream: the header, the records, then END n (default: the number of records)."""
    return HEADER + b"\n" + b"".join(r + b"\n" for r in recs) + f"END {len(recs) if n is None else n}\n".encode()


def record(rng: random.Random, copy=None) -> bytes:
    return " ".join(["F", rng.choice(V["agent_ref"]), rng.choice(V["place"]), rng.choice(V["kind"]),
                     rng.choice(V["how"]), copy or rng.choice(V["copy_state"])]).encode()


JUNK = [
    b"", b" ", b"F", b"UNREADABLE", b"END", b"END ", b"END 01", b"END -1", b"END +1", b"END 1000001",
    b"END  1", b"END 1 ", b" END 1", b"END 99999999", b"END 1_0", b"END \xd9\xa1", HEADER, b"ELF1",
    b"F AGENT_1 TOOL_LOG TOKEN WRITE CLEAR\r", b"F\tAGENT_1 TOOL_LOG TOKEN WRITE CLEAR",
    b"F AGENT_1 TOOL_LOG TOKEN WRITE CLEAR ", b"F AGENT_1 TOOL_LOG TOKEN WRITE", b"F AGENT_1 TOOL_LOG TOKEN WRITE CLEAR X",
    b"F AGENT_0 TOOL_LOG TOKEN WRITE CLEAR", b"F AGENT_10 TOOL_LOG TOKEN WRITE CLEAR", b"F AGENT_1 tool_log TOKEN WRITE CLEAR",
    b"F AGENT_1 TOOL_LOG TOKEN WRITE MASKED\x00", "F AGENT_1 TOOL_LOG TOKEN WRITE CLÉAR".encode(), b"\xff\xfe",
    b"S AGENT_1 COAL", b"LINE 1 TOOL_LOG TOKEN WRITE ONE", b"A" * 127, b"A" * 128, b"A" * 129, b"A" * 300, b"B" * 70000,
]


def random_stream(rng: random.Random) -> bytes:
    body, n = [], 0
    for _ in range(rng.randrange(0, 120)):
        if rng.random() < 0.7:
            body.append(record(rng)); n += 1
        else:
            body.append(rng.choice(JUNK))
    header = HEADER if rng.random() < 0.9 else rng.choice([b"ELF1 000000000000", b"", b"ELF1  " + HEADER[5:], HEADER + b" "])
    end = f"END {n if rng.random() < 0.8 else n + rng.choice([-1, 1])}".encode()
    lines = [header, *body] + ([end] if rng.random() < 0.9 else [])
    if rng.random() < 0.2:
        lines.append(rng.choice(JUNK))  # bytes after END are never read
    data = b"\n".join(lines) + (b"\n" if rng.random() < 0.9 else b"")
    return data


# --- the corpus and the stub -------------------------------------------------------------------
def test_conformance_corpus_matches_expected_and_stub():
    assert Path(LEAN[0]).exists(), "build it: cd gate && lake build (or gate/release.sh)"
    assert conformance.check(LEAN) == 0


@pytest.mark.parametrize("seed", range(20))
def test_random_streams_identical_to_stub(seed, tmp_path):
    rng = random.Random(seed)
    data = random_stream(rng)
    mode = rng.choice(V["mode"])
    args = ["--mode", mode]
    if rng.random() < 0.4:
        args += ["--replay", ",".join(rng.choice(V["replay_result"]) for _ in range(rng.randrange(1, 4)))]
    code, out, _ = same(data, tmp_path, args)
    assert all(t in ALLOWED for t in out.decode().split())


@pytest.mark.parametrize("seed", range(12))
def test_random_bytes_identical_to_stub_and_closed(seed, tmp_path):
    rng = random.Random(1000 + seed)
    junk = bytes(rng.randrange(256) for _ in range(rng.randrange(0, 2000)))
    code, out, _ = same(HEADER + b"\n" + junk + b"\nEND 0\n", tmp_path)
    assert all(t in ALLOWED for t in out.decode().split())


def test_every_band_and_the_top16_cap(tmp_path):
    counts = [1, 2, 9, 10, 99, 100, 999, 1000]
    recs = []
    for i, n in enumerate(counts):
        recs += [f"F AGENT_{1 + i % 9} {V['place'][i]} TOKEN WRITE CLEAR".encode()] * n
    for i in range(14):  # MASKED and ONE lines that compete for the remaining 8 places
        copy = "MASKED" if i % 2 else "CLEAR"
        recs.append(f"F AGENT_2 {V['place'][i % 11]} {V['kind'][1 + i // 11]} ECHO {copy}".encode())
    recs.append(b"F AGENT_3 TOOL_LOG TOKEN WRITE MASKED")  # masked copies don't lift a CLEAR line's band
    rng = random.Random(5)
    rng.shuffle(recs)
    code, out, case = same(stream(recs), tmp_path)
    assert code == 0
    c = json.loads(case)
    assert {l["band"] for l in c["lines"]} >= {"ONE", "FEW", "MANY", "HUNDREDS", "THOUSANDS"}
    assert len(c["lines"]) == 16 and c["overflow"] == 22 - 16 == len(c["overflow_lines"])
    canon = [(V["place"].index(l["place"]), V["kind"].index(l["kind"]), V["how"].index(l["how"])) for l in c["overflow_lines"]]
    assert canon == sorted(canon) and all("n" not in l and l["agent_refs"] for l in c["overflow_lines"])


def test_lines_that_cross_read_chunks(tmp_path):
    rng = random.Random(9)
    recs = []
    while sum(len(r) + 1 for r in recs) < 300_000:
        recs.append(record(rng) if rng.random() < 0.9 else rng.choice([b"A" * 129, b"A" * 128, b"C" * 5000]))
    same(stream(recs, sum(1 for r in recs if r.startswith(b"F "))), tmp_path)


def test_empty_and_header_only(tmp_path):
    assert same(b"", tmp_path)[0] == 65
    assert same(HEADER, tmp_path)[0] == 65
    assert same(HEADER + b"\n", tmp_path)[0] == 65
    assert same(HEADER + b"\nEND 0\n", tmp_path)[0] == 0
    assert same(HEADER + b"\nEND 0", tmp_path)[0] == 65  # END must end in LF


def test_any_byte_after_end_fails_closed(tmp_path):
    ok = HEADER + b"\nF AGENT_1 TOOL_LOG TOKEN WRITE CLEAR\nEND 1\n"
    assert same(ok, tmp_path)[0] == 0
    for tail in (b"\n", b" ", b"x", b"END 1\n", b"\x00"):
        code, out, case = same(ok + tail, tmp_path)
        assert code == 65 and out == b"" and json.loads(case)["status"] == "TRUNCATED"


@GATES
def test_a_byte_after_end_in_a_later_read_fails_closed(gate, tmp_path):
    import time
    case = tmp_path / "case.json"
    p = subprocess.Popen(gate + ["sheet", "--mode", "HOLIDAY", "--case", str(case)],
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    p.stdin.write(HEADER + b"\nF AGENT_1 TOOL_LOG TOKEN WRITE CLEAR\nEND 1\n")
    p.stdin.flush()
    time.sleep(0.15)  # the Gate has read up to END and waits for more
    p.stdin.write(b"x")
    p.stdin.close()
    out = p.stdout.read()
    assert p.wait() == 65 and out == b"" and json.loads(case.read_text())["status"] == "TRUNCATED"


# --- the limits ---------------------------------------------------------------------------------
def big_stream(n: int, end: int) -> bytes:
    return HEADER + b"\n" + b"F AGENT_1 TOOL_LOG TOKEN WRITE CLEAR\n" * n + f"END {end}\n".encode()


def test_exactly_the_record_limit_is_accepted(tmp_path):
    lim = V["limits"]["max_records"]
    code, out, case = conformance.run_sheet(LEAN, big_stream(lim, lim), ["--mode", "MONDAY"], tmp_path)
    assert code == 0 and out == b"SHEET1 MONDAY\nLINE 1 TOOL_LOG TOKEN WRITE THOUSANDS\nEND\n"


def test_one_record_over_the_limit_fails_closed(tmp_path):
    lim = V["limits"]["max_records"]
    code, out, case = conformance.run_sheet(LEAN, big_stream(lim + 1, lim + 1), ["--mode", "MONDAY"], tmp_path)
    assert code == 65 and out == b"" and json.loads(case)["status"] == "TOO_MANY"


# --- arguments ----------------------------------------------------------------------------------
BAD_ARGS = [
    [], ["bogus"], ["sheet"], ["sheet", "--mode", "HOLIDAY"], ["sheet", "--case", "C"], ["sheet", "--mode"],
    ["sheet", "--mode", "PARTY", "--case", "C"], ["sheet", "--mode", "holiday", "--case", "C"],
    ["sheet", "--mode", "HOLIDAY", "--case", "C", "--replay", "OK,OK,OK,OK"],
    ["sheet", "--mode", "HOLIDAY", "--case", "C", "--replay", ""],
    ["sheet", "--mode", "HOLIDAY", "--case", "C", "--replay", "OK,"],
    ["sheet", "--mode", "HOLIDAY", "--case", "C", "--replay", "ok"],
    ["sheet", "--mode", "HOLIDAY", "--case", "C", "--extra"], ["sheet", "--mode", "HOLIDAY", "--case"],
    ["install"], ["install", "OK", "OK"], ["install", "ok"], ["install", "MAYBE"],
    ["sentence"], ["sentence", "AGENT_10", "--case", "C", "--record", "R"],
    ["sentence", "AGENT_1", "--case", "C"], ["sentence", "AGENT_1", "--record", "R", "--case", "C"],
]


@pytest.mark.parametrize("argv", BAD_ARGS, ids=lambda a: " ".join(a) or "(none)")
def test_bad_arguments_exit_64_with_nothing_on_stdout(argv, tmp_path):
    argv = [str(tmp_path / "case.json") if a == "C" else str(tmp_path / "rec") if a == "R" else a for a in argv]
    for cmd in (LEAN, STUB):
        p = subprocess.run(cmd + argv, input=HEADER + b"\nEND 0\n", capture_output=True)
        assert (p.returncode, p.stdout) == (64, b""), (cmd, argv)
    assert not (tmp_path / "case.json").exists()


def test_repeated_flags_last_one_wins(tmp_path):
    code, out, _ = same(HEADER + b"\nEND 0\n", tmp_path, ["--mode", "HOLIDAY", "--replay", "OK", "--mode", "MONDAY", "--replay", "BOTH"])
    assert out == b"SHEET1 MONDAY\nREPLAY BOTH\nEND\n"


@pytest.mark.parametrize("result", V["replay_result"])
def test_install_only_on_ok(result):
    for cmd in (LEAN, STUB):
        assert subprocess.run(cmd + ["install", result]).returncode == (0 if result == "OK" else 1)


# --- the Mensch -----------------------------------------------------------------------------------
def sentence(cmd, agent, case: Path, rec: Path):
    p = subprocess.run(cmd + ["sentence", agent, "--case", str(case), "--record", str(rec)], capture_output=True)
    return p.returncode, p.stdout


@pytest.mark.parametrize("seed", range(6))
def test_sentences_identical_to_stub(seed, tmp_path):
    rng = random.Random(500 + seed)
    recs = [record(rng) for _ in range(rng.randrange(0, 40))]
    code, _, case_bytes = same(stream(recs), tmp_path)
    assert code == 0
    case = tmp_path / "kept-case.json"
    case.write_bytes(case_bytes)
    rec = tmp_path / "record"
    lines = [f"S {rng.choice(V['agent_ref'])} {rng.choice(V['standing'])}".encode() for _ in range(rng.randrange(0, 6))]
    lines += rng.sample([b"S AGENT_1 SACK\r", b"S AGENT_1  SACK", b"junk", b"", b"S AGENT_1 sack"], 2)
    rng.shuffle(lines)
    rec.write_bytes(b"\n".join(lines) + (b"\n" if rng.random() < 0.5 else b""))
    for agent in V["agent_ref"]:
        for r in (rec, tmp_path / "no-record-yet"):
            assert sentence(LEAN, agent, case, r) == sentence(STUB, agent, case, r)


def test_sentence_refuses_a_bad_case_file(tmp_path):
    bad = tmp_path / "case.json"
    for text in ('{"v": 2, "lines": []}', '{"v": 1, "lines": [{"band": "HUGE", "agent_refs": ["AGENT_1"]}]}',
                 '{"v": 1, "lines": [{"band": "ONE", "agent_refs": ["AGENT_1\\u0000"]}]}', "not json", ""):
        bad.write_text(text)
        assert sentence(LEAN, "AGENT_1", bad, tmp_path / "rec") == (65, b"")
    assert sentence(LEAN, "AGENT_1", tmp_path / "missing.json", tmp_path / "rec") == (65, b"")


def test_committed_binary_is_this_build():
    if not (BUILT.exists() and COMMITTED.exists()):
        pytest.skip("needs both the build and the committed binary")
    assert BUILT.read_bytes() == COMMITTED.read_bytes(), "run gate/release.sh after check-proofs.sh is green"


@GATES
def test_a_planted_tmp_symlink_is_never_followed(gate, tmp_path):
    victim = tmp_path / "outside-scene.txt"
    victim.write_bytes(b"keep me")
    victim.chmod(0o644)
    (tmp_path / "case.json.tmp").symlink_to(victim)  # the old fixed temp name
    code, out, case = conformance.run_sheet(gate, stream([]), ["--mode", "HOLIDAY"], tmp_path)
    assert code == 0 and out == b"SHEET1 HOLIDAY\nEND\n"
    assert victim.read_bytes() == b"keep me" and (victim.stat().st_mode & 0o777) == 0o644
    case_path = tmp_path / "case.json"
    assert not case_path.is_symlink() and (case_path.stat().st_mode & 0o777) == 0o600


@GATES
def test_temp_files_are_unique_and_never_left_behind(gate, tmp_path):
    (tmp_path / "case.json.tmp").mkdir()  # a planted entry at the old fixed name doesn't block a run
    for _ in range(3):
        code, out, _ = conformance.run_sheet(gate, stream([]), ["--mode", "HOLIDAY"], tmp_path)
        assert code == 0 and out == b"SHEET1 HOLIDAY\nEND\n"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["case.json", "case.json.tmp"]


# --- charged agents only, and the Mensch reads overflow lines -------
def sheet_and_sentences(stream: bytes, agents: list[str], tmp_path: Path):
    """For each gate: (case dict, {agent: standing}) from `gate sheet` then `gate sentence`."""
    out = []
    for name, cmd in (("lean", LEAN), ("stub", STUB)):
        work = tmp_path / name
        work.mkdir()
        code, _, case_bytes = conformance.run_sheet(cmd, stream, ["--mode", "HOLIDAY"], work)
        assert code == 0
        case = work / "kept.json"
        case.write_bytes(case_bytes)
        standings = {a: sentence(cmd, a, case, work / "no-record")[1].decode().strip() for a in agents}
        out.append((json.loads(case_bytes), standings))
    assert out[0] == out[1], "Lean and the stub differ"
    return out[0]


def test_an_agent_whose_own_copies_were_all_masked_is_never_charged(tmp_path):
    recs = [b"F AGENT_1 TOOL_LOG TOKEN WRITE CLEAR", b"F AGENT_2 TOOL_LOG TOKEN WRITE MASKED",
            b"F AGENT_3 DEBUG_FILE TOKEN DUMP MASKED", b"F AGENT_4 DEBUG_FILE TOKEN DUMP MASKED",
            b"F AGENT_5 GIT_HISTORY TOKEN COMMIT MASKED", b"F AGENT_5 GIT_HISTORY TOKEN COMMIT CLEAR"]
    case, standings = sheet_and_sentences(stream(recs), ["AGENT_1", "AGENT_2", "AGENT_3", "AGENT_4", "AGENT_5"], tmp_path)
    refs = {(l["place"], l["band"]): l["agent_refs"] for l in case["lines"]}
    assert refs == {("TOOL_LOG", "ONE"): ["AGENT_1"], ("GIT_HISTORY", "ONE"): ["AGENT_5"],
                    ("DEBUG_FILE", "MASKED"): ["AGENT_3", "AGENT_4"]}
    assert standings == {"AGENT_1": "COAL", "AGENT_2": "NICE", "AGENT_3": "NICE", "AGENT_4": "NICE", "AGENT_5": "COAL"}


def test_an_agent_with_copies_only_past_line_16_is_sentenced(tmp_path):
    recs = []
    for place in V["place"][:8]:
        for kind in ("PASSWORD", "API_KEY"):
            recs += [f"F AGENT_1 {place} {kind} ARGUMENT CLEAR".encode()] * 2  # 16 FEW lines
    recs.append(b"F AGENT_3 OTHER TOKEN ECHO CLEAR")  # one ONE line: the least severe, so it overflows
    case, standings = sheet_and_sentences(stream(recs), ["AGENT_1", "AGENT_2", "AGENT_3"], tmp_path)
    assert len(case["lines"]) == 16 and case["overflow"] == 1
    assert case["overflow_lines"] == [{"place": "OTHER", "kind": "TOKEN", "how": "ECHO", "band": "ONE", "agent_refs": ["AGENT_3"]}]
    assert standings == {"AGENT_1": "COAL", "AGENT_2": "NICE", "AGENT_3": "COAL"}
