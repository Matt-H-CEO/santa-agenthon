#!/usr/bin/env bash
# The Elf smoke (run by make smoke): build the full scene in a temp folder (never scene/, which holds the stage
# scene), fingerprint and scan it in the sandbox, check every exhibit is found, hand the stream to the Gate, then
# The escape tests (six escapes and a control). fake-op until the switch. Prints counts only, never a value.
set -euo pipefail
cd "$(dirname "$0")/.."
PY=.venv/bin/python
T="$(mktemp -d)"
trap 'rm -rf "$T"' EXIT
$PY -I elf/cli.py scene build --dir "$T/scene"
$PY -I elf/cli.py scan --root "$T/scene/home" --keep-fps "$T/fps.json" --findings "$T/findings.jsonl" > "$T/stream.elf1"
$PY -I elf/cli.py scene check --dir "$T/scene" --findings "$T/findings.jsonl" | tail -1
read -r -a gate_cmd <<< "$($PY -c 'import sys; sys.path.insert(0, "."); import vocab, shlex; print(shlex.join(vocab.gate_command()[0]))')"
"${gate_cmd[@]}" sheet --mode HOLIDAY --case "$T/case.json" < "$T/stream.elf1" | sed -n '1p;$p' | tr '\n' ' '
echo "(naughty list framing ok)"
$PY -I elf/sandbox/escape_test.py --scene "$T/escape"
