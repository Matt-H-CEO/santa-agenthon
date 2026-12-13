# Each component adds a smoke step as <component>/smoke.sh (run by scripts/smoke.sh).
PY := .venv/bin/python
.PHONY: test smoke vocab
test:
	$(PY) -m pytest
smoke:
	LIVE=$(LIVE) scripts/smoke.sh
vocab:
	$(PY) scripts/gen-vocab
