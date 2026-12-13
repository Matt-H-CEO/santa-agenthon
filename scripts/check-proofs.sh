#!/usr/bin/env bash
# scripts/check-proofs.sh: the proof check. A wrapper around gate/check-proofs.sh.
# --release also fails if the committed Gate binary differs from a fresh build.
set -euo pipefail
cd "$(dirname "$0")/.."
if [ ! -x gate/check-proofs.sh ]; then
  echo "check-proofs: gate/check-proofs.sh is missing" >&2
  exit 69
fi
exec gate/check-proofs.sh --release "$@"
