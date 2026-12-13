"""Find copies of fingerprinted secrets in bytes, without ever holding the secrets.

Pass 1 slides one keyed hash of a WINDOW-byte window over every byte position; a hit on a prefix
hash is verified against the full-length keyed hash. Pass 2 catches values split across lines:
it rejoins each line break (a real one, or a literal \\n inside JSON) with nothing and with one
space, and checks only the windows that cross a join, plus pass-1 prefix hits that failed to verify.
"""
import bisect
import hashlib
import re
from collections import defaultdict
from typing import NamedTuple

JOIN = re.compile(rb"[ \t]*(?:\r?\n|\\r\\n|\\n)[ \t]*")


class Hit(NamedTuple):
    start: int   # offset in the original bytes
    end: int
    vid: int     # which value (an index, never the value)
    kind: str


class Matcher:
    def __init__(self, fps: dict):
        self.window = fps["window"]
        self._h = hashlib.blake2b(key=bytes.fromhex(fps["key"]), digest_size=16)
        by_prefix = defaultdict(list)
        for f in fps["fps"]:
            by_prefix[bytes.fromhex(f["p"])].append((f["len"], bytes.fromhex(f["h"]), f["v"], f["kind"]))
        self.by_prefix = {p: sorted(c, key=lambda x: -x[0]) for p, c in by_prefix.items()}  # longest first

    def _digest(self, b) -> bytes:
        h = self._h.copy()
        h.update(b)
        return h.digest()

    def _verify(self, mv, i: int, cands):
        for n, full, vid, kind in cands:
            if i + n <= len(mv) and self._digest(mv[i:i + n]) == full:
                return n, vid, kind
        return None

    def find(self, data: bytes) -> list[Hit]:
        mv, w, lookup, cp = memoryview(data), self.window, self.by_prefix.get, self._h.copy
        hits, pending, i, last = [], [], 0, len(data) - w
        while i <= last:
            h = cp()
            h.update(mv[i:i + w])
            cands = lookup(h.digest())
            if cands:
                m = self._verify(mv, i, cands)
                if m:
                    hits.append(Hit(i, i + m[0], m[1], m[2]))
                    i += m[0]
                    continue
                pending.append(i)
            i += 1
        return self._joined(data, hits, pending)

    def _joined(self, data: bytes, hits: list[Hit], pending: list[int]) -> list[Hit]:
        runs = [(m.start(), m.end()) for m in JOIN.finditer(data)]
        if not runs:
            return hits
        run_starts = [s for s, _ in runs]
        taken = [(h.start, h.end) for h in hits]
        found = {h.start for h in hits}
        for joiner in (b"", b" "):
            text, jpos, shift = bytearray(), [], []  # shift[k]: original - joined, after join k
            prev, removed = 0, 0
            for s, e in runs:
                text += data[prev:s]
                jpos.append(len(text))
                text += joiner
                removed += (e - s) - len(joiner)
                shift.append(removed)
                prev = e
            text += data[prev:]
            mv, w, n_join = memoryview(bytes(text)), self.window, len(joiner)

            def to_orig(p: int) -> int:  # byte index, joined -> original
                k = bisect.bisect_right(jpos, p) - 1
                if k < 0:
                    return p
                return runs[k][0] if p < jpos[k] + n_join else p + shift[k]

            def to_joined(o: int) -> int:  # byte index, original -> joined
                k = bisect.bisect_right(run_starts, o) - 1
                if k < 0:
                    return o
                return jpos[k] if o < runs[k][1] else o - shift[k]

            starts = {to_joined(p) for p in pending}
            for j in jpos:
                starts.update(range(max(0, j - w + 1), j + n_join))
            for p in sorted(starts):
                if p + w > len(mv):
                    continue
                cands = self.by_prefix.get(self._digest(mv[p:p + w]))
                m = cands and self._verify(mv, p, cands)
                if not m:
                    continue
                o_start, o_end = to_orig(p), to_orig(p + m[0] - 1) + 1
                if o_start in found or any(a < o_end and o_start < b for a, b in taken):
                    continue
                found.add(o_start)
                taken.append((o_start, o_end))
                hits.append(Hit(o_start, o_end, m[1], m[2]))
        return sorted(hits)
