"""Database schema constants."""

# (table, column) pairs the models no longer map and a later release drops, so
# `alembic check` accepts them. Remove a pair in the migration that drops it.
COLUMNS_AWAITING_DROP: frozenset[tuple[str, str]] = frozenset()
