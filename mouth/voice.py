"""Voice: Krampus and the Mensch through xAI text to speech (POST https://api.x.ai/v1/tts; language is required).

Two roles, chosen and confirmed against GET /v1/tts/voices on 12 Dec:
  krampus and mensch: see VOICES below (the API's speed range is 0.7 to 1.5; a speed under 1 makes a line longer to say, so
  Krampus's spoken fields, story and roast, are capped by maxLength in the response schema, about 10 words, never cut afterwards).
  The Mensch is plain and pre-recorded.
Fixed lines are pre-generated once and cached by a hash of (voice, speed, text); Grok-written lines are generated live
and spoken as written. No values ever reach this module (it never sees any).
  python -m mouth.voice --mensch-from <demo script>          pre-generate every Mensch line quoted in the demo script
  python -m mouth.voice --role krampus --pregen lines.txt   one line of text per clip; needs XAI_API_KEY
"""
import argparse
import base64
import hashlib
import json
import os
import re
import shutil
import sys
import threading
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "court_record" / "voice-cache"
URL = "https://api.x.ai/v1/tts"
VOICES = {"krampus": ("zagan", 0.8), "mensch": ("leo", 1.1)}      # role -> (voice_id, speed); the API allows speed 0.7 to 1.5


def clip_key(text: str, voice_id: str, speed: float) -> str:
    return hashlib.sha256(f"{voice_id}\0{speed}\0{text}".encode()).hexdigest()[:24]


def synth(text: str, voice_id: str, speed: float, timeout: float = 3.0) -> bytes:
    body = json.dumps({"text": text, "voice_id": voice_id, "speed": speed, "language": "en"}).encode()
    req = urllib.request.Request(URL, body, {"Authorization": f"Bearer {os.environ['XAI_API_KEY']}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = r.read()
    if data[:1] == b"{":                         # the JSON envelope form: {"audio": "<base64>", ...}
        data = base64.b64decode(json.loads(data)["audio"])
    if not (data[:3] == b"ID3" or data[:1] == b"\xff"):
        raise ValueError("TTS did not return an mp3")
    return data


def with_deadline(fn, secs: float):
    """Run fn with a wall-clock deadline (urlopen's timeout is per socket read). A stuck call is abandoned on a daemon thread."""
    box = {}

    def run():
        try:
            box["value"] = fn()
        except Exception as e:
            box["error"] = e

    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(secs)
    if "value" in box:
        return box["value"]
    raise box.get("error") or TimeoutError(f"no answer in {secs}s")


def clip(text: str, role: str, dest: Path | None = None, *, fetch=synth, timeout: float = 3.0, fallback: Path | None = None) -> Path | None:
    """Return an mp3 path for the line: the cache, else live TTS within `timeout` seconds, else the rehearsal audio, else None."""
    voice_id, speed = VOICES[role]
    cached = CACHE / f"{clip_key(text, voice_id, speed)}.mp3"
    if not cached.exists():
        try:
            data = with_deadline(lambda: fetch(text, voice_id, speed, timeout), timeout)
        except Exception as e:                  # slow, offline, no key or credit: play the rehearsal audio
            print(f"voice: TTS failed ({type(e).__name__}); using rehearsal audio", file=sys.stderr)
            return fallback
        CACHE.mkdir(parents=True, exist_ok=True)
        cached.write_bytes(data)
    if dest:                                    # court_record/<run>/voice/<step>.mp3
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(cached, dest)
        return dest
    return cached


def say(run_dir: Path, step: str, text: str, role: str, *, label: str = "SCENE", rehearsal_dir: Path | None = None, fetch=synth) -> Path | None:
    """Speak one line for a step and record it: court_record/<run>/voice/<step>.mp3, plus one event whose `audio` is that path.
    If live audio isn't ready in 3 seconds, the same step's clip from a rehearsal run plays instead (rehearsal_dir/voice/<step>.mp3).
    The event is written either way, so the caption never depends on the speakers."""
    from vocab import events
    run_dir = Path(run_dir)
    fallback = rehearsal_dir / "voice" / f"{step}.mp3" if rehearsal_dir and (rehearsal_dir / "voice" / f"{step}.mp3").exists() else None
    audio = clip(text, role, run_dir / "voice" / f"{step}.mp3", fetch=fetch, fallback=fallback)
    events.append(run_dir, src="mouth", step=step, phase="EVENT", type="voice", text=text[:1000], label=label,
                  audio=str(audio.relative_to(run_dir)) if audio and audio.is_relative_to(run_dir) else (str(audio) if audio else None))
    return audio


def mensch_lines(script: Path) -> list[str]:
    """Every line the demo script quotes for the Mensch, in order, without repeats."""
    seen = []
    for m in re.finditer(r'Mensch: "([^"]+)"', script.read_text()):
        if m.group(1) not in seen:
            seen.append(m.group(1))
    return seen


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mensch-from", type=Path, help="demo script to take the Mensch's quoted lines from")
    ap.add_argument("--pregen", type=Path, help="a file with one line of text per clip")
    ap.add_argument("--role", choices=sorted(VOICES), default="mensch")
    a = ap.parse_args()
    if a.mensch_from:
        lines, role = mensch_lines(a.mensch_from), "mensch"
    elif a.pregen:
        lines, role = [ln.strip() for ln in a.pregen.read_text().splitlines() if ln.strip()], a.role
    else:
        ap.error("give --mensch-from or --pregen")
    failed = 0
    for ln in lines:
        p = clip(ln, role, timeout=15)
        failed += p is None
        print(f"{'ok  ' if p else 'FAIL'} {role}: {ln[:60]}" + (f"  -> {p.name}" if p else ""))
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
