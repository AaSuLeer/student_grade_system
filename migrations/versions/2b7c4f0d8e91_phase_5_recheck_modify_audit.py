"""phase 5 recheck modify audit

Revision ID: 2b7c4f0d8e91
Revises: f14a593201b1
Create Date: 2026-06-22 00:00:00.000000
"""

from alembic import op
import sqlalchemy as sa


revision = "2b7c4f0d8e91"
down_revision = "f14a593201b1"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("grades", sa.Column("pending_regular_score", sa.Integer(), nullable=True))
    op.add_column("grades", sa.Column("pending_experiment_score", sa.Integer(), nullable=True))
    op.add_column("grades", sa.Column("pending_midterm_score", sa.Integer(), nullable=True))
    op.add_column("grades", sa.Column("pending_final_score", sa.Integer(), nullable=True))
    op.add_column("grades", sa.Column("pending_total_score", sa.Integer(), nullable=True))
    op.add_column("grades", sa.Column("pending_grade_point", sa.Numeric(3, 1), nullable=True))
    op.add_column("grades", sa.Column("pending_modify_reason", sa.String(length=300), nullable=True))
    op.add_column(
        "grades",
        sa.Column("modify_count", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column("grades", sa.Column("last_modified_at", sa.DateTime(), nullable=True))
    op.add_column(
        "grade_modify_requests",
        sa.Column("requested_at", sa.DateTime(), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
    )
    op.alter_column("grades", "modify_count", server_default=None)


def downgrade():
    op.drop_column("grade_modify_requests", "requested_at")
    op.drop_column("grades", "last_modified_at")
    op.drop_column("grades", "modify_count")
    op.drop_column("grades", "pending_modify_reason")
    op.drop_column("grades", "pending_grade_point")
    op.drop_column("grades", "pending_total_score")
    op.drop_column("grades", "pending_final_score")
    op.drop_column("grades", "pending_midterm_score")
    op.drop_column("grades", "pending_experiment_score")
    op.drop_column("grades", "pending_regular_score")
