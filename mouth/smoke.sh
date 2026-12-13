#!/usr/bin/env bash
# The Mouth smoke: offline. Builds a request from a fixed sheet, checks pins fail closed, runs the unit tests.
set -euo pipefail
cd "$(dirname "$0")/.."
.venv/bin/python -m pytest -q mouth/tests
