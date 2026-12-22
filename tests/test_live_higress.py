from __future__ import annotations

import json
import os
import unittest
from pathlib import Path

from agentos.config import Settings
from agentos.runtime import build_runtime
from tests.base import DATA_DIR, workspace_tempdir


def _live_higress_ready() -> bool:
    if os.getenv("RUN_LIVE_HIGRESS") != "1":
        return False
    settings = Settings()
    if settings.model_backend != "higress":
        return False
    if not settings.higress_base_url:
        return False
    if settings.higress_api_key is None:
        return False
    return bool(settings.higress_api_key.get_secret_value().strip())


@unittest.skipUnless(
    _live_higress_ready(),
    "Real Higress smoke requires RUN_LIVE_HIGRESS=1, MODEL_BACKEND=higress, "
    "HIGRESS_BASE_URL and HIGRESS_API_KEY",
)
class LiveHigressSmokeTest(unittest.TestCase):
    def test_live_higress_smoke(self) -> None:
        payload = json.loads(
            (DATA_DIR / "procurement_exception.json").read_text(encoding="utf-8")
        )
        with workspace_tempdir() as tmp:
            settings = Settings().model_copy(
                update={
                    "agentos_db_path": Path(tmp) / "agentos.sqlite3",
                    "agentos_data_dir": DATA_DIR,
                }
            )
            with build_runtime(settings) as runtime:
                result = runtime.service.run(payload)

        self.assertEqual("completed", result.status, result.errors)
        self.assertIsNotNone(result.suggestion)
        assert result.suggestion is not None
        self.assertEqual("MOTOR-42", result.suggestion.material_id)
        self.assertTrue(result.suggestion.evidence_ids)
        self.assertEqual(
            len(result.suggestion.evidence_ids),
            len(result.suggestion.evidence),
        )


if __name__ == "__main__":
    unittest.main()
