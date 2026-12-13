"""Video layers on top of the uncut recording: corner badge, name cards, real cutaways and the end card.

Everything is timed from captions.tsv and cutaways.tsv, so re-timing after rehearsal 1 is one edit. Nothing is
invented: a cutaway whose file is missing is skipped with a warning, and the end card's "what surprised us" line
comes only from endcard.txt (you write it); without that file the line is left out.
"""
from __future__ import annotations

import csv
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
CUTAWAYS = HERE / "cutaways"          # gitignored: real captures (approval prompt, Activity tab, chat line, phone)
END_CARD_SECONDS = 5.0
MAX_SECONDS = 120.0
DOCKET_URL = "https://elf-on-the-shell-the-docket-ofrg.pages.grok.bot/"
REPO_LINE = "github.com/Matt-H-CEO/santa-agenthon"
WHO_CARDS = {
    "KRAMPUS": "KRAMPUS · Grok, sees only counts",
    "THE MENSCH": "THE MENSCH · the judge, fixed rules",
    "SANTA": "SANTA · approves in 1Password",
    "THE CLERK": "THE CLERK · Grok Bot, publishes the counts",
}
FONT = "/System/Library/Fonts/HelveticaNeue.ttc"


def secs(t: str) -> float:
    return sum(float(x) * 60 ** i for i, x in enumerate(reversed(t.split(":"))))


def load_cutaways(path: Path = HERE / "cutaways.tsv", folder: Path = CUTAWAYS, shift: float = 0.0) -> tuple[list[dict], list[str]]:
    """(cutaways that have their file, warnings for those that do not). Each is 2 to 4 seconds."""
    good, warn = [], []
    if not path.exists():
        return good, warn
    for r in csv.DictReader(path.read_text().splitlines(), delimiter="\t"):
        start, end = secs(r["start"]) + shift, secs(r["end"]) + shift
        if not 2.0 <= end - start <= 4.0:
            raise ValueError(f"cutaway {r['id']} must be 2 to 4 seconds, not {end - start:.1f}")
        f = folder / r["file"]
        if f.exists():
            good.append({"id": r["id"], "start": start, "end": end, "path": f,
                         "video": f.suffix.lower() in (".mp4", ".mov", ".m4v")})
        else:
            warn.append(f"cutaway {r['id']}: {f.name} is not in {folder.name}/, skipped")
    return good, warn


def end_window(total: float) -> tuple[float, float]:
    return total - END_CARD_SECONDS, total


def check_total(caps: list[dict], cutaways: list[dict], length: float | None = None) -> float:
    """The video's length: the real output length when known, else the end of the tsv timeline. It must stay under 2:00
    including the 5 s end card, which sits in the last 5 s."""
    total = length or max([c["end"] for c in caps] + [c["end"] for c in cutaways])
    if total > MAX_SECONDS:
        raise ValueError(f"the video runs {total:.0f} s; it must stay under {MAX_SECONDS:.0f} s (use --trim and --speed)")
    return total


def _font(size: int):
    from PIL import ImageFont
    return ImageFont.truetype(FONT, size)


def badge_png(text: str, out: Path, width: int) -> None:
    from PIL import Image, ImageDraw
    size = int(width / 64)
    font = _font(size)
    pad = size // 2
    w = int(ImageDraw.Draw(Image.new("RGBA", (1, 1))).textlength(text, font=font)) + 2 * pad
    img = Image.new("RGBA", (w, size * 2), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((0, 0, w - 1, size * 2 - 1), size // 2, fill=(20, 20, 20, 210))
    d.text((pad, size // 2 - 2), text, font=font, fill=(255, 255, 255, 255))
    img.save(out)


def card_png(text: str, out: Path, width: int) -> None:
    from PIL import Image, ImageDraw
    size = int(width / 48)
    font = _font(size)
    pad = size
    w = int(ImageDraw.Draw(Image.new("RGBA", (1, 1))).textlength(text, font=font)) + 2 * pad
    img = Image.new("RGBA", (w, int(size * 2.4)), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((0, 0, w - 1, img.height - 1), size // 2, fill=(180, 30, 30, 235))
    d.text((pad, size * 0.6), text, font=font, fill=(255, 255, 255, 255))
    img.save(out)


def qr_png(url: str, out: Path) -> None:
    subprocess.run(["qrencode", "-o", str(out), "-s", "10", "-m", "2", url], check=True)


def endcard_png(out: Path, width: int, height: int, qr: Path, surprised: str | None) -> None:
    import textwrap
    from PIL import Image, ImageDraw
    img = Image.new("RGB", (width, height), (16, 16, 20))
    d = ImageDraw.Draw(img)
    big, mid = _font(int(width / 28)), _font(int(width / 44))
    line = int(width / 44 * 1.3)

    def centred(text, y, font):
        d.text(((width - d.textlength(text, font=font)) / 2, y), text, font=font, fill=(255, 255, 255))
    centred("ELF ON THE SHELL", height * 0.12, big)  # below the name card and badge rows
    q = Image.open(qr).convert("RGB")
    side = int(height * 0.28)
    img.paste(q.resize((side, side), Image.NEAREST), ((width - side) // 2, int(height * 0.20)))
    y = height * 0.20 + side + 12  # everything stays above the caption band (the bottom 15%)
    centred("Scan for the docket (counts only)", y, mid)
    centred(REPO_LINE, y + line, mid)
    if surprised:
        for i, text in enumerate(textwrap.wrap(surprised, 72)[:3]):  # three lines at most, clear of the caption
            centred(text, y + line * (2.4 + i), mid)
    img.save(out)
