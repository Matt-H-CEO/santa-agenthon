"""The stage entry points for the `elf` dispatcher (elfcli.py). Stubs.

Contract: fn(argv: list[str]) -> int, where argv is everything after the subcommand.
Delete `fn.elf_stub = True` when a function is real.
"""
import sys


def _stub(name: str) -> int:
    print(f"elf {name}: not built yet", file=sys.stderr)
    return 69


def direct(argv: list[str]) -> int:
    return _stub("direct")


direct.elf_stub = True
