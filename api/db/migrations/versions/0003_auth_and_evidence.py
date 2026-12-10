from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003_auth_and_evidence"
down_revision: str | None = "0002_composite_indexes"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "users" not in existing_tables:
        op.create_table(
            "users",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("username", sa.String(128), nullable=False, unique=True),
            sa.Column("password_hash", sa.String(255), nullable=False),
            sa.Column("role", sa.String(32), nullable=False, server_default="viewer"),
            sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("mfa_enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_users_username", "users", ["username"], unique=True)

    if "service_tokens" not in existing_tables:
        op.create_table(
            "service_tokens",
            sa.Column("id", sa.String(128), primary_key=True),
            sa.Column("name", sa.String(128), nullable=False),
            sa.Column("token_hash", sa.String(128), nullable=False, unique=True),
            sa.Column("scope", sa.String(32), nullable=False, server_default="ingest"),
            sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        )
        op.create_index(
            "ix_service_tokens_token_hash", "service_tokens", ["token_hash"], unique=True
        )

    if "evidence_objects" not in existing_tables:
        op.create_table(
            "evidence_objects",
            sa.Column("opaque_key", sa.String(128), primary_key=True),
            sa.Column(
                "event_id", sa.String(128), sa.ForeignKey("compliance_events.id"), nullable=True
            ),
            sa.Column("camera_id", sa.String(128), sa.ForeignKey("cameras.id"), nullable=False),
            sa.Column("content_type", sa.String(64), nullable=False, server_default="image/jpeg"),
            sa.Column("byte_size", sa.Integer(), nullable=False),
            sa.Column("sha256", sa.String(128), nullable=False),
            sa.Column("storage_path", sa.String(512), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_evidence_objects_camera_id", "evidence_objects", ["camera_id"])
        op.create_index("ix_evidence_objects_expires_at", "evidence_objects", ["expires_at"])


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())
    for table in ("evidence_objects", "service_tokens", "users"):
        if table in existing_tables:
            op.drop_table(table)
