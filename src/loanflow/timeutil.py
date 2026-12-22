"""Timezone helpers. All timestamps are timezone-aware, defaulting to Asia/Dubai."""

from datetime import datetime
from zoneinfo import ZoneInfo

DUBAI_TZ = ZoneInfo("Asia/Dubai")


def now_dubai() -> datetime:
    return datetime.now(DUBAI_TZ)
