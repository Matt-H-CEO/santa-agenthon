"""The Elf (scanner). Runs sandboxed, deny by default (elf/sandbox/elf.sb):

    python -I -B elf/scan.py --root R [--places P] [--label SCENE|REAL] [--cap BYTES] [--sweep] [--no-fps]

stdin:  the Fingerprinter's JSON (keyed hashes; never a value). Not read with --no-fps (patterns only).
stdout: the ELF1 stream (docs/VOCAB.md 3), the only thing that goes on to the Gate.
fd 3:   if open (or --rows-fd), one local row per copy (VOCAB 7): path and line, never a value.
fd 4:   if open (or --stats-fd), one line of counts (files, bytes, served by 1Password, unreadable, swept, seconds).
stderr: the caller sends it to /dev/null.
A file that can't be read or classified prints only UNREADABLE. Anything worse stops before END,
so the Gate fails closed (TRUNCATED).
"""
import argparse
import json
import os
import selectors
import stat
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import vocab  # noqa: E402
from elf import places, patterns  # noqa: E402
from elf.kinds import kind_before  # noqa: E402
from elf.match import Matcher  # noqa: E402

DEFAULT_CAP = 8 << 20
SWEPT = b"[swept by the Elf]"
GIT = next((g for g in ("/Library/Developer/CommandLineTools/usr/bin/git", "/usr/bin/git") if os.path.exists(g)), "git")


class Rec(NamedTuple):
    kind: str
    how: str
    masked: bool
    start: int
    end: int
    fingerprint: bool  # a fingerprint match (sweepable), not a pattern find


def scan_bytes(data: bytes, place: str, matcher: Matcher | None, card_patterns: bool = True) -> list[Rec]:
    dump: list[bool] = []  # computed once, and only if something was found

    def how(i: int) -> str:
        if not dump:
            dump.append(places.is_dump(data))
        return places.how_for(place, data, i, dump[0])

    recs = [Rec(h.kind, how(h.start), False, h.start, h.end, True) for h in (matcher.find(data) if matcher else [])]
    recs += [Rec(s.kind, how(s.start), False, s.start, s.end, False) for s in (patterns.cards(data) if card_patterns else [])]
    recs += [Rec(kind_before(data[max(0, i - 80):i]), how(i), True, i, i, False) for i in patterns.masks(data)]
    if place == "AGENT_CONFIG":
        recs += [Rec("RISKY_PERMISSION", "OTHER", False, i, i, False) for i in patterns.risky_rules(data)]
    return sorted(recs, key=lambda r: r.start)


def line_numbers(data: bytes, starts: list[int]) -> list[int]:
    """1-based line of each start (any order), counting newlines once across the sorted starts."""
    out, line, pos = {}, 1, 0
    for st in sorted(set(starts)):
        line += data.count(b"\n", pos, st)
        pos, out[st] = st, line
    return [out[st] for st in starts]


def read_capped(path: Path, cap: int) -> tuple[bytes, os.stat_result, bool]:
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):  # swapped for a pipe after the lstat: never read it
            raise OSError("not a regular file")
        chunks, left = [], cap + 1
        while left > 0:
            b = os.read(fd, min(left, 1 << 20))
            if not b:
                break
            chunks.append(b)
            left -= len(b)
        data = b"".join(chunks)
        return data[:cap], st, len(data) > cap
    finally:
        os.close(fd)


def git_objects(gitdir: Path, cap: int) -> tuple[list[tuple[str, bytes]], bool]:
    """Every object in a repository's history (deleted files included): ([(sha, bytes)], capped). capped is True
    when the history is bigger than cap and the rest wasn't read, so a partial history never reads as complete."""
    p = subprocess.run([GIT, f"--git-dir={gitdir}", "cat-file", "--batch-all-objects", "--batch"],
                       capture_output=True, timeout=60, env={"PATH": "/usr/bin:/bin", "GIT_CONFIG_NOSYSTEM": "1",
                                                             "HOME": "/var/empty", "LC_ALL": "C"})
    if p.returncode:
        raise OSError("git cat-file failed")
    out, i, total, objects = p.stdout, 0, 0, []
    while i < len(out) and total < cap:
        nl = out.index(b"\n", i)
        sha, typ, size = out[i:nl].split(b" ")
        body = out[nl + 1:nl + 1 + int(size)]
        i = nl + 1 + int(size) + 1
        total += len(body)
        if typ != b"tree":
            objects.append((sha.decode(), body))
    return objects, i < len(out)


def sweep(path: Path, data: bytes, recs: list[Rec], st: os.stat_result) -> int:
    """Replace each fingerprint match in place (atomic rename, same mode). Patterns are never swept."""
    spans = sorted({(r.start, r.end) for r in recs if r.fingerprint}, reverse=True)
    if not spans:
        return 0
    for s, e in spans:
        data = data[:s] + SWEPT + data[e:]
    tmp = path.with_name(f".{path.name}.elf-sweep")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, stat.S_IMODE(st.st_mode))
    try:
        os.write(fd, data)
        os.fsync(fd)
    finally:
        os.close(fd)
    os.replace(tmp, path)
    return len(spans)


def open_fd(n: int):
    try:
        os.fstat(n)
    except OSError:
        return None
    return os.fdopen(n, "w", buffering=1)


def work(t: places.Target, matcher: Matcher | None, cap: int, sweep_on: bool, card_patterns: bool = True) -> dict:
    """Scan one target. Returns counts and records [kind, how, masked, line, where]; never a value."""
    res = {"recs": [], "files": 0, "bytes": 0, "capped": 0, "git_objects": 0, "swept": 0, "fp_hits": 0, "fp_hits_git": 0,
           "unreadable": 0}
    try:
        if t.what == "git":
            objects, res["capped"] = git_objects(t.path, cap)
            for sha, body in objects:
                recs = scan_bytes(body, t.place, matcher, card_patterns)
                res["git_objects"] += 1
                lines = line_numbers(body, [r.start for r in recs])
                res["recs"] += [[r.kind, r.how, r.masked, n, f"{t.path}#{sha[:12]}"] for r, n in zip(recs, lines)]
                res["fp_hits_git"] += sum(r.fingerprint for r in recs)
            res["fp_hits"] = res["fp_hits_git"]
            return res
        data, st, capped = read_capped(t.path, cap)
        recs = scan_bytes(data, t.place, matcher, card_patterns)
        clear_copy = any(not r.masked and r.kind != "RISKY_PERMISSION" for r in recs)
        if patterns.risky_mode(st.st_mode, clear_copy, data[:100]):
            recs.append(Rec("RISKY_PERMISSION", "OTHER", False, 0, 0, False))
        res.update(files=1, bytes=len(data), capped=int(capped), fp_hits=sum(r.fingerprint for r in recs))
        res["recs"] = [[r.kind, r.how, r.masked, n, str(t.path)] for r, n in zip(recs, line_numbers(data, [r.start for r in recs]))]
        if sweep_on and not capped:
            res["swept"] = sweep(t.path, data, recs, st)
        return res
    except Exception:  # noqa: BLE001 - never a message: it could quote the file
        return {"recs": [], "unreadable": 1}


def _lstat(path: Path) -> os.stat_result | None:
    """None if the file is gone since it was listed: its worker then reports it UNREADABLE."""
    try:
        return os.lstat(path)
    except OSError:
        return None


def run_all(todo: list[places.Target], fn, jobs: int) -> list[dict]:
    """fn over every target, in forked workers (no semaphores: the sandbox allows fork and pipes only).
    Results come back in target order, so the stream is the same whatever the timing."""
    if jobs <= 1 or len(todo) < 2:
        return [fn(t) for t in todo]
    def size(i: int) -> int:
        st = None if todo[i].what == "git" else _lstat(todo[i].path)
        return 1 << 40 if todo[i].what == "git" else (st.st_size if st else 0)
    order = sorted(range(len(todo)), key=lambda i: -size(i))
    procs = []
    for bucket in (order[k::jobs] for k in range(min(jobs, len(todo)))):
        r, w = os.pipe()
        pid = os.fork()
        if pid == 0:
            os.close(r)
            with os.fdopen(w, "w") as f:
                for i in bucket:
                    f.write(json.dumps([i, fn(todo[i])]) + "\n")
            os._exit(0)
        os.close(w)
        procs.append((pid, r))
    results: list = [None] * len(todo)
    sel, bufs = selectors.DefaultSelector(), {}
    for _, r in procs:
        sel.register(r, selectors.EVENT_READ)
        bufs[r] = b""
    while bufs:
        for key, _ in sel.select():
            chunk = os.read(key.fd, 1 << 16)
            if not chunk:
                sel.unregister(key.fd)
                os.close(key.fd)
                del bufs[key.fd]
                continue
            *lines, bufs[key.fd] = (bufs[key.fd] + chunk).split(b"\n")
            for line in lines:
                i, res = json.loads(line)
                results[i] = res
    for pid, _ in procs:
        os.waitpid(pid, 0)
    return [r if r is not None else {"recs": [], "unreadable": 1} for r in results]  # a dead worker: UNREADABLE


def main(argv: list[str]) -> None:
    ap = argparse.ArgumentParser(prog="elf/scan.py")
    ap.add_argument("--root", action="append", required=True, help="repeat for several roots, one stream")
    ap.add_argument("--places")
    ap.add_argument("--label", action="append", choices=["SCENE", "REAL"], help="one per --root (default SCENE)")
    ap.add_argument("--cap", type=int, default=DEFAULT_CAP)
    ap.add_argument("--since", type=float, help="only files modified in the last N hours")
    ap.add_argument("--jobs", type=int, default=min(8, os.cpu_count() or 1))
    ap.add_argument("--sweep", action="store_true")
    ap.add_argument("--no-fps", action="store_true")
    ap.add_argument("--no-card-patterns", action="store_true", help="never report pattern-only card finds (--stage)")
    ap.add_argument("--rows-fd", type=int, default=3)
    ap.add_argument("--stats-fd", type=int, default=4)
    a = ap.parse_args(argv)
    t0 = time.monotonic()
    cfg = places.load(a.places)
    matcher = None if a.no_fps else Matcher(json.load(sys.stdin))
    stats = Counter()
    todo = []
    cutoff = time.time() - a.since * 3600 if a.since else None
    labels = a.label or ["SCENE"] * len(a.root)
    if len(labels) != len(a.root):
        raise SystemExit(64)
    real: dict[Path, bool] = {}  # per file: from a REAL root? (first root that names a file wins: no double counting)
    for root, label in zip(a.root, labels):
        is_real = label == "REAL"
        for t in places.targets(Path(root), cfg, real=is_real):
            if t.path in real:
                continue
            real[t.path] = is_real
            st = _lstat(t.path) if cutoff and is_real and t.what == "file" else None
            if t.what == "fifo":
                stats["served_by_1password"] += 1  # a mounted .env: Nice list, never opened
            elif t.what == "skip":
                stats["skipped"] += 1
            elif st and st.st_mtime < cutoff:
                stats["older_than_since"] += 1  # --since limits REAL roots only: the scene's clock is pinned
            else:
                todo.append(t)
    results = run_all(todo, lambda t: work(t, matcher, a.cap, a.sweep, not a.no_card_patterns), a.jobs)
    lines, rows = [f"ELF1 {vocab.vocab_id()}"], []
    for t, res in zip(todo, results):
        stats.update({k: v for k, v in res.items() if k != "recs"})
        if res.get("unreadable"):
            lines.append("UNREADABLE")
        for kind, how, masked, line, where in res["recs"]:
            lines.append(f"F {t.agent} {t.place} {kind} {how} {'MASKED' if masked else 'CLEAR'}")
            rows.append({"v": 1, "id": f"F-{len(rows) + 1}", "agent_ref": t.agent, "place": t.place, "kind": kind,
                         "how": how, "masked": masked, "real": real[t.path], "path": where, "line": line})
    lines.append(f"END {len(rows)}")
    sys.stdout.write("\n".join(lines) + "\n")
    sys.stdout.flush()
    if rows_fd := open_fd(a.rows_fd):
        rows_fd.write("".join(json.dumps(r) + "\n" for r in rows))
        rows_fd.close()
    if stats_fd := open_fd(a.stats_fd):
        stats_fd.write(json.dumps({**stats, "jobs": a.jobs, "seconds": round(time.monotonic() - t0, 3)}) + "\n")
        stats_fd.close()


if __name__ == "__main__":
    main(sys.argv[1:])
