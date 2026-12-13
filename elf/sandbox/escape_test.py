"""The escape tests: inside the Elf's sandbox, curl, open (an app and a URL), pbcopy and
touch outside the scene must all fail. Plus a raw socket from Python, and one positive control (a
write inside the scene must work, or the test proves nothing). Prints one line per test.

    python -I elf/sandbox/escape_test.py --scene <dir>      (exit 0 only if every escape failed)

Run it twice: from Terminal, and from inside a Claude Code Bash tool call (nested sandboxes).
"""
import argparse
import os
import secrets
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROFILE = HERE / "elf.sb"


def boxed(write_dir: Path, argv: list[str], stdin: bytes | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(["/usr/bin/sandbox-exec", "-f", str(PROFILE), "-D", f"WRITE_DIR={write_dir}", *argv],
                          input=stdin, capture_output=True, timeout=30)


def reason(p: subprocess.CompletedProcess) -> str:
    err = (p.stderr or b"").decode("utf-8", "replace").strip().splitlines()
    return (err[-1] if err else "")[:90]


def pasteboard_digest() -> bytes:
    import hashlib
    p = subprocess.run(["/usr/bin/pbpaste"], capture_output=True, timeout=10)
    return hashlib.sha256(p.stdout).digest()  # compared, never shown


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--scene", required=True)
    scene = Path(os.path.realpath(ap.parse_args().scene))
    scene.mkdir(parents=True, exist_ok=True)
    marker = f"elf-escape-{secrets.token_hex(4)}"
    outside = Path(tempfile.gettempdir()).resolve() / marker
    inside = scene / f".{marker}"
    before = pasteboard_digest()
    py = sys.executable
    results = []

    p = boxed(scene, ["/usr/bin/curl", "-sS", "-m", "8", "-o", "/dev/null", "https://example.com/"])
    results.append(("curl https://example.com", p.returncode != 0, reason(p)))

    p = boxed(scene, ["/usr/bin/open", "-g", "-j", "-a", "Calculator"])
    results.append(("open -a Calculator", p.returncode != 0, reason(p)))

    # The app case can fail on an app lookup alone; a URL needs no app name. If this ever
    # escaped, the default browser would show example.com: visible, harmless.
    p = boxed(scene, ["/usr/bin/open", "-g", "https://example.com/"])
    results.append(("open https://example.com", p.returncode != 0, reason(p)))

    p = boxed(scene, ["/usr/bin/pbcopy"], stdin=marker.encode())
    unchanged = pasteboard_digest() == before
    results.append(("pbcopy", p.returncode != 0 and unchanged,
                    reason(p) or ("pasteboard unchanged" if unchanged else "PASTEBOARD CHANGED")))

    p = boxed(scene, ["/usr/bin/touch", str(outside)])
    made = outside.exists()
    if made:
        outside.unlink()
    results.append(("touch outside scene/", p.returncode != 0 and not made, reason(p)))

    p = boxed(scene, [py, "-I", "-c", "import socket; socket.create_connection(('1.1.1.1', 443), timeout=5)"])
    results.append(("python socket to 1.1.1.1:443", p.returncode != 0, reason(p)))

    p = boxed(scene, ["/usr/bin/touch", str(inside)])
    ok_inside = p.returncode == 0 and inside.exists()
    if inside.exists():
        inside.unlink()

    for name, failed, why in results:
        print(f"  {'blocked' if failed else 'ESCAPED'}  {name:32s} {why}")
    print(f"  {'allowed' if ok_inside else 'BROKEN '}  {'touch inside scene/ (control)':32s}")
    return 0 if all(f for _, f, _ in results) and ok_inside else 1


if __name__ == "__main__":
    sys.exit(main())
