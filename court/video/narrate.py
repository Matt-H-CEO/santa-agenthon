"""Narration: Grok reads each caption's text, and nothing else, so the voice and the captions always match.

  op run --environment <elf-mouth> -- python court/video/narrate.py render --voice ara --speed 1.0   # one approval
  python court/video/narrate.py report                                                                # spoken length vs each slot

Uses the Mouth's existing TTS call (mouth.voice.synth, not edited) with the same key the Mouth uses (XAI_API_KEY from
The environment, never printed). One mp3 per caption goes into court/video/narration/ (gitignored). A caption row
that names a character (KRAMPUS, THE MENSCH in the `who` column) is not narrated: those voices are never talked over.
captions.py places each clip at its caption's start when it builds the video.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent.parent))
import captions  # noqa: E402

MANIFEST = "manifest.json"


def narrated(caps: list[dict]) -> list[dict]:
    return [c for c in caps if c["who"] not in captions.SILENT_WHO]


def render(caps: list[dict], voice: str, speed: float, folder: Path = captions.NARRATION, synth=None) -> list[str]:
    """Render one mp3 per narrated caption that does not already have a current one (same text, voice, speed), three
    calls at a time. Returns the ids now in the manifest. The key is read by synth from the environment."""
    if synth is None:
        from mouth.voice import synth  # the Mouth's own TTS call
    folder.mkdir(parents=True, exist_ok=True)
    old = json.loads((folder / MANIFEST).read_text()) if (folder / MANIFEST).exists() else {}
    want = {c["id"]: captions.digest(c["text"], voice, speed) for c in narrated(caps)}
    todo = [c for c in narrated(caps) if not ((folder / f"{c['id']}.mp3").exists() and old.get(c["id"], {}).get("digest") == want[c["id"]])]

    def one(c):
        try:
            return c, synth(c["text"], voice, speed, 30.0)
        except KeyError:
            raise SystemExit("narrate: XAI_API_KEY is not set (run under op run --environment <elf-mouth>)") from None
        except Exception as e:  # never echo the request: a urllib error can carry the URL
            raise SystemExit(f"narrate: TTS failed for {c['id']} ({type(e).__name__})") from None
    with ThreadPoolExecutor(max_workers=3) as pool:
        for c, data in pool.map(one, todo):
            (folder / f"{c['id']}.mp3").write_bytes(data)
    manifest = {i: {"voice": voice, "speed": speed, "digest": d} for i, d in want.items()}
    (folder / MANIFEST).write_text(json.dumps(manifest, indent=1))
    return list(manifest)


def duration(path: Path) -> float:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                         capture_output=True, text=True)
    return float(out.stdout.strip())


def report(caps: list[dict], folder: Path = captions.NARRATION) -> list[dict]:
    """Per narrated caption: spoken seconds, its slot, whether it fits, and whether the clip is stale (text changed)."""
    manifest = json.loads((folder / MANIFEST).read_text()) if (folder / MANIFEST).exists() else {}
    rows = []
    for c in narrated(caps):
        clip, m = folder / f"{c['id']}.mp3", manifest.get(c["id"])
        if not clip.exists():
            rows.append({"id": c["id"], "state": "MISSING", "slot": c["end"] - c["start"]})
            continue
        spoken, slot = duration(clip), c["end"] - c["start"]
        stale = not m or m["digest"] != captions.digest(c["text"], m["voice"], m["speed"])
        rows.append({"id": c["id"], "spoken": spoken, "slot": slot, "over": max(spoken - slot, 0.0),
                     "state": "STALE" if stale else ("OVER" if spoken > slot else "ok")})
    return rows


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="narrate.py")
    ap.add_argument("action", choices=("render", "report"))
    ap.add_argument("--voice")
    ap.add_argument("--speed", type=float)
    a = ap.parse_args(argv)
    caps = captions.load()
    if a.action == "render":
        if not a.voice or a.speed is None:
            ap.error("--voice and --speed are required")
        print("rendered:", ", ".join(render(caps, a.voice, a.speed)))
    skipped = [c["id"] for c in caps if c["who"] in captions.SILENT_WHO]
    print(f"{'caption':<9}{'spoken':>8}{'slot':>8}  state")
    bad = 0
    for r in report(caps):
        print(f"{r['id']:<9}{r.get('spoken', 0):>7.1f}s{r['slot']:>7.1f}s  {r['state']}"
              + (f"  (runs {r['over']:.1f}s over: shorten the text)" if r["state"] == "OVER" else ""))
        bad += r["state"] != "ok"
    if skipped:
        print("not narrated (a character voice owns the row):", ", ".join(skipped))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
