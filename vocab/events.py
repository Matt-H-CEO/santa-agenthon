"""The one writer for court_record/<run>/events.jsonl (docs/VOCAB.md section 12).

Append-only: O_APPEND, one write() per line, lines capped at 4,096 bytes, so
concurrent writers never interleave half-lines. Every event is validated.
"""
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RECORD = ROOT / "court_record"
PHASES = {"START", "END", "EVENT"}
LABELS = {"REAL", "SCENE"}
MAX_TEXT, MAX_LINE = 1000, 4096
RUN_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def new_run(name: str | None = None) -> Path:
    """Create court_record/<run>/ and point court_record/latest at it (atomic swap)."""
    name = name or datetime.now().strftime("run-%Y%m%d-%H%M%S")
    if not RUN_NAME.match(name):
        raise ValueError("run name: letters, digits, . _ - only")
    run_dir = RECORD / name
    (run_dir / "voice").mkdir(parents=True, exist_ok=True)
    tmp = RECORD / f".latest-{os.getpid()}"
    if tmp.is_symlink() or tmp.exists():
        tmp.unlink()
    tmp.symlink_to(name)
    os.replace(tmp, RECORD / "latest")
    return run_dir


KEYS = {"v", "t", "run", "src", "step", "phase", "type", "text", "label"}


def validate(event: dict) -> None:
    """Raise ValueError unless event is a valid v1 event. Writers and readers share this."""
    if not isinstance(event, dict) or event.get("v") != 1:
        raise ValueError("not a v1 event")
    extra = set(event) - KEYS - {"audio"}
    if extra or not KEYS <= set(event):
        raise ValueError("event keys: " + ", ".join(sorted(extra or KEYS - set(event))))
    if event["phase"] not in PHASES:
        raise ValueError(f"phase must be one of {sorted(PHASES)}")
    if event["label"] not in LABELS:
        raise ValueError(f"label must be one of {sorted(LABELS)}")
    if not all(isinstance(event[k], str) for k in KEYS - {"v"}):
        raise ValueError("event fields must be strings")
    if len(event["text"]) > MAX_TEXT:
        raise ValueError("event text over 1,000 characters")
    if "audio" in event and not isinstance(event["audio"], str):
        raise ValueError("audio must be a path string")


def append(run_dir: Path | str, *, src: str, step: str, phase: str, type: str, text: str,
           label: str, audio: str | None = None) -> dict:
    run_dir = Path(run_dir)
    event = {"v": 1, "t": now(), "run": run_dir.name, "src": src, "step": step, "phase": phase,
             "type": type, "text": text, "label": label}
    if audio is not None:
        event["audio"] = audio
    validate(event)
    line = (json.dumps(event, ensure_ascii=False) + "\n").encode()
    if len(line) > MAX_LINE:
        raise ValueError("event line over 4,096 bytes")
    fd = os.open(run_dir / "events.jsonl", os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    try:
        os.write(fd, line)
    finally:
        os.close(fd)
    return event
