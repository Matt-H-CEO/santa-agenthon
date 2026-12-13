"""The one way to call 1Password's CLI (docs/VOCAB.md section 11).

ELF_OP names the binary: scripts/fake-op for tests, `op` for real runs.
This is an ALLOWLIST (fail closed): only the op command shapes this project uses can run.
Anything else, unknown flags included, is refused before anything runs.
Global flags before the subcommand (`op --account x item get ...`) are refused too.
The Mouth's real Grok call (op run --environment elf-mouth) is the documented exception: real=True.
"""
import json
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OP = str(ROOT / "scripts" / "fake-op")  # set ELF_OP=op for real runs
BANNED_EXIT = 2
VERIFY_STORED = "bailiff/verify_stored.py"

# flags that take a value (as `--flag value` or `--flag=value`)
VALUE_FLAGS = {"--account", "--config", "--encoding", "--format", "--environment"}
# flags with no value that are harmless
BOOL_FLAGS = {"--cache", "--iso-timestamps", "--no-color"}
# never allowed: values or tokens on the command line, unmasking, debug output
NEVER = {"--value", "--reveal", "--no-masking", "--session", "--debug", "--env-file", "--name", "--vault"}


class Banned(Exception):
    """A command forbids, or one not on the allowlist. Never retried."""


def binary(real: bool = False) -> str:
    return "op" if real else os.environ.get("ELF_OP", DEFAULT_OP)


def _parse(args: list[str]) -> tuple[list[str], dict, list[str]]:
    """Split op's own args (before `--`) into words and flags. Returns (words, flags, child_cmd)."""
    if "--" in args:
        i = args.index("--")
        own, child = args[:i], args[i + 1:]
    else:
        own, child = args, []
    words, flags, k = [], {}, 0
    while k < len(own):
        a = own[k]
        if a.startswith("-") and a != "-":
            name, eq, val = a.partition("=")
            if name in NEVER or a in ("-h", "-v"):
                raise Banned(f"op flag {name} is not allowed")
            if name in VALUE_FLAGS:
                if not eq:
                    if k + 1 >= len(own):
                        raise Banned(f"op flag {name} needs a value")
                    val, k = own[k + 1], k + 1
                flags.setdefault(name, []).append(val)
            elif name in BOOL_FLAGS:
                flags.setdefault(name, []).append(val or "true")
            elif name == "--help" or name == "--version":
                flags.setdefault(name, []).append("true")
            else:
                raise Banned(f"op flag {name} is not on the allowlist")
        else:
            words.append(a)
        k += 1
    return words, flags, child


def check(args: list[str], stdin: bytes | None = None, caller: str | None = None) -> None:
    """Raise Banned unless args match one allowed shape. Never echoes argument values."""
    words, flags, child = _parse(args)
    envs = flags.get("--environment", [])
    if words == [] and set(flags) <= {"--version"} and flags:
        return  # op --version
    if words == ["whoami"] or words == ["environment", "list"]:
        return
    if words == ["run"]:
        if not envs or not child:
            raise Banned("op run needs --environment and -- <command>")
        return
    if child:
        raise Banned("only op run takes -- <command>")
    if len(words) == 5 and words[:3] in (["environment", "secret", "edit"], ["environment", "secret", "create"]) \
            and words[4] == "-" and len(envs) == 1:  # create added 13:53 (the pins are new secrets)
        try:
            change = json.loads(stdin or b"{}")
        except ValueError:
            raise Banned("secret edit needs JSON on stdin") from None
        if not isinstance(change, dict) or change.get("concealed") is not True or "value" not in change:
            raise Banned('secret edit needs {"value": ..., "concealed": true} on stdin')
        return
    if len(words) == 4 and words[:3] == ["environment", "secret", "get"] and len(envs) == 1:
        if caller != VERIFY_STORED:
            raise Banned(f"op environment secret get outside {VERIFY_STORED}")
        return
    shown = " ".join(words[:3]) if words and words[0] in {"read", "item", "inject", "document", "environment", "run", "signin", "service-account"} else "(command)"
    raise Banned(f"op {shown} is not on the allowlist (vocab/op.py)")


def run(args: list[str], *, stdin: bytes | None = None, real: bool = False, caller: str | None = None,
        capture: bool = True, env: dict | None = None, timeout: float | None = None) -> subprocess.CompletedProcess:
    """Run op (or fake-op) after the allowlist check. Output is captured in memory by default."""
    check(args, stdin, caller)
    return subprocess.run([binary(real), *args], input=stdin, capture_output=capture, env=env, timeout=timeout)


def run_argv(environment: str, cmd: list[str], *, real: bool = False) -> list[str]:
    """argv for `op run --environment <id> -- cmd`, for callers that need to exec or stream."""
    args = ["run", "--environment", environment, "--", *cmd]
    check(args)
    return [binary(real), *args]
