"""The redraft loop (docs/VOCAB.md section 10): Grok drafts, the Bailiff replays, we try again, at most 3 drafts.

Run it during charges 1-3, never live in the climax. Rules are redrafted one line at a time. A line's rule
is every entry Grok gave with that id (one pattern can't cover --value, --value= and PGPASSWORD=).
Injected, so it's testable offline:
  gate_sheet(history: list[str]) -> sheet     the Gate's sheet; history becomes its REPLAY line (oldest first)
  ask(sheet) -> mouth.ask() result            one Grok call
  replay(line_id, rules) -> result            the Bailiff's replay: OK | MISSES_A_VARIANT | BLOCKS_NORMAL_WORK | BOTH
Prints what really happened: "Draft 1: misses a variant", ..., "Draft N: installed".
"""
import json
from pathlib import Path

from mouth.mouth import Abort
from vocab import events, load

PHRASE = {"OK": "installed", "MISSES_A_VARIANT": "misses a variant", "BLOCKS_NORMAL_WORK": "blocks normal work",
          "BOTH": "misses a variant and blocks normal work"}
REHEARSAL = Path(__file__).with_name("rehearsal_rules.json")
DRAFT_HOW = {"ARGUMENT", "DUMP", "ECHO"}                       # what mouth/envelope.json asks Grok to draft


def sheet_hows(sheet: str) -> dict[int, str]:
    """{line number: how} from the sheet's `LINE n place kind how band` rows."""
    return {int(w[1]): w[4] for ln in sheet.split("\n") if len(w := ln.split()) == 6 and w[0] == "LINE"}


def is_rule(r: dict) -> bool:
    """A usable rule: a DENY_BASH with a pattern, or a DENY_READ with a place (pattern NONE and place NONE mean "no rule fits")."""
    return r["pattern"] != "NONE" if r["action"] == "DENY_BASH" else r["place"] != "NONE"


def rules_for(answer: dict | None, line_id: int) -> list[dict]:
    return [r for r in answer["rules"] if r["id"] == line_id and is_rule(r)] if answer else []


def draftable(sheet: str, answer: dict | None) -> list[int]:
    """Lines to draft: those the envelope asks rules for (ARGUMENT, DUMP) plus any Grok volunteered, so a skipped line still reaches the fallback."""
    asked = {n for n, how in sheet_hows(sheet).items() if how in DRAFT_HOW}
    return sorted(asked | {r["id"] for r in (answer or {"rules": []})["rules"] if is_rule(r)})


def rehearsal_rules(sheet: str, line_id: int) -> list[dict]:
    """The rule set written ahead of time for this `how`; always shown labelled 'rehearsal rule'."""
    return [{"id": line_id, **rule} for rule in json.loads(REHEARSAL.read_text()).get(sheet_hows(sheet).get(line_id, ""), [])]


def redraft(sheet0: str, answer0: dict, *, gate_sheet, ask, replay, say=print, run_dir=None, out: list | None = None,
            focus: set[int] | None = None) -> list[dict]:
    """Returns one outcome per rule-bearing line: {id, rules, status: INSTALLED|REHEARSAL_RULE|NONE, drafts: [results], fallback}."""
    cap = load()["limits"]["max_replay_results"]
    out = [] if out is None else out          # the caller may pass a list to keep partial results if a later line fails

    def note(step, text):
        say(text)
        if run_dir:
            events.append(run_dir, src="mouth", step=step, phase="EVENT", type="draft", text=text, label="SCENE")

    for line_id in draftable(sheet0, answer0):
        rules, history, fallback = rules_for(answer0, line_id), [], None
        line_cap = cap if focus is None or line_id in focus else 1   # --focus: only those lines are redrafted live (safety-2: 12 calls, 646 s)
        for draft in range(1, line_cap + 1):
            result = replay(line_id, rules) if rules else "MISSES_A_VARIANT"     # no rule drafted is a missed draft
            note(f"draft-{line_id}-{draft}", f"Line {line_id}, draft {draft}: {PHRASE[result]}")
            if result == "OK":
                status = "INSTALLED"
                break
            history.append(result)
            if draft < line_cap:
                try:
                    rules = rules_for(ask(gate_sheet(history))["answer"], line_id)   # a bad answer is a missed draft
                except Abort:
                    raise                                   # a pin or key refusal, or a cached miss, must stop the loop, not be hidden
                except Exception as e:                      # network, credit or timeout: also a missed draft
                    rules = []
                    note(f"draft-{line_id}-{draft}-error", f"Line {line_id}: Grok call failed ({type(e).__name__})")
        else:
            rules = rehearsal_rules(sheet0, line_id)
            fallback = replay(line_id, rules) if rules else None             # the fallback is replayed too: never trusted blind
            ok = fallback == "OK"                                           # install nothing unless the replay says OK
            status, rules = ("REHEARSAL_RULE", rules) if ok else ("NONE", [])
            note(f"draft-{line_id}-fallback", f"Line {line_id}: " + (f"all {cap} drafts failed; " if line_cap == cap else "Grok's first rule missed; ") + (
                "using the rehearsal rule (labelled rehearsal rule)" if ok else "no rule installed"))
        out.append({"id": line_id, "rules": rules, "status": status, "drafts": history, "fallback": fallback})
    return out
