from __future__ import annotations

import datetime
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)
# The offline verification intentionally never runs the live Higress test.
os.environ.pop("RUN_LIVE_HIGRESS", None)


def run_tests() -> bool:
    print("=== F1/F2 unit/integration tests ===")
    suite = unittest.defaultTestLoader.discover(
        str(ROOT / "tests"),
        top_level_dir=str(ROOT),
    )
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    return result.wasSuccessful()


def run_cli_smoke() -> bool:
    from agentos.cli import main

    task_id = "f2-verify-" + datetime.datetime.now().strftime("%Y%m%d%H%M%S%f")
    db_path = ROOT / "var" / "f2-verify.sqlite3"
    input_path = ROOT / "data" / "fake" / "procurement_exception.json"

    print("=== F2 offline CLI smoke (evidence citations) ===")
    rc = main(
        [
            "run",
            "--input",
            str(input_path),
            "--backend",
            "fake",
            "--db-path",
            str(db_path),
            "--task-id",
            task_id,
        ]
    )
    if rc != 0:
        return False

    rc = main(["show", "--task-id", task_id, "--db-path", str(db_path)])
    return rc == 0


if __name__ == "__main__":
    if not run_tests():
        raise SystemExit(1)
    if not run_cli_smoke():
        raise SystemExit(1)
    print("F2 offline verification completed.")
