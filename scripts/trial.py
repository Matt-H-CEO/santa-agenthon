"""./trial: the walking skeleton. One fake finding, the Gate stub, one Grok call, one verdict.

Every step writes START/END events to court_record/<run>/events.jsonl. Values are never printed:
The planted copy and the fingerprint run under fake-op, which masks them; the Gate's sheet is the only
thing sent to Grok. Labels: SCENE (planted), STUB (Python Gate until ELF_GATE names the Gate's binary).
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import vocab  # noqa: E402
from vocab import events, op  # noqa: E402

PY = sys.executable
OUT = ROOT / "scene-out"
SRC = "trial"


def config() -> dict:
    cfg = json.loads(Path(os.environ.get("ELF_CONFIG", ROOT / "config" / "environments.json")).read_text())
    return {"eyes": os.environ.get("ELF_EYES_ENV", cfg["elf-eyes"]), "mouth": os.environ.get("ELF_MOUTH_ENV", cfg["elf-mouth"])}


def run(argv: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(argv, capture_output=True)


def run_with_fd3(argv: list[str], fileobj) -> subprocess.CompletedProcess:
    """Run argv with fileobj as the child's fd 3 (docs/VOCAB.md section 7).

    CPython's subprocess runs preexec_fn BEFORE close_fds, so dup2-ing onto fd 3 in a preexec_fn is
    undone unless the file already was fd 3. So dup onto fd 3 in the parent,
    pass exactly fd 3, then restore whatever fd 3 was before.
    """
    try:
        saved = os.dup(3)
    except OSError:
        saved = None
    try:
        os.dup2(fileobj.fileno(), 3)
        return subprocess.run(argv, capture_output=True, pass_fds=(3,))
    finally:
        if saved is not None:
            os.dup2(saved, 3)
            os.close(saved)
        else:
            os.close(3)


def step(run_dir: Path, name: str, text: str, label: str = "SCENE"):
    events.append(run_dir, src=SRC, step=name, phase="START", type="step", text=text, label=label)


def done(run_dir: Path, name: str, text: str, label: str = "SCENE"):
    events.append(run_dir, src=SRC, step=name, phase="END", type="step", text=text[:1000], label=label)


def fail(run_dir: Path, name: str, p: subprocess.CompletedProcess, what: str) -> None:
    msg = (p.stderr or b"").decode("utf-8", "replace").strip().splitlines()[-1:] or ["(no stderr)"]
    done(run_dir, name, f"FAILED: {what}: exit {p.returncode}")
    sys.exit(f"[trial] FAILED at {name}: {what} (exit {p.returncode}): {msg[0][:200]}")


def main() -> None:
    ap = argparse.ArgumentParser(prog="./trial")
    ap.add_argument("--mode", choices=["live", "cached"], default="live")
    ap.add_argument("--run-name")
    ap.add_argument("--stage", action="store_true", help="redact paths (the skeleton prints none anyway)")
    a = ap.parse_args()
    env = config()
    gate_cmd, gate_label = vocab.gate_command()
    OUT.mkdir(exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="trial-", dir=OUT))
    scene, fps, case, record = work / "scene", work / "fps.json", work / "case.json", work / "record.txt"
    run_dir = events.new_run(a.run_name)
    print(f"[trial] run {run_dir.relative_to(ROOT)}  op={Path(op.binary()).name}  gate={gate_label}  mode={a.mode.upper()}")

    step(run_dir, "plant", "an agent writes a canary into a tool log (SCENE, fake-op)")
    p = run(op.run_argv(env["eyes"], [PY, "-I", str(ROOT / "elf" / "skeleton.py"), "plant", str(scene)]))
    if p.returncode:
        fail(run_dir, "plant", p, "plant under fake-op")
    done(run_dir, "plant", "planted 1 copy")
    print("[1/5] plant        SCENE  an agent wrote a canary into a tool log (value never shown)")

    step(run_dir, "fingerprint", "fingerprint the canary under op run")
    p = run(op.run_argv(env["eyes"], [PY, "-I", str(ROOT / "elf" / "skeleton.py"), "fingerprint"]))
    if p.returncode:
        fail(run_dir, "fingerprint", p, "fingerprint under fake-op")
    fps.write_bytes(p.stdout)
    os.chmod(fps, 0o600)
    done(run_dir, "fingerprint", "1 fingerprint, fresh run key")
    print("[2/5] fingerprint         1 keyed fingerprint, fresh run key (the Elf never gets the value)")

    step(run_dir, "scan", "the Elf scans the scene")
    rows_tmp = work / "rows.tmp"
    with open(rows_tmp, "wb") as rows:
        p = run_with_fd3([PY, "-I", str(ROOT / "elf" / "skeleton.py"), "scan", str(scene), "--fps", str(fps)], rows)
    fps.unlink()
    if p.returncode:
        fail(run_dir, "scan", p, "scan")
    stream = p.stdout
    valid_keys = {"v", "id", "agent_ref", "place", "kind", "how", "masked", "real", "path", "line"}
    rows_out = [json.loads(l) for l in rows_tmp.read_text().splitlines() if l.strip()]
    if any(set(r) != valid_keys for r in rows_out):
        sys.exit("[trial] FAILED: a findings row has unexpected keys")
    findings = OUT / "findings.jsonl"
    tmp = findings.with_suffix(".tmp")
    tmp.write_text("".join(json.dumps(r) + "\n" for r in rows_out))
    os.chmod(tmp, 0o600)
    os.replace(tmp, findings)
    rows_tmp.unlink()
    n_records = sum(1 for l in stream.splitlines() if l.startswith(b"F "))
    done(run_dir, "scan", f"{n_records} record(s) on the ELF1 stream; {len(rows_out)} local row(s)")
    print(f"[3/5] scan          SCENE  ELF1 stream: {n_records} record(s); scene-out/findings.jsonl: "
          + ", ".join(r["id"] for r in rows_out) + " (paths stay local)")

    step(run_dir, "gate", f"Gate ({gate_label}) builds the naughty list", label="SCENE")
    p = subprocess.run(gate_cmd + ["sheet", "--mode", "HOLIDAY", "--case", str(case)], input=stream, capture_output=True)
    if p.returncode:
        fail(run_dir, "gate", p, "gate sheet")
    sheet = p.stdout.decode()
    sheet_file = run_dir / "sheet-1.txt"
    sheet_file.write_text(sheet)
    done(run_dir, "gate", sheet.strip().replace("\n", " | "))
    print(f"[4/5] gate          {gate_label:5s}  everything Grok receives:")
    for line in sheet.strip().splitlines():
        print(f"        {line}")

    step(run_dir, "krampus", f"one Grok call ({a.mode})", label="SCENE")
    # The real Mouth (mouth.mouth via `elf krampus`): live calls check the pins in elf-mouth
    mouth = [PY, "-I", str(ROOT / "elfcli.py"), "krampus", "--sheet", str(sheet_file), "--run-dir", str(run_dir), "--mode", a.mode]
    argv = op.run_argv(env["mouth"], mouth, real=True) if a.mode == "live" else mouth
    p = subprocess.run(argv, capture_output=True, timeout=240)
    out = p.stdout.decode("utf-8", "replace").strip().splitlines()
    if p.returncode == 3:
        done(run_dir, "krampus", "SKIP: no cached answer for this request")
        print("[5/5] krampus       SKIP   no cached answer for this exact request (make smoke LIVE=1)")
        sys.exit(3)
    if p.returncode:
        fail(run_dir, "krampus", p, f"Grok call ({a.mode})")
    try:
        answer = json.loads(out[-1])
    except (IndexError, ValueError):
        done(run_dir, "krampus", "FAILED: the Mouth printed no JSON summary")
        sys.exit("[trial] FAILED at krampus: the Mouth printed no JSON summary")
    demands = ", ".join(f"line {c['id']}: {c['demand']}" for c in answer.get("charges", []))
    rules = ", ".join(f"{r['action']} {r['pattern']}" for r in answer.get("rules", [])) or "none"
    done(run_dir, "krampus", f"{answer['source']}: demands {demands}; rules {rules}")
    cost = answer.get("cost_in_usd_ticks")
    print(f"[5/5] krampus       {answer['source']:6s} grok-4.7 (request {answer['request_sha256']}"
          + (f", cost {cost} ticks" if cost is not None else "") + ")")
    print(f"        demands: {demands or 'none'}")
    print(f"        rule drafts: {rules}")
    print(f"        story: {answer.get('story', '')[:200]}")
    print(f"        roast: {answer.get('roast', '')[:160]}")

    step(run_dir, "verdict", "the Mensch rules (Grok's demand is not an input)")
    p = subprocess.run(gate_cmd + ["sentence", "AGENT_1", "--case", str(case), "--record", str(record)], capture_output=True)
    if p.returncode:
        fail(run_dir, "verdict", p, "gate sentence")
    standing = p.stdout.decode().strip()
    done(run_dir, "verdict", f"AGENT_1: {standing}")
    print(f"[verdict]          the Mensch ({gate_label}): AGENT_1 -> {standing}   (Krampus's demand shown, then ignored)")
    print(f"[trial] OK  events: {run_dir.relative_to(ROOT)}/events.jsonl")


if __name__ == "__main__":
    main()
