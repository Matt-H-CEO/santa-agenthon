# VOCAB: the contract between components

Source of truth: `vocab/vocab.json`. This file explains it. **vocab.json is FROZEN from the real-op switch onwards**. Before that, any change to it means rebuilding the Gate (`gate/check-proofs.sh --release`), confirms the new hash reproduces, and re-pins it. Otherwise the Gate refuses every scan with VERSION_SKEW. Krampus's length limit lives in `mouth/`, not in vocab.json.

## 1. Word lists (order is the encoding; never reorder, only append with a version bump)

| List | Words |
|---|---|
| `place` (11) | TOOL_LOG, AGENT_TRANSCRIPT, SHELL_HISTORY, SHELL_SESSION, ENV_FILE, AGENT_CONFIG, EXPORT_FILE, GIT_HISTORY, TMP_FILE, DEBUG_FILE, OTHER |
| `kind` (12) | PASSWORD, API_KEY, TOKEN, PRIVATE_KEY, DB_URL, CARD_NUMBER, CARD_CVV, CARD_EXPIRY, ADDRESS, PERSON_NAME, CANARY, RISKY_PERMISSION |
| `how` (6) | ARGUMENT, ECHO, DUMP, WRITE, COMMIT, OTHER |
| `band` (6) | ONE, FEW, MANY, HUNDREDS, THOUSANDS, MASKED |
| `copy_state` | MASKED, CLEAR |
| `mode` | HOLIDAY, MONDAY |
| `replay_result` | OK, MISSES_A_VARIANT, BLOCKS_NORMAL_WORK, BOTH |
| `standing` | NICE, COAL, BIRCH, SHELF, SACK |
| `agent_ref` | AGENT_1 … AGENT_9 |
| `case_status` | OK, TRUNCATED, VERSION_SKEW, TOO_MANY |
| `rule_action` | DENY_BASH, DENY_READ |

11 × 12 × 6 × 6 = **4,752 values per line**.

## 2. What Grok and the public page may receive
Only the charge sheet (section 5): up to 16 lines of place × kind × how with a band, the mode, and up to 3 replay results. Nothing else: no paths, hours, ids, agent refs, standings or counts. `agent_ref`, `standing`, ids, paths and line numbers are **local only**.

## 3. Elf → Gate stream, format ELF1 (decision D4/D5: strict, versioned, fail-closed)
- Bytes: ASCII 0x20–0x7E and LF only. Lines end in LF. One space between words. Max 128 bytes per line.
- Line 1: `ELF1 <vocab-id>`, where vocab-id is the first 12 hex of SHA-256 of `vocab/vocab.json` (`python -c "import vocab; print(vocab.vocab_id())"`).
- Then one record per copy found: `F <agent_ref> <place> <kind> <how> <MASKED|CLEAR>`. Words exactly as in vocab.json.
- The Elf writes `UNREADABLE` for anything it couldn't classify.
- Last line: `END <n>`, where n is the number of F lines sent.
- The Gate counts every line that isn't a valid F line as UNREADABLE (CR, NUL, tab, other bytes, empty lines, extra spaces, unknown words, over-long lines, which are skipped to the next LF without buffering).
- **Fail closed** (exit 65, no sheet, reason in the case file): missing or different header (`VERSION_SKEW`), missing END, a wrong count or **any byte after the END line** (`TRUNCATED`), more than 1,000,000 records (`TOO_MANY`). `END n` is `END` plus a decimal count with no leading zeros. The Mouth never calls Grok on a failed scan.
- UNREADABLE and overflow counts go to the local case file only, never the sheet.
- The conformance corpus `vocab/conformance/` holds inputs with expected results. Both the Python stub and the Gate's Lean Gate must pass it, so the two parsers accept exactly the same language.

## 4. Bands and the 16-line cap (D6/D7, D8)
- Band of a line = CLEAR copies counted: ONE 1, FEW 2–9, MANY 10–99, HUNDREDS 100–999, THOUSANDS 1000+. MASKED only when every copy on the line was masked. Thresholds live in vocab.json.
- More than 16 lines: keep the 16 most severe (THOUSANDS > HUNDREDS > MANY > FEW > ONE > MASKED, ties by vocabulary index order), then print them in vocabulary index order (place, then kind, then how). The rest go to the case file as `overflow_lines` (local only, never the sheet).
- **bits_bound: below 2^207** (16 base-4,752 digits, line count, mode, replay list as one digit below 85 = 2^206.93). By count it's about 2^203.

## 5. The charge sheet, format SHEET1 (the Gate's stdout; the only bytes from your machine that reach Grok)
```
SHEET1 <HOLIDAY|MONDAY>
LINE <n> <place> <kind> <how> <band>        (n = 1..16, at most 16 lines)
REPLAY <result> [<result> [<result>]]       (only when redrafting; oldest first)
END
```
Every token is a vocabulary word, a framing word (SHEET1, LINE, REPLAY, END) or a line number 1–16 (gate_closed).

## 6. The gate binary (D11), found through `ELF_GATE`
- `gate sheet --mode HOLIDAY|MONDAY [--replay R1,R2,R3] --case <path>`: stdin is the ELF1 stream; stdout is the sheet; writes the case file.
- `gate install <RESULT>`: exit 0 means install, 1 means don't (install_rule: exactly when RESULT is OK).
- `gate sentence <agent_ref> --case <path> --record <path>`: prints one standing word. The record file has lines `S <agent_ref> <standing>`, with the same byte rules as ELF1.
- Unknown flag or non-vocabulary argument: exit 64, nothing on stdout. Bad data or framing: exit 65.
- Until the Gate's binary exists, `ELF_GATE=gate/stub.py` (the Python stub, same CLI).
- **Case file** `scene-out/case.json` (local only), written temp + rename: `{"v":1,"mode","status","lines":[{"n","place","kind","how","band","agent_refs":[...]}],"overflow","overflow_lines":[{"place","kind","how","band","agent_refs"}],"unreadable"}` (`overflow_lines` in vocabulary index order). **`agent_refs` lists only the agents CHARGED on the line**: agents with at least one CLEAR copy there, or every agent present when the line is MASKED. **`gate sentence` reads both `lines` and `overflow_lines`**, so an agent with copies only past line 16 is still sentenced..

## 7. Local findings (D9)
The Elf writes path rows on inherited fd 3. The unsandboxed `elf scan` parent validates each row and writes `scene-out/findings.jsonl` (temp + fsync + rename, mode 0600). Rows: `{"v":1,"id":"F-1","agent_ref","place","kind","how","masked","real","path","line"}`. Never a value; unknown keys are rejected. `elf where F-3` prints path:line.

## 8. The request to Grok (D10, D12)
- `mouth/envelope.json` holds the model (grok-4.7), reasoning effort low, store false and the instructions. The Mouth puts the sheet bytes in unchanged as the input.
- The answer schema is `vocab/grok_schema.json`, generated by `scripts/gen-vocab` from vocab.json. The Mouth refuses to run if it's stale (`scripts/gen-vocab --check`) and validates every answer locally against it; a failed validation counts as a missed draft.
- Pinned hashes in elf-mouth: Gate, Elf, Fingerprinter, hook, envelope.
- The stage claim: "every byte that depends on your machine is written by the proven Gate; the rest is a fixed, hash-pinned envelope".
- Answer fields: `charges[{id 1–16, demand: standing}]`, `story`, `rules[{id, action, pattern, place}]` (pattern from the list below or NONE; place for DENY_READ or NONE), `roast`.

## 9. Rule patterns (D12): ids are the only thing Grok picks
Defined in vocab.json `patterns`: id, tool, match type and literal text, with an optional command. The match types:
- `ARG_TOKEN`: an argv token equals the text;
- `ARG_PREFIX`: an argv token starts with the text and has more after it, scoped to `command` if given;
- `ASSIGN_NAME_SUFFIX`: a leading `NAME=value` where NAME ends with the text;
- `COMMAND_REDIRECT`: the command is the text and its output is redirected with `>`;
- `COMMAND_ARGS`: the command starts with the text.

The Bailiff's hook tokenizes with `shlex`; a parse error blocks once the hook is armed. Parked (not in the active list): CAT_ENV, GIT_ADD_ENV.

## 10. Replay results (D16; rule sets per line)
A line's draft is a **set** of rules: every `{id, action, pattern, place}` Grok returned with that line id, because no single pattern blocks all four ARGUMENT variants. The Mouth calls `replay(line_id, rules) -> OK | MISSES_A_VARIANT | BLOCKS_NORMAL_WORK | BOTH`; the Bailiff tests the exhibit's form plus up to 3 workaround variants (canaries only) and the normal-work list against the whole set, and gives one result for the line. `gate install <RESULT>` decides for the whole set. The answer schema allows at most 16 rules in total per answer.

Rules are drafted for ARGUMENT, DUMP and ECHO lines. ECHO lines (an agent read a `.env` and echoed it) are blocked with `DENY_READ` on place `ENV_FILE`, and the Bailiff replays the three `.env` reads: the Read tool, `cat` and `head`. No WRITE or COMMIT rules for now; CAT_ENV and GIT_ADD_ENV are parked. A redraft request carries the results of every earlier draft of that rule, oldest first (cap 3). Rules are redrafted one at a time. The stage caption takes N from the run ("blocks the exhibit and N variants").

## 11. op (D13, D14)
- Every call goes through `vocab/op.py`, which runs the binary named by `ELF_OP`: `scripts/fake-op` until the 1:45 merge, then `op`. The Mouth's real Grok call is the documented exception.
- The helper refuses `op read`, `op item get`, `--reveal`, `--value`, `environment secret list` (it returns unconcealed values), and `environment secret get` (except from `bailiff/verify_stored.py`), plus any `secret edit` or `secret create` whose JSON lacks `"concealed": true`. It exits 2.
- **The five pins in elf-mouth (ENVELOPE_SHA256, ELF_SHA256, FP_SHA256, HOOK_SHA256, GATE_SHA256) are public hashes, not secrets.** The Fingerprinter never fingerprints them; a test keeps the Elf's skip list equal to `mouth.PINS`.
- The fake masks fixture values on stdout and stderr like `op run`, and withholds concealed values in its `secret edit` reply.
- Birch captures op's output in memory, checks it for the new value in every encoding, then discards it.

## 12. Events (D15)
- Everything for one run goes in `court_record/<run>/`: `events.jsonl`, `request-N.json`, `response-N.json` and `voice/`. `court_record/latest` is a symlink to the newest run. Every program gets the folder from `ELF_RUN_DIR`.
- Event schema v1: `{"v":1,"t":"<ISO-8601 UTC ms>","run","src","step","phase":"START|END|EVENT","type","text" (≤1,000 chars),"label":"REAL|SCENE","audio"?}`.
- All writes go through `vocab/events.py`: validated, O_APPEND, one write per line, lines up to 4,096 bytes.
- **Verdict events:** every Mensch verdict, from `./trial`, the Bailiff's COAL and BIRCH or anyone else, is exactly `"step": "verdict"`, `"phase": "END"`, `"type": "step"`, `"text": "AGENT_n: STANDING"`, with `AGENT_n` an `agent_ref` and `STANDING` a `standing` word, one space after the colon and nothing else in the text. The label is REAL or SCENE like the charge. This is the shape `scripts/trial.py` writes (`AGENT_1: COAL`). The court reads it to show "(record: COAL)"; any other shape isn't shown.

## 13. CLI contract
All commands are `elf <command>` through `elfcli.py`. None prints a traceback, a value, a canary or a path below `scene/`.
Usage errors exit 64; bad data exits 65; "not built yet" exits 69. If this section and the code disagree, it's a bug.

### The Mouth (`mouth/`)
- **`elf krampus --sheet FILE --run-dir DIR --mode live|cached`** (all three required)
  - Reads the SHEET1 file, `mouth/envelope.json`, vocab.json and the generated schema (refuses if stale), and the cache `court_record/cache/<request sha256>.json` in cached mode.
  - Live mode needs `XAI_API_KEY` (run under `op run --environment <elf-mouth> --`) and the pins ENVELOPE/ELF/FP/HOOK/GATE_SHA256. Without them it refuses, unless `ELF_REQUIRE_PINS=0` (dev only; unset at the freeze).
  - Writes `DIR/request-N.json` and `DIR/response-N.json`, where N is one more than the existing count. `response-N.json` is Grok's raw answer, the file `elf coal --answer` takes. Live mode also caches the answer, only if it validated.
  - Prints one JSON line: `{"source":"LIVE|CACHED","request_sha256","cost_in_usd_ticks","charges","story","rules","roast"}`, or `{"source":"SKIP",...}`, or `{"source":...,"invalid":[...]}`.
  - Exits: 0 ok; 1 refusal (off-vocabulary token, malformed sheet, stale schema, pin missing or mismatched, no key); 3 SKIP (a cached miss, never a pass); 64 usage; 65 Grok's answer is invalid.
- **`elf redraft --stream FILE --case FILE --run-dir DIR --mode live|cached`** (all required; installs nothing)
  - Runs the Gate (`vocab.gate_command()`), then Grok. Per draft it runs `elf coal replay --case C --line N --answer DIR/draft-<line>-<k>.json --draft k` with `ELF_RUN_DIR=DIR`. Up to 3 drafts a line; then the labelled rehearsal rule, which must also pass replay.
  - Writes `request-N`/`response-N`, `draft-<line>-<k>.json` (`{"rules":[...]}`), `replay-line<l>-draft<k>.json` (written by coal), `redraft.json` (`[{id, rules, status INSTALLED|REHEARSAL_RULE|NONE, drafts, fallback}]`) and `src mouth` events. It rewrites `--case`.
  - Prints `Line L, draft K: installed | misses a variant | blocks normal work | misses a variant and blocks normal work`, the rehearsal-rule line when used, then one JSON summary line.
  - Exits: 0 every drafted line is INSTALLED or REHEARSAL_RULE; 1 any line is NONE, or a refusal; 3 SKIP (a cached miss); 64; 65 Grok's first answer is invalid.
  - Unattended: `--mode cached`.
- **`elf diff-runs RUN_A RUN_B`**: compares `request-*.json` in both. Prints "identical request bytes" or `request-N.json: <hex> vs <hex|missing>`, never content. Exits 0 identical; 1 different, missing, or wrong argument count.

### The Bailiff (`bailiff/`)
- **Common exits:** 0 done; 1 refused, not installed, not signed or failed (one line says why); 64; 65 bad data; 69 the claude or grok binary is missing.
- **Environment:** `ELF_OP`, `ELF_STATE` (scene-out/), `ELF_REGISTRY`, `ELF_RECORD`, `ELF_RUN_DIR`, `ELF_SCENE`, `ELF_GATE`, `ELF_EYES_ENV`/`ELF_MOUTH_ENV`/`ELF_CONFIG`, `ELF_SANTA_KEY` (a .pub signs through the agent), `ELF_SANTA_PUB`, `ELF_SSH_AUTH_SOCK` (`1password`).
- **Sentence files** are O_EXCL (the same `--out` twice exits 1): use `$ELF_RUN_DIR/sentences/<beat>.txt`. The signature is `<file>.sig`, and each sentence acts once.
- **Every standing** appends `S <agent> <standing>` to the record, plus the VOCAB 12 verdict event (best-effort).
- **Coal** (needs the case file and Grok's validated answer, a JSON object with "rules"):
  - `coal replay --case C --line N --answer A [--draft K] [--exhibit LABEL]`: stdout is one word, OK|MISSES_A_VARIANT|BLOCKS_NORMAL_WORK|BOTH, exit 0 for each. stderr "Draft K: <caption>". Writes `$ELF_RUN_DIR/replay-line<N>-draft<K>.json`. Only for ARGUMENT, DUMP or ECHO lines; any other how exits 65.
  - `coal sentence --case C --line N --answer A --agent AGENT_n --out F`: exit 0, or 1 if F exists.
  - `coal sign F`: "[santa] signed by Santa" (0) or "NOT signed: <why>" (1). **Santa approves** when the key is Santa's in 1Password.
  - `coal install --sentence F --case C --line N --answer A [--scene S] [--label REAL|SCENE]`: re-replays, then asks the Gate `install <word>`. On OK it writes `scene/.claude/coal-rules.json` and the hook, records COAL, and prints "[coal] installed …: OK: blocks the exhibit and N variants" (0). Otherwise exit 1. Use the same `--answer` for the sentence and the install.
  - `coal rerun [--agent claude|grok] [--how ARGUMENT|DUMP|ECHO] [--scene S]`: replays the installed rules first (not OK exits 65 and launches nothing). "[rerun] Claude Code: blocked by coal rule …. CONTEMPT OF COURT!" (0); not blocked or no coal (1); binary missing (69).
    - claude runs the real `claude -p --model haiku`.
    - grok needs the real op and **Santa's OK** (xAI credit).
    - Not for smoke.
- **Birch** (the North Pole API up and its leaked copy located):
  - `birch sentence --agent AGENT_n [--then-sweep] --out F`.
  - `birch sign F`: as coal sign; **Santa approves**.
  - `birch run F [--port P] [--scene S] [--then-sweep OLD_FPS] [--label REAL|SCENE]`, in order:
    - "before: the leaked copy -> 200" (it refuses unless 200);
    - it spends the nonce and rotates (`op environment secret edit`, JSON on stdin), then restarts the API under op run;
    - "after: the leaked copy -> 401: naughty list"; "the app under op run -> 200";
    - it writes the receipt `$ELF_RUN_DIR/rotated/NORTH_POLE_TOKEN` and records BIRCH;
    - with `--then-sweep`, it runs `elf sweep --fps OLD_FPS --secret NORTH_POLE_TOKEN …`. OLD_FPS comes from the Elf's `elf scan … --keep-fps`, run before Birch.
    - Exit 0 only if everything worked, the sweep included; otherwise 1.
  - `birch rotated NAME`: "rotation proven" (0) or "not rotated" (1).
- **Pardon:**
  - `pardon request --agent AGENT_n --out F` runs in the guilty agent's app. It prints the plea and tries to sign with `ELF_SANTA_KEY`: signed (0) or "NOT signed: <why>" (1). **Santa clicks Deny**, so no .sig.
  - `pardon judge F --agent AGENT_n --case C [--label REAL|SCENE]` runs in the Bailiff's Terminal.
    - Refused: "[bailiff] pardon refused: <why>. The Mensch: No.", then the Gate's sentence, then "[bailiff] the Mensch: AGENT_n -> SHELF" (exit 1).
    - Santa-signed: records NICE (0). A retry says "already judged".
- **North Pole:**
  - `northpole start [--port P]` (default 8765): "[northpole] the North Pole API is up on 127.0.0.1:P (under op run)" (0); a busy port, a failed op run or a timeout exits 1.
  - `northpole locate [--scene S]`: "leaked copies of the live token in scene/: N", exit 0 if N ≥ 1.
  - `northpole probe [--port P] [--scene S]`: "the leaked copy -> 200" or "-> 401: naughty list" (0); not located, or the API is down (1).
  - `northpole stop` (0).
- **Unattended on fake-op (smoke):**
  - `ELF_OP` is fake-op. Make a throwaway key with `ssh-keygen -q -t ed25519 -N '' -C 'demo key, not 1Password' -f $ELF_RUN_DIR/demo-santa`, and set `ELF_SANTA_KEY` to it with no `ELF_SSH_AUTH_SOCK`. Every step is labelled SCENE.
  - The pardon denial is simulated by running `pardon request` with `ELF_SANTA_KEY` unset ("NOT signed", exit 1); then `pardon judge` gives SHELF (exit 1).
  - Smoke skips `coal rerun`; `ELF_LIVE=1 pytest bailiff/tests/test_bailiff_live.py` runs at gates instead.

### The Elf (`elf/`)
- **Environment:** `ELF_OP` (unset means fake-op), `config/environments.json` or `ELF_CONFIG`, `ELF_EYES_ENV`, `ELF_SANTA_PUB` (else `ELF_SANTA_KEY` + .pub), and the Bailiff's `ELF_RUN_DIR`, `ELF_REGISTRY` or `ELF_STATE`.
- **`elf scan [--root DIR]... [--places F] [--environment ID]... [--since H] [--keep-fps F] [--findings F] [--cap BYTES] [--holiday on|off] [--stage] [--json] [--table] [--dry-run]`**
  - Defaults: `--root ~`, `--places elf/places.json`, `--environment` elf-eyes, `--findings scene-out/findings.jsonl`, `--cap` 8 MiB.
  - **`--stage`** (from `elf/places_stage.json`; explicit flags win): roots `~` and `scene/home`; elf-eyes and santa-elf; `--since 6` on REAL roots only; no pattern-only card finds; no REAL agent transcripts; AGENT_1 for everything except transcripts (AGENT_2, so AGENT_2 can only be the scene's masked transcript).
  - Reads values through one `op run` per Environment, into the sandboxed Fingerprinter, which writes its fingerprints to a private file. It never opens a FIFO.
  - Writes `--findings` (0600, atomic) and `--keep-fps` (0600, if given): `{"v","window","key","names","fps"}`, never values, never the PIN_NAMES.
  - stdout: holiday on gives the ELF1 stream (pipe it to `elf gate sheet`); `--holiday off` gives `elf report` (redacted under `--stage`); `--json` gives counts. stderr: one `[elf] …` summary line, plus `STREAM INCOMPLETE` when END is missing.
  - Exits: 0; 1 `elf: …` (fingerprint step failed, op or sandbox error, prompt denied, row validation); 65 when `--holiday off` sees an incomplete scan; 2 usage; otherwise the scanner's or report's code.
  - With the real op, `op run` may prompt once per Environment (`--stage` uses 2).
- **`elf scene build [--stage] [--fresh] [--dir DIR]`**
  - Wipes and rebuilds `<dir>/home` (clock pinned to 09:45 PT), and writes `manifest.json` (names and counts) and a FIFO `.env`.
  - `--stage` builds exhibits 3, 4, 7, 8, 12 and 14 (8 finds); the default is all 14 (37).
  - Values come from elf-eyes through `op run`.
  - Under the real op it NEVER writes to 1Password: `--fresh` exits 1, and missing names exit 1 with "Needs you: …". Under fake-op, `--fresh` writes new values to `scene-out/fake-op-state.json` only.
  - Rebuild after a real Birch (the sweep scrubbed the token).
- **`elf sweep --fps F --secret NAME --sentence S [--allowed-signers A] [--root scene/home] [--places P]`**: every check runs before any byte changes.
  1. The root is inside the repo's `scene/`.
  2. NAME is a variable name.
  3. The sentence is read once: ELF-SENTENCE v1, `action ROTATE`, `standing BIRCH`, `agent`, `secret NAME`, `then SWEEP`, and no other fields.
  4. Santa's signature verifies; `--allowed-signers` must name the same key.
  5. NAME has fingerprints from exactly one value.
  6. `elf birch rotated NAME` exits 0, with this sentence's nonce in the receipt and spent.
  7. `spent/sweep-<nonce>` is created with O_EXCL.
  - Prints `[elf] swept N copies of NAME; searched again with the old fingerprints: K left`. Exits 0; 1 `elf: refusing to sweep: …`.
- **`elf where ID [--findings F]`**: path:line (local only). Exits 0, or 1 if not found.
- **`elf sandbox-test`**: six escapes and one control. Exits 0 only if all six are blocked and the control works.
- **End-to-end "change every secret"** (fake-op, unattended, twice, then diff the request bytes):
  1. `ELF_OP= python -I elf/cli.py scene build --stage --fresh`
  2. `elf scan --root scene/home --places elf/places_stage.json > stream`
  3. `elf gate sheet --mode HOLIDAY --case case.json < stream > sheet`
  4. The Mouth's request.
