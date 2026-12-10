from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002_composite_indexes"
down_revision: str | None = "0001_initial"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

INDEXES: tuple[tuple[str, str, list[str]], ...] = (
    ("ix_compliance_events_camera_occurred", "compliance_events", ["camera_id", "occurred_at"]),
    ("ix_count_events_camera_occurred", "count_events", ["camera_id", "occurred_at"]),
    (
        "ix_camera_health_events_camera_occurred",
        "camera_health_events",
        ["camera_id", "occurred_at"],
    ),
)


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    for name, table, columns in INDEXES:
        existing = {idx["name"] for idx in inspector.get_indexes(table)}
        if name not in existing:
            op.create_index(name, table, columns)


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    for name, table, _ in INDEXES:
        existing = {idx["name"] for idx in inspector.get_indexes(table)}
        if name in existing:
            op.drop_index(name, table_name=table)
