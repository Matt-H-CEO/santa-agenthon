"""The Mouth (Krampus): one Grok call per naughty list, nothing else leaves the machine.

  python -m mouth.mouth --sheet <file> --run-dir <dir> --mode live|cached

Before a live call it (1) stops on any hash mismatch (Gate, Elf, Fingerprinter, hook, envelope: the
pins are in the elf-mouth Environment), (2) checks every token of the sheet against vocab.json, and
(3) sends the Gate's bytes unchanged as the input. Every answer is validated locally (schema, then
meaning); a bad answer is a missed draft, never an error that skips the loop.
Responses API only: client.responses.create, grok-4.7, effort low, store=false, strict json_schema.
live needs XAI_API_KEY (run under `op run --environment <elf-mouth>`). cached replays by request hash;
a miss exits 3 (SKIP), never PASS.
"""
import argparse
import functools
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import vocab  # noqa: E402
from vocab import schema_check  # noqa: E402

ENVELOPE = ROOT / "mouth" / "envelope.json"
CACHE = ROOT / "court_record" / "cache"
SKIP = 3
# pin name in elf-mouth -> where the pinned thing lives (the Gate is whatever vocab.gate_command() runs: see gate_path(); the rest are folders)
PINS = {"ENVELOPE_SHA256": "mouth/envelope.json", "ELF_SHA256": "elf", "FP_SHA256": "elf/fingerprint",
        "HOOK_SHA256": "bailiff/hooks", "GATE_SHA256": None}
SKIP_DIRS = {"__pycache__", "tests", ".venv", ".pytest_cache"}
JUNK = {".DS_Store"}


class Abort(Exception):
    """Stop the run. The redraft loop re-raises every Abort; any other error is only a missed draft."""


class Refuse(Abort):
    """The Mouth won't call Grok. The reason is printed; the exit is non-zero."""


class Skip(Abort):
    """cached mode and no cached answer for this exact request: SKIP, never PASS."""


CALL_TIMEOUT_S = 90   # one attempt; the SDK's own silent retries are off (max_retries=0) so every attempt is timed on screen
CALL_ATTEMPTS = 3     # the same 3 attempts the SDK made by default, now visible

def hash_path(p: Path) -> str:
    """SHA-256 of a file, or of a folder's files (sorted names + bytes, no caches or tests)."""
    if p.is_file():
        return hashlib.sha256(p.read_bytes()).hexdigest()
    def keep(q: Path) -> bool:
        return q.is_file() and not (SKIP_DIRS & set(q.relative_to(p).parts)) and q.suffix not in {".pyc", ".swp"} and q.name not in JUNK
    h = hashlib.sha256()
    for f in sorted(filter(keep, p.rglob("*"))):
        h.update(f.relative_to(p).as_posix().encode() + b"\0" + hashlib.sha256(f.read_bytes()).digest())
    return h.hexdigest()


def gate_path() -> Path:
    """The file that actually runs as the Gate: the same resolution as `vocab.gate_command()` (ELF_GATE, else the committed Lean
    binary on macOS arm64, else the stub), so GATE_SHA256 pins what ./trial and the Bailiff run. Its own hash check fails closed."""
    try:
        return Path(vocab.gate_command()[0][-1])          # the file the argv ends in: the binary, or the .py script after python -I
    except (vocab.GateHashMismatch, OSError, IndexError) as e:      # a tampered binary, or a missing or empty .sha256 sidecar
        raise Refuse(f"the Gate can't be verified: {type(e).__name__}: {e}") from e


def check_pins(pins=os.environ, require: bool = True) -> dict:
    """Compare each pinned program with its expected hash. Missing pin while `require`: refuse (fail closed).
    `pins` supplies the pin values only; which Gate is hashed comes from the process environment (ELF_GATE), as for vocab.gate_command().
    With require=False (ELF_REQUIRE_PINS=0, dev) a Gate that can't be verified is reported, not refused."""
    report = {}
    for name, rel in PINS.items():
        try:
            path = gate_path() if rel is None else ROOT / rel
        except Refuse:
            if require:
                raise
            report[name] = "unverifiable"
            continue
        want = pins.get(name)
        if not path.exists():
            if require:
                raise Refuse(f"{name}: {path} is missing")
            report[name] = "absent"          # dev mode only: reported, never silently OK
            continue
        got = hash_path(path)
        if not want:
            if require:
                raise Refuse(f"{name} is not pinned (set it in elf-mouth)")
            report[name] = "unpinned"
        elif want != got:
            raise Refuse(f"{name} mismatch: the program on disk ({got[:12]}) is not the pinned one ({want[:12]}); re-pin it in elf-mouth if the change is yours")
        else:
            report[name] = "ok"
    return report


def allowed_tokens(v: dict) -> set[str]:
    words = {w for k in ("place", "kind", "how", "band", "mode", "replay_result") for w in v[k]}
    return words | {"SHEET1", "LINE", "REPLAY", "END"} | {str(n) for n in range(1, v["limits"]["max_lines"] + 1)}


TOO_LONG = "longer than"            # schema_check's error text for a field over its maxLength
SAYS_CHARGE = "says charge"         # our error text for a spoken field containing "charge": people hear "mischief" and "the naughty list"
RETRY_ON = (TOO_LONG, SAYS_CHARGE)  # answers whose only faults are these are asked again
LENGTH_RETRIES = 2                # a live answer whose only fault is a spoken field over its cap is asked again, up to twice
SPOKEN = ("story", "roast")      # the fields Krampus says aloud


def response_schema(env: dict | None = None, v: dict | None = None) -> dict:
    """Grok's answer schema: the contract's (generated from vocab.json) plus the Mouth's own cap on what is spoken.
    The cap lives in the pinned envelope, not in vocab.json, so it never changes the Gate's vocabulary."""
    env = env or json.loads(ENVELOPE.read_text())
    schema = vocab.grok_schema(v)
    for key in SPOKEN:
        schema["properties"][key]["maxLength"] = env["spoken_max_chars"]
    return schema


@functools.cache
def _schema_is_fresh() -> bool:
    return vocab.SCHEMA_PATH.read_text() == vocab.schema_text()      # can't change within a run


def build_request(sheet: str) -> dict:
    env, v = json.loads(ENVELOPE.read_text()), vocab.load()
    schema = response_schema(env, v)
    if not _schema_is_fresh():
        raise Refuse("vocab/grok_schema.json is stale (run scripts/gen-vocab)")
    lines = sheet.split("\n")
    if not sheet.startswith("SHEET1 ") or lines[-2:] != ["END", ""]:
        raise Refuse("not a charge sheet (must start SHEET1 and end END)")
    ok = allowed_tokens(v)
    bad = [t for t in sheet.split() if t not in ok]
    if bad:
        raise Refuse(f"{len(bad)} token(s) outside the vocabulary")
    if not re.fullmatch(r"[A-Z0-9_]+( [A-Z0-9_]+)*(\n[A-Z0-9_]+( [A-Z0-9_]+)*)*\n", sheet):
        raise Refuse("sheet is not plain single-spaced ASCII words")
    return {
        "model": env["model"],
        "input": [{"role": "system", "content": env["instructions"]}, {"role": "user", "content": sheet}],
        "reasoning": env["reasoning"],
        "store": env["store"],
        "text": {"format": {"type": "json_schema", "name": env["schema_name"], "schema": schema, "strict": True}},
    }


def spoken_fault(error: str) -> bool:
    """An error on story or roast that asking again can fix: too long, or says "charge"."""
    return error.removeprefix("$.").startswith(SPOKEN) and any(k in error for k in RETRY_ON)


def validate_answer(text: str, sheet: str, schema: dict | None = None) -> tuple[dict | None, list[str]]:
    """Schema first, then meaning. Grok's words only ever choose from fixed lists, so there is nothing to compile."""
    try:
        answer = json.loads(text)
    except ValueError:
        return None, ["not JSON"]
    schema = schema or response_schema()
    errs = schema_check.errors(answer, schema)
    if errs:
        return None, errs[:5]
    for key in SPOKEN:
        if "charge" in answer[key].lower():            # any case, any word containing it (charge, charged, discharge): deliberate and simple
            errs.append(f"{key}: {SAYS_CHARGE}")
    n = sheet.count("\nLINE ")                       # cross-field rules the schema can't express (VOCAB 5, 8)
    for key in ("charges", "rules"):
        for item in answer[key]:
            if item["id"] > n:
                errs.append(f"{key}: id {item['id']} is not a line of this sheet")
    ids = [c["id"] for c in answer["charges"]]
    if len(ids) != len(set(ids)):
        errs.append("charges: duplicate ids")
    for r in answer["rules"]:
        if r["action"] == "DENY_READ" and (r["pattern"] != "NONE" or r["place"] == "NONE"):
            errs.append(f"rule {r['id']}: DENY_READ takes a place and pattern NONE")
        if r["action"] == "DENY_BASH" and r["place"] != "NONE":
            errs.append(f"rule {r['id']}: DENY_BASH takes place NONE")
    return (None, errs) if errs else (answer, [])


def ask(sheet: str, run_dir: Path, mode: str, require_pins: bool = True) -> dict:
    """One call. Returns {source, request_sha256, cost_in_usd_ticks, answer|None, errors}. Saves request-N/response-N.
    A live call checks the pins first, here, so every caller (CLI, redraft) gets the check."""
    request = build_request(sheet)
    if mode == "live":
        check_pins(require=require_pins)
    key = hashlib.sha256(json.dumps(request, sort_keys=True).encode()).hexdigest()
    for _ in range(1 + (LENGTH_RETRIES if mode == "live" else 0)):
        r = _call(request, key, sheet, run_dir, mode)
        if not r["errors"] or not all(spoken_fault(e) for e in r["errors"]):
            break                                    # retry only when the sole faults are spoken-field ones (too long, or says charge)
    return r


def _call(request: dict, key: str, sheet: str, run_dir: Path, mode: str) -> dict:
    cached, cost = CACHE / f"{key}.json", None
    if mode == "cached":
        if not cached.exists():
            return {"source": "SKIP", "request_sha256": key[:12], "answer": None, "errors": ["no cached answer for this exact request"]}
        text, source = cached.read_text(), "CACHED"
    else:
        from openai import OpenAI
        if not os.environ.get("XAI_API_KEY"):
            raise Refuse("XAI_API_KEY is not set (run under op run --environment <elf-mouth>)")
        client = OpenAI(api_key=os.environ["XAI_API_KEY"], base_url="https://api.x.ai/v1", timeout=CALL_TIMEOUT_S, max_retries=0)
        resp = None
        for attempt in range(1, CALL_ATTEMPTS + 1):
            t0 = time.monotonic()
            try:
                resp = client.responses.create(**request)
            except Exception as e:                   # timeout, connection or server error: say so, then try again
                print(f"  Grok call {attempt} of {CALL_ATTEMPTS} failed after {time.monotonic() - t0:.1f} s ({type(e).__name__})",
                      file=sys.stderr, flush=True)
                if attempt == CALL_ATTEMPTS:
                    raise
                continue
            print(f"  Grok answered in {time.monotonic() - t0:.1f} s", file=sys.stderr, flush=True)
            break
        text, source = resp.output_text, "LIVE"
        cost = getattr(getattr(resp, "usage", None), "cost_in_usd_ticks", None)
    run_dir.mkdir(parents=True, exist_ok=True)
    n = len(list(run_dir.glob("request-*.json"))) + 1
    (run_dir / f"request-{n}.json").write_text(json.dumps(request, indent=1) + "\n")
    (run_dir / f"response-{n}.json").write_text(text + "\n")
    answer, errs = validate_answer(text, sheet, request["text"]["format"]["schema"])
    if source == "CACHED" and errs:                  # saved under older rules (e.g. before the "charge" check): re-record it, never replay it
        return {"source": "SKIP", "request_sha256": key[:12], "answer": None, "errors": [f"cached answer no longer passes validation: {errs[0]}"]}
    if source == "LIVE" and not errs:               # only good answers are cached and replayed later
        CACHE.mkdir(parents=True, exist_ok=True)
        cached.write_text(text)
    return {"source": source, "request_sha256": key[:12], "cost_in_usd_ticks": cost, "n": n, "answer": answer, "errors": errs}


def main(argv: list[str] | None = None, require_pins: bool | None = None) -> None:
    """CLI. ELF_REQUIRE_PINS=0 is the dev bypass for live calls; it must be unset by the freeze."""
    if require_pins is None:
        require_pins = os.environ.get("ELF_REQUIRE_PINS") != "0"
    ap = argparse.ArgumentParser()
    ap.add_argument("--sheet", required=True)
    ap.add_argument("--run-dir", required=True, type=Path)
    ap.add_argument("--mode", choices=["live", "cached"], required=True)
    a = ap.parse_args(argv)
    try:
        r = ask(Path(a.sheet).read_text(), a.run_dir, a.mode, require_pins)
    except OSError as e:
        sys.exit(f"mouth: cannot read the sheet: {type(e).__name__}")
    except Refuse as e:
        sys.exit(f"mouth: refusing: {e}")
    if r["source"] == "SKIP":
        print(json.dumps({"source": "SKIP", "reason": r["errors"][0] + "; run make smoke LIVE=1"}))
        sys.exit(SKIP)
    if r["errors"]:
        print(json.dumps({"source": r["source"], "invalid": r["errors"]}))
        sys.exit(65)
    print(json.dumps({"source": r["source"], "request_sha256": r["request_sha256"],
                      "cost_in_usd_ticks": r["cost_in_usd_ticks"], **r["answer"]}))


if __name__ == "__main__":
    main()
