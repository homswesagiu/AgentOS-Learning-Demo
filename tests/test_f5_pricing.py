from __future__ import annotations

import json
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from agentos.domain.pricing import pricing_period

DATA_DIR = Path(__file__).resolve().parents[1] / "data" / "fake"


class PricingPeriodTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        rules = json.loads((DATA_DIR / "pricing_periods.json").read_text(encoding="utf-8"))
        cls.rule = rules["deepseek-flash"]

    def period(self, value: datetime) -> str:
        return pricing_period(value, self.rule)

    def test_peak_weekday_morning_utc(self) -> None:
        self.assertEqual(
            "peak",
            self.period(datetime(2026, 12, 21, 2, 0, tzinfo=timezone.utc)),
        )

    def test_peak_second_window_utc(self) -> None:
        self.assertEqual(
            "peak",
            self.period(datetime(2026, 12, 21, 6, 0, tzinfo=timezone.utc)),
        )

    def test_between_peak_windows_is_offpeak(self) -> None:
        self.assertEqual(
            "offpeak",
            self.period(datetime(2026, 12, 21, 5, 0, tzinfo=timezone.utc)),
        )

    def test_exact_end_is_offpeak(self) -> None:
        self.assertEqual(
            "offpeak",
            self.period(datetime(2026, 12, 21, 10, 0, tzinfo=timezone.utc)),
        )

    def test_weekend_is_offpeak(self) -> None:
        self.assertEqual(
            "offpeak",
            self.period(datetime(2026, 12, 20, 2, 0, tzinfo=timezone.utc)),
        )

    def test_chinese_public_holiday_is_offpeak(self) -> None:
        self.assertEqual(
            "offpeak",
            self.period(datetime(2026, 10, 1, 2, 0, tzinfo=timezone.utc)),
        )

    def test_naive_datetime_is_utc(self) -> None:
        self.assertEqual(
            "peak",
            self.period(datetime(2026, 12, 21, 2, 0)),
        )

    def test_timezone_is_normalized_to_utc(self) -> None:
        beijing = timezone(timedelta(hours=8))
        self.assertEqual(
            "peak",
            self.period(datetime(2026, 12, 21, 10, 0, tzinfo=beijing)),
        )


if __name__ == "__main__":
    unittest.main()
