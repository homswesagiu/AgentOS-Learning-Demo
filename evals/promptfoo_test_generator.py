from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from evals.golden import load_golden_set, promptfoo_tests  # noqa: E402


def generate_tests(config: dict | None = None) -> list[dict]:
    path = None
    if config and config.get("golden_set"):
        path = Path(__file__).resolve().parent / config["golden_set"]
    return promptfoo_tests(load_golden_set(path))
