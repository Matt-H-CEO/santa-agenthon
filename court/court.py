"""The terminal court (holiday mode): draws court_record/<run>/events.jsonl and the naughty list.

Left: the events, each tagged REAL (found on this laptop) or SCENE (planted). Right: "Everything Grok
receives", the sheet file's bytes and nothing else. The Mensch speaks only the fixed lines in lines.md.
--stage is the default: every path in event text is redacted. Reads files, never writes.
"""
import argparse
import functools
import json
import os
import re
import shutil
import sys
import time
from pathlib import Path

import vocab
from court.stage import redact_text
from vocab.events import validate

ROOT = Path(__file__).resolve().parent.parent
LINES = Path(__file__).with_name("lines.md")
MENSCH = "mensch"
BIRCH_SUBTITLE = "whipped with sticks (as is tradition)"  # holiday-mode display text only
BIRCH_RESULT = 'The password is changed. The leaked copy now gets "401: naughty list".'
VERDICT = re.compile(r"(\w+): (\w+)")  # a "verdict" step: "AGENT_1: COAL" (scripts/trial.py)
CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")


def clean(s: str) -> str:
    """Planted text must never move the cursor or clear the projector."""
    return CONTROL.sub(" ", s)


@functools.cache
def mensch_lines() -> set[str]:
    return {l.strip() for l in LINES.read_text().splitlines() if l.strip() and not l.startswith("#")}


def load_events(run_dir: Path) -> list[dict]:
    """Valid v1 events only; a bad or partial line is skipped, never shown."""
    out = []
    try:
        raw = (run_dir / "events.jsonl").read_text(errors="replace").splitlines()
    except (OSError, ValueError):
        return out
    for line in raw:
        try:
            e = json.loads(line)
        except ValueError:
            continue
        try:
            validate(e)
        except (ValueError, TypeError):
            continue
        out.append(e)
    return out


def latest_sheet(run_dir: Path) -> str:
    numbered = [(int(m.group(1)), p) for p in run_dir.glob("sheet-*.txt") if (m := re.fullmatch(r"sheet-(\d+)", p.stem))]
    try:
        return max(numbered)[1].read_text(errors="replace") if numbered else ""
    except (OSError, ValueError):
        return ""


def _fit(s: str, w: int) -> str:
    return s if len(s) <= w else s[: max(w - 1, 0)] + "…"


def event_line(e: dict, stage: bool, fixed: set[str], note: str = "") -> str:
    """One row. The Mensch gate runs on the event's own text; the record note is added after it."""
    text = redact_text(e["text"]) if stage else e["text"]
    if e["src"].strip().lower() == MENSCH and not parse_verdict(e) and e["text"].strip() not in fixed:
        text = "[not one of the Mensch's fixed lines]"
    verdict = parse_verdict(e)
    if verdict and verdict[1] == "BIRCH":
        text += f"  ({BIRCH_SUBTITLE})"
    elif e["src"] == "director" and e["step"] == "birch" and e["phase"] == "END" and e["text"] == "ok":
        text = BIRCH_RESULT  # shown only when the real step finished ok; the 401 is the step's own result
    return clean(f"{e['t'][11:19]} {e['label']:<5} {e['src']}: {text}{note}")


@functools.cache
def vocab_words() -> tuple[frozenset, frozenset]:
    v = vocab.load()
    return frozenset(v["agent_ref"]), frozenset(v["standing"])


def parse_verdict(e: dict) -> tuple[str, str] | None:
    """(agent_ref, standing) for a verdict per VOCAB section 12: step verdict, phase END, "AGENT_n: STANDING"."""
    m = VERDICT.fullmatch(e["text"]) if e["step"] == "verdict" and e["phase"] == "END" else None
    agents, standings = vocab_words()
    return m.groups() if m and m.group(1) in agents and m.group(2) in standings else None


def record_notes(events: list[dict]) -> list[str]:
    """For each event, "  (record: COAL)" when it is a later verdict for an agent that already has one: the
    sentence follows from the record (one rung at a time, no pre-seeded record). Events are never changed."""
    record: dict[str, list[str]] = {}
    notes = []
    for e in events:
        v = parse_verdict(e)
        before = record.setdefault(v[0], []) if v else []
        notes.append(f"  (record: {' > '.join(before)})" if before else "")
        if v:
            before.append(v[1])
    return notes


def render(events: list[dict], sheet: str, width: int = 100, height: int = 30, stage: bool = True) -> str:
    """One frame as plain text. Pure: the same inputs give the same frame."""
    fixed = mensch_lines()
    lw = max(width * 6 // 10 - 1, 20)
    rw = max(width - lw - 3, 12)
    n = max(height - 3, 1)
    notes = record_notes(events)  # over the whole run: an old verdict is still in the record
    left = [_fit(event_line(e, stage, fixed, note), lw) for e, note in list(zip(events, notes))[-n:]]
    body = [clean(l) for l in sheet.splitlines()] or ["(nothing sent yet)"]
    right = [_fit(l, rw) for l in ["EVERYTHING GROK RECEIVES", "-" * 24] + body][:n + 1]
    head = _fit("ELF ON THE SHELL: The court" + ("  [--stage]" if stage else ""), width)
    rows = [head, "=" * min(width, len(head) + 4)]
    for i in range(max(len(left), len(right), 1)):
        l = left[i] if i < len(left) else ""
        r = right[i] if i < len(right) else ""
        rows.append(_fit(f"{l:<{lw}} | {r}".rstrip(), width))
    return "\n".join(rows)


def run_dir_from(arg: str | None) -> Path:
    return Path(arg or os.environ.get("ELF_RUN_DIR") or ROOT / "court_record" / "latest")


def court_main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="elf court", description="The terminal courtroom.")
    ap.add_argument("--run-dir", help="default: $ELF_RUN_DIR, else court_record/latest")
    ap.add_argument("--no-stage", action="store_true", help="show paths unredacted (never on stage)")
    ap.add_argument("--once", action="store_true", help="draw one frame and exit")
    a = ap.parse_args(argv)
    run_dir, stage = run_dir_from(a.run_dir), not a.no_stage
    last = None
    while True:
        size = shutil.get_terminal_size((100, 30))
        frame = render(load_events(run_dir), latest_sheet(run_dir), size.columns, size.lines, stage)
        if a.once:
            print(frame)
            return 0
        if frame != last:  # repaint only on change: no flicker
            print("\x1b[2J\x1b[H" + frame, flush=True)
            last = frame
        try:
            time.sleep(0.5)
        except KeyboardInterrupt:
            return 0


if __name__ == "__main__":
    sys.exit(court_main())
