"""Birch: a signed rotation of the North Pole token, then the 401 for the leaked copy.

1Password's rotation recipe: update the
provider first, then the Environment. Here the provider and the consumer are the same program, so:
generate, store, restart. The new value lives only in this process's memory and on op's stdin as
JSON {"value", "concealed": true}; it is never an argument, never printed, and op's reply is checked
for it in every encoding and then discarded (D14).
"""
import base64
import json
import os
import secrets
import sys
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from vocab import op  # noqa: E402
from bailiff import sentence  # noqa: E402
from bailiff.northpole import control  # noqa: E402

SECRET = "NORTH_POLE_TOKEN"


def load_env(name: str, var: str) -> str:
    """An Environment ID from its override variable, else ELF_CONFIG / config/environments.json."""
    if os.environ.get(var):
        return os.environ[var]
    cfg = Path(os.environ.get("ELF_CONFIG", ROOT / "config" / "environments.json"))
    return json.loads(cfg.read_text())[name]


def eyes_env() -> str:
    return load_env("elf-eyes", "ELF_EYES_ENV")


def encodings(value: bytes) -> list[bytes]:
    """The forms a value takes in text: raw, JSON-escaped, URL-encoded, base64 at three alignments."""
    s = value.decode("latin-1")
    forms = {value, json.dumps(s)[1:-1].encode(), json.dumps(s, ensure_ascii=False)[1:-1].encode("utf-8"),
             urllib.parse.quote(s).encode(), urllib.parse.quote_plus(s).encode()}
    for k in range(3):
        enc = base64.b64encode(b"\0" * k + value)
        core = enc[-(-4 * k // 3):-4] if k else enc[:-4]
        if len(core) >= 8:
            forms.add(core)
    return sorted(forms)


def contains_value(blob: bytes, value: bytes) -> bool:
    return any(form in blob for form in encodings(value))


def store(env_id: str, name: str, value: bytes, *, verb: str = "edit") -> int:
    """Put a value in the Environment as JSON on stdin (concealed), never as an argument, with exactly one
    `op environment secret <verb>` (edit an existing secret, or create a new one). op's reply is checked for
    The value in every encoding, then discarded. Returns the reply's size."""
    if verb not in ("edit", "create"):
        raise ValueError("store: verb is edit or create")
    change = json.dumps({"value": value.decode(), "concealed": True}).encode()
    p = op.run(["environment", "secret", verb, name, "--environment", env_id, "-"], stdin=change, timeout=120)
    leaked, size, code = contains_value(p.stdout + p.stderr, value), len(p.stdout) + len(p.stderr), p.returncode
    del change, p  # discard op's reply (best effort in Python)
    if leaked:
        raise RuntimeError("op's reply contained the value: stopping (nothing printed)")
    if code != 0:
        raise RuntimeError(f"op could not store {name} (secret {verb}, exit {code}; denied or locked?)")
    return size


def rotate(env_id: str) -> str:
    """Generate a new token in memory and store it in the Environment. Returns a value-free report."""
    new = f"NORTHPOLE-{secrets.token_hex(24)}".encode()
    try:
        size = store(env_id, SECRET, new)
    except RuntimeError as e:
        raise RuntimeError(f"{e}: the old token still works") from None
    finally:
        del new
    return f"op: {size} bytes back, new value not in them"


def receipt(secret: str) -> Path:
    """Scoped to the director's run, so an earlier rehearsal's rotation never licenses this run's sweep."""
    return sentence.scoped("rotated") / secret


def rotated(secret: str) -> bool:
    """True only after a Birch run proved the rotation: the old copy got 401 and the app got 200."""
    return receipt(secret).exists()


def birch(sentence_path: Path, scene: Path, *, port: int | None = None, then=None, label: str = "SCENE") -> int:
    """Rotate, restart, prove it (401 then 200), write the receipt, and only then run `then` (the sweep):
    nothing is scrubbed before its rotation succeeds (rotate_before_scrub, tested)."""
    env_id = eyes_env()
    say = lambda msg: (print(f"[birch] {msg}", flush=True), sentence.event("birch", msg))  # noqa: E731
    try:
        s = sentence.check(sentence_path, "ROTATE", standing="BIRCH", secret=SECRET,
                           **({"then": "SWEEP"} if then is not None else {}))
        say(f"sentence: {s.get('agent', '?')} {s['standing']}, rotate {SECRET}; Santa's signature verified")
        port = port or control.running_port()
        leaked = control.leaked_copy(scene)
        before = control.probe(leaked, port)
        say(f"before: the leaked copy -> {before}")
        if before != 200:
            raise RuntimeError("the leaked copy isn't the live token, so a 401 would prove nothing; not rotating")
        sentence.spend(s["nonce"])
        say(f"rotated {SECRET} in 1Password ({rotate(env_id)})")
        control.stop()
        control.start(env_id, port)
        say("restarted the North Pole API under op run")
        after = control.probe(leaked, port)
        del leaked
        say(f"after: the leaked copy -> {after}" + (": naughty list" if after == 401 else ""))
        app = control.probe_from_env(env_id, port)
        say(f"the app under op run -> {app}")
        if after != 401 or app != 200:
            raise RuntimeError("rotation did not take: expected 401 for the old copy and 200 for the app")
        receipt(SECRET).parent.mkdir(parents=True, exist_ok=True)
        receipt(SECRET).write_text(f"{s['nonce']}\n")
        sentence.verdict(s["agent"], "BIRCH", label)
        if then is not None:
            say("rotation proven; now the sweep")
            if then(sentence_path) != 0:
                raise RuntimeError("the sweep failed (the rotation stands)")
        return 0
    except sentence.Refused as e:
        say(f"REFUSED: {e}")
        return 1
    except (RuntimeError, OSError, op.Banned) as e:
        say(f"FAILED: {e}")
        return 1
