"""Which vocabulary `kind` a secret is, from its variable name and shape. Never returns or logs a value."""
import re

# Shape first (a key is a key whatever it's called), then the name, first match wins.
_SHAPE = [
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"), "PRIVATE_KEY"),
    (re.compile(r"^[a-z][a-z0-9+.-]*://[^/\s:@]+:[^/\s@]+@"), "DB_URL"),
]
_NAME = [
    (r"CANARY", "CANARY"),
    (r"PRIVATE_KEY|SSH_KEY|_PEM$", "PRIVATE_KEY"),
    (r"DATABASE_URL|DB_URL|_DSN$|CONNECTION_STRING", "DB_URL"),
    (r"PASSPHRASE|PASSWORD|PASSWD|_PASS$|_PWD$", "PASSWORD"),
    (r"CVV|CVC", "CARD_CVV"),
    (r"EXPIRY|EXPIRES|_EXP$", "CARD_EXPIRY"),
    (r"CARD_NUMBER|CARD_NO|_PAN$", "CARD_NUMBER"),
    (r"API_KEY|APIKEY|ACCESS_KEY|SECRET_KEY|_KEY$", "API_KEY"),
    (r"TOKEN|BEARER|SECRET|SESSION|AUTH", "TOKEN"),
    (r"ADDRESS|STREET|_ADDR$", "ADDRESS"),
    (r"(^|_)NAME$|FULL_NAME|HOLDER", "PERSON_NAME"),
]
_NAME_RE = [(re.compile(p), k) for p, k in _NAME]
NAME_BEFORE = re.compile(rb"([A-Za-z_][A-Za-z0-9_]*)[\"']?\s*[=:]\s*[\"']?$")


def kind_for(name: str, value: str = "") -> str:
    for rx, kind in _SHAPE:
        if rx.search(value):
            return kind
    upper = name.upper()
    for rx, kind in _NAME_RE:
        if rx.search(upper):
            return kind
    return "TOKEN"


def kind_before(prefix: bytes) -> str:
    """Kind from a `NAME=` or `"NAME":` just before a span (used for 1Password's mask)."""
    m = NAME_BEFORE.search(prefix[-80:])
    return kind_for(m.group(1).decode("ascii")) if m else "TOKEN"
