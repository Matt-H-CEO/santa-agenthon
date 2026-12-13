#!/usr/bin/env bash
# make smoke: ./trial end to end plus one smoke step per component (<component>/smoke.sh), under 60 seconds.
# Offline by default: the Grok step replays the answer cached for the exact request (CACHED);
# a cache miss is SKIP, never PASS. LIVE=1 makes the one real call.
set -uo pipefail
cd "$(dirname "$0")/.."
start=$(date +%s); fails=0; skips=0; passes=0
mode=cached; [ "${LIVE:-}" = "1" ] && mode=live
echo "== smoke: ./trial --mode $mode"
./trial --mode "$mode" --run-name "smoke-$(date +%H%M%S)"; rc=$?
case $rc in 0) passes=$((passes+1));; 3) skips=$((skips+1)); echo "SKIP: trial's Grok step (no cached answer for this request)";; *) fails=$((fails+1)); echo "FAIL: ./trial exit $rc";; esac
echo "== smoke: every demo beat (elf step <beat> --unattended, fake-op, a fresh run folder)"
beats_run=$(mktemp -d); export ELF_RUN_DIR="$beats_run"
for beat in $(.venv/bin/python -c "import steps; print(' '.join(steps.BEATS))"); do
  .venv/bin/python elfcli.py step "$beat" --unattended >/dev/null 2>"scene-out/smoke-step-$beat.err"; rc=$?
  case $rc in
    0) passes=$((passes+1));;
    69|3) skips=$((skips+1)); echo "SKIP: elf step $beat ($(tail -1 "scene-out/smoke-step-$beat.err" | cut -c1-80))";;
    *) fails=$((fails+1)); echo "FAIL: elf step $beat exit $rc: $(tail -1 "scene-out/smoke-step-$beat.err")";;
  esac
done
unset ELF_RUN_DIR; rm -rf "$beats_run"
echo "== smoke: elf direct --unattended (the director through every beat, fake-op)"
d=$(mktemp -d)
if ELF_RUN_DIR="$d" .venv/bin/python elfcli.py direct --unattended >/dev/null 2>scene-out/smoke-direct.err; then
  passes=$((passes+1))
else
  fails=$((fails+1)); echo "FAIL: elf direct --unattended: $(tail -1 scene-out/smoke-direct.err)"
fi
rm -rf "$d"
for part in elf gate mouth bailiff court stage; do
  if [ -x "$part/smoke.sh" ]; then
    echo "== smoke: $part"
    if "$part/smoke.sh"; then passes=$((passes+1)); else fails=$((fails+1)); echo "FAIL: $part/smoke.sh"; fi
  fi
done
secs=$(( $(date +%s) - start ))
[ "$secs" -le 60 ] || { echo "FAIL: smoke took ${secs}s (limit 60)"; fails=$((fails+1)); }
echo "SMOKE: ${passes} passed, ${skips} skipped, ${fails} failed in ${secs}s"
[ "$fails" -eq 0 ]
