#!/usr/bin/env bash
# gate/smoke.sh: the committed Gate binary matches its SHA-256, its words
# are current with vocab.json, and it passes vocab/conformance byte for byte against the stub.
set -uo pipefail
cd "$(dirname "$0")/.."
PY=.venv/bin/python; [ -x "$PY" ] || PY=python3
bin=gate/bin/gate-darwin-arm64
[ -x "$bin" ] || { echo "gate: no committed binary at $bin"; exit 1; }
want=$(cut -d' ' -f1 gate/bin/gate-darwin-arm64.sha256)
got=$(shasum -a 256 "$bin" | cut -d' ' -f1)
[ "$want" = "$got" ] || { echo "gate: $bin does not match gate/bin/gate-darwin-arm64.sha256"; exit 1; }
"$PY" gate/gen_vocab.py --check || exit 1
"$PY" gate/conformance.py "$bin" || { echo "gate: conformance FAILED"; exit 1; }
echo "gate: LEAN binary sha256 $got passes vocab/conformance (same bytes as the stub)"
