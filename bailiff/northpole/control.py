"""Start, stop and probe the North Pole API; locate and replay its leaked copy (never printed).

The API always runs under `op run --environment <elf-eyes>` (through vocab/op.py, so ELF_OP picks
fake-op or the real op), in its own process group, so a restart picks up a rotated token.
"""
import hashlib
import http.client
import json
import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from vocab import op  # noqa: E402
from bailiff import sentence  # noqa: E402
from bailiff.coal import inside  # noqa: E402

HERE = Path(__file__).resolve().parent
NO_NETWORK = "(version 1)(allow default)(deny network*)"
DEFAULT_PORT = 8765


state_dir = sentence.state


def pidfile() -> Path:
    return state_dir() / "northpole.json"


def leakfile() -> Path:
    return state_dir() / "northpole-leak.json"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def port_open(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(0.2)
        return s.connect_ex(("127.0.0.1", port)) == 0


def start(env_id: str, port: int = DEFAULT_PORT, wait: float = 15.0) -> int:
    """Start the API under op run; return its process-group id once it answers."""
    if port_open(port):
        raise RuntimeError(f"port {port} is already in use: stop the old North Pole API first")
    argv = op.run_argv(env_id, [sys.executable, "-I", "-S", str(HERE / "api.py"), str(port)])
    proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            start_new_session=True)
    state_dir().mkdir(parents=True, exist_ok=True)
    pidfile().write_text(json.dumps({"pgid": proc.pid, "port": port}))
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"the North Pole API exited {proc.returncode} (op run failed or was denied?)")
        if port_open(port):
            return proc.pid
        time.sleep(0.02)
    stop()
    raise RuntimeError("the North Pole API did not start in time")


def stop() -> bool:
    if not pidfile().exists():
        return False
    info = json.loads(pidfile().read_text())
    leader = subprocess.run(["ps", "-ww", "-o", "command=", "-p", str(info["pgid"])], capture_output=True, text=True).stdout
    if str(HERE / "api.py") in leader:  # never signal a process group that isn't our API (stale pid reused)
        try:
            os.killpg(info["pgid"], signal.SIGTERM)
        except ProcessLookupError:
            pass
    deadline = time.monotonic() + 5
    while port_open(info["port"]) and time.monotonic() < deadline:
        time.sleep(0.02)
    pidfile().unlink()
    return True


def running_port() -> int:
    if not pidfile().exists():
        raise RuntimeError("the North Pole API is not running (elf northpole start)")
    return json.loads(pidfile().read_text())["port"]


def probe(token: bytes, port: int) -> int:
    """HTTP status for this token. The token goes only into the request to 127.0.0.1."""
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        conn.request("GET", "/", headers={"Authorization": "Bearer " + token.decode("latin-1")})
        return conn.getresponse().status
    finally:
        conn.close()


def locate(env_id: str, scene: Path) -> dict:
    """Run leak.py under op run, inside a no-network sandbox: where the live token's leaked copy is."""
    out = leakfile()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.unlink(missing_ok=True)  # never report an earlier run's count
    cmd = ["/usr/bin/sandbox-exec", "-p", NO_NETWORK, sys.executable, "-I", "-S", str(HERE / "leak.py"),
           str(scene), str(out)]
    p = subprocess.run(op.run_argv(env_id, cmd), capture_output=True, timeout=60)
    if p.returncode not in (0, 1) or not out.exists():
        raise RuntimeError(f"locating the leaked token failed (exit {p.returncode})")
    return json.loads(out.read_text())


def leaked_copy(scene: Path) -> bytes:
    """The leaked bytes, read from the scene file where locate() found them, checked against the hash."""
    info = json.loads(leakfile().read_text()) if leakfile().exists() else {}
    first = info.get("first")
    if not first:
        raise RuntimeError("no leaked copy located (elf northpole locate)")
    with open(inside(scene / first["path"], scene), "rb") as f:
        f.seek(first["offset"])
        data = f.read(first["length"])
    if hashlib.sha256(data).hexdigest() != first["sha256"]:
        raise RuntimeError("the leaked copy is no longer there (swept?): can't show the 401 honestly")
    return data


def probe_from_env(env_id: str, port: int) -> int:
    """The app side: a fresh op run hands the CURRENT token to a probe. Proves the app still works."""
    code = ("import os,sys,http.client as h;c=h.HTTPConnection('127.0.0.1',int(sys.argv[1]),timeout=5);"
            "c.request('GET','/',headers={'Authorization':'Bearer '+os.environ.pop('NORTH_POLE_TOKEN')});"
            "print(c.getresponse().status)")
    p = subprocess.run(op.run_argv(env_id, [sys.executable, "-I", "-S", "-c", code, str(port)]),
                       capture_output=True, timeout=60)
    out = p.stdout.decode().strip()
    return int(out) if p.returncode == 0 and out.isdigit() else -1
