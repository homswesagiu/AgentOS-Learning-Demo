"""根据可配置规则计算 Langfuse 成本所需的价期元数据。"""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Mapping


def pricing_period(
    when: datetime | None,
    rule: Mapping[str, Any],
) -> str:
    """根据规则和 UTC 时间计算价格时段（peak/offpeak）。"""

    current = when or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    utc_time = current.astimezone(timezone.utc)
    peak_weekdays = {
        int(day) for day in rule.get("peak_weekdays", (0, 1, 2, 3, 4))
    }
    holidays = {
        date.fromisoformat(str(value)) for value in rule.get("holidays", ())
    }
    peak_ranges = rule.get("peak_hours_utc", ())
    if (
        utc_time.weekday() in peak_weekdays
        and utc_time.date() not in holidays
        and any(
            int(start) <= utc_time.hour < int(end) for start, end in peak_ranges
        )
    ):
        return "peak"
    return "offpeak"
