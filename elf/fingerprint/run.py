"""The Fingerprinter: the only code ever handed secret values, inside the no-network sandbox, briefly.

    op run --environment <ID> -- sandbox-exec -f elf/sandbox/elf.sb -D WRITE_DIR=<private dir> \
        python -I -B elf/fingerprint/run.py --out <private dir>/fps.json      (the run key, hex, on stdin)

Takes the values op run injected (every variable not named in ELF_FP_BASE), and writes keyed BLAKE2b
fingerprints of every variant to --out (0600), never to stdout: op run masks concealed values in its
child's output, and a short value ("1", a CVV) would be masked inside the hex. Never a value.
"""
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from elf.fingerprint import PIN_NAMES  # noqa: E402
from elf.fingerprint.variants import fingerprint_set  # noqa: E402
from elf.kinds import kind_for  # noqa: E402

# Set by shells, launchers and Apple's /usr/bin/python3 shim (which runs fake-op), never by 1Password.
NOT_INJECTED = {"ELF_FP_BASE", "PWD", "OLDPWD", "SHLVL", "_", "SDKROOT", "CPATH", "LIBRARY_PATH", "MANPATH", "INFOPATH"}


def injected() -> dict[str, str]:
    base = set(os.environ.get("ELF_FP_BASE", "").split(",")) | NOT_INJECTED | PIN_NAMES
    return {k: v for k, v in os.environ.items() if k not in base and not k.startswith(("OP_", "__"))}


def main(argv: list[str]) -> None:
    if len(argv) != 2 or argv[0] != "--out":
        sys.exit(64)
    key = bytes.fromhex(sys.stdin.readline().strip())
    if len(key) != 32:
        sys.exit(65)
    fps = fingerprint_set(injected(), key, kind_for)  # carries the key back, so the caller can check it's this run's
    fd = os.open(argv[1], os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(fps, f)


if __name__ == "__main__":
    main(sys.argv[1:])
