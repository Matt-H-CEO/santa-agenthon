# gate/: the Lean Gate and the Mensch

One binary, `gate`, written in Lean 4 (core only, no Mathlib). It reads the Elf's ELF1 stream and
writes the charge sheet, the only bytes from your machine that reach Grok (docs/VOCAB.md sections 3–6).

    gate sheet --mode HOLIDAY|MONDAY [--replay R1,R2,R3] --case <path>   stdin ELF1, stdout SHEET1
    gate install <RESULT>                                                  exit 0 install, 1 not
    gate sentence <agent_ref> --case <path> --record <path>                prints one standing

Use it with `ELF_GATE=gate/bin/gate-darwin-arm64` (the committed, proven build). `gate/stub.py`
is the Python stub with the same CLI; both pass `vocab/conformance/` with identical bytes.

## What is proven (gate/check-proofs.sh)

| Theorem | Says |
|---|---|
| `gate_closed`, `gate_closed_input` | every token on the sheet is a vocabulary word, a framing word (SHEET1, LINE, REPLAY, END) or a line number 1–16, for every sheet and so for every input |
| `bits_bound`, `bits_bound_input` | every sheet's code is below 2^207 |
| `code_injective`, `toFin_injective` | different sheets have different codes, so at most 2^207 sheets exist |
| `rows_keep_every_line` | rendering never drops a line |
| `no_vote` | the verdict is the same whatever Grok answered |
| `install_rule` | a rule is installed exactly when the replay result is OK |
| `masked_dismissed` | if every case-file line naming the agent is MASKED (1Password masked every copy on it), the case is dismissed (NICE) |
| `no_exhibit_no_charge` | any sentence but NICE has a case-file line (kept or overflow) behind it that names the agent and isn't MASKED |
| `dismissed_never_counts` | a NICE entry on the record never changes a later sentence |
| `one_rung` | a charged agent goes exactly one rung above its record, capped at SACK |
The headline list is in `check-proofs.sh`. It also checks every other theorem in the sources (41
in all: supporting lemmas, the generated size facts, and `status_words`, which ties the case
file's status words to vocab.json) for the same axioms.

`check-proofs.sh` rebuilds, runs `#print axioms` on each theorem, and is RED if any is missing or
uses anything beyond Lean's standard axioms (propext, Classical.choice, Quot.sound); `sorry`,
`native_decide`, `admit` and new axioms are refused in the sources too.

**Tested, not proven:** the parser's agreement with the stub (vocab/conformance plus a
differential fuzz in `gate/tests`), the byte join of rows into stdout (`Sheet.render` is that
join), the case file's JSON, which agents a line names (`agent_refs`: agents with a CLEAR copy
there, or all of them when the line is MASKED, so an agent whose own copies were all masked is
never charged), and the IO around them. rotate_before_scrub, no_self_pardon and ceiling are
the Bailiff's job (the Bailiff acts; the Gate doesn't): tested there, not proven here.

The Mensch sentences on the kept lines and `overflow_lines` both (VOCAB §6), and the ladder never
resets: a NICE on the record (a dismissal or a pardon) never changes a later sentence.

## Files

- `gen_vocab.py`: writes `Gate/Vocab.lean` from `vocab/vocab.json`; `--check` fails if stale. The
  vocab id is compiled in, so **any edit to vocab.json needs a new Gate binary** (and a new GATE_SHA256 pin).
- `Gate/Sheet.lean` (sheet, render, gate_closed, bits_bound), `Gate/Parse.lean` (ELF1 parser,
  bands, top-16), `Gate/Mensch.lean` (sentence, install), `Gate/CaseFile.lean` (case file), `Main.lean` (CLI).
- `check-proofs.sh`, `release.sh` (copies the build to `bin/` only when the proofs are green),
  `smoke.sh` (run by `make smoke`), `conformance.py`, `tests/test_gate.py`.
- `corpus-proposed/`: two corpus cases (and their expected.json entries, with the optional
  `agent_refs`, `overflow_lines` and `sentences` keys that `conformance.py` checks)
  to add to vocab/conformance.
- `bin/gate-darwin-arm64`, its `.sha256` and `BUILD.txt`. The build is reproducible: a clean
  `lake build` gives the same SHA-256.
