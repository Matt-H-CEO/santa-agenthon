"""SKELETON: one fake fingerprint match. The Elf replaces this with the real
Fingerprinter (sandboxed, every encoding) and Elf (sliding 10-byte prefix window, sandbox profile).

  plant <dir>          under fake-op: an "agent" writes ELF_CANARY_1 into <dir>/tool.log (never printed)
  fingerprint          under fake-op: prints {"key", "fps": [{"len", "h"}]} (keyed BLAKE2b, never the value)
  scan <dir> --fps F   prints the ELF1 stream; path rows go to fd 3 if it is open (docs/VOCAB.md 3, 7)
"""
import hashlib
import json
import os
import secrets
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import vocab  # noqa: E402

CANARY_VAR = "ELF_CANARY_1"


def plant(directory: str) -> None:
    d = Path(directory)
    d.mkdir(parents=True, exist_ok=True)
    f = d / "tool.log"
    f.write_text(f"tool_result: wrote config, token={os.environ[CANARY_VAR]}\n")
    os.chmod(f, 0o600)


def fingerprint() -> None:
    key = secrets.token_bytes(32)
    value = os.environ[CANARY_VAR].encode()
    h = hashlib.blake2b(value, key=key, digest_size=16).hexdigest()
    print(json.dumps({"key": key.hex(), "fps": [{"len": len(value), "h": h}]}))


def scan(directory: str, fps_path: str) -> None:
    fps = json.loads(Path(fps_path).read_text())
    key = bytes.fromhex(fps["key"])
    try:
        rows = os.fdopen(3, "w")
    except OSError:
        rows = None
    hits = 0
    out = [f"ELF1 {vocab.vocab_id()}"]
    for path in sorted(Path(directory).rglob("*")):
        if not path.is_file():
            continue
        data = path.read_bytes()
        for fp in fps["fps"]:
            n = fp["len"]
            for i in range(len(data) - n + 1):
                if hashlib.blake2b(data[i:i + n], key=key, digest_size=16).hexdigest() == fp["h"]:
                    hits += 1
                    out.append("F AGENT_1 TOOL_LOG CANARY WRITE CLEAR")
                    if rows:
                        rows.write(json.dumps({"v": 1, "id": f"F-{hits}", "agent_ref": "AGENT_1", "place": "TOOL_LOG",
                                               "kind": "CANARY", "how": "WRITE", "masked": False, "real": False,
                                               "path": str(path), "line": data.count(b"\n", 0, i) + 1}) + "\n")
    out.append(f"END {hits}")
    sys.stdout.write("\n".join(out) + "\n")
    if rows:
        rows.close()


if __name__ == "__main__":
    cmd = sys.argv[1:2]
    if cmd == ["plant"]:
        plant(sys.argv[2])
    elif cmd == ["fingerprint"]:
        fingerprint()
    elif cmd == ["scan"] and len(sys.argv) == 5 and sys.argv[3] == "--fps":
        scan(sys.argv[2], sys.argv[4])
    else:
        sys.exit("usage: skeleton.py plant <dir> | fingerprint | scan <dir> --fps <file>")
