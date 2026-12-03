"""Reports and citations."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def fk(name: str, target: str) -> sa.Column:
    return sa.Column(name, sa.Uuid(), sa.ForeignKey(target, ondelete="CASCADE"), nullable=False)


def upgrade() -> None:
    op.create_table(
        "reports",
        sa.Column("id", sa.Uuid(), primary_key=True),
        fk("project_id", "research_projects.id"),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("origin", sa.Text(), nullable=False),
        sa.Column("sections", JSONB(), nullable=False),
        sa.Column("claim_map", JSONB(), nullable=False),
        sa.Column("review", JSONB()),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint("project_id", "version", name="uq_reports_project_version"),
        sa.CheckConstraint(
            "origin IN ('generated', 'edited', 'regenerated')", name="ck_reports_origin"
        ),
    )
    op.create_table(
        "citations",
        sa.Column("id", sa.Uuid(), primary_key=True),
        fk("report_id", "reports.id"),
        fk("claim_id", "claims.id"),
        fk("evidence_id", "evidence.id"),
        sa.UniqueConstraint("report_id", "claim_id", "evidence_id", name="uq_citations"),
    )


def downgrade() -> None:
    op.drop_table("citations")
    op.drop_table("reports")
