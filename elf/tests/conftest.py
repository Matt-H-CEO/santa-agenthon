"""Every Elf test runs on its own copy of fake-op, so its values live in a temp folder: tests never
rewrite the repo's scene-out/fake-op-state.json (other components' values), and never reach the real op."""
import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def isolated_fake_op(tmp_path_factory, monkeypatch) -> Path:
    root = tmp_path_factory.mktemp("fake-op-root")
    for rel in ("scripts/fake-op", "fixtures/fake-op.json"):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / rel, root / rel)
    monkeypatch.setenv("ELF_OP", str(root / "scripts" / "fake-op"))
    return root
