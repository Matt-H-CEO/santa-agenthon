"""Monday-mode report (`elf scan --holiday off`): a plain table, fix lines, hook templates, JSON.

Reads only the local findings file (docs/VOCAB.md section 7) and never a value:
rows carry words and a path, nothing else. No Grok, no network, no 1Password.
"""
import json
import os
from collections import Counter
from pathlib import Path

from court.stage import redact_path, stage_rows

ROW_KEYS = {"v", "id", "agent_ref", "place", "kind", "how", "masked", "real", "path", "line"}
SHELL_PROFILES = {".zshrc", ".zprofile", ".zshenv", ".bashrc", ".bash_profile", ".profile"}
SERVE = ("serve it from a 1Password Environment (op run, a mounted .env, or the Environments "
         "MCP server, which returns names only)")
WATCHTOWER = "Developer Watchtower covers this: Import it into an Environment"


def load_findings(path: str | Path, vocab: dict) -> list[dict]:
    """Validate every row: exact keys, vocabulary words only. Raises ValueError on a bad row."""
    rows = []
    for n, line in enumerate(Path(path).read_text().splitlines(), 1):
        if not line.strip():
            continue
        row = json.loads(line)
        if not isinstance(row, dict) or set(row) != ROW_KEYS or row["v"] != 1:
            raise ValueError(f"findings line {n}: unknown or missing keys")
        if not (isinstance(row["masked"], bool) and isinstance(row["real"], bool)
                and isinstance(row["path"], str) and isinstance(row["line"], int)):
            raise ValueError(f"findings line {n}: wrong field type")
        for key in ("place", "kind", "how"):
            if row[key] not in vocab[key]:
                raise ValueError(f"findings line {n}: {key} is not a vocabulary word")
        rows.append(row)
    return rows


def fix_line(row: dict) -> str:
    """The suggested fix for one finding."""
    place, kind, path = row["place"], row["kind"], row["path"]
    name = os.path.basename(path or "")
    if kind == "RISKY_PERMISSION" and place == "AGENT_CONFIG":
        return ("delete the saved rule and let the agent ask; give agents names, never values, "
                "through the 1Password Environments MCP server")
    if kind == "RISKY_PERMISSION":
        return "chmod 600 the file, or git rm --cached it and add it to .gitignore; then " + SERVE
    if place == "AGENT_CONFIG":
        return ('wrap the MCP server in "command": "op" with args run --environment <id> -- then the '
                "original command (full path, such as /opt/homebrew/bin/op, for GUI hosts), and "
                "delete the env block")
    if place == "ENV_FILE" and name in SHELL_PROFILES:
        return "use 1Password Shell Plugins to sign in with biometrics, and remove the plaintext key from the profile"
    if place == "ENV_FILE":  # Watchtower scans .env files and SSH keys on disk, not agent transcripts
        return WATCHTOWER
    return "rotate it, then " + SERVE


# One offline hook template per `how` (six). Templates only: nothing is installed.
HOOKS = {
    "ARGUMENT": ("Block shell commands that pass a secret as an argument (patterns ARG_VALUE, "
                 "ARG_VALUE_EQ, ARG_PASSWORD, ARG_PASSWORD_EQ, MYSQL_P_INLINE, SSHPASS_P)."),
    "ECHO": ("Block assignments and echoes of secret-named variables (patterns ASSIGN_PASSWORD, "
             "ASSIGN_TOKEN, ASSIGN_SECRET, ASSIGN_KEY)."),
    "DUMP": ("Block environment dumps redirected anywhere (patterns ENV_DUMP, PRINTENV_DUMP, "
             "SET_DUMP, EXPORT_P_DUMP)."),
    "WRITE": "Block commands that read a .env file into the transcript (pattern CAT_ENV).",
    "COMMIT": "Block committing .env files (pattern GIT_ADD_ENV).",
    "OTHER": "Review by hand: No fixed pattern covers this; remove the saved rule or copy.",
}
HOOK_SNIPPET = ('{"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", '
                '"command": "<path to the elf hook>", "onFailure": "block"}]}]}}')


def summarise(rows: list[dict]) -> dict:
    table = Counter((r["place"], r["kind"]) for r in rows)
    return {"total": len(rows), "real": sum(1 for r in rows if r["real"]),
            "masked": sum(1 for r in rows if r["masked"]), "by": table}


def build(rows: list[dict], stage: bool = False) -> dict:
    """The report as plain data; the text and JSON views both come from this (--stage hides card kinds)."""
    if stage:
        rows = stage_rows(rows)
    show = redact_path if stage else str
    findings = [{"id": r["id"], "place": r["place"], "kind": r["kind"], "how": r["how"],
                 "masked": r["masked"], "real": r["real"], "label": "REAL" if r["real"] else "SCENE",
                 "path": show(r["path"]), "line": r["line"], "fix": fix_line(r)} for r in rows]
    s = summarise(rows)
    return {"v": 1, "stage": stage, "total": s["total"], "real": s["real"], "masked": s["masked"],
            "table": [{"place": p, "kind": k, "count": c} for (p, k), c in sorted(s["by"].items())],
            "findings": findings,
            "hooks": {h: HOOKS[h] for h in sorted({r["how"] for r in rows})}}


def render_json(rows: list[dict], stage: bool = False) -> str:
    return json.dumps(build(rows, stage), indent=2, ensure_ascii=False)


def cap1(s: str) -> str:
    return s[:1].upper() + s[1:]


def render_text(rows: list[dict], stage: bool = False) -> str:
    rep = build(rows, stage)
    out = [f"Summary: Copies found: {rep['total']} ({rep['real']} REAL, "
           f"{rep['total'] - rep['real']} SCENE, {rep['masked']} masked by 1Password)", ""]
    w = max([len("PLACE")] + [len(t["place"]) for t in rep["table"]])
    k = max([len("KIND")] + [len(t["kind"]) for t in rep["table"]])
    out.append(f"{'PLACE':<{w}}  {'KIND':<{k}}  COUNT")
    out += [f"{t['place']:<{w}}  {t['kind']:<{k}}  {t['count']}" for t in rep["table"]]
    out += ["", "Where each one is: Run elf where <id>", "", "Findings:"]
    for f in rep["findings"]:
        out.append(f"{f['id']}  {f['label']}  {f['place']} {f['kind']} {f['how']}  {f['path']}:{f['line']}")
        out.append(f"      Fix: {cap1(f['fix'])}")
    if rep["hooks"]:
        out += ["", "Hook templates (offline, nothing installed):"]
        out += [f"  {how}: {text}" for how, text in rep["hooks"].items()]
        out.append(f"  Settings entry: {HOOK_SNIPPET}")
    real = next((f for f in rep["findings"] if f["real"]), None)
    out.append("")
    if real:
        out += ["The one REAL Finding:", f"  {real['path']}:{real['line']}",
                f"  How it got there: {real['kind']} left by {real['how']} in {real['place']}",
                f"  Hook: {HOOKS[real['how']]}", f"  Fix: {cap1(real['fix'])}", f"  Then {SERVE}."]
    else:
        out.append(f"No REAL Findings on this machine. Everything above is SCENE. {sum(not f['masked'] for f in rep['findings'])} unmasked.")
    return "\n".join(out)
