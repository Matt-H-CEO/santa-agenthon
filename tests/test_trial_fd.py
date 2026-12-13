"""./trial hands the Elf's row stream to the child as fd 3, even when the parent has many files open."""
import importlib.util
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("trial", ROOT / "scripts" / "trial.py")
trial = importlib.util.module_from_spec(spec)
spec.loader.exec_module(trial)


def test_child_writes_fd3_with_many_files_open(tmp_path):
    held = [tempfile.TemporaryFile() for _ in range(8)]  # push the rows file well past fd 3
    try:
        before = os.fstat(3) if _open(3) else None
        with open(tmp_path / "rows", "wb") as rows:
            assert rows.fileno() != 3
            p = trial.run_with_fd3([sys.executable, "-c", "import os; os.write(3, b'row-1\\n')"], rows)
        assert p.returncode == 0, p.stderr
        assert (tmp_path / "rows").read_bytes() == b"row-1\n"
        after = os.fstat(3) if _open(3) else None
        assert (before and after and (before.st_ino, before.st_dev) == (after.st_ino, after.st_dev)) or (before is None and after is None)
    finally:
        for f in held:
            f.close()


def _open(fd: int) -> bool:
    try:
        os.fstat(fd)
        return True
    except OSError:
        return False
