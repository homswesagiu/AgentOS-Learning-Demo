from __future__ import annotations

import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))
os.chdir(ROOT)
os.environ.pop("RUN_LIVE_HIGRESS", None)
os.environ.pop("RUN_LIVE_MCP", None)


def main() -> int:
    print("=== F1-F5 unit/integration tests ===")
    suite = unittest.defaultTestLoader.discover(
        str(ROOT / "tests"),
        top_level_dir=str(ROOT),
    )
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    if not result.wasSuccessful():
        return 1

    print("=== F5 golden set (same source as Promptfoo) ===")
    golden = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "run_golden_set.py")],
        cwd=ROOT,
    )
    if golden.returncode != 0:
        return golden.returncode

    print("")
    print("Deterministic F5 verification passed.")
    print("Live model/Promptfoo verification requires Promptfoo and the local Higress gateway:")
    print("  cd evals")
    print("  .\\node_modules\\.bin\\promptfoo.cmd eval -c promptfoo.config.yaml --no-cache --no-share -o ..\\var\\promptfoo-results.json")
    print("  $env:CI='1'; .\\node_modules\\.bin\\promptfoo.cmd redteam run -c redteam.config.yaml --no-cache -o redteam.generated.yaml")
    print("  # Langfuse trace self-audit: python scripts/live_higress_smoke.py, then query /api/public/v2/observations")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
