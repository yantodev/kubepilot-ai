"""Exercise real TSX components with isolated network fixtures (no live writes)."""
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("script", ["governance_ui.cjs", "approval_submission_ui.cjs"])
def test_governance_frontend_behavior(script: str) -> None:
    if not shutil.which("node") or not (ROOT / "web/node_modules/typescript").exists():
        pytest.skip("Install web dependencies to run TSX behavior tests")
    result = subprocess.run(
        ["node", str(ROOT / "tests" / script)], cwd=ROOT,
        capture_output=True, text=True, timeout=30, check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
