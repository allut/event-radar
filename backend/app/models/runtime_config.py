from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class RuntimeOverride(Base):
    """An admin's override of one runtime value (ADR 0007). No row means the
    repo default applies, or that a private value is not supplied."""

    __tablename__ = "runtime_values"

    key: Mapped[str] = mapped_column(Text, primary_key=True)
    value: Mapped[Any] = mapped_column(JSONB, nullable=False)
    # The repo default the override was written against: the hash decides
    # staleness, the value is what the console shows next to the new default.
    # Both NULL for a private value.
    default_hash: Mapped[str | None] = mapped_column(Text, nullable=True)
    default_value: Mapped[Any | None] = mapped_column(
        JSONB(none_as_null=True), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
