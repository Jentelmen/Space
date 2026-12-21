"""Initial SpaceMonitor schema with 6 related tables.

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-21 14:30:00
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0001_initial_schema"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Создаёт таблицы sources, asteroids, approaches, launches, data_updates и apod_entries."""
    op.create_table(
        "sources",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("base_url", sa.String(length=512), nullable=False),
        sa.Column("source_type", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint("source_type IN ('api', 'html', 'manual')", name="ck_sources_type"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("code"),
    )
    op.create_index(op.f("ix_sources_code"), "sources", ["code"], unique=True)

    op.create_table(
        "asteroids",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("source_id", sa.Integer(), nullable=False),
        sa.Column("nasa_id", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("absolute_magnitude_h", sa.Float(), nullable=True),
        sa.Column("diameter_min_km", sa.Float(), nullable=True),
        sa.Column("diameter_max_km", sa.Float(), nullable=True),
        sa.Column("is_potentially_hazardous", sa.Boolean(), nullable=False),
        sa.Column("nasa_jpl_url", sa.String(length=512), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint(
            "diameter_min_km IS NULL OR diameter_min_km >= 0",
            name="ck_asteroids_diameter_min_non_negative",
        ),
        sa.CheckConstraint(
            "diameter_max_km IS NULL OR diameter_max_km >= 0",
            name="ck_asteroids_diameter_max_non_negative",
        ),
        sa.CheckConstraint(
            "diameter_min_km IS NULL OR diameter_max_km IS NULL OR diameter_max_km >= diameter_min_km",
            name="ck_asteroids_diameter_range",
        ),
        sa.ForeignKeyConstraint(["source_id"], ["sources.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("nasa_id", name="uq_asteroids_nasa_id"),
    )
    op.create_index(op.f("ix_asteroids_nasa_id"), "asteroids", ["nasa_id"], unique=True)
    op.create_index(op.f("ix_asteroids_source_id"), "asteroids", ["source_id"], unique=False)

    op.create_table(
        "approaches",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("asteroid_id", sa.Integer(), nullable=False),
        sa.Column("close_approach_date", sa.Date(), nullable=False),
        sa.Column("close_approach_datetime", sa.String(length=64), nullable=True),
        sa.Column("relative_velocity_km_s", sa.Float(), nullable=False),
        sa.Column("miss_distance_km", sa.Float(), nullable=False),
        sa.Column("miss_distance_lunar", sa.Float(), nullable=True),
        sa.Column("orbiting_body", sa.String(length=64), nullable=False),
        sa.Column("notified", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint(
            "relative_velocity_km_s >= 0",
            name="ck_approaches_velocity_non_negative",
        ),
        sa.CheckConstraint(
            "miss_distance_km > 0",
            name="ck_approaches_distance_positive",
        ),
        sa.ForeignKeyConstraint(["asteroid_id"], ["asteroids.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "asteroid_id",
            "close_approach_date",
            "orbiting_body",
            name="uq_approaches_asteroid_date_body",
        ),
    )
    op.create_index(op.f("ix_approaches_asteroid_id"), "approaches", ["asteroid_id"], unique=False)
    op.create_index(
        op.f("ix_approaches_close_approach_date"),
        "approaches",
        ["close_approach_date"],
        unique=False,
    )
    op.create_index(
        op.f("ix_approaches_miss_distance_km"),
        "approaches",
        ["miss_distance_km"],
        unique=False,
    )

    op.create_table(
        "launches",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("source_id", sa.Integer(), nullable=False),
        sa.Column("mission_name", sa.String(length=255), nullable=False),
        sa.Column("launch_date", sa.Date(), nullable=True),
        sa.Column("launch_year", sa.Integer(), nullable=False),
        sa.Column("country", sa.String(length=128), nullable=False),
        sa.Column("rocket", sa.String(length=255), nullable=True),
        sa.Column("launch_site", sa.String(length=255), nullable=True),
        sa.Column("outcome", sa.String(length=128), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint(
            "launch_year >= 1940 AND launch_year <= 2100",
            name="ck_launches_valid_year",
        ),
        sa.ForeignKeyConstraint(["source_id"], ["sources.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "mission_name",
            "launch_year",
            "country",
            name="uq_launches_mission_year_country",
        ),
    )
    op.create_index(op.f("ix_launches_launch_date"), "launches", ["launch_date"], unique=False)
    op.create_index(op.f("ix_launches_launch_year"), "launches", ["launch_year"], unique=False)
    op.create_index(op.f("ix_launches_source_id"), "launches", ["source_id"], unique=False)
    op.create_index("ix_launches_year_country", "launches", ["launch_year", "country"], unique=False)

    op.create_table(
        "data_updates",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("source_id", sa.Integer(), nullable=False),
        sa.Column("started_at", sa.DateTime(), nullable=False),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("records_fetched", sa.Integer(), nullable=False),
        sa.Column("records_saved", sa.Integer(), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "status IN ('success', 'partial', 'failed')",
            name="ck_data_updates_status",
        ),
        sa.CheckConstraint(
            "records_fetched >= 0 AND records_saved >= 0",
            name="ck_data_updates_counts_non_negative",
        ),
        sa.ForeignKeyConstraint(["source_id"], ["sources.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_data_updates_source_id"), "data_updates", ["source_id"], unique=False)

    op.create_table(
        "apod_entries",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("source_id", sa.Integer(), nullable=False),
        sa.Column("apod_date", sa.Date(), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("explanation", sa.Text(), nullable=False),
        sa.Column("url", sa.String(length=1024), nullable=False),
        sa.Column("hdurl", sa.String(length=1024), nullable=True),
        sa.Column("media_type", sa.String(length=32), nullable=False),
        sa.Column("copyright", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["source_id"], ["sources.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("apod_date", name="uq_apod_entries_date"),
    )
    op.create_index(op.f("ix_apod_entries_apod_date"), "apod_entries", ["apod_date"], unique=True)
    op.create_index(op.f("ix_apod_entries_source_id"), "apod_entries", ["source_id"], unique=False)


def downgrade() -> None:
    """Удаляет все таблицы в порядке, обратном зависимостям внешних ключей."""
    op.drop_table("apod_entries")
    op.drop_table("data_updates")
    op.drop_table("launches")
    op.drop_table("approaches")
    op.drop_table("asteroids")
    op.drop_table("sources")
