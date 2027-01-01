""" "Promoted" trust tagging (#612): an event with a live `paid` Promotion.
Reports on it are tagged, sorted first and marked in the notify subject. A
report never pauses a Promotion; only the fill gate does."""

from datetime import date

from sqlalchemy import ColumnElement, exists
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import QueryableAttribute

from app.models.promotions import Promotion
from app.promotions.live import live_promotion_filter, live_promotion_id


def promoted_clause(
    event_id_col: QueryableAttribute[int], today: date
) -> ColumnElement[bool]:
    """EXISTS a paid Promotion on `event_id_col` whose window covers `today`."""
    return exists().where(
        Promotion.event_id == event_id_col, live_promotion_filter(today)
    )


async def is_event_promoted(db: AsyncSession, event_id: int, today: date) -> bool:
    return await live_promotion_id(db, event_id, today) is not None
