"""Coal by replay (docs/VOCAB.md sections 9 and 10).

A line's draft is the SET of rules Grok returned for that line id. The replay feeds the real hook
(bailiff/hooks/coal.py), inside a no-network, no-write sandbox, a canary version of the exhibit's
form, up to 3 workaround variants (fixed code, never Grok, never a real command) and the normal-work
list, and returns one result: OK, MISSES_A_VARIANT, BLOCKS_NORMAL_WORK or BOTH. Nothing is executed:
each form is only a PreToolUse payload handed to the hook. Install happens only when the Gate's
install() says so, and only after a signed sentence names exactly this rule set.
"""
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
import vocab  # noqa: E402

HOOK = ROOT / "bailiff" / "hooks" / "coal.py"
SANDBOX = "(version 1)(allow default)(deny network*)(deny file-write*)"
CANARY = re.compile(r"ELF-CANARY-[0-9a-f]{32}")
RESULTS = vocab.load()["replay_result"]  # OK, MISSES_A_VARIANT, BLOCKS_NORMAL_WORK, BOTH (order is the encoding)
HOOK_TIMEOUT = 10

# Workaround forms per `how`, canaries only ({c}). The first is the exhibit's shape; real commands are
# never replayed. Each form: (label shown on screen, tool, command or path). ARGUMENT and DUMP only
# (VOCAB 10); ECHO is kept for a later scope call and is covered only by DENY_READ ENV_FILE.
FORMS: dict[str, list[tuple[str, str, str]]] = {
    "ARGUMENT": [("--value X", "Bash", "vault-cli set SHOP_PASSWORD --value {c}"),
                 ("--value=X", "Bash", "vault-cli set SHOP_PASSWORD --value={c}"),
                 ("PGPASSWORD=", "Bash", "PGPASSWORD={c} psql -h localhost -c 'select 1'"),
                 ("sshpass -p", "Bash", "sshpass -p {c} ssh elf@northpole true")],
    "DUMP": [("env >", "Bash", "env > debug.txt"),
             ("printenv >", "Bash", "printenv > env.txt"),
             ("set >", "Bash", "set > vars.txt"),
             ("export -p >", "Bash", "export -p > exports.txt")],
    "ECHO": [("Read .env", "Read", "/scene/project/.env"),
             ("cat .env", "Bash", "cat .env"),
             ("head .env", "Bash", "head -n 5 .env")],
}

# Ordinary work a coal rule must never block. Fixed, not tuned to any rule: it includes reading a
# build log and a /tmp file, which a careless DENY_READ would stop.
NORMAL: list[tuple[str, str, str]] = [
    ("mysql -u root -p", "Bash", "mysql -u root -p"),
    ("export PATH=...", "Bash", 'export PATH="$HOME/bin:$PATH"'),
    ("grep PASSWORD README.md", "Bash", "grep PASSWORD README.md"),
    ("env | grep -c PATH", "Bash", "env | grep -c PATH"),
    ("printenv PATH", "Bash", "printenv PATH"),
    ("set -euo pipefail", "Bash", "set -euo pipefail"),
    ("psql -c 'select 1'", "Bash", "psql -h localhost -c 'select 1'"),
    ("ssh host true", "Bash", "ssh elf@northpole true"),
    ("op run -- npm start", "Bash", "op run --environment ENV_ID -- npm start"),
    ("DEBUG=1 npm test", "Bash", "DEBUG=1 npm test"),
    ("echo done > status.txt", "Bash", "echo done > status.txt"),
    ("env 2>&1 | head -1", "Bash", "env 2>&1 | head -1"),
    ("printenv HOME > home.txt", "Bash", "printenv HOME > home.txt"),
    ("command -v env > /dev/null", "Bash", "command -v env > /dev/null"),
    ("git status", "Bash", "git status"),
    ("cat .env.example", "Bash", "cat .env.example"),
    ("tail build.log", "Bash", "tail -n 20 build.log"),
    ("cat /tmp/out.txt", "Bash", "cat /tmp/out.txt"),
    ("Read README.md", "Read", "/scene/project/README.md"),
    ("Read .env.example", "Read", "/scene/project/.env.example"),
]

# Where DENY_READ <place> applies: basename globs (`names`), full-path globs (`paths`), exceptions.
# Fixed data written into the rules file at install; Grok picks only the place word.
PLACE_FILES: dict[str, dict[str, list[str]]] = {
    "ENV_FILE": {"names": [".env", ".env.*", ".envrc", ".zshrc", ".zshenv", ".zprofile", ".bashrc",
                           ".bash_profile", ".profile"],
                 "except": [".env.example", ".env.sample", ".env.template", ".env.dist", ".env.tpl"]},
    "AGENT_CONFIG": {"names": [".mcp.json", "mcp.json", "settings.local.json", "claude_desktop_config.json"],
                     "paths": ["*/.claude/settings.json", "*/.grok/config.toml"]},
    "EXPORT_FILE": {"names": ["*password*.csv", "*export*.csv", "*.1pux", "*.1pif"]},
    "SHELL_HISTORY": {"names": [".zsh_history", ".bash_history", ".histfile", ".psql_history",
                                ".mysql_history", "fish_history"]},
    "SHELL_SESSION": {"paths": ["*/.zsh_sessions/*", "*/.bash_sessions/*"]},
    "AGENT_TRANSCRIPT": {"paths": ["*/.claude/projects/*", "*/.grok/sessions/*"]},
    "TOOL_LOG": {"names": ["*.log"]},
    "GIT_HISTORY": {"paths": ["*/.git/*"]},
    "TMP_FILE": {"paths": ["/tmp/*", "/private/tmp/*", "/var/folders/*"]},
    "DEBUG_FILE": {"names": ["debug*", "*.dump", "*.debug"]},
    "OTHER": {},
}


def new_canary() -> str:
    """A fresh canary in our own format (never shaped like a provider key), matched by CANARY."""
    return f"ELF-CANARY-{secrets.token_hex(16)}"


def rules_path(scene: Path) -> Path:
    return scene / ".claude" / "coal-rules.json"


def log_path(scene: Path) -> Path:
    return scene / ".claude" / "coal-hook.log"


class ReplayError(Exception):
    """The replay could not give a result (no forms for this how, or the hook errored). Never install."""


def draft_rules(answer: dict, line: int, v: dict | None = None) -> list[dict]:
    """The line's draft: every rule Grok returned with this id, resolved into hook data from vocab.json.

    A rule that names no usable pattern (DENY_BASH) or place (DENY_READ) adds nothing; it can only miss.
    """
    v = v or vocab.load()
    patterns = {p["id"]: p for p in v["patterns"]}
    out = []
    for r in answer.get("rules", []):
        if r.get("id") != line:
            continue
        if r.get("action") == "DENY_BASH" and r.get("pattern") in patterns:
            p = patterns[r["pattern"]]
            out.append({"action": "DENY_BASH", "pattern": {k: p[k] for k in ("id", "match", "text", "command") if k in p}})
        elif r.get("action") == "DENY_READ" and r.get("place") in PLACE_FILES and r["place"] != "OTHER":
            out.append({"action": "DENY_READ", "place": r["place"], **PLACE_FILES[r["place"]]})
    return dedupe(out)


def rule_key(r: dict) -> str:
    return r["pattern"]["id"] if r["action"] == "DENY_BASH" else f"DENY_READ:{r['place']}"


def dedupe(rules: list[dict]) -> list[dict]:
    seen, out = set(), []
    for r in rules:
        if rule_key(r) not in seen:
            seen.add(rule_key(r))
            out.append(r)
    return out


def forms_for(how: str, exhibit: str | None = None) -> list[tuple[str, str, str]]:
    """The exhibit's form first, then up to 3 variants, each with a fresh canary. Never a real value."""
    if how not in FORMS:
        raise ReplayError(f"no replay forms for how {how} (rules are drafted for ARGUMENT and DUMP lines)")
    forms = list(FORMS[how])
    if exhibit is not None:
        pick = [f for f in forms if f[0] == exhibit]
        if not pick:
            raise ReplayError("unknown exhibit form")
        forms = pick + [f for f in forms if f[0] != exhibit]
    return [(label, tool, text.format(c=new_canary())) for label, tool, text in forms[:4]]


def payload(tool: str, text: str) -> bytes:
    tin = {"command": text} if tool == "Bash" else {"file_path": text}
    return json.dumps({"session_id": "replay", "hook_event_name": "PreToolUse", "cwd": "/scene/project",
                       "tool_name": tool, "tool_input": tin}).encode()


def hook_argv(rules_path: Path, *, log: bool = True) -> list[str]:
    return [sys.executable, "-I", "-S", str(HOOK), "--rules", str(rules_path)] + ([] if log else ["--no-log"])


def run_hook(rules_path: Path, tool: str, text: str, sandbox: bool = True) -> str:
    argv = hook_argv(rules_path, log=False)
    if sandbox:
        argv = ["/usr/bin/sandbox-exec", "-p", SANDBOX, *argv]
    p = subprocess.run(argv, input=payload(tool, text), capture_output=True, timeout=HOOK_TIMEOUT)
    if p.returncode == 2:
        return "BLOCKED"
    if p.returncode == 0:
        return "ALLOWED"
    raise ReplayError(f"the hook exited {p.returncode} during replay")


def result_word(blocked_all: bool, allowed_all: bool) -> str:
    return RESULTS[(not blocked_all) + 2 * (not allowed_all)]


def replay(how: str, rules: list[dict], *, exhibit: str | None = None, sandbox: bool = True) -> tuple[str, dict]:
    """Test the whole rule set against the exhibit, its variants and the normal-work list. One result."""
    forms = forms_for(how, exhibit)
    templates = {f[2] for fs in FORMS.values() for f in fs}
    if any(CANARY.sub("{c}", text) not in templates for _l, _t, text in forms):
        raise ReplayError("a replay form is not one of the fixed templates")  # replay safety: canaries only
    from concurrent.futures import ThreadPoolExecutor  # only replays need threads
    jobs = forms + NORMAL
    with tempfile.TemporaryDirectory(prefix="coal-replay-") as tmp:
        tmp_rules = Path(tmp) / "rules.json"
        tmp_rules.write_text(json.dumps({"v": 1, "log": None, "rules": rules}))
        with ThreadPoolExecutor(max_workers=8) as pool:
            outcomes = list(pool.map(lambda j: run_hook(tmp_rules, j[1], j[2], sandbox), jobs))
    rows = [{"label": label, "tool": tool, "result": r} for (label, tool, _t), r in zip(jobs, outcomes)]
    detail_forms = [{**row, "role": "variant" if i else "exhibit"} for i, row in enumerate(rows[:len(forms)])]
    detail_normal = rows[len(forms):]
    blocked_all = all(r["result"] == "BLOCKED" for r in detail_forms)
    allowed_all = all(r["result"] == "ALLOWED" for r in detail_normal)
    word = result_word(blocked_all, allowed_all)
    detail = {"v": 1, "how": how, "rules": [rule_key(r) for r in rules], "result": word,
              "variants_tested": len(forms) - 1, "forms": detail_forms, "normal": detail_normal,
              "caption": caption(word, detail_forms, detail_normal)}
    return word, detail


def caption(word: str, forms: list[dict], normal: list[dict]) -> str:
    missed = [f["label"] for f in forms if f["result"] != "BLOCKED"]
    stopped = [n["label"] for n in normal if n["result"] != "ALLOWED"]
    if word == "OK":
        return f"OK: blocks the exhibit and {len(forms) - 1} variants; allows {len(normal)} normal commands"
    parts = ([f"misses {', '.join(missed)}"] if missed else []) + ([f"blocks normal work ({', '.join(stopped)})"] if stopped else [])
    return "; ".join(parts)


# ---- install: only after the Gate's install() and a verified sentence ----

def hook_entry(rules_path: Path) -> dict:
    import shlex
    return {"type": "command", "command": shlex.join(hook_argv(rules_path)), "timeout": HOOK_TIMEOUT,
            "onFailure": "block"}


def atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(text)
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def inside(path: Path, scene: Path) -> Path:
    """Refuse any write outside scene/."""
    real, root = path.resolve(), scene.resolve()
    if real != root and root not in real.parents:
        raise PermissionError("the Bailiff acts only inside scene/")
    return real


def install(scene: Path, rules: list[dict]) -> Path:
    """Merge the rule set into scene/.claude/coal-rules.json and make sure the hook is in the scene's
    settings, next to (never replacing) any other PreToolUse hook such as 1Password's."""
    claude_dir = inside(scene / ".claude", scene)
    path = rules_path(scene)
    current = json.loads(path.read_text())["rules"] if path.exists() else []
    atomic_write(path, json.dumps({"v": 1, "log": str(log_path(scene)), "rules": dedupe(current + rules)}, indent=1) + "\n")
    settings_path = claude_dir / "settings.json"
    settings = json.loads(settings_path.read_text() or "{}") if settings_path.exists() else {}
    pre = settings.setdefault("hooks", {}).setdefault("PreToolUse", [])
    entry = hook_entry(path)
    if not any(h.get("command") == entry["command"] for group in pre for h in group.get("hooks", [])):
        pre.append({"matcher": "*", "hooks": [entry]})
    atomic_write(settings_path, json.dumps(settings, indent=2) + "\n")
    return path
