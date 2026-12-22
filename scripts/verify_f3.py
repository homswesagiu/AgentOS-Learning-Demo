from __future__ import annotations

import contextlib
import datetime
import io
import json
import os
import sys
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)
# The offline verification intentionally never runs the live Higress test.
os.environ.pop("RUN_LIVE_HIGRESS", None)


def run_tests() -> bool:
    print("=== F1/F2/F3 unit/integration tests ===")
    suite = unittest.defaultTestLoader.discover(
        str(ROOT / "tests"),
        top_level_dir=str(ROOT),
    )
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    return result.wasSuccessful()


def _call_cli(args: list[str]) -> tuple[int, Any, str]:
    from agentos.cli import main

    stdout = io.StringIO()
    stderr = io.StringIO()
    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
        rc = main(args)
    output = stdout.getvalue().strip()
    value: Any = None
    if output:
        try:
            value = json.loads(output)
        except json.JSONDecodeError:
            value = output
    return rc, value, stderr.getvalue().strip()


def run_cli_smoke() -> bool:
    timestamp = datetime.datetime.now().strftime("%Y%m%d%H%M%S%f")
    workdir = ROOT / "var" / f"f3-verify-{timestamp}"
    workdir.mkdir(parents=True, exist_ok=False)
    db_path = workdir / "agentos.sqlite3"
    os.environ["FAKE_ERP_DB_PATH"] = str(workdir / "fake_erp.sqlite3")

    print("=== F3 CLI smoke: analysis -> policy -> approval -> outbox -> ERP ===")
    rc, analysis, err = _call_cli(
        [
            "run",
            "--input",
            str(ROOT / "data" / "fake" / "procurement_exception.json"),
            "--backend",
            "fake",
            "--db-path",
            str(db_path),
        ]
    )
    if rc != 0 or not isinstance(analysis, dict):
        print(err or analysis)
        return False
    task_id = analysis["task_id"]
    print(f"analysis: {analysis['status']} task_id={task_id}")

    rc, change, err = _call_cli(
        [
            "submit-change",
            "--task-id",
            task_id,
            "--purchase-request-id",
            "PR-MOTOR42-001",
            "--new-quantity",
            "100",
            "--expected-version",
            "1",
            "--reason",
            "核对合同价和库存缺口后调整采购数量",
            "--actor",
            "u-zhang",
            "--db-path",
            str(db_path),
        ]
    )
    if rc != 0 or not isinstance(change, dict):
        print(err or change)
        return False
    change_id = change["change_id"]
    print(
        f"change: {change['status']} change_id={change_id} "
        f"policy={change['policy']['outcome']}"
    )

    rc, approved, err = _call_cli(
        [
            "approve-change",
            "--change-id",
            change_id,
            "--actor",
            "u-li",
            "--reason",
            "合同、预算和历史价已核对",
            "--db-path",
            str(db_path),
        ]
    )
    if rc != 0 or not isinstance(approved, dict):
        print(err or approved)
        return False
    print(f"approval: {approved['status']} outbox_id={approved['outbox_id']}")

    rc, processed, err = _call_cli(
        [
            "process-outbox",
            "--db-path",
            str(db_path),
        ]
    )
    if rc != 0 or not isinstance(processed, list) or len(processed) != 1:
        print(err or processed)
        return False
    print(f"outbox: {processed[0]['status']} write={processed[0]['write_result']['status']}")

    rc, final_change, err = _call_cli(
        [
            "show-change",
            "--change-id",
            change_id,
            "--db-path",
            str(db_path),
        ]
    )
    if rc != 0 or not isinstance(final_change, dict):
        print(err or final_change)
        return False
    print(
        f"final: {final_change['status']} "
        f"erp_version={final_change['write_result']['erp_version']}"
    )
    if final_change["status"] != "succeeded":
        return False
    print(f"artifacts: {workdir}")
    return True


if __name__ == "__main__":
    if not run_tests():
        raise SystemExit(1)
    if not run_cli_smoke():
        raise SystemExit(1)
    print("F3 offline verification completed.")
