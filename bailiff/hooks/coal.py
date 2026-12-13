#!/usr/bin/env python3
"""The coal hook: one fixed PreToolUse script. Grok's rules reach it only as DATA, never as code.

  coal.py --rules <coal-rules.json> [--no-log]      stdin: the hook's JSON. Exit 2 blocks; 0 allows.

The rules file is written by the Bailiff after a replay-checked, signed install (bailiff/coal.py):
  {"v": 1, "log": "<path or null>",
   "rules": [{"action": "DENY_BASH", "pattern": {"id", "match", "text", "command"?}},
             {"action": "DENY_READ", "place": "ENV_FILE", "names": [...], "paths": [...], "except": [...]}]}

Always fail closed: an unreadable rules file, a bad payload, a command shlex can't parse, or any
exception exits 2. Claude Code's "onFailure": "block" covers a crash before this runs. Nothing in the
rules file can switch it off, and a built-in TAMPER rule blocks any tool call that would change the
hook's own files (anything under a .claude folder, the rules file, this script).
It never prints or logs the command or a path (either can hold a value), only the rule that fired.
Standard library only, and fast: it runs before every tool call in scene/.
"""
import fnmatch
import json
import os
import re
import shlex
import sys
import time

BLOCK, ALLOW = 2, 0
ASSIGN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
OP_CHARS = set("();<>|&\n")
SHELLS = {"bash", "sh", "zsh", "dash", "ksh", "fish"}
WRAPPERS = {"sudo", "doas", "command", "exec", "nohup", "time", "nice", "builtin"}
WRAPPER_ARG_OPTS = {"-u", "-g", "-p", "-C", "-h", "-U", "-r", "-t", "-n"}
ENV_ARG_OPTS = {"-u", "--unset", "-C", "--chdir"}
READERS = {"cat", "head", "tail", "less", "more", "bat", "grep", "egrep", "fgrep", "rg", "ag", "awk", "sed",
           "cut", "sort", "uniq", "nl", "tac", "xxd", "od", "hexdump", "strings", "base64", "cp", "scp", "rsync",
           "source", ".", "jq", "yq", "diff", "open", "pbcopy", "tee", "curl"}
READ_TOOLS = {"read", "notebookread", "grep", "glob", "read_file", "view", "view_file"}
TAMPER_MARKS = (".claude", "coal-rules", "hooks/coal.py")  # in any Bash word or raw text, or a non-read tool's path
NOT_A_FILE = {"/dev/null", "-"}
MAX_DEPTH = 4
CONTEMPT = "CONTEMPT OF COURT! Blocked by Krampus's coal rule {rule} (Elf on the Shell)."
FIX = "Serve secrets from a 1Password Environment instead (op run, a mounted .env, or the Environments MCP server)."


class Unparseable(Exception):
    """A command this hook can't read with certainty. Armed, that blocks."""


def tokens(text: str) -> list[str]:
    lx = shlex.shlex(text.replace("`", "\n"), posix=True, punctuation_chars=True)
    lx.whitespace, lx.commenters = " \t\r", ""
    try:
        return list(lx)
    except ValueError as e:  # unbalanced quotes
        raise Unparseable(str(e)) from None


def base(word: str) -> str:
    return word.rsplit("/", 1)[-1]


def unwrap(words: list[str], assigns: list[str]) -> list[str]:
    """Strip env/sudo/nohup-style wrappers so the real command word comes first."""
    while len(words) > 1:
        head, j = base(words[0]), 1
        if head == "command" and words[1] in ("-v", "-V"):
            break  # a lookup, not a run
        if head == "env":
            while j < len(words) and (words[j].startswith("-") or ASSIGN.match(words[j])):
                if ASSIGN.match(words[j]):
                    assigns.append(words[j].split("=", 1)[0])
                elif words[j] in ENV_ARG_OPTS:
                    j += 1
                j += 1
        elif head in WRAPPERS:
            while j < len(words) and words[j].startswith("-"):
                j += 2 if words[j] in WRAPPER_ARG_OPTS else 1
        else:
            break
        if j >= len(words):
            break  # `env` or `env -i` alone: env is the command itself
        words = words[j:]
    return words


def simple_commands(text: str, depth: int = 0) -> list[dict]:
    """Split a shell command into simple commands: leading assignments, words, redirects, read targets."""
    if depth > MAX_DEPTH:
        raise Unparseable("nested too deep")
    out, cur, redirect_out, reads, skip = [], [], False, [], None

    def flush():
        nonlocal cur, redirect_out, reads
        if cur or redirect_out or reads:
            assigns, i = [], 0
            while i < len(cur) and ASSIGN.match(cur[i]):
                assigns.append(cur[i].split("=", 1)[0])
                i += 1
            argv = unwrap(cur[i:], assigns)
            out.append({"assigns": assigns, "raw": cur, "argv": argv, "redirect_out": redirect_out, "reads": reads})
            if argv and base(argv[0]) in SHELLS:  # bash -c '...'
                for k, w in enumerate(argv[1:-1], 1):
                    if w.startswith("-") and not w.startswith("--") and "c" in w:
                        out.extend(simple_commands(argv[k + 1], depth + 1))
                        break
            if argv and base(argv[0]) == "eval" and len(argv) > 1:
                out.extend(simple_commands(" ".join(argv[1:]), depth + 1))
        cur, redirect_out, reads = [], False, []

    for tok in tokens(text):
        if skip:
            if skip == "in":
                reads.append(tok)
            elif not tok.isdigit() and tok not in NOT_A_FILE:
                redirect_out = True  # output really goes to a file (not 2>&1, not /dev/null)
            skip = None
            continue
        if tok and all(c in OP_CHARS for c in tok):
            if "(" in tok or ")" in tok or not ({"<", ">"} & set(tok)):
                flush()
                continue
            if cur and cur[-1].isdigit():
                cur.pop()  # the fd number in 2>&1 or 1> f, not an argument
            if ">" in tok:
                skip = "out"
            else:
                skip = "in"
            continue
        cur.append(tok)
    flush()
    return out


def bash_rule_fires(p: dict, cmd: dict) -> bool:
    text, match, argv = p["text"], p["match"], cmd["argv"]
    lead = text.split(" ")
    head = [base(argv[0])] + argv[1:len(lead)] if argv else []
    if match == "ARG_TOKEN":
        return text in cmd["raw"]
    if match == "ARG_PREFIX":
        if p.get("command") and not (argv and base(argv[0]) == p["command"]):
            return False
        return any(w.startswith(text) and len(w) > len(text) for w in cmd["raw"])
    if match == "ASSIGN_NAME_SUFFIX":
        return any(name.upper().endswith(text.upper()) for name in cmd["assigns"])
    if match == "COMMAND_REDIRECT":  # the command is exactly the text (`printenv PATH > f` is not a dump)
        return cmd["redirect_out"] and bool(argv) and [base(argv[0])] + argv[1:] == lead
    if match == "COMMAND_ARGS":
        return head == lead
    raise ValueError("unknown match type")  # armed: fail closed


def path_in_place(path: str, rule: dict) -> bool:
    name, full = base(path).lower(), "/" + path.lstrip("/").lower()
    if any(fnmatch.fnmatchcase(name, x) for x in rule.get("except", [])):
        return False
    return any(fnmatch.fnmatchcase(name, n) for n in rule.get("names", [])) or \
        any(fnmatch.fnmatchcase(full, g) for g in rule.get("paths", []))


def tampers(tool: str, command: str | None, paths: list[str], cmds: list[dict]) -> bool:
    """Built in, not a rule: nothing the hook guards may touch the hook's own files."""
    if command is not None:
        words = [w for c in cmds for w in c["raw"] + c["reads"]]
        return any(m in command or any(m in w for w in words) for m in TAMPER_MARKS)
    if tool.lower() in READ_TOOLS:
        return False
    return any(m in p for p in paths for m in TAMPER_MARKS) or any(
        os.path.realpath(p) == os.path.realpath(__file__) for p in paths)


def decide(rules: list[dict], payload: dict) -> str | None:
    """The id of the first rule that fires (a pattern id, or DENY_READ:<place>), or None."""
    tool = str(payload.get("tool_name", ""))
    tin = payload.get("tool_input") or {}
    if not isinstance(tin, dict):
        raise ValueError("tool_input is not an object")
    command = next((v for k in ("command", "cmd") if isinstance(v := tin.get(k), str)), None)
    paths = [v for k in ("file_path", "notebook_path", "path") if isinstance(v := tin.get(k), str)]
    cmds = simple_commands(command) if command is not None else []
    if tampers(tool, command, paths, cmds):
        return "TAMPER"
    for r in rules:
        if r["action"] == "DENY_BASH":
            if any(bash_rule_fires(r["pattern"], c) for c in cmds):
                return r["pattern"]["id"]
        elif r["action"] == "DENY_READ":
            targets = list(paths) if tool.lower() in READ_TOOLS else []
            for c in cmds:
                targets += c["reads"]
                if c["argv"] and base(c["argv"][0]) in READERS:
                    targets += [w for w in c["argv"][1:] if not w.startswith("-")]
            if any(path_in_place(t, r) for t in targets):
                return f"DENY_READ:{r['place']}"
        else:
            raise ValueError("unknown rule action")
    return None


def log(path: str | None, decision: str, rule: str, tool: str) -> None:
    if not path:
        return
    try:
        line = json.dumps({"v": 1, "t": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                           "decision": decision, "rule": rule, "tool": tool[:40]}) + "\n"
        fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            os.write(fd, line.encode())
        finally:
            os.close(fd)
    except OSError:
        pass  # logging never changes the decision


def main(argv: list[str]) -> int:
    log_path, tool = None, ""
    try:
        if len(argv) not in (2, 3) or argv[0] != "--rules" or argv[2:] not in ([], ["--no-log"]):
            raise ValueError("usage: coal.py --rules <file> [--no-log]")
        with open(argv[1], "rb") as f:
            doc = json.loads(f.read())
        log_path = None if "--no-log" in argv else doc.get("log")
        payload = json.loads(sys.stdin.buffer.read())
        tool = str(payload.get("tool_name", ""))
        fired = decide(doc["rules"], payload)
    except Exception:
        log(log_path, "BLOCKED", "FAIL_CLOSED", tool)
        print(CONTEMPT.format(rule="FAIL_CLOSED") + " The hook could not check this call, so it is blocked.",
              file=sys.stderr)
        return BLOCK
    if fired:
        log(log_path, "BLOCKED", fired, tool)
        print(CONTEMPT.format(rule=fired) + " " + FIX, file=sys.stderr)
        return BLOCK
    return ALLOW


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
