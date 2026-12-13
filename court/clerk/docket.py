"""Fallback docket: a static HTML page from the same payload the routine gets (counts only)."""
import html
import sys

from court.clerk.post import build_payload


def render(payload: dict) -> str:
    rows = "".join("<tr>" + "".join(f"<td>{html.escape(row[k])}</td>" for k in ("place", "kind", "how", "band")) + "</tr>"
                   for row in payload["lines"])
    return ("<!doctype html><meta charset=utf-8><title>Elf on the Shell: Docket</title>"
            "<style>body{font:20px system-ui;max-width:48em;margin:2em auto}td,th{padding:.3em 1em;text-align:left}</style>"
            f"<h1>Docket</h1><p>Mode {html.escape(payload['mode'])}. "
            "Counts only: No paths, no names, no values.</p>"
            f"<table><tr><th>Place</th><th>Kind</th><th>How</th><th>How many</th></tr>{rows}</table>"
            "<p>Fallback page. Repo and <code>--dry-run</code> command: see the README.</p>")


if __name__ == "__main__":
    print(render(build_payload(sys.stdin.read())))
