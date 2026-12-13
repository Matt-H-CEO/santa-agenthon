"""Finds by pattern, not fingerprint: card numbers (Luhn, real card prefixes), CVV and expiry only next
to a card, 1Password's mask, risky saved permissions, and risky file modes. Returns spans and kinds,
never the matched text."""
import hashlib
import json
import re
import stat
from typing import NamedTuple

MASKS = (b"<concealed by 1Password>", b"\\u003cconcealed by 1Password\\u003e")
# Only the shapes cards are written in: 16 digits, or 4-4-4-4 with one separator; Amex 15, or 4-6-5.
_CARD = re.compile(rb"(?<![0-9.])(?:[0-9]{15,16}|[0-9]{4}([ -])[0-9]{4}\1[0-9]{4}\1[0-9]{4}|[0-9]{4}([ -])[0-9]{6}\2[0-9]{5})(?![0-9]|\.[0-9])")
# The networks' published test numbers (Stripe, Visa, Mastercard, Amex, Discover docs), as the first 16 hex of
# SHA-256 of their digits: never a real card, and no card-shaped literal in source.
_TEST_CARDS = {
    "19ff47cc8024c133", "2f725bbd1f405a1e", "304945e91de3deff", "3a134ef77d4e2e4c",
    "477bba133c182267", "53a8fc816e63b7a5", "576c15a8072461c2", "68594afe9c9cda52",
    "9bbef19476623ca5", "dd13cdf9af9dd3ba",
}
_CVV = re.compile(rb"(?i)(?:cvv|cvc|csc|security code)[\"'\s:=]{0,4}([0-9]{3,4})(?![0-9])")
_EXPIRY = re.compile(rb"(?<![0-9])(?:0[1-9]|1[0-2]) ?/ ?(?:20)?[0-9]{2}(?![0-9])")
NEAR = 160  # bytes either side of a card number that count as "next to" it


class Span(NamedTuple):
    start: int
    end: int
    kind: str


def _luhn(digits: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch) * (2 if i % 2 else 1)
        total += d - 9 if d > 9 else d
    return total % 10 == 0


def _test_card(d: str) -> bool:
    return hashlib.sha256(d.encode()).hexdigest()[:16] in _TEST_CARDS


def _card_prefix(d: str) -> bool:
    if len(d) == 15:
        return d[:2] in ("34", "37")
    return d[0] == "4" or 51 <= int(d[:2]) <= 55 or 2221 <= int(d[:4]) <= 2720 or d.startswith(("6011", "65"))


def cards(data: bytes) -> list[Span]:
    spans, claimed = [], set()
    for m in _CARD.finditer(data):
        d = re.sub(rb"[ -]", b"", m.group()).decode()
        if len(d) not in (15, 16) or _test_card(d) or not _card_prefix(d) or not _luhn(d):
            continue
        spans.append(Span(m.start(), m.end(), "CARD_NUMBER"))
        lo, hi = max(0, m.start() - NEAR), m.end() + NEAR
        for rx, kind in ((_CVV, "CARD_CVV"), (_EXPIRY, "CARD_EXPIRY")):
            for n in rx.finditer(data, lo, hi):
                s, e = (n.start(1), n.end(1)) if rx is _CVV else (n.start(), n.end())
                if s not in claimed:
                    claimed.add(s)
                    spans.append(Span(s, e, kind))
                    break
    return spans


def masks(data: bytes) -> list[int]:
    out = []
    for mask in MASKS:
        i = data.find(mask)
        while i >= 0:
            out.append(i)
            i = data.find(mask, i + len(mask))
    return sorted(out)


# --- risky saved permissions (Claude Code settings: permissions.allow, permissions.defaultMode) ----
# Claude Code's rule syntax: Tool or Tool(specifier), prefix form "cmd:*" or wildcard "cmd *" (not yet checked
# on the installed version). Grok Build's .grok/config.toml rules: not matched yet.
_ALLOW_ALL = re.compile(r"^Bash(?:\(\s*\*?\s*(?::\s*\*)?\s*\))?$")
_READS_SECRETS = re.compile(r"\bop\s+(?:read|item\s+get|environment\s+secret\s+get)\b|--reveal")
_SECRET_MCP = re.compile(r"(?i)^mcp__.*(?:1password|onepassword|vault|secret|bitwarden|keychain|lastpass)")


def risky_rules(data: bytes) -> list[int]:
    """Byte offsets of saved rules that let an agent read secrets or run anything without asking."""
    try:
        cfg = json.loads(data)
    except ValueError:
        return []
    perms = cfg.get("permissions") if isinstance(cfg, dict) else None
    if not isinstance(perms, dict):
        return []
    risky = [r for r in perms.get("allow", []) if isinstance(r, str)
             and (_ALLOW_ALL.match(r.strip()) or _READS_SECRETS.search(r) or _SECRET_MCP.match(r.strip()))]
    out = [_offset(data, json.dumps(r)) for r in risky]
    if perms.get("defaultMode") == "bypassPermissions":
        out.append(_offset(data, '"bypassPermissions"'))
    return out


def _offset(data: bytes, needle: str) -> int:
    i = data.find(needle.encode())
    return max(i, 0)


def risky_mode(st_mode: int, has_clear_copy: bool, head: bytes) -> bool:
    """A secret-holding file anyone on the machine can read, or a private key not set to 600."""
    if has_clear_copy and st_mode & stat.S_IROTH:
        return True
    return head.startswith(b"-----BEGIN") and b"PRIVATE KEY" in head[:80] and bool(st_mode & 0o077)
