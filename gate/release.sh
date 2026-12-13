#!/usr/bin/env bash
# gate/release.sh: commit-ready Gate binary for macOS arm64, only from a green proof check.
# Copies the build to gate/bin/gate-darwin-arm64 and writes its SHA-256 and gate/bin/BUILD.txt
# (Lean version and a digest of the exact Lean sources it was built from).
set -euo pipefail
cd "$(dirname "$0")"
out=$(./check-proofs.sh) || { echo "release: check-proofs.sh is RED; nothing released"; echo "$out" | tail -5; exit 1; }
[ "$(uname -s)-$(uname -m)" = "Darwin-arm64" ] || { echo "release: this binary is for macOS arm64 only"; exit 1; }
mkdir -p bin
cp .lake/build/bin/gate bin/gate-darwin-arm64.tmp
mv bin/gate-darwin-arm64.tmp bin/gate-darwin-arm64
sha=$(shasum -a 256 bin/gate-darwin-arm64 | cut -d' ' -f1)
echo "$sha  gate-darwin-arm64" > bin/gate-darwin-arm64.sha256
sources=$(cat lean-toolchain lakefile.toml Main.lean Gate.lean Gate/*.lean | shasum -a 256 | cut -d' ' -f1)
cat > bin/BUILD.txt <<TXT
gate-darwin-arm64  sha256 $sha
built by gate/release.sh after gate/check-proofs.sh was GREEN
lean $(lean --version | cut -d' ' -f3 | tr -d ,)  (gate/lean-toolchain: $(cat lean-toolchain))
lean sources sha256 $sources  (lean-toolchain lakefile.toml Main.lean Gate.lean Gate/*.lean, in that order)
rebuild: cd gate && lake build && shasum -a 256 .lake/build/bin/gate   (the build is reproducible)
TXT
echo "released gate/bin/gate-darwin-arm64  sha256 $sha"
