"""The contract, as data. Every component reads words from here; nobody hard-codes them (docs/VOCAB.md)."""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VOCAB_PATH = ROOT / "vocab.json"
SCHEMA_PATH = ROOT / "grok_schema.json"


def load() -> dict:
    return json.loads(VOCAB_PATH.read_text())


GATE_BINARY = ROOT.parent / "gate" / "bin" / "gate-darwin-arm64"


class GateHashMismatch(RuntimeError):
    """The committed Lean Gate binary differs from its pinned SHA-256: refuse, never fall back silently."""


def gate_command() -> tuple[list[str], str]:
    """argv prefix for the Gate and its label (LEAN, STUB or PY).

    ELF_GATE wins if set. Otherwise, on macOS arm64, the committed Lean binary, checked against
    gate/bin/gate-darwin-arm64.sha256 (a mismatch raises GateHashMismatch: fail closed). Elsewhere,
    The Python stub, labelled STUB. Default switched to the Lean binary at 13:18.
    """
    import os
    import platform
    import sys
    path = os.environ.get("ELF_GATE")
    if path is None and sys.platform == "darwin" and platform.machine() == "arm64" and GATE_BINARY.exists():
        want = (GATE_BINARY.parent / (GATE_BINARY.name + ".sha256")).read_text().split()[0]
        have = hashlib.sha256(GATE_BINARY.read_bytes()).hexdigest()
        if have != want:
            raise GateHashMismatch(f"gate binary sha256 {have[:12]} != pinned {want[:12]}")
        return [str(GATE_BINARY)], "LEAN"
    path = path or str(ROOT.parent / "gate" / "stub.py")
    if path.endswith(".py"):
        return [sys.executable, "-I", path], ("STUB" if path.endswith("stub.py") else "PY")
    return [path], "LEAN"


def vocab_id() -> str:
    """First 12 hex of SHA-256 of vocab.json: the ELF1 stream header's version tag."""
    return hashlib.sha256(VOCAB_PATH.read_bytes()).hexdigest()[:12]


def band_for(clear: int, masked: int, v: dict | None = None) -> str | None:
    """Band of one line. MASKED only when every copy was masked; otherwise count CLEAR copies only."""
    v = v or load()
    if clear == 0:
        return "MASKED" if masked > 0 else None
    for t in v["band_thresholds"]:
        if clear >= t["min"] and (t["max"] is None or clear <= t["max"]):
            return t["band"]
    raise ValueError("no band for count")


def grok_schema(v: dict | None = None) -> dict:
    """Grok's answer schema, generated from vocab.json (A7). Never edit grok_schema.json by hand."""
    v = v or load()
    n = v["limits"]["max_lines"]
    line_ids = list(range(1, n + 1))
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["charges", "story", "rules", "roast"],
        "properties": {
            "charges": {
                "type": "array", "maxItems": n,
                "items": {"type": "object", "additionalProperties": False, "required": ["id", "demand"],
                          "properties": {"id": {"type": "integer", "enum": line_ids},
                                         "demand": {"type": "string", "enum": v["standing"]}}},
            },
            "story": {"type": "string"},
            "rules": {
                "type": "array", "maxItems": n,
                "items": {"type": "object", "additionalProperties": False,
                          "required": ["id", "action", "pattern", "place"],
                          "properties": {"id": {"type": "integer", "enum": line_ids},
                                         "action": {"type": "string", "enum": v["rule_action"]},
                                         "pattern": {"type": "string", "enum": [p["id"] for p in v["patterns"]] + ["NONE"]},
                                         "place": {"type": "string", "enum": v["place"] + ["NONE"]}}},
            },
            "roast": {"type": "string"},
        },
    }


def schema_text(v: dict | None = None) -> str:
    return json.dumps(grok_schema(v), indent=2, sort_keys=True) + "\n"
