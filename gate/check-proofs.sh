#!/usr/bin/env bash
# gate/check-proofs.sh: the proof check behind "proven" on stage.
#   1. gate/Gate/Vocab.lean is current with vocab/vocab.json (gen_vocab.py --check);
#   2. no sorry, admit, native_decide or new axiom in the Lean sources;
#   3. lake build;
#   4. #print axioms for the headline theorems below (each must exist) and for every other theorem
#      in the sources: all must use only Lean's three standard axioms (propext, Classical.choice,
#      Quot.sound). sorryAx or anything else is RED;
#   5. prints the built binary's SHA-256, and whether the committed binary (gate/bin) matches it.
# Exit 0 only when every theorem is green. With --release, a committed binary that differs from
# The build is also a failure (gate/release.sh refreshes it).
set -uo pipefail
cd "$(dirname "$0")"
release=0; [ "${1:-}" = "--release" ] && release=1
PY=../.venv/bin/python; [ -x "$PY" ] || PY=python3
THEOREMS=(
  gate_closed gate_closed_input rows_keep_every_line
  bits_bound bits_bound_input code_injective toFin_injective
  no_vote install_rule masked_dismissed no_exhibit_no_charge dismissed_never_counts one_rung
)
STANDARD="propext Classical.choice Quot.sound"
fail=0

"$PY" gen_vocab.py --check || { echo "RED: gate/Gate/Vocab.lean is stale (run gate/gen_vocab.py)"; fail=1; }

# Comments may say the word; code may not. Strip /- -/ and -- comments, then search.
banned=$("$PY" -I - Main.lean Gate.lean Gate/*.lean <<'PYEOF'
import re, sys
for path in sys.argv[1:]:
    code = re.sub(r"/-.*?-/", lambda m: "\n" * m.group().count("\n"), open(path).read(), flags=re.S)
    for n, line in enumerate(code.splitlines(), 1):
        line = line.split("--")[0]
        if re.search(r"\b(sorry|admit|native_decide|implemented_by|extern|axiom|unsafe)\b", line):
            print(f"{path}:{n}: {line.strip()}")
PYEOF
)
[ -z "$banned" ] || { echo "RED: banned construct in the Lean sources:"; echo "$banned"; fail=1; }

build_log=$(lake build 2>&1); build_rc=$?
if [ $build_rc -ne 0 ]; then echo "$build_log" | tail -30; echo "RED: lake build failed"; exit 1; fi
echo "$build_log" | grep -q "declaration uses 'sorry'" && { echo "RED: a declaration uses sorry"; fail=1; }

# Every theorem in the sources, fully qualified (Vocab.lean is namespace Gate.Vocab, the rest Gate).
ALL=$(for f in Gate/*.lean; do
  ns=Gate; [ "$f" = Gate/Vocab.lean ] && ns=Gate.Vocab
  grep -hoE '^(private )?theorem [A-Za-z0-9_.]+' "$f" | awk -v ns="$ns" '{print ns "." $NF}'
done)
probe_dir=$(mktemp -d)
probe="$probe_dir/axioms.lean"
trap 'rm -rf "$probe_dir"' EXIT
{ echo "import Gate"; for t in $ALL; do echo "#print axioms $t"; done; } > "$probe"
ax=$(lake env lean "$probe" 2>&1)
axioms_ok() {  # $1: full name. Prints the axioms used; fails if missing or non-standard.
  local line used a
  line=$(echo "$ax" | grep -F "'$1' " || true)
  [ -n "$line" ] || return 2
  used=$(echo "$line" | sed -n 's/.*depends on axioms: \[\(.*\)\]/\1/p' | tr -d ',')
  echo "$used"
  for a in $used; do case " $STANDARD " in *" $a "*) ;; *) return 1;; esac; done
}
green=0
for t in "${THEOREMS[@]}"; do
  used=$(axioms_ok "Gate.$t"); rc=$?
  case $rc in
    0) echo "  PROVEN  $t${used:+ (axioms: $used)}"; green=$((green+1));;
    2) echo "  RED     $t (not found)"; fail=1;;
    *) echo "  RED     $t (axioms: $used)"; fail=1;;
  esac
done
total=0
for t in $ALL; do
  total=$((total+1))
  axioms_ok "$t" > /dev/null || { echo "  RED     $t (a supporting theorem: missing or non-standard axioms)"; fail=1; }
done
echo "$ax" | grep -qE "error|unknown" && { echo "$ax" | grep -E "error|unknown" | head -5; fail=1; }

bin=.lake/build/bin/gate
sha=$(shasum -a 256 "$bin" | cut -d' ' -f1)
echo "binary: gate/$bin  sha256 $sha  (Lean $(lean --version | cut -d' ' -f3 | tr -d ,))"
if [ -f bin/gate-darwin-arm64.sha256 ]; then
  committed=$(cut -d' ' -f1 bin/gate-darwin-arm64.sha256)
  if [ "$committed" = "$sha" ]; then echo "committed binary gate/bin/gate-darwin-arm64: matches this build"
  else
    echo "committed binary gate/bin/gate-darwin-arm64: DIFFERS from this build (run gate/release.sh)"
    [ $release -eq 1 ] && fail=1
  fi
fi
echo "theorems: $green of ${#THEOREMS[@]} proven; all $total theorems in the sources use only the standard axioms"
[ $fail -eq 0 ] && echo "CHECK-PROOFS: GREEN" || echo "CHECK-PROOFS: RED"
exit $fail
