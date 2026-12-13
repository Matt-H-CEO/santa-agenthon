# The rule language

Grok never writes rule text. For each line of the naughty list it picks from this fixed list; the Bailiff's hook
reads the chosen ids as data. A rule is `{id, action, pattern, place}`:

- `DENY_BASH` + a pattern id: deny the Bash tool when the command matches the pattern. `place` is `NONE`.
- `DENY_READ` + a place word: deny reading that kind of place. `pattern` is `NONE`.
- `pattern: NONE` with `DENY_BASH`: nothing in the list fits. It counts as a missed draft.
- ECHO lines (an agent read a `.env` and echoed it) get `DENY_READ` on `ENV_FILE`; the Bailiff replays the Read tool, `cat` and `head` of a `.env` against it.

A line may carry several rules (same `id`): the Bailiff replays them together as one rule set, because no single
pattern blocks `--value X`, `--value=X`, `PGPASSWORD=X cmd` and `sshpass -p X` at once.

| Pattern id | Blocks | How |
|---|---|---|
| ARG_VALUE, ARG_VALUE_EQ | `--value X`, `--value=X` | ARGUMENT |
| ARG_PASSWORD, ARG_PASSWORD_EQ | `--password X`, `--password=X` | ARGUMENT |
| MYSQL_P_INLINE | `mysql -pSECRET` | ARGUMENT |
| SSHPASS_P | `sshpass -p X ...` | ARGUMENT |
| ASSIGN_PASSWORD / _TOKEN / _SECRET / _KEY | `NAME_PASSWORD=x cmd` (inline assignment) | ARGUMENT |
| ENV_DUMP, PRINTENV_DUMP, SET_DUMP, EXPORT_P_DUMP | `env >`, `printenv >`, `set >`, `export -p >` | DUMP |

The list itself lives in `vocab/vocab.json` (`patterns`); this table only explains it. New patterns are added there
(CAT_ENV and GIT_ADD_ENV are parked: no WRITE or COMMIT rules for now). After 3 failed drafts the Mouth uses `rehearsal_rules.json` and says so ("rehearsal rule").
