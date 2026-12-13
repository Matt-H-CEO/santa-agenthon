#!/usr/bin/env bash
# The Court smoke: the report renders a synthetic findings file (words and fake paths only), --stage hides names.
set -euo pipefail
cd "$(dirname "$0")/.."
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
printf '%s\n' '{"v":1,"id":"F-1","agent_ref":"AGENT_1","place":"AGENT_TRANSCRIPT","kind":"CANARY","how":"ECHO","masked":false,"real":false,"path":"/Users/x/.claude/projects/-acme-matter/a.jsonl","line":4}' > "$tmp/f.jsonl"
out=$(.venv/bin/python -I -c "import sys;sys.path.insert(0,'.');from court.cli import main;sys.exit(main(['--findings','$tmp/f.jsonl']))")
case "$out" in *acme*) echo "stage leak"; exit 1;; esac
case "$out" in *"Copies found: 1"*) ;; *) echo "no table"; exit 1;; esac
echo "court smoke ok"
sheet=$'SHEET1 HOLIDAY\nLINE 1 AGENT_TRANSCRIPT CANARY ECHO FEW\nEND'
out=$(printf '%s\n' "$sheet" | .venv/bin/python -I -c "import sys;sys.path.insert(0,'.');from court.clerk.post import main;sys.exit(main([]))")
case "$out" in *FIXTURE*'"lines"'*) echo "clerk fixture ok";; *) echo "clerk fixture failed"; exit 1;; esac
run=$(mktemp -d); trap 'rm -rf "$tmp" "$run"' EXIT
.venv/bin/python -I -c "
import sys;sys.path.insert(0,'.')
from pathlib import Path
from vocab import events
r=Path('$run');events.append(r,src='elf',step='scan',phase='EVENT',type='step',text='copy in /Users/x/.claude/projects/-acme/a.jsonl',label='SCENE')"
printf 'SHEET1 HOLIDAY\nLINE 1 TOOL_LOG CANARY WRITE ONE\nEND\n' > "$run/sheet-1.txt"
frame=$(.venv/bin/python -I -c "import sys;sys.path.insert(0,'.');from court.cli import court_main;sys.exit(court_main(['--run-dir','$run','--once']))")
case "$frame" in *acme*) echo "court leaked a name"; exit 1;; esac
case "$frame" in *"SCENE elf"*"LINE 1 TOOL_LOG"*|*"SCENE elf"*) echo "court frame ok";; *) echo "court frame failed"; exit 1;; esac
tryout=$(.venv/bin/python -I -c "import sys;sys.path.insert(0,'.');from court.cli import try_main;sys.exit(try_main())")
case "$tryout" in *"SHEET1 HOLIDAY"*"TRY: Done"*) echo "try ok";; *) echo "try failed"; exit 1;; esac
case "$tryout" in *ELF-CANARY*) echo "try printed a canary"; exit 1;; esac
dout=$(.venv/bin/python -m court.direct --unattended --auto 1 --run-name "e-smoke-$$" 2>&1) || { echo "direct --unattended failed (exit $?: 69 means no beat really ran)"; echo "$dout" | tail -5; exit 1; }
case "$dout" in *"0 failed"*) echo "direct ok: $(echo "$dout" | tail -1)";; *) echo "direct unexpected"; exit 1;; esac
