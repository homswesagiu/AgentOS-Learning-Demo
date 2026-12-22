from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)
os.environ["RUN_LIVE_HIGRESS"] = "1"


def main() -> int:
    print("=== Live Higress smoke ===")
    suite = unittest.defaultTestLoader.loadTestsFromName(
        "tests.test_live_higress"
    )
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    if result.skipped:
        print(
            "Live smoke was skipped. Configure MODEL_BACKEND=higress, "
            "HIGRESS_BASE_URL and HIGRESS_API_KEY (for example in .env), "
            "and configure the provider key/model alias inside Higress.",
            file=sys.stderr,
        )
        return 2
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
