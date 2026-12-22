from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from evals.golden import load_golden_set  # noqa: E402


def main() -> int:
    golden = load_golden_set()
    loader = unittest.TestLoader()
    results = []
    passed = 0
    for case in golden["cases"]:
        suite = loader.loadTestsFromName(case["test_ref"])
        result = unittest.TestResult()
        suite.run(result)
        ok = result.wasSuccessful()
        if ok:
            passed += 1
        results.append(
            {
                "id": case["id"],
                "category": case["category"],
                "test_ref": case["test_ref"],
                "passed": ok,
                "tests_run": result.testsRun,
                "failures": [str(item[1]) for item in result.failures],
                "errors": [str(item[1]) for item in result.errors],
            }
        )
        status = "PASS" if ok else "FAIL"
        print(f"{status} {case['id']} {case['title']}")

    report = {
        "version": golden["version"],
        "case_count": len(results),
        "passed": passed,
        "failed": len(results) - passed,
        "cases": results,
    }
    report_path = ROOT / "var" / "f5-golden-set-results.json"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"golden set: {passed}/{len(results)} passed; report={report_path}")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
