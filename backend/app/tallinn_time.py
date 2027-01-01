"""Tallinn calendar arithmetic shared by every domain."""

from datetime import datetime

from app.constants.core import TALLINN_TZ


def tallinn_day_start(now: datetime) -> datetime:
    """Midnight that opened the Tallinn day holding an aware instant."""
    return now.astimezone(TALLINN_TZ).replace(hour=0, minute=0, second=0, microsecond=0)
