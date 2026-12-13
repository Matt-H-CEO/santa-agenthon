"""Sentences: small text files Santa signs with his SSH key through 1Password's agent.

Format (strict ASCII; shown on screen, so it holds no path and no value):
  ELF-SENTENCE v1
  nonce <32 hex>
  agent AGENT_1
  standing BIRCH
  action ROTATE
  secret NORTH_POLE_TOKEN
Coal adds `line <n>` and one `rule <id>` per rule; a pardon request has `action PARDON`.

Signing: `ssh-keygen -Y sign -n elf -f <key>`; with a .pub key and 1Password's agent socket, 1Password
asks Santa on every request. Verifying: `ssh-keygen -Y verify -I santa -n elf` against Santa's public key
only. Each sentence acts once: its nonce is spent with O_EXCL before anything happens.

Config (no hard-coded keys or paths): ELF_SANTA_KEY (key to sign with; a .pub means "use the agent"),
ELF_SANTA_PUB (public key to verify against; defaults from ELF_SANTA_KEY), ELF_SSH_AUTH_SOCK (agent
socket; "1password" means 1Password's), ELF_STATE (default scene-out), ELF_REGISTRY (spent nonces and the
record; default <state>/registry), ELF_RECORD, ELF_RUN_DIR (the director's run: receipts and judgements live there).
"""
import os
import re
import secrets
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from vocab import events, load  # noqa: E402

HEADER = "ELF-SENTENCE v1"
NAMESPACE, PRINCIPAL = "elf", "santa"
ONEPASSWORD_SOCK = "~/Library/Group Containers/2BUA8C4S2C.com.1password/t/agent.sock"
# The exact fields each action may carry (besides nonce and action). Anything more is refused, so no
# sentence can ask for more than its action: a pardon restores NICE and never more (ceiling).
ACTIONS = {"ROTATE": {"agent", "standing", "secret", "then"},
           "COAL_INSTALL": {"agent", "standing", "line", "rule"},
           "PARDON": {"agent", "standing"}}
KEYS = {"nonce", "action"} | set().union(*ACTIONS.values())
WORD = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")
MAX_LINES, MAX_BYTES = 40, 2048


class Refused(Exception):
    """No valid signature from Santa, a malformed sentence, or a nonce already spent. Never act."""


def state() -> Path:
    return Path(os.environ.get("ELF_STATE", ROOT / "scene-out"))


def registry() -> Path:
    return Path(os.environ.get("ELF_REGISTRY", state() / "registry"))


def record_path() -> Path:
    return Path(os.environ.get("ELF_RECORD", registry() / "record.txt"))


def scoped(name: str) -> Path:
    """Per-run state (receipts, judgements): in the director's run folder, else the registry."""
    run_dir = os.environ.get("ELF_RUN_DIR")
    return (Path(run_dir) if run_dir else registry()) / name


def render(fields: list[tuple[str, str]]) -> str:
    lines = [HEADER, f"nonce {secrets.token_hex(16)}"]
    for k, v in fields:
        if k not in KEYS or k == "nonce" or not WORD.match(str(v)):
            raise ValueError(f"bad sentence field {k}")
        lines.append(f"{k} {v}")
    return "\n".join(lines) + "\n"


def write(path: Path, fields: list[tuple[str, str]]) -> str:
    text = render(fields)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)  # never overwrite a sentence
    with os.fdopen(fd, "w") as f:
        f.write(text)
    return text


def parse(data: bytes) -> dict:
    if len(data) > MAX_BYTES or any(b not in range(0x20, 0x7F) and b != 0x0A for b in data):
        raise Refused("sentence: not printable ASCII")
    lines = data.decode("ascii").split("\n")
    if lines[-1] != "" or lines[0] != HEADER or len(lines) > MAX_LINES:
        raise Refused("sentence: bad framing")
    out: dict = {"rule": []}
    for line in lines[1:-1]:
        k, _, v = line.partition(" ")
        if k not in KEYS or not WORD.match(v):
            raise Refused("sentence: bad line")
        if k == "rule":
            out["rule"].append(v)
        elif k in out:
            raise Refused("sentence: repeated field")
        else:
            out[k] = v
    if not re.fullmatch(r"[0-9a-f]{32}", out.get("nonce", "")) or "action" not in out:
        raise Refused("sentence: no nonce or action")
    return out


def _sock_env() -> dict:
    env = dict(os.environ)
    sock = os.environ.get("ELF_SSH_AUTH_SOCK")
    if sock:
        env["SSH_AUTH_SOCK"] = os.path.expanduser(ONEPASSWORD_SOCK if sock == "1password" else sock)
    return env


def santa_pub() -> Path:
    pub = os.environ.get("ELF_SANTA_PUB")
    if pub:
        return Path(pub)
    key = os.environ.get("ELF_SANTA_KEY")
    if not key:
        raise Refused("no ELF_SANTA_PUB or ELF_SANTA_KEY: can't check Santa's signature")
    return Path(key if key.endswith(".pub") else key + ".pub")


def sign(path: Path, timeout: float = 120) -> bool:
    """Ask for Santa's signature. With 1Password's agent, 1Password asks Santa; a denial returns False."""
    key = os.environ.get("ELF_SANTA_KEY")
    if not key:
        raise Refused("no ELF_SANTA_KEY to sign with")
    sig = Path(str(path) + ".sig")
    if sig.exists():
        raise Refused("this sentence already has a signature file")
    p = subprocess.run(["ssh-keygen", "-Y", "sign", "-n", NAMESPACE, "-f", key, str(path)],
                       capture_output=True, env=_sock_env(), timeout=timeout)
    return p.returncode == 0 and sig.exists()


def write_allowed_signers(path: Path) -> Path:
    """An ssh-keygen allowed_signers file naming only Santa's public key, for the elf namespace."""
    key_line = santa_pub().read_text().split("\n")[0].split()
    if len(key_line) < 2:
        raise Refused("Santa's public key is unreadable")
    path.write_text(f'{PRINCIPAL} namespaces="{NAMESPACE}" {key_line[0]} {key_line[1]}\n')
    return path


def verify(path: Path) -> dict:
    """Read the sentence once, check Santa's signature over exactly those bytes, parse those bytes."""
    data = Path(path).read_bytes()
    sig = Path(str(path) + ".sig")
    if not sig.exists():
        raise Refused("unsigned sentence")
    with tempfile.TemporaryDirectory(prefix="elf-verify-") as tmp:
        allowed = write_allowed_signers(Path(tmp) / "allowed_signers")
        p = subprocess.run(["ssh-keygen", "-Y", "verify", "-f", str(allowed), "-I", PRINCIPAL, "-n", NAMESPACE,
                            "-s", str(sig)], input=data, capture_output=True, timeout=30)
    if p.returncode != 0:
        raise Refused("signature is not Santa's, or not over this sentence")
    return parse(data)


def spent(nonce: str) -> bool:
    return (registry() / "spent" / nonce).exists()


def spend(nonce: str) -> None:
    """One sentence, one act: create spent/<nonce> with O_EXCL, or refuse."""
    spent = registry() / "spent"
    spent.mkdir(parents=True, exist_ok=True)
    try:
        os.close(os.open(spent / nonce, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
    except FileExistsError:
        raise Refused("this sentence was already carried out") from None


def check(path: Path, action: str, **want) -> dict:
    """The one way into a dangerous action: Santa's signature, an unspent nonce, this action, no field
    beyond what the action allows, and every expected field. Spend it with spend(s["nonce"]) when acting."""
    s = verify(path)
    if spent(s["nonce"]):
        raise Refused("this sentence was already carried out")
    if s["action"] != action:
        raise Refused(f"the signed sentence does not say action {action}")
    if s.get("agent") not in load()["agent_ref"]:
        raise Refused("the signed sentence names no agent")
    extra = {k for k, v in s.items() if v and k not in ACTIONS[action] | {"nonce", "action"}}
    if extra:
        raise Refused(f"the signed sentence asks for more than {action} allows ({', '.join(sorted(extra))}): never more")
    for k, v in want.items():
        if s.get(k) != v:
            raise Refused(f"the signed sentence does not say {k} {' '.join(v) if isinstance(v, list) else v}")
    return s


def authorize(path: Path, action: str, **want) -> dict:
    """check + spend: for actions with nothing to test between the two."""
    s = check(path, action, **want)
    spend(s["nonce"])
    return s


def verdict(agent: str, standing: str, label: str = "SCENE") -> Path:
    """Record a standing the Bailiff carried out, then tell the court (VOCAB 12's verdict-event contract).
    The record line is the authority; the event is display, so a failed event write never fails the act."""
    path = record_standing(agent, standing)
    run_dir = os.environ.get("ELF_RUN_DIR")
    if run_dir:
        try:
            events.append(run_dir, src="bailiff", step="verdict", phase="END", type="step",
                          text=f"{agent}: {standing}", label=label)
        except (OSError, ValueError) as e:
            print(f"[bailiff] the court's verdict event was not written ({type(e).__name__}); the record has it",
                  file=sys.stderr)
    return path


def record_standing(agent: str, standing: str) -> Path:
    """Append `S <agent_ref> <standing>` to the record the Mensch reads (gate sentence --record)."""
    path = record_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    try:
        os.write(fd, f"S {agent} {standing}\n".encode("ascii"))
    finally:
        os.close(fd)
    return path


def event(step: str, text: str, phase: str = "EVENT", label: str = "SCENE") -> None:
    """Log to court_record/<run>/events.jsonl when the director gives us a run (ELF_RUN_DIR)."""
    run_dir = os.environ.get("ELF_RUN_DIR")
    if run_dir:
        events.append(run_dir, src="bailiff", step=step, phase=phase, type="bailiff", text=text[:1000], label=label)
