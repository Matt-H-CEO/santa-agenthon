"""The Clerk: turn the Gate's naughty list into the public docket JSON and POST it to Grok Bot's routine.

Payload is exactly {"mode", "lines": [{"place","kind","how","band"}]} (docs/VOCAB.md section 2: no hours).
Nothing else ever. Replay results, line numbers and ids are dropped.
Run live only under: op run --environment env-elf-mouth-example -- python -m court.clerk.post --live
GROKBOT_WEBHOOK_URL and GROKBOT_WEBHOOK_KEY come from the environment and are never printed.
Default is fixture mode: build and show the request (key hidden), send nothing.
"""
import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

import vocab

URL_VAR, KEY_VAR = "GROKBOT_WEBHOOK_URL", "GROKBOT_WEBHOOK_KEY"


def parse_sheet(text: str) -> tuple[str, list[dict]]:
    """Strictly parse SHEET1 (docs/VOCAB.md section 5). Any deviation raises ValueError."""
    v = vocab.load()
    lines = text.split("\n")
    if lines[-1] == "":
        lines.pop()
    if len(lines) < 2 or lines[-1] != "END":
        raise ValueError("Sheet: Missing END")
    head = lines[0].split(" ")
    if len(head) != 2 or head[0] != "SHEET1" or head[1] not in v["mode"]:
        raise ValueError("Sheet: Bad header")
    out = []
    # Mirror of the Gate grammar (docs/VOCAB.md section 5); replace with a shared parser if one is added.
    for raw in lines[1:-1]:
        w = raw.split(" ")
        if w[0] == "REPLAY":
            if not all(x in v["replay_result"] for x in w[1:]) or len(w) < 2 or len(w) > 4:
                raise ValueError("Sheet: Bad REPLAY line")
            continue  # replay results never reach the docket
        if len(w) != 6 or w[0] != "LINE" or not w[1].isdigit() or not 1 <= int(w[1]) <= v["limits"]["max_lines"]:
            raise ValueError("Sheet: Bad LINE")
        if int(w[1]) != len(out) + 1:
            raise ValueError("Sheet: Line numbers out of order")
        place, kind, how, band = w[2:]
        if place not in v["place"] or kind not in v["kind"] or how not in v["how"] or band not in v["band"]:
            raise ValueError("Sheet: Word not in vocabulary")
        out.append({"place": place, "kind": kind, "how": how, "band": band})
    if len(out) > v["limits"]["max_lines"]:
        raise ValueError("Sheet: Too many lines")
    return head[1], out


def build_payload(sheet: str) -> dict:
    mode, lines = parse_sheet(sheet)
    return {"mode": mode, "lines": lines}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None  # never forward the bearer key to another host


_OPENER = urllib.request.build_opener(_NoRedirect)


def send(payload: dict, url: str, key: str, timeout: float = 15.0) -> int:
    """POST the payload. Returns the HTTP status. Raises RuntimeError without the URL or key in the message."""
    if not url.startswith(("https://", "http://127.0.0.1")):
        raise RuntimeError("Clerk: Webhook must be https")
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"})
    try:
        with _OPENER.open(req, timeout=timeout) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except Exception as e:  # urllib's messages can carry the URL, so name the class only
        raise RuntimeError(f"Clerk: Request failed ({type(e).__name__})") from None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="elf clerk-post")
    ap.add_argument("--sheet", default="-", help="the Gate's stdout, a file or - for stdin")
    ap.add_argument("--live", action="store_true", help="really POST (needs the webhook variables)")
    a = ap.parse_args(argv)
    try:
        text = sys.stdin.read() if a.sheet == "-" else Path(a.sheet).read_text()
        payload = build_payload(text)
    except (OSError, ValueError) as e:
        print(f"Clerk: {e}", file=sys.stderr)
        return 65
    if not a.live:
        print("FIXTURE (nothing sent): POST <webhook url>  Authorization: Bearer <hidden>")
        print(json.dumps(payload, indent=2))
        return 0
    url, key = os.environ.get(URL_VAR), os.environ.get(KEY_VAR)
    if not url or not key:
        print(f"Clerk: {URL_VAR} and {KEY_VAR} must be set (run under op run --environment ...)", file=sys.stderr)
        return 64
    try:
        status = send(payload, url, key)
    except RuntimeError as e:
        print(e, file=sys.stderr)
        return 1
    print(f"Clerk: Routine webhook answered {status}")
    return 0 if 200 <= status < 300 else 1


if __name__ == "__main__":
    sys.exit(main())
