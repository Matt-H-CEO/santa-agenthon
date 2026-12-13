"""The North Pole API: 200 for the current token, "401: naughty list" for anything else.

Run under `op run --environment <elf-eyes> -- python -I api.py [port]`; the token comes only from
NORTH_POLE_TOKEN in the environment, is compared in constant time, and is never logged or printed.
"""
import hmac
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TOKEN = os.environ.pop("NORTH_POLE_TOKEN").encode()


class NorthPole(BaseHTTPRequestHandler):
    def do_GET(self):
        sent = self.headers.get("Authorization", "").removeprefix("Bearer ").encode("latin-1", "replace")
        ok = hmac.compare_digest(sent, TOKEN)
        body = b"200: nice list\n" if ok else b"401: naughty list\n"
        self.send_response(200 if ok else 401)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):  # never log requests: headers can carry the token
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1]) if len(sys.argv) > 1 else 8765), NorthPole).serve_forever()
