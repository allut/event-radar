"""Which Promotions are live: paid, with a window that covers today."""

from datetime import date

from sqlalchemy import ColumnElement, and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.constants.promotions import PROMOTION_STATUS_PAID
from app.models.promotions import Promotion


def live_promotion_filter(today: date) -> ColumnElement[bool]:
    return and_(
        Promotion.status == PROMOTION_STATUS_PAID,
        Promotion.start_date <= today,
        Promotion.end_date >= today,
    )


async def load_live_promotions(db: AsyncSession, today: date) -> list[Promotion]:
    """Every live Promotion, ordered by id (the cap keeps this to a handful)."""
    return list(
        (
            await db.scalars(
                select(Promotion)
                .where(live_promotion_filter(today))
                .order_by(Promotion.id)
            )
        ).all()
    )


async def live_promotion_id(db: AsyncSession, event_id: int, today: date) -> int | None:
    """The live Promotion for this event, if any."""
    return await db.scalar(
        select(Promotion.id)
        .where(Promotion.event_id == event_id, live_promotion_filter(today))
        .order_by(Promotion.id)
        .limit(1)
    )
