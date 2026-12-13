import io
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from court.clerk import docket, post  # noqa: E402

SHEET = ("SHEET1 HOLIDAY\nLINE 1 AGENT_TRANSCRIPT CANARY ECHO FEW\nLINE 2 DEBUG_FILE API_KEY WRITE ONE\n"
         "REPLAY OK BOTH\nEND\n")
KEY = "placeholder-not-a-real-credential"


def test_payload_has_exactly_two_keys_and_line_fields():
    p = post.build_payload(SHEET)
    assert set(p) == {"mode", "lines"} and p["mode"] == "HOLIDAY"
    assert all(set(l) == {"place", "kind", "how", "band"} for l in p["lines"]) and len(p["lines"]) == 2
    assert "REPLAY" not in json.dumps(p) and "OK" not in json.dumps(p["lines"])


@pytest.mark.parametrize("bad", ["", "SHEET1 HOLIDAY\n", "SHEET2 HOLIDAY\nEND\n", "SHEET1 HOLIDAY\nLINE 1 X Y Z W\nEND\n",
                                 "SHEET1 HOLIDAY\nLINE 1 AGENT_TRANSCRIPT CANARY ECHO FEW extra\nEND\n",
                                 "SHEET1 HOLIDAY\nLINE 17 AGENT_TRANSCRIPT CANARY ECHO FEW\nEND\n",
                                 "SHEET1 HOLIDAY\nhello /Users/me\nEND\n"])
def test_bad_sheets_rejected(bad):
    with pytest.raises(ValueError):
        post.build_payload(bad)


def test_fixture_mode_sends_nothing_and_shows_no_key(capsys, monkeypatch):
    monkeypatch.setenv("GROKBOT_WEBHOOK_KEY", KEY)
    monkeypatch.setattr(sys, "stdin", io.StringIO(SHEET))
    assert post.main([]) == 0
    out = capsys.readouterr()
    assert KEY not in out.out + out.err and "FIXTURE" in out.out


def test_live_post_headers_body_and_secrecy(capsys, monkeypatch):
    seen = {}

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            seen["auth"] = self.headers["Authorization"]
            seen["body"] = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            self.send_response(200); self.end_headers()
        def log_message(self, *a): pass
    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.handle_request, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_port}/hook-secret-path"
    monkeypatch.setenv("GROKBOT_WEBHOOK_URL", url)
    monkeypatch.setenv("GROKBOT_WEBHOOK_KEY", KEY)
    monkeypatch.setattr(sys, "stdin", io.StringIO(SHEET))
    assert post.main(["--live"]) == 0
    out = capsys.readouterr()
    assert seen["auth"] == f"Bearer {KEY}" and set(seen["body"]) == {"mode", "lines"}
    assert KEY not in out.out + out.err and "hook-secret-path" not in out.out + out.err


def test_failure_message_never_contains_url_or_key(capsys, monkeypatch):
    monkeypatch.setenv("GROKBOT_WEBHOOK_URL", "http://127.0.0.1:1/hook-secret-path")
    monkeypatch.setenv("GROKBOT_WEBHOOK_KEY", KEY)
    monkeypatch.setattr(sys, "stdin", io.StringIO(SHEET))
    assert post.main(["--live"]) == 1
    out = capsys.readouterr()
    assert KEY not in out.out + out.err and "hook-secret-path" not in out.out + out.err


def test_live_without_variables_refuses(monkeypatch):
    monkeypatch.delenv("GROKBOT_WEBHOOK_URL", raising=False)
    monkeypatch.delenv("GROKBOT_WEBHOOK_KEY", raising=False)
    monkeypatch.setattr(sys, "stdin", io.StringIO(SHEET))
    assert post.main(["--live"]) == 64


def test_docket_html_escapes_and_has_counts_only():
    page = docket.render({"mode": "HOLIDAY", "lines": [
        {"place": "<script>x</script>", "kind": "K", "how": "H", "band": "FEW"}]})
    assert "<script>" not in page and "&lt;script&gt;" in page and "FEW" in page


def test_refuses_plain_http_and_redirects(monkeypatch):
    with pytest.raises(RuntimeError):
        post.send({}, "http://example.com/x", KEY)

    class R(BaseHTTPRequestHandler):
        def do_POST(self):
            self.send_response(307); self.send_header("Location", "http://127.0.0.1:1/x"); self.end_headers()
        def log_message(self, *a): pass
    srv = HTTPServer(("127.0.0.1", 0), R)
    threading.Thread(target=srv.handle_request, daemon=True).start()
    assert post.send({}, f"http://127.0.0.1:{srv.server_port}/", KEY) == 307


def test_line_numbers_must_run_in_order():
    with pytest.raises(ValueError):
        post.build_payload("SHEET1 HOLIDAY\nLINE 2 AGENT_TRANSCRIPT CANARY ECHO FEW\nEND\n")
