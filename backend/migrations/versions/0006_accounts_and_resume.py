"""Sign-in sessions, resumable runs and the checkpoint schema."""

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

BEFORE = (
    "'draft', 'running', 'researched', 'completed', 'completed_with_limitations', "
    "'failed', 'cancelled'"
)


def statuses(values: str) -> None:
    op.drop_constraint("ck_research_projects_status", "research_projects")
    op.create_check_constraint(
        "ck_research_projects_status", "research_projects", f"status IN ({values})"
    )


def upgrade() -> None:
    op.create_table(
        "user_sessions",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_user_sessions_user", "user_sessions", ["user_id"])
    op.add_column("research_projects", sa.Column("run_id", sa.Uuid()))
    op.add_column("research_projects", sa.Column("worker_id", sa.Text()))
    op.add_column("research_projects", sa.Column("heartbeat_at", sa.DateTime(timezone=True)))
    op.add_column(
        "research_projects",
        sa.Column("resume_count", sa.Integer(), server_default="0", nullable=False),
    )
    statuses(BEFORE + ", 'interrupted'")
    # LangGraph's checkpoint tables live apart, so they never mix with the app's schema.
    op.execute("CREATE SCHEMA IF NOT EXISTS langgraph")


def downgrade() -> None:
    op.execute("DROP SCHEMA IF EXISTS langgraph CASCADE")
    op.execute("UPDATE research_projects SET status = 'failed' WHERE status = 'interrupted'")
    statuses(BEFORE)
    for column in ("resume_count", "heartbeat_at", "worker_id", "run_id"):
        op.drop_column("research_projects", column)
    op.drop_table("user_sessions")
