"""The forms a secret takes in agent files. Runs inside the
Fingerprinter only: values stay in memory and never leave as anything but keyed hashes."""
import base64
import hashlib
import json
import re
import shlex
from urllib.parse import quote, quote_plus

WINDOW = 10  # bytes in the sliding prefix window
_SETTING = re.compile(r"[a-z][a-z._-]*")  # production, info.debug: ordinary settings never match
_PATHLIKE = re.compile(r"/[\w./+-]*(?::/[\w./+-]*)*:?")  # a path, or a PATH-style list of them
_PLAIN_URL = re.compile(r"[a-z][a-z0-9+.-]*://[^@\s]*")  # a URL with no user:password@


def fingerprintable(value: str) -> bool:
    """Concealed or high-entropy values of WINDOW+ characters. Card numbers and short values: pattern only."""
    if len(value.encode()) < WINDOW:
        return False
    digits = re.sub(r"[ -]", "", value)
    if digits.isdigit() and 13 <= len(digits) <= 19:
        return False
    return not any(rx.fullmatch(value) for rx in (_SETTING, _PATHLIKE, _PLAIN_URL))


def _b64_aligned(raw: bytes) -> list[bytes]:
    """base64 of raw at the three alignments it can sit at inside a longer blob, unstable edges trimmed."""
    out = []
    for k in range(3):
        start, end = (0, 2, 3)[k], (8 * (k + len(raw))) // 6
        for enc in (base64.b64encode, base64.urlsafe_b64encode):
            out.append(enc(b"\0" * k + raw)[start:end])
    return out


def variants(value: str) -> set[bytes]:
    """raw, JSON-escaped (both ensure_ascii, and nested once), URL-encoded, shell-quoted, base64 x3."""
    forms = {
        value,
        json.dumps(value)[1:-1],
        json.dumps(value, ensure_ascii=False)[1:-1],
        json.dumps(json.dumps(value))[3:-3],
        quote(value, safe=""),
        quote(value),
        quote_plus(value),
        shlex.quote(value),
        "'" + value.replace("'", "'\\''") + "'",
        value.replace("\\", "\\\\").replace('"', '\\"').replace("$", "\\$").replace("`", "\\`"),
    }
    out = {f.encode() for f in forms}
    out.update(_b64_aligned(value.encode()))
    return {f for f in out if len(f) >= WINDOW}


def keyed(key: bytes, data: bytes) -> str:
    return hashlib.blake2b(data, key=key, digest_size=16).hexdigest()


def fingerprint_set(values: dict[str, str], key: bytes, kind_for) -> dict:
    """{"v", "window", "key", "names": [name per value id], "fps": [{"v": value id, "kind", "len", "p", "h"}]}.
    Names aren't secrets (1Password's MCP server shows them too); they let `elf sweep` act per secret."""
    fps = []
    for vid, name in enumerate(sorted(values)):
        value = values[name]
        if not fingerprintable(value):
            continue
        kind = kind_for(name, value)
        for form in sorted(variants(value)):
            fps.append({"v": vid, "kind": kind, "len": len(form), "p": keyed(key, form[:WINDOW]), "h": keyed(key, form)})
    return {"v": 1, "window": WINDOW, "key": key.hex(), "names": sorted(values), "fps": fps}
