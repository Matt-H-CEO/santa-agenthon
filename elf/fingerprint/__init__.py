"""The Fingerprinter's package. PIN_NAMES: the hash pins kept (concealed) in elf-mouth. They're public SHA-256
hashes, not secrets, so they're never fingerprinted. A test checks that this equals mouth.PINS' keys."""
PIN_NAMES = frozenset({"ENVELOPE_SHA256", "ELF_SHA256", "FP_SHA256", "HOOK_SHA256", "GATE_SHA256"})
