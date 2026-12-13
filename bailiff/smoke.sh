#!/usr/bin/env bash
# The Bailiff smoke step (run by `make smoke`): offline, fake-op, a throwaway key, a temp scene. About 3 s.
#  1. replay: ARG_VALUE alone misses a variant; the four-pattern set is OK
#  2. a signed coal sentence installs the set; the installed hook blocks the exhibit's form
#  3. Birch: signed rotation, the leaked copy 200 -> 401, the app under op run 200
set -euo pipefail
cd "$(dirname "$0")/.."
PY=.venv/bin/python
W=$(mktemp -d "${TMPDIR:-/tmp}/bailiff-smoke-XXXXXX")
cleanup() { ELF_STATE="$W/state" $PY bailiff/cli.py northpole stop >/dev/null 2>&1 || true; rm -rf "$W"; }
trap cleanup EXIT
mkdir -p "$W/op/scripts" "$W/op/fixtures" "$W/scene/.claude" "$W/scene/logs"
cp scripts/fake-op "$W/op/scripts/" && cp fixtures/fake-op.json "$W/op/fixtures/"
echo '{}' > "$W/scene/.claude/settings.json"
ssh-keygen -q -t ed25519 -N '' -C 'smoke santa (not 1Password)' -f "$W/santa"
export ELF_OP="$W/op/scripts/fake-op" ELF_STATE="$W/state" ELF_REGISTRY="$W/state/registry" \
       ELF_SANTA_KEY="$W/santa" ELF_SCENE="$W/scene" ELF_RUN_DIR=
unset ELF_SANTA_PUB ELF_RUN_DIR
EYES=$($PY -c "import sys; sys.path.insert(0, '.'); from bailiff.birch import eyes_env; print(eyes_env())")

printf 'ELF1 %s\nF AGENT_1 SHELL_HISTORY PASSWORD ARGUMENT CLEAR\nEND 1\n' "$($PY -c 'import vocab; print(vocab.vocab_id())')" \
  | $PY -I gate/stub.py sheet --mode HOLIDAY --case "$W/case.json" >/dev/null
rule() { printf '{"id":1,"action":"DENY_BASH","pattern":"%s","place":"NONE"}' "$1"; }
echo "{\"rules\":[$(rule ARG_VALUE)]}" > "$W/d1.json"
echo "{\"rules\":[$(rule ARG_VALUE),$(rule ARG_VALUE_EQ),$(rule ASSIGN_PASSWORD),$(rule SSHPASS_P)]}" > "$W/d2.json"
r1=$($PY bailiff/cli.py coal replay --case "$W/case.json" --line 1 --answer "$W/d1.json" 2>/dev/null)
r2=$($PY bailiff/cli.py coal replay --case "$W/case.json" --line 1 --answer "$W/d2.json" --draft 2 2>/dev/null)
[ "$r1" = MISSES_A_VARIANT ] && [ "$r2" = OK ] || { echo "FAIL: replay gave $r1 / $r2"; exit 1; }
echo "PASS: replay: draft 1 $r1, draft 2 $r2"

$PY bailiff/cli.py coal sentence --case "$W/case.json" --line 1 --answer "$W/d2.json" --agent AGENT_1 --out "$W/coal.txt" >/dev/null
$PY bailiff/cli.py coal sign "$W/coal.txt" >/dev/null
$PY bailiff/cli.py coal install --sentence "$W/coal.txt" --case "$W/case.json" --line 1 --answer "$W/d2.json" >/dev/null
hook=$($PY -c "import json,sys; print(json.load(open(sys.argv[1]))['hooks']['PreToolUse'][0]['hooks'][0]['command'])" "$W/scene/.claude/settings.json")
set +e
echo '{"tool_name":"Bash","tool_input":{"command":"PGPASSWORD=ELF-CANARY-0 psql -c 1"}}' | eval "$hook" 2>/dev/null; rc=$?
set -e
[ "$rc" = 2 ] || { echo "FAIL: installed hook exit $rc (want 2)"; exit 1; }
echo "PASS: signed coal installed; the hook blocks (exit 2)"

port=$($PY -c "import socket; s=socket.socket(); s.bind(('127.0.0.1',0)); print(s.getsockname()[1])")
"$ELF_OP" run --environment "$EYES" -- $PY -I -c "import os,sys; open(sys.argv[1],'w').write('Bearer '+os.environ['NORTH_POLE_TOKEN']+'\n')" "$W/scene/logs/tool.log"
$PY bailiff/cli.py northpole start --port "$port" >/dev/null
$PY bailiff/cli.py northpole locate >/dev/null
$PY bailiff/cli.py birch sentence --agent AGENT_1 --out "$W/birch.txt" >/dev/null
$PY bailiff/cli.py birch sign "$W/birch.txt" >/dev/null
out=$($PY bailiff/cli.py birch run "$W/birch.txt" --port "$port")
echo "$out" | grep -q "before: the leaked copy -> 200" && echo "$out" | grep -q "after: the leaked copy -> 401" \
  && echo "$out" | grep -q "the app under op run -> 200" || { echo "FAIL: birch"; echo "$out"; exit 1; }
echo "PASS: birch: leaked copy 200 -> 401; the app under op run 200"
