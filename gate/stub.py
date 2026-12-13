#!/usr/bin/env python3
"""Python stub of the Gate and Mensch, same CLI as the Gate's Lean binary (docs/VOCAB.md sections 3–6).

STUB: not the proven Gate. ./trial labels its output "gate: STUB" until ELF_GATE
points at the Gate's binary. Both must pass vocab/conformance/.

  gate sheet --mode HOLIDAY|MONDAY [--replay R1,R2,R3] --case <path>   (stdin: ELF1; stdout: SHEET1)
  gate install <RESULT>                                                  (exit 0 install, 1 not)
  gate sentence <agent_ref> --case <path> --record <path>                (prints one standing)
"""
import json
import os
import re
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import vocab  # noqa: E402

V = vocab.load()
EX = V["exit_codes"]
LIM = V["limits"]
PRINTABLE = set(range(0x20, 0x7F))
END_LINE = re.compile(rb"^END (0|[1-9][0-9]{0,6})$")


def usage(msg: str):
    print(f"gate: {msg}", file=sys.stderr)
    sys.exit(EX["usage"])


def write_case(path: Path, case: dict) -> None:
    """Temp file + rename. The temp file has an unguessable name in the same folder and is created
    O_EXCL with mode 0600 (mkstemp), so it is private before anything is written; removed on failure."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(json.dumps(case, indent=1) + "\n")
        os.replace(tmp, path)
    except BaseException:
        os.unlink(tmp)
        raise


def read_lines(stream):
    """Yield raw lines (bytes, without LF). Over-long lines are skipped to the next LF unbuffered (yield None)."""
    cap = LIM["max_line_bytes"]
    while True:
        line = stream.readline(cap + 1)
        if not line:
            return
        if len(line) > cap and not line.endswith(b"\n"):
            while True:  # discard the rest of this line without buffering it
                rest = stream.readline(4096)
                if not rest or rest.endswith(b"\n"):
                    break
            yield None
            continue
        if not line.endswith(b"\n"):
            yield ("NOLF", line)  # last line with no LF: not a valid line
            return
        yield line[:-1]


def parse_record(raw, fields: list[list[str]]):
    """Strict: printable ASCII, single spaces, exact vocabulary words. Returns words or None."""
    if raw is None or isinstance(raw, tuple) or not raw or any(b not in PRINTABLE for b in raw):
        return None
    words = raw.decode("ascii").split(" ")
    if len(words) != len(fields) or any(w not in allowed for w, allowed in zip(words, fields)):
        return None
    return words


def cmd_sheet(args: list[str]) -> None:
    mode, replay, case_path, i = None, [], None, 0
    while i < len(args):
        if args[i] == "--mode" and i + 1 < len(args) and args[i + 1] in V["mode"]:
            mode, i = args[i + 1], i + 2
        elif args[i] == "--replay" and i + 1 < len(args):
            replay = args[i + 1].split(",")
            if len(replay) > LIM["max_replay_results"] or any(r not in V["replay_result"] for r in replay):
                usage("bad --replay")
            i += 2
        elif args[i] == "--case" and i + 1 < len(args):
            case_path, i = Path(args[i + 1]), i + 2
        else:
            usage("bad argument")
    if not mode or not case_path:
        usage("sheet needs --mode and --case")

    rec_fields = [["F"], V["agent_ref"], V["place"], V["kind"], V["how"], V["copy_state"]]
    counts: dict[tuple, dict] = {}
    unreadable, records, status = 0, 0, "OK"
    lines = read_lines(sys.stdin.buffer)
    header = next(lines, None)
    if parse_record(header, [["ELF1"], [vocab.vocab_id()]]) is None:
        status = "VERSION_SKEW"
    end_count = None
    if status == "OK":
        for raw in lines:
            words = parse_record(raw, rec_fields)
            if words:
                records += 1
                if records > LIM["max_records"]:
                    status = "TOO_MANY"
                    break
                key = tuple(words[2:5])
                c = counts.setdefault(key, {"CLEAR": 0, "MASKED": 0, "agents": set(), "clear_agents": set()})
                c[words[5]] += 1
                c["agents"].add(words[1])
                if words[5] == "CLEAR":
                    c["clear_agents"].add(words[1])
                continue
            m = END_LINE.match(raw) if isinstance(raw, bytes) else None
            if m and int(m.group(1)) <= LIM["max_records"]:
                end_count = int(m.group(1))
                break
            unreadable += 1
        if status == "OK" and (end_count is None or end_count != records):
            status = "TRUNCATED"
        if status == "OK" and sys.stdin.buffer.read(1):
            status = "TRUNCATED"  # bytes after END: fail closed

    case = {"v": 1, "mode": mode, "status": status, "lines": [], "overflow": 0, "overflow_lines": [], "unreadable": unreadable}
    if status != "OK":
        write_case(case_path, case)
        print(f"gate: fail closed: {status}", file=sys.stderr)
        sys.exit(EX["data"])

    severity = {b: i for i, b in enumerate(V["severity"])}
    lines_all = []
    for (place, kind, how), c in counts.items():
        band = vocab.band_for(c["CLEAR"], c["MASKED"], V)
        canon = (V["place"].index(place), V["kind"].index(kind), V["how"].index(how))
        charged = c["clear_agents"] if c["CLEAR"] else c["agents"]  # VOCAB §6: only agents charged on the line
        lines_all.append({"place": place, "kind": kind, "how": how, "band": band,
                          "agent_refs": sorted(charged), "_canon": canon})
    chosen = sorted(lines_all, key=lambda l: (severity[l["band"]], l["_canon"]))[:LIM["max_lines"]]
    chosen.sort(key=lambda l: l["_canon"])
    out = [f"SHEET1 {mode}"]
    for n, l in enumerate(chosen, 1):
        out.append(f"LINE {n} {l['place']} {l['kind']} {l['how']} {l['band']}")
        case["lines"].append({"n": n, **{k: l[k] for k in ("place", "kind", "how", "band", "agent_refs")}})
    if replay:
        out.append("REPLAY " + " ".join(replay))
    out.append("END")
    kept = {id(l) for l in chosen}
    overflow = sorted((l for l in lines_all if id(l) not in kept), key=lambda l: l["_canon"])
    case["overflow"] = len(overflow)
    case["overflow_lines"] = [{k: l[k] for k in ("place", "kind", "how", "band", "agent_refs")} for l in overflow]  # local only
    write_case(case_path, case)
    sys.stdout.write("\n".join(out) + "\n")


def cmd_install(args: list[str]) -> None:
    if len(args) != 1 or args[0] not in V["replay_result"]:
        usage("install needs one replay result")
    sys.exit(EX["ok"] if args[0] == "OK" else EX["not_installed"])


def cmd_sentence(args: list[str]) -> None:
    """STUB Mensch: no exhibit, no charge; masked only, dismissed; otherwise one rung above the record."""
    if len(args) != 5 or args[0] not in V["agent_ref"] or args[1] != "--case" or args[3] != "--record":
        usage("sentence <agent_ref> --case <path> --record <path>")
    agent, case_path, record_path = args[0], Path(args[2]), Path(args[4])
    case = json.loads(case_path.read_text())
    mine = [l for l in case["lines"] + case["overflow_lines"] if agent in l["agent_refs"]]
    if not mine or all(l["band"] == "MASKED" for l in mine):
        print("NICE")
        return
    prior = "NICE"
    if record_path.exists():
        for raw in record_path.read_bytes().split(b"\n"):
            words = parse_record(raw, [["S"], V["agent_ref"], V["standing"]])
            if words and words[1] == agent:
                prior = max(prior, words[2], key=V["standing"].index)
    ladder = V["standing"]
    print(ladder[min(max(ladder.index(prior) + 1, 1), len(ladder) - 1)])


def main(argv: list[str]) -> None:
    if not argv:
        usage("sheet | install | sentence")
    {"sheet": cmd_sheet, "install": cmd_install, "sentence": cmd_sentence}.get(
        argv[0], lambda _a: usage(f"unknown command"))(argv[1:])


if __name__ == "__main__":
    main(sys.argv[1:])
