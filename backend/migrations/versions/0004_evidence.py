"""Documents, chunks, claims and evidence."""

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def fk(name: str, target: str, ondelete: str = "CASCADE", **kw) -> sa.Column:
    kw.setdefault("nullable", False)
    return sa.Column(name, sa.Uuid(), sa.ForeignKey(target, ondelete=ondelete), **kw)


def text(name: str, **kw) -> sa.Column:
    return sa.Column(name, sa.Text(), nullable=False, **kw)


def integer(name: str) -> sa.Column:
    return sa.Column(name, sa.Integer(), nullable=False)


def upgrade() -> None:
    op.create_table(
        "documents",
        sa.Column("id", sa.Uuid(), primary_key=True),
        fk("user_id", "users.id"),
        text("filename"),
        text("mime_type"),
        text("content_hash"),
        text("storage_path"),
        sa.Column("page_count", sa.Integer()),
        text("extracted_text"),
        sa.Column("page_starts", JSONB(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint("user_id", "content_hash", name="uq_documents_user_hash"),
    )
    op.create_table(
        "project_documents",
        fk("project_id", "research_projects.id", primary_key=True),
        fk("document_id", "documents.id", "RESTRICT", primary_key=True),
    )
    op.add_column("sources", fk("document_id", "documents.id", "RESTRICT", nullable=True))
    for column in ("url", "canonical_url", "relevance_score"):
        op.alter_column("sources", column, nullable=True)
    op.create_check_constraint(
        "ck_sources_origin", "sources", "url IS NOT NULL OR document_id IS NOT NULL"
    )
    op.add_column("research_tasks", sa.Column("analysis", JSONB()))
    op.create_table(
        "source_chunks",
        sa.Column("id", sa.Uuid(), primary_key=True),
        fk("source_id", "sources.id"),
        integer("position"),
        text("content"),
        sa.Column("embedding", Vector(384), nullable=False),
        integer("start_offset"),
        integer("end_offset"),
        sa.Column("page_number", sa.Integer()),
        sa.Column(
            "tsv",
            TSVECTOR(),
            sa.Computed("to_tsvector('english'::regconfig, content)", persisted=True),
            nullable=False,
        ),
        sa.UniqueConstraint("source_id", "position", name="uq_source_chunks_position"),
    )
    op.create_index("ix_source_chunks_tsv", "source_chunks", ["tsv"], postgresql_using="gin")
    op.create_table(
        "evidence",
        sa.Column("id", sa.Uuid(), primary_key=True),
        fk("source_id", "sources.id"),
        fk("chunk_id", "source_chunks.id"),
        text("supporting_passage"),
        integer("start_offset"),
        integer("end_offset"),
    )
    op.create_index("ix_evidence_source", "evidence", ["source_id"])
    op.create_table(
        "claims",
        sa.Column("id", sa.Uuid(), primary_key=True),
        fk("project_id", "research_projects.id"),
        fk("task_id", "research_tasks.id"),
        integer("position"),
        text("statement"),
        text("kind"),
        text("verification_status"),
        sa.Column("issues", JSONB(), nullable=False),
        sa.CheckConstraint(
            "verification_status IN ('unchecked', 'verified', 'partially_supported', "
            "'contradicted', 'unsupported', 'needs_revision')",
            name="ck_claims_status",
        ),
    )
    op.create_index("ix_claims_project", "claims", ["project_id"])
    op.create_table(
        "claim_evidence",
        fk("claim_id", "claims.id", primary_key=True),
        fk("evidence_id", "evidence.id", primary_key=True),
        text("stance"),
        sa.CheckConstraint(
            "stance IN ('supports', 'contradicts', 'context')", name="ck_claim_evidence_stance"
        ),
    )


def downgrade() -> None:
    for table in ("claim_evidence", "claims", "evidence", "source_chunks"):
        op.drop_table(table)
    op.drop_column("research_tasks", "analysis")
    op.execute("DELETE FROM sources WHERE document_id IS NOT NULL")
    op.drop_constraint("ck_sources_origin", "sources")
    op.execute("UPDATE sources SET relevance_score = 0 WHERE relevance_score IS NULL")
    for column in ("url", "canonical_url", "relevance_score"):
        op.alter_column("sources", column, nullable=False)
    op.drop_column("sources", "document_id")
    op.drop_table("project_documents")
    op.drop_table("documents")
