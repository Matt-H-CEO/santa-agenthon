# mouth/: the Mouth (Krampus)

The Mouth. One Grok call per naughty list, and nothing else leaves the machine. Contract: docs/VOCAB.md section 8.

- `mouth.py`: builds the request from the Gate's sheet bytes unchanged, inside the pinned `envelope.json`; refuses an off-vocabulary or malformed sheet, a stale schema, or any hash mismatch; checks every answer against the schema and its meaning.
- `redraft.py`: the redraft loop (at most 3 drafts a line, earlier replay results oldest first, a labelled rehearsal rule if all fail).
- `voice.py`: Krampus and the Mensch through xAI text to speech (voices and speeds: `VOICES` in that file).
- `diff_runs.py`: do two runs send Grok the same bytes?
- `rules.md`, `rehearsal_rules.json`: the fixed rule list Grok chooses from.

```
elf krampus --sheet sheet.txt --run-dir court_record/<run> --mode live    # under: op run --environment <elf-mouth> --
elf diff-runs court_record/<runA> court_record/<runB>
```

Pins (in elf-mouth): ENVELOPE_SHA256, ELF_SHA256, FP_SHA256, HOOK_SHA256, GATE_SHA256. GATE_SHA256 pins the Gate that actually runs, resolved like `vocab.gate_command()`: `ELF_GATE` if set, else the committed Lean binary on macOS arm64 (its hash is in `gate/bin/gate-darwin-arm64.sha256`), else the stub. A live call refuses without them.
`ELF_REQUIRE_PINS=0` is a dev bypass and must be unset at the freeze.
Hash of this folder (code, envelope and rule list; tests and caches excluded):
`python -c "from mouth import mouth; print(mouth.hash_path(mouth.ROOT / 'mouth'))"`
