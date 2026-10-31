"""add college resource hierarchy

Revision ID: 7c91e6f52a10
Revises: 2b7c4f0d8e91
Create Date: 2026-06-24 00:00:00.000000
"""

from alembic import op
import sqlalchemy as sa


revision = "7c91e6f52a10"
down_revision = "2b7c4f0d8e91"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "colleges",
        sa.Column("college_id", sa.Integer(), nullable=False),
        sa.Column("college_code", sa.String(length=20), nullable=False),
        sa.Column("college_name", sa.String(length=100), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("college_id"),
        sa.UniqueConstraint("college_code"),
    )

    op.add_column("majors", sa.Column("college_id", sa.Integer(), nullable=True))
    op.add_column("teachers", sa.Column("college_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        "fk_majors_college_id",
        "majors",
        "colleges",
        ["college_id"],
        ["college_id"],
    )
    op.create_foreign_key(
        "fk_teachers_college_id",
        "teachers",
        "colleges",
        ["college_id"],
        ["college_id"],
    )

    colleges = sa.table(
        "colleges",
        sa.column("college_id", sa.Integer()),
        sa.column("college_code", sa.String()),
        sa.column("college_name", sa.String()),
    )
    op.bulk_insert(
        colleges,
        [
            {
                "college_id": 1,
                "college_code": "CEM",
                "college_name": "经济与管理学院",
            }
        ],
    )
    op.execute(sa.text("UPDATE majors SET college_id = 1 WHERE college_id IS NULL"))
    op.execute(sa.text("UPDATE teachers SET college_id = 1 WHERE college_id IS NULL"))


def downgrade():
    op.drop_constraint("fk_teachers_college_id", "teachers", type_="foreignkey")
    op.drop_constraint("fk_majors_college_id", "majors", type_="foreignkey")
    op.drop_column("teachers", "college_id")
    op.drop_column("majors", "college_id")
    op.drop_table("colleges")
