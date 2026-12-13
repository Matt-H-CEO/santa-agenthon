"""Compatibility shim for ./trial: the same CLI, now backed by mouth.mouth, the one request builder.

  python -m mouth.skeleton --sheet <file> --run-dir <dir> --mode live|cached

Pins are not required here (the trial runs before elf-mouth holds them). Switch trial to
`python -m mouth.mouth` once the pins exist, then delete this file.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mouth.mouth import main  # noqa: E402

if __name__ == "__main__":
    main(require_pins=False)
