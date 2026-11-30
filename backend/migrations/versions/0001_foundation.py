"""Foundation: pgvector, default user, research projects."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.create_table(
        "users",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("email", sa.Text(), nullable=False, unique=True),
        sa.Column("password_hash", sa.Text()),
    )
    op.create_table(
        "research_projects",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("query", sa.Text(), nullable=False),
        sa.Column("config", postgresql.JSONB(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'running', 'completed', "
            "'completed_with_limitations', 'failed', 'cancelled')",
            name="ck_research_projects_status",
        ),
    )
    op.create_index(
        "ix_research_projects_user_created", "research_projects", ["user_id", "created_at"]
    )
    op.execute(
        "INSERT INTO users (id, email) VALUES "
        "('00000000-0000-0000-0000-000000000001', 'local@researchpilot.invalid')"
    )


def downgrade() -> None:
    op.drop_table("research_projects")
    op.drop_table("users")
    op.execute("DROP EXTENSION IF EXISTS vector")
