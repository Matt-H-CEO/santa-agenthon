"""Video kit: captions in DEMO order, naming each 1Password tool where it is used and the Grok Bot Clerk.

  python3 court/video/captions.py build rehearsal.mov elf.mp4 [--shift S]

writes captions.srt (also upload it to YouTube) and one PNG per caption (needs Pillow: use the system python3),
then prints and runs ONE ffmpeg command that overlays them, because this Mac's ffmpeg has no libass or drawtext.
Times are the clock of the recording (--shift moves them all); at most 8 captions.
"""
from __future__ import annotations

import argparse
import csv
from datetime import datetime
import hashlib
import json
import re
import shlex
import subprocess
import sys
import textwrap
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))  # layers.py sits next to this file
import layers as L  # noqa: E402
from layers import secs  # noqa: E402
NARRATION = HERE / "narration"  # gitignored: one mp3 per caption (narrate.py)
# Characters with their own voices: the narrator stays silent while a caption row names one of them.
SILENT_WHO = frozenset({"KRAMPUS", "THE MENSCH"})
WIDTH, MAX_LINES = 1920, 2


def load(path: Path = HERE / "captions.tsv", shift: float = 0.0) -> list[dict]:
    caps = []
    for r in csv.DictReader(path.read_text().splitlines(), delimiter="\t"):
        caps.append({"id": r["id"], "start": secs(r["start"]) + shift, "end": secs(r["end"]) + shift,
                     "tool": r["tool"], "who": r.get("who") or "", "text": r["text"]})
    for c in caps:
        if c["who"] and c["who"] not in L.WHO_CARDS:
            raise ValueError(f"caption {c['id']}: unknown who '{c['who']}' (one of {', '.join(L.WHO_CARDS)})")
    caps.sort(key=lambda c: c["start"])
    for a, b in zip(caps, caps[1:]):
        if a["end"] > b["start"]:
            raise ValueError(f"captions overlap: {a['id']} and {b['id']}")
    for c in caps:
        if not 0 <= c["start"] < c["end"]:
            raise ValueError(f"caption {c['id']}: bad times")
    return caps


def wrap(text: str, chars: int = 64) -> list[str]:
    lines = textwrap.wrap(text, chars)
    if len(lines) > MAX_LINES:
        raise ValueError(f"caption needs {len(lines)} lines (max {MAX_LINES}): {text[:40]}")
    return lines


def stamp(s: float) -> str:
    ms = round(s * 1000)
    return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"


def srt(caps: list[dict]) -> str:
    return "\n".join(f"{i}\n{stamp(c['start'])} --> {stamp(c['end'])}\n" + "\n".join(wrap(c["text"])) + "\n"
                     for i, c in enumerate(caps, 1))


def render_png(cap: dict, out: Path, width: int = WIDTH) -> None:
    from PIL import Image, ImageDraw, ImageFont  # system python3 has it; the project itself does not need it
    font = ImageFont.truetype("/System/Library/Fonts/HelveticaNeue.ttc", int(width / 40))
    lines = wrap(cap["text"])
    lh = int(width / 40 * 1.35)
    img = Image.new("RGBA", (width, lh * len(lines) + 40), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((width * 0.04, 0, width * 0.96, img.height - 1), 14, fill=(0, 0, 0, 200))
    for i, line in enumerate(lines):
        w = d.textlength(line, font=font)
        d.text(((width - w) / 2, 20 + i * lh), line, font=font, fill=(255, 255, 255, 255))
    img.save(out)


def spoken(text: str) -> str:
    """The words a voice says: case and punctuation (capitalising after a colon, quote marks) do not change them."""
    return " ".join(re.sub(r"[^a-z0-9 ]", " ", text.lower()).split())


def digest(text: str, voice: str, speed: float) -> str:
    return hashlib.sha256(f"{voice}\0{speed}\0{spoken(text)}".encode()).hexdigest()[:16]


def narration_clips(caps: list[dict], folder: Path = NARRATION) -> list[tuple[Path, float]]:
    """(mp3, start) for every caption the narrator speaks: its clip exists and no character voice owns the row.

    A clip whose caption text changed since it was rendered (or that has no manifest entry) is refused, so the
    voice and the captions can never disagree: re-run narrate.py render."""
    manifest = json.loads((folder / "manifest.json").read_text()) if (folder / "manifest.json").exists() else {}
    clips = []
    for c in caps:
        clip = folder / f"{c['id']}.mp3"
        if c["who"] in SILENT_WHO or not clip.exists():
            continue
        m = manifest.get(c["id"])
        if not m or m["digest"] != digest(c["text"], m["voice"], m["speed"]):
            raise ValueError(f"narration for '{c['id']}' is stale or has no manifest entry: re-run narrate.py render")
        clips.append((clip, c["start"]))
    return clips


def atempo(speed: float) -> str:
    """ffmpeg's atempo takes 0.5 to 2.0 per filter: chain for more."""
    parts = []
    while speed > 2.0:
        parts.append("atempo=2.0")
        speed /= 2.0
    parts.append(f"atempo={speed:.4f}")
    return ",".join(parts)


def ffmpeg_cmd(video: str, out: str, caps: list[dict], pngs: list[Path], clips: list[tuple[Path, float]] = (),
               recorded_audio: bool = True, layers: list[dict] = (), size: tuple[int, int] = (1920, 1080),
               trim: tuple[float, float] | None = None, speed: float = 1.0, out_width: int | None = None,
               fps: int | None = None) -> list[str]:
    """One ffmpeg command. The recording may be trimmed to one continuous excerpt (trim) and sped up (speed) first; every
    time in the tsv files is on the OUTPUT timeline. Layers (cutaways, end card, name cards, badges) go on first, each
    during its window; the caption PNGs go on last so they stay readable; each narration clip is placed at its caption's
    start and mixed over the recording's own audio. out_width and fps shrink a 2880x1800 60 fps screen recording."""
    cmd = ["ffmpeg", "-y"] + (["-ss", f"{trim[0]:.3f}", "-to", f"{trim[1]:.3f}"] if trim else []) + ["-i", video]
    for p in pngs:
        cmd += ["-i", str(p)]
    for p, _ in clips:
        cmd += ["-i", str(p)]
    for layer in layers:
        cmd += ["-i", str(layer["path"])]
    silent = not recorded_audio  # no recording audio: mix the narration over silence for the video's length
    if clips and silent:
        cmd += ["-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo"]
    first_clip, first_layer = 1 + len(pngs), 1 + len(pngs) + len(clips)

    chain, n = [], 0
    last = "0:v"
    if speed != 1.0 or fps:  # drop frames first, so every overlay below touches only the frames that are kept
        chain.append("[0:v]" + ",".join(([f"setpts=PTS/{speed:.4f}"] if speed != 1.0 else []) + ([f"fps={fps}"] if fps else [])) + "[bv]")
        last = "bv"
    base_audio = "[0:a]"
    if speed != 1.0 and recorded_audio:
        chain.append(f"[0:a]{atempo(speed)}[ba]")
        base_audio = "[ba]"

    def overlay(input_label, x, y, start, end):
        nonlocal last, n
        n += 1
        chain.append(f"[{last}]{input_label}overlay={x}:{y}:enable='between(t,{start:.3f},{end:.3f})'[v{n}]")
        last = f"v{n}"
    for k, layer in enumerate(layers):
        src = f"[{first_layer + k}:v]"
        if layer["full"]:
            shift = f",setpts=PTS+{layer['start']:.3f}/TB" if layer.get("video") else ""
            chain.append(f"{src}scale={size[0]}:{size[1]}{shift}[l{k}]")
            src = f"[l{k}]"
        overlay(src, layer["x"], layer["y"], layer["start"], layer["end"])
    for i, c in enumerate(caps, 1):
        overlay(f"[{i}:v]", "(W-w)/2", "H-h-H/30", c["start"], c["end"])
    if out_width:  # shrink last, so the overlays are drawn at full resolution and stay sharp
        chain.append(f"[{last}]scale={out_width}:-2[vout]")
        last = "vout"
    audio = ["-map", "0:a?", "-c:a", "copy"]
    if speed != 1.0 and recorded_audio and not clips:
        audio = ["-map", "[ba]", "-c:a", "aac"]
    if clips:
        labels = []
        for j, (_, start) in enumerate(clips):
            ms = round(start * 1000)
            chain.append(f"[{first_clip + j}:a]adelay={ms}|{ms}[n{j}]")
            labels.append(f"[n{j}]")
        mix = [f"[{first_layer + len(layers)}:a]" if silent else base_audio] + labels
        chain.append(f"{''.join(mix)}amix=inputs={len(mix)}:duration=first:normalize=0[aout]")
        audio = ["-map", "[aout]", "-c:a", "aac"] + (["-shortest"] if silent else [])
    return cmd + ["-filter_complex", ";".join(chain), "-map", f"[{last}]", *audio,
                  "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-crf", "18", out]


def build_layers(caps: list[dict], cutaways: list[dict], work: Path, width: int, height: int, total: float,
                 surprised: str | None, text_width: int) -> list[dict]:
    """Render the layer PNGs and return them in drawing order: cutaways, end card, name cards, corner badges."""
    out = [{"path": c["path"], "start": c["start"], "end": c["end"], "x": "0", "y": "0", "full": True,
            "video": c["video"]} for c in cutaways]
    qr = work / "docket-qr.png"
    L.qr_png(L.DOCKET_URL, qr)
    card = work / "endcard.png"
    L.endcard_png(card, width, height, qr, surprised)
    start, end = L.end_window(total)
    out.append({"path": card, "start": start, "end": end, "x": "0", "y": "0", "full": True, "video": False})
    for c in caps:
        if c["who"] in L.WHO_CARDS:
            p = work / f"who-{c['id']}.png"
            L.card_png(L.WHO_CARDS[c["who"]], p, text_width)
            out.append({"path": p, "start": c["start"], "end": c["end"], "x": "W/48", "y": "H/32", "full": False})
        if c["tool"] and c["tool"] != "-":
            p = work / f"badge-{c['id']}.png"
            L.badge_png(c["tool"], p, text_width)
            out.append({"path": p, "start": c["start"], "end": c["end"], "x": "W-w-W/48", "y": "H/32", "full": False})
    return out


def probe(video: str) -> tuple[int, int, bool, float]:
    """(width, height, has an audio track, duration in seconds) from one ffprobe call."""
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height:format=duration",
                          "-of", "json", video], capture_output=True, text=True)
    try:
        data = json.loads(out.stdout)
        v = next(x for x in data["streams"] if x["codec_type"] == "video")
        try:
            duration = float(data["format"]["duration"])
        except (KeyError, ValueError, TypeError):
            duration = 0.0  # some containers have none: keep the real size and audio anyway
        return v["width"], v["height"], any(x["codec_type"] == "audio" for x in data["streams"]), duration
    except (ValueError, KeyError, StopIteration):
        return WIDTH, WIDTH * 9 // 16, False, 0.0


def parse_trim(text: str | None) -> tuple[float, float] | None:
    """'A:B' in seconds or m:ss (for example '0:12-2:05' or '12-125')."""
    if not text:
        return None
    a, _, b = text.partition("-")
    start, end = secs(a), secs(b)
    if not 0 <= start < end:
        raise ValueError(f"--trim wants START-END with START before END, got {text!r}")
    return start, end


def beat_times(events_path: Path, offset: float = 0.0) -> list[tuple[str, str, float]]:
    """(step id, START or END, seconds into the recording) for the director's events only: ids and times, never text.
    Time zero is the first director event; offset is how many seconds of recording come before it."""
    rows = []
    for line in events_path.read_text(errors="replace").splitlines():
        try:
            e = json.loads(line)
            if e["src"] == "director" and e["phase"] in ("START", "END"):
                rows.append((e["step"], e["phase"], datetime.fromisoformat(e["t"].replace("Z", "+00:00")).timestamp()))
        except (ValueError, KeyError, TypeError):
            continue
    t0 = min((r[2] for r in rows), default=0.0)
    return [(i, p, t - t0 + offset) for i, p, t in rows]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="captions.py")
    ap.add_argument("action", choices=("build", "srt", "command", "frames", "beats"))
    ap.add_argument("video", nargs="?")
    ap.add_argument("out", nargs="?")
    ap.add_argument("--shift", type=float, default=0.0)
    ap.add_argument("--width", type=int, help="the recording's width in pixels (default: probed with ffprobe)")
    ap.add_argument("--trim", help="one continuous excerpt of the recording, START-END (seconds or m:ss), for example 0:12-2:05")
    ap.add_argument("--speed", type=float, default=1.0, help="play the (trimmed) recording this much faster; tsv times are on the output clock")
    ap.add_argument("--out-width", type=int, help="shrink the output to this width (for example 1920 for a 2880 recording)")
    ap.add_argument("--fps", type=int, help="output frame rate (for example 30 for a 60 fps recording)")
    ap.add_argument("--offset", type=float, default=0.0, help="beats: seconds of recording before the first beat")
    a = ap.parse_args(argv)
    if not 0.5 <= a.speed <= 8.0:
        ap.error("--speed must be between 0.5 and 8")
    if a.action == "beats":  # where each director beat starts and ends in the recording, to re-time the tsv files
        if not a.video:
            ap.error("beats needs the run's events.jsonl")
        for step, phase, t in beat_times(Path(a.video), a.offset):
            print(f"{t:8.1f}s  {phase:<5} {step}")
        return 0
    caps = load(shift=a.shift)
    if a.action == "srt":
        print(srt(caps), end="")
        return 0
    if a.action == "frames":  # one JPG per second of the FINISHED video, for a stage check to read before upload
        if not a.video:
            ap.error("the finished video is required")
        folder = HERE / "build" / "frames"
        folder.mkdir(parents=True, exist_ok=True)
        for old in folder.glob("*.jpg"):
            old.unlink()
        r = subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", a.video, "-vf", "fps=1", str(folder / "f%04d.jpg")])
        print(f"{len(list(folder.glob('*.jpg')))} frames in {folder}")
        return r.returncode
    if not (a.video and a.out):
        ap.error("video and out are required")
    work = HERE / "build"
    work.mkdir(exist_ok=True)
    (work / "captions.srt").write_text(srt(caps))
    width, height, recorded_audio, duration = probe(a.video)  # overlays are scaled to the recording itself
    text_width = a.width or width  # --width only sizes the text
    trim = parse_trim(a.trim)
    if trim and duration and trim[1] > duration + 0.5:
        ap.error(f"--trim ends at {trim[1]:.0f} s but the recording is only {duration:.0f} s long")
    length = ((trim[1] - trim[0]) if trim else duration) / a.speed  # the finished video's length: the end card sits in its last 5 s
    cutaways, warnings = L.load_cutaways(shift=a.shift)
    total = L.check_total(caps, cutaways, length)
    warnings += [f"caption {c['id']} ends at {c['end']:.0f} s, after the video's end ({length:.0f} s)" for c in caps if length and c["end"] > length]
    endcard_txt = HERE / "endcard.txt"
    surprised = endcard_txt.read_text().strip() if endcard_txt.exists() else None
    for w in warnings + ([] if surprised else ["endcard.txt is missing: the end card has no 'what surprised us' line"]):
        print(f"warning: {w}", file=sys.stderr)
    layer_list = build_layers(caps, cutaways, work, width, height, total, surprised, text_width)
    pngs = []
    for c in caps:
        p = work / f"{c['id']}.png"
        render_png(c, p, text_width)
        pngs.append(p)
    cmd = ffmpeg_cmd(a.video, a.out, caps, pngs, narration_clips(caps), recorded_audio, layer_list, (width, height),
                     trim, a.speed, a.out_width, a.fps)
    print(" ".join(shlex.quote(x) for x in cmd))
    return 0 if a.action == "command" else subprocess.run(cmd).returncode


if __name__ == "__main__":
    sys.exit(main())
