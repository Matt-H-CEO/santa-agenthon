"""--stage redaction: one function, exported for the web court.

Paths are shown only up to the agent folder: ~/.claude/projects/‹redacted›/…
Never a project, client or matter name. Fail closed: anything not recognised
as an agent folder, a known home dotfile or the planted scene is fully redacted.
"""
import os
import re
from pathlib import Path

import vocab

REDACTED = "‹redacted›"
ELLIPSIS = "…"

# Agent folders directly under the home folder.
AGENT_DIRS = frozenset({".claude", ".grok", ".codex", ".cursor", ".gemini", ".aider", ".continue",
                       ".windsurf", ".copilot", ".config", ".local"})
# Subfolders of an agent folder whose own names are generic (never a project name).
SAFE_SUBDIRS = frozenset({"projects", "todos", "shell-snapshots", "sessions", "logs", "history",
                          "statsig", "ide", "plans", "conversations", "tmp", "cache", "state"})
# Home dotfiles with fixed, generic names.
HOME_FILES = frozenset({".zsh_history", ".bash_history", ".zshrc", ".zprofile", ".zshenv", ".bashrc",
                        ".bash_profile", ".profile", ".python_history", ".node_repl_history",
                        ".psql_history", ".mysql_history", ".lesshst", ".viminfo"})
# The planted scene lives in the repo and is labelled SCENE; its names are ours.
SCENE_PREFIXES = ("scene/", "scene-out/")
_ROOT = Path(__file__).resolve().parent.parent
SCENE_DIRS = (_ROOT / "scene", _ROOT / "scene-out")


def redact_path(path: str, home: str | None = None) -> str:
    """Return a path that is safe to show on a projector."""
    if not isinstance(path, str) or not path:
        return REDACTED
    home = (home if home is not None else os.path.expanduser("~")).rstrip("/")
    p = path
    for d in SCENE_DIRS:  # the planted scene of this checkout, by absolute path
        if p.startswith(str(d) + "/") and ".." not in p.split("/"):
            return p[len(str(d.parent)) + 1:]
    if home and (p == home or p.startswith(home + "/")):
        p = "~" + p[len(home):]
    if "\x00" in p or "\n" in p or ".." in p.split("/"):
        return REDACTED
    parts = [x for x in p.split("/") if x not in ("", ".")]
    if p.startswith("~/"):
        parts = parts[1:]
        if not parts:
            return "~"
        if len(parts) == 1 and parts[0] in HOME_FILES:
            return "~/" + parts[0]
        if parts[0] in AGENT_DIRS:
            keep = ["~", parts[0]]
            rest = parts[1:]
            if rest and rest[0] in SAFE_SUBDIRS:
                keep.append(rest[0])
                rest = rest[1:]
            if rest:
                return "/".join(keep + [REDACTED, ELLIPSIS])
            return "/".join(keep)
        return f"~/{REDACTED}/{ELLIPSIS}"
    if p.startswith(SCENE_PREFIXES):
        return p
    return f"{REDACTED}/{ELLIPSIS}"


_PATHISH = re.compile(r"(?:~|/)[^\s'\"<>|;&()]*")


def redact_text(text: str, home: str | None = None) -> str:
    """Redact every path-looking token in free text (captions, event text)."""
    return _PATHISH.sub(lambda m: redact_path(m.group(0), home), text)


# A pattern-only "looks like a card" finding must never reach a projector or a video.
CARD_KINDS = frozenset(k for k in vocab.load()["kind"] if k.startswith("CARD_"))  # a new card kind is hidden too


def stage_rows(rows: list[dict]) -> list[dict]:
    """The rows that may be shown under --stage: every card-kind row is dropped before anything is counted."""
    return [r for r in rows if r["kind"] not in CARD_KINDS]
