"""Research tasks, agent runs and events."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

OLD = "'draft', 'running', 'completed', 'completed_with_limitations', 'failed', 'cancelled'"


def set_statuses(values: str) -> None:
    op.drop_constraint("ck_research_projects_status", "research_projects")
    op.create_check_constraint(
        "ck_research_projects_status", "research_projects", f"status IN ({values})"
    )


def project_id() -> sa.Column:
    return sa.Column(
        "project_id",
        sa.Uuid(),
        sa.ForeignKey("research_projects.id", ondelete="CASCADE"),
        nullable=False,
    )


def upgrade() -> None:
    set_statuses(OLD + ", 'researched'")
    op.add_column("research_projects", sa.Column("error", sa.Text()))
    op.add_column("research_projects", sa.Column("started_at", sa.DateTime(timezone=True)))
    op.add_column("research_projects", sa.Column("finished_at", sa.DateTime(timezone=True)))
    op.create_table(
        "research_tasks",
        sa.Column("id", sa.Uuid(), primary_key=True),
        project_id(),
        sa.Column("key", sa.Text(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("task_name", sa.Text(), nullable=False),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("search_query", sa.Text(), nullable=False),
        sa.Column("priority", sa.Text(), nullable=False),
        sa.Column("expected_evidence", JSONB(), nullable=False),
        sa.Column("source_types", JSONB(), nullable=False),
        sa.Column("depends_on", JSONB(), nullable=False),
        sa.Column("assigned_agent", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("round", sa.Integer(), nullable=False),
        sa.Column("error", sa.Text()),
        sa.UniqueConstraint("project_id", "key", name="uq_research_tasks_project_key"),
        sa.CheckConstraint(
            "status IN ('pending', 'running', 'completed', 'failed', 'skipped', 'cancelled')",
            name="ck_research_tasks_status",
        ),
    )
    op.create_table(
        "task_sources",
        sa.Column(
            "task_id",
            sa.Uuid(),
            sa.ForeignKey("research_tasks.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "source_id",
            sa.Uuid(),
            sa.ForeignKey("sources.id", ondelete="CASCADE"),
            primary_key=True,
        ),
    )
    op.create_table(
        "agent_runs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        project_id(),
        sa.Column("task_id", sa.Uuid(), sa.ForeignKey("research_tasks.id", ondelete="CASCADE")),
        sa.Column("agent_name", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("output", JSONB()),
        sa.Column("error", sa.Text()),
        sa.Column("tokens_used", sa.Integer(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("execution_time", sa.Float()),
    )
    op.create_index("ix_agent_runs_project", "agent_runs", ["project_id"])
    op.create_table(
        "research_events",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        project_id(),
        sa.Column("event_type", sa.Text(), nullable=False),
        sa.Column("payload", JSONB(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index("ix_research_events_project", "research_events", ["project_id", "id"])


def downgrade() -> None:
    op.drop_table("research_events")
    op.drop_table("agent_runs")
    op.drop_table("task_sources")
    op.drop_table("research_tasks")
    for column in ("finished_at", "started_at", "error"):
        op.drop_column("research_projects", column)
    op.execute(
        "UPDATE research_projects SET status = 'draft' WHERE status IN ('researched', 'running')"
    )
    set_statuses(OLD)
