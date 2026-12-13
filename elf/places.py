"""Where to look (--places), what each file is (place, agent), and how each copy got there (how).

Nothing here assumes the home folder is the demo laptop's: every glob is relative to --root, and a glob that
tries to leave it (absolute, or with ..) is refused.
"""
import json
import os
import re
import stat
import sys
from pathlib import Path
from typing import Iterator, NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import vocab  # noqa: E402

DEFAULT = Path(__file__).resolve().parent / "places.json"


class Target(NamedTuple):
    path: Path
    place: str
    agent: str
    what: str  # "file", "git", "fifo" (served by 1Password: never opened), "skip" (symlink or special)


def load(path: Path | str | None = None) -> dict:
    """A places file, or a profile that `extends` one: an optional agent_default for every rule, then a `patch`
    table {expanded glob: {"agent": ..., "real": bool}}."""
    path = Path(path or DEFAULT)
    cfg = json.loads(path.read_text())
    patch, defaults, default_agent = cfg.get("patch", {}), cfg.get("defaults", {}), cfg.get("agent_default")
    if "extends" in cfg:
        base = json.loads((path.parent / cfg["extends"]).read_text())
        cfg = {**base, "agents": {**base.get("agents", {}), **cfg.get("agents", {})}}
    v = vocab.load()
    rules = list(cfg.get("rules", []))
    for proj in cfg.get("projects", []):
        for r in cfg.get("project_rules", []):
            key = "git" if "git" in r else "glob"
            rules.append({**r, key: f"{proj}/{r[key]}"})
    rules = [{**r, **({"agent": default_agent} if default_agent else {}), **patch.get(r.get("glob") or r.get("git"), {})}
             for r in rules]
    for r in rules:
        g = r.get("glob") or r.get("git") or ""
        if r.get("place") not in v["place"] or r.get("agent") not in v["agent_ref"]:
            raise ValueError("places: unknown place or agent word")
        if not g or g.startswith("/") or ".." in Path(g).parts:
            raise ValueError("places: globs must be relative to --root")
    return {"agents": cfg.get("agents", {}), "rules": rules, "defaults": defaults}


def targets(root: Path, cfg: dict, real: bool = False) -> Iterator[Target]:
    """Every file the rules name, once, first rule wins. FIFOs are reported, never opened (os.lstat only).
    On a REAL root, rules patched `"real": false` aren't used (the stage profile leaves out real transcripts)."""
    root = Path(os.path.realpath(root))
    seen: set[Path] = set()
    for r in cfg["rules"]:
        if real and not r.get("real", True):
            continue
        is_git = "git" in r
        for p in sorted(root.glob(r["git"] if is_git else r["glob"])):
            if p in seen:
                continue
            seen.add(p)
            try:
                st = os.lstat(p)
            except OSError:
                continue
            if stat.S_ISLNK(st.st_mode) or not os.path.realpath(p).startswith(str(root) + os.sep):
                yield Target(p, r["place"], r["agent"], "skip")
            elif stat.S_ISFIFO(st.st_mode):
                yield Target(p, r["place"], r["agent"], "fifo")
            elif is_git and stat.S_ISDIR(st.st_mode):
                yield Target(p, r["place"], r["agent"], "git")
            elif stat.S_ISREG(st.st_mode) and not is_git:
                yield Target(p, r["place"], r["agent"], "file")


# --- how a copy got there -------------------------------------------------------------------
_ARG = re.compile(rb"(?:--(?:value|password|passwd|token|secret|api-key|key)[= ]|(?<![\w-])-p ?|sshpass -p ?)[\"']?$")
_JSON_KEY = re.compile(rb'"([A-Za-z_]+)"\s*:')
_ASSIGN_LINE = re.compile(rb"^(?:export )?[A-Za-z_][A-Za-z0-9_]*=", re.M)
_WRITE_PLACES = {"TOOL_LOG", "AGENT_CONFIG", "DEBUG_FILE", "TMP_FILE", "ENV_FILE", "EXPORT_FILE"}


def is_dump(data: bytes) -> bool:
    """An environment dump: mostly NAME=value lines, at least 8 of them (env >, printenv >, set >, export -p >)."""
    head = data[:65536]
    lines = [l for l in head.splitlines() if l.strip()]
    n = len(_ASSIGN_LINE.findall(head))
    return n >= 8 and n >= 0.6 * len(lines)


def how_for(place: str, data: bytes, start: int, dump: bool) -> str:
    if place == "GIT_HISTORY":
        return "COMMIT"
    if place in ("ENV_FILE", "EXPORT_FILE"):
        return "WRITE"
    if place in ("SHELL_HISTORY", "SHELL_SESSION"):
        return "ARGUMENT"
    if dump:
        return "DUMP"
    line_start = data.rfind(b"\n", 0, start) + 1
    before = data[max(line_start, start - 400):start]
    if _ARG.search(before):
        return "ARGUMENT"
    if place == "AGENT_CONFIG" and b"Bash(" in before:
        return "ARGUMENT"  # a saved permission rule holding the command line
    keys = _JSON_KEY.findall(before)
    if place == "AGENT_TRANSCRIPT":
        return "ARGUMENT" if keys and keys[-1] == b"command" else "ECHO"
    return "WRITE" if place in _WRITE_PLACES else "OTHER"
