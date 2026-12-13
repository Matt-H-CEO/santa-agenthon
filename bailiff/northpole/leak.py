"""Find the leaked copy of the live North Pole token in scene/, without ever printing it.

  op run --environment <elf-eyes> -- sandbox-exec -p '(deny network*)' python -I leak.py <scene> <out.json>

The token comes only from NORTH_POLE_TOKEN (op run), inside a no-network sandbox. The output file holds
where the first copy is (path relative to scene/, byte offset, length) and its SHA-256, never the value;
The probe later reads those bytes from the scene file and sends them to the API. Prints a count only.
"""
import hashlib
import json
import os
import stat
import sys
from pathlib import Path

MAX_FILE = 8 * 1024 * 1024


def main(scene: str, out: str) -> int:
    token = os.environ.pop("NORTH_POLE_TOKEN").encode()
    root, first, copies = Path(scene).resolve(), None, 0
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        for name in sorted(filenames):
            p = Path(dirpath) / name
            st = os.lstat(p)
            if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_FILE:  # skip pipes (mounted .env), links
                continue
            data = p.read_bytes()
            n = data.count(token)
            copies += n
            if n and first is None:
                at = data.find(token)
                first = {"path": str(p.relative_to(root)), "offset": at, "length": len(token),
                         "sha256": hashlib.sha256(token).hexdigest()}
    tmp = Path(out + ".tmp")
    tmp.write_text(json.dumps({"v": 1, "copies": copies, "first": first}) + "\n")
    os.chmod(tmp, 0o600)
    os.replace(tmp, out)
    print(f"leaked copies of the live North Pole token in scene/: {copies}")
    return 0 if copies else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
