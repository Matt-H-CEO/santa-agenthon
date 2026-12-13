"""Test, then use: does `op environment secret get` print a stored value?

  python -I bailiff/verify_stored.py test [--create]   (real op; 1Password asks. --create on the first run only)

This writes one canary to 1Password, so it runs only once that write is approved.

The only file allowed to run `op environment secret get` (vocab/op.py checks the caller). It never
prints the command's output: only the
exit code, the byte and line counts, and whether any form of the canary is in it.
1. a fresh canary, in memory, stored as ELF_GET_TEST in elf-eyes with exactly one op call: `secret create`
   on the first run (--create), `secret edit` after that. One fixed name, so runs never pile up secrets;
2. `op environment secret get ELF_GET_TEST --environment <elf-eyes>`, output captured in memory;
3. report the exit code, the byte count and whether any encoding of the canary is in the output.
PASS: exit 0 and no form of the canary. FAIL: any form appears, so the command joins the banned list.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from vocab import op  # noqa: E402
from bailiff.birch import contains_value, eyes_env, store  # noqa: E402
from bailiff.coal import new_canary  # noqa: E402

CALLER = "bailiff/verify_stored.py"
NAME = "ELF_GET_TEST"
def test(create: bool = False) -> int:
    env_id = eyes_env()
    canary = new_canary().encode()
    verb = "create" if create else "edit"
    try:
        store(env_id, NAME, canary, verb=verb)
    except RuntimeError as e:
        hint = "" if create else " (if it doesn't exist yet, rerun with --create; if 1Password said no, just rerun)"
        print(f"[verify_stored] could not store the canary {NAME} cleanly ({e}){hint}; not testing")
        return 2
    print(f"[verify_stored] stored a fresh canary as {NAME} in elf-eyes (secret {verb})")
    got = op.run(["environment", "secret", "get", NAME, "--environment", env_id], caller=CALLER, timeout=60)
    blob = got.stdout + got.stderr
    leaked = contains_value(blob, canary)
    del canary
    print(f"[verify_stored] op environment secret get: exit {got.returncode}, {len(blob)} bytes, "
          f"canary in output: {'YES' if leaked else 'no'}")
    if leaked:
        print("[verify_stored] FAIL: it prints stored values. Add `op environment secret get` to the banned list.")
        return 1
    print(f"[verify_stored] output shape: {blob.count(bytes([10]))} lines (never printed)")
    if got.returncode != 0:
        print("[verify_stored] no result: the command failed (unsupported by fake-op, or not in this CLI)")
        return 2
    print("[verify_stored] PASS: exit 0 and no form of the canary in the output")
    return 0


if __name__ == "__main__":
    import argparse

    class Parser(argparse.ArgumentParser):
        def error(self, message):
            self.print_usage(sys.stderr)
            print(f"verify_stored.py: {message}", file=sys.stderr)
            sys.exit(64)

    p = Parser(prog="verify_stored.py", allow_abbrev=False)
    p.add_argument("cmd", choices=["test"])
    p.add_argument("--create", action="store_true", help="first run only: create ELF_GET_TEST instead of editing it")
    sys.exit(test(create=p.parse_args().create))
