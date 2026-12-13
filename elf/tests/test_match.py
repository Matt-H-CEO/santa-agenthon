"""The Elf matching test: one canary in 11 forms, all must be found. Assertions compare counts and
form names only, never values, so a failing test can't print a canary."""
import base64
import json
import secrets
import shlex
import sys
from pathlib import Path
from urllib.parse import quote, quote_plus

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from elf.fingerprint.variants import fingerprint_set, fingerprintable  # noqa: E402
from elf.kinds import kind_for  # noqa: E402
from elf.match import Matcher  # noqa: E402
from elf.patterns import cards  # noqa: E402
from elf.scene import card  # noqa: E402


def plain() -> str:
    return "ELF-CANARY-" + secrets.token_hex(12)


def awkward() -> str:  # every character class an encoder touches: quote, backslash, slash, $, space, ', non-ASCII
    return "ELF-CANARY-" + secrets.token_hex(4) + "\"q\\b/s$ x'é" + secrets.token_hex(4)


def forms(c: str) -> dict[str, bytes]:
    return {
        "raw": f"result: {c} ok\n".encode(),
        "bearer": f"Authorization: Bearer {c}\n".encode(),
        "key=value": f"API_KEY={c}\n".encode(),
        "json-escaped": json.dumps({"tool_result": f"value is {c}"}).encode(),
        "literal-backslash-n": ("{\"out\": \"" + json.dumps(c)[1:-1] + "\\nnext line\"}").encode(),
        "shell-quoted": f"psql --password {shlex.quote(c)} -c 'select 1'\n".encode(),
        "url-encoded": f"GET https://x.invalid/cb?k={quote_plus(c)}&y=1\n".encode(),
        "base64-user-secret-x": b"Basic " + base64.b64encode(f"user:{c}:x".encode()) + b"\n",
        "glued": f"abc{c}xyz".encode(),
        "split-across-lines": f"key: {c[:13]}\n      {c[13:]}\n".encode(),
        "json-allow-rule": json.dumps({"permissions": {"allow": [
            f"Bash(curl -H 'Authorization: Bearer {c}' https://x.invalid)"]}}, indent=2).encode(),
    }


def _spaced(digits: str) -> str:
    return " ".join(digits[i:i + 4] for i in range(0, len(digits), 4))


def matcher_for(values: dict[str, str]) -> Matcher:
    return Matcher(fingerprint_set(values, secrets.token_bytes(32), kind_for))


@pytest.mark.parametrize("make", [plain, awkward], ids=["plain", "awkward"])
def test_all_11_forms_found(make):
    c = make()
    m = matcher_for({"ELF_CANARY_1": c})
    found = {name: len(m.find(data)) for name, data in forms(c).items()}
    assert len(found) == 11
    assert {k: v for k, v in found.items() if v != 1} == {}


def test_single_quote_escape_form_and_url_quote():
    c = awkward()
    m = matcher_for({"PG_PASSWORD": c})
    for data in ("echo '" + c.replace("'", "'\\''") + "'\n", "x=" + quote(c, safe="") + "&", "x=" + quote(c) + "&"):
        assert len(m.find(data.encode())) == 1


@pytest.mark.parametrize("cut", [3, 9, 10, 12, 20])
def test_split_anywhere(cut):
    c = plain()
    m = matcher_for({"T": c})
    for sep in ("\n", "\r\n", "\\n", "\n    "):
        assert len(m.find(f"[{c[:cut]}{sep}{c[cut:]}]".encode())) == 1, (cut, repr(sep))


def test_multi_word_value_wrapped_at_a_space():
    addr = f"{secrets.randbelow(9000) + 1000} Candy Cane Lane, North Pole AK 99705"
    m = matcher_for({"SANTA_ADDRESS": addr})
    assert len(m.find(f"ship to {addr}.".encode())) == 1
    wrapped = addr.replace(" Lane, ", " Lane,\n")
    assert len(m.find(f"ship to {wrapped}.".encode())) == 1


def test_kind_and_value_id_come_back_not_the_value():
    a, b = plain(), plain()
    m = matcher_for({"ELF_TEST_PASSWORD": a, "NORTH_POLE_TOKEN": b})
    hits = m.find(f"x {b} y {a} z {b}".encode())
    assert [h.kind for h in hits] == ["TOKEN", "PASSWORD", "TOKEN"]
    assert hits[0].vid == hits[2].vid != hits[1].vid


def test_no_false_matches():
    c = plain()
    m = matcher_for({"T": c})
    assert m.find(c[:-1].encode() + b"#") == []
    assert m.find((c[:12] + " " + c[12:]).encode()) == []  # only line breaks are rejoined
    assert m.find(plain().encode()) == []


def test_fingerprints_hold_no_value():
    c = awkward()
    text = json.dumps(fingerprint_set({"T": c}, secrets.token_bytes(32), kind_for))
    for f in (c, json.dumps(c)[1:-1], base64.b64encode(c.encode()).decode()[:12], c[:10]):
        assert f not in text


@pytest.mark.parametrize("value,ok", [
    ("production", False), ("info.debug", False), ("short", False),
    ("/usr/local/bin/thing", False), ("https://api.example.invalid/v1", False),
    ("postgres://elf:hunter22hunter@db.invalid/x", True), ("tinsel gumdrop reindeer marzipan", True),
    ("ELF-CANARY-0123456789", True),
])
def test_fingerprintable(value, ok):
    assert fingerprintable(value) is ok


def test_card_shapes_and_neighbours():
    c = card()
    found = cards(f"card {_spaced(c['CARD'])} exp {c['EXPIRY']} cvv {c['CVV']}".encode())
    assert sorted(s.kind for s in found) == ["CARD_CVV", "CARD_EXPIRY", "CARD_NUMBER"]
    assert len(cards(f"cvv {c['CVV']} and 12/29 with no card".encode())) == 0
    columns = " ".join(c["CARD"])  # digits in columns, as in terminal output: not a card shape
    assert cards(columns.encode()) == []
    published = "42" * 8  # Stripe's test card, built at runtime: no card-shaped literal in source
    assert cards(f"{published} exp 12/34 cvv 123".encode()) == []


def test_floats_are_not_cards():
    d = card()["CARD"]
    assert cards(f'{{"costUSD": 0.{d}, "x": {d}.5}}'.encode()) == []
    assert len(cards(f'{{"card": "{d}"}}'.encode())) == 1


def test_card_numbers_are_never_fingerprinted():
    c = card()["CARD"]
    assert not fingerprintable(c) and not fingerprintable(_spaced(c))


def test_path_lists_are_settings():
    assert not fingerprintable("/usr/share/man:/opt/homebrew/share/man:")
    assert not fingerprintable("/Library/Developer/CommandLineTools/SDKs/MacOSX.sdk")
