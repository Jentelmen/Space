"""Тесты базы данных SQLite/SQLAlchemy: CRUD, связи, ограничения целостности и миграции."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config as AlembicConfig
from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError

from app.config import PROJECT_ROOT
from app.database.connection import DatabaseManager
from app.database.models import Approach, Asteroid, Launch, utcnow
from app.database.repository import SpaceRepository


def test_insert_and_query_all_related_tables(tmp_db_manager: DatabaseManager) -> None:
    """Проверяет добавление и чтение записей во всех связанных таблицах SQLite."""
    with tmp_db_manager.session_scope() as session:
        repo = SpaceRepository(session)
        src = repo.get_or_create_source(
            code="nasa_neows",
            name="NASA NeoWs",
            base_url="https://api.nasa.gov",
            source_type="api",
        )
        ast, created = repo.upsert_asteroid(
            source_id=src.id,
            nasa_id="99942",
            name="99942 Apophis",
            diameter_min_km=0.31,
            diameter_max_km=0.37,
            is_potentially_hazardous=True,
        )
        assert created is True

        ap, ap_created = repo.upsert_approach(
            asteroid_id=ast.id,
            close_approach_date=date(2029, 4, 13),
            relative_velocity_km_s=7.42,
            miss_distance_km=38012.0,
            orbiting_body="Earth",
        )
        assert ap_created is True
        assert ap.asteroid.nasa_id == "99942"

        launch, l_created = repo.upsert_launch(
            source_id=src.id,
            mission_name="Artemis II",
            launch_year=2026,
            country="United States",
        )
        assert l_created is True

        upd = repo.record_data_update(
            source_id=src.id,
            status="success",
            records_fetched=3,
            records_saved=3,
            started_at=utcnow(),
        )
        assert upd.source.code == "nasa_neows"

    with tmp_db_manager.session_scope() as session:
        repo = SpaceRepository(session)
        asteroids = repo.list_asteroids(only_hazardous=True)
        assert len(asteroids) == 1
        assert asteroids[0].approaches[0].miss_distance_km == pytest.approx(38012.0)
        assert len(repo.list_launches(year=2026)) == 1
        assert len(repo.list_data_updates()) == 1


def test_upsert_prevents_duplicate_records(tmp_db_manager: DatabaseManager) -> None:
    """Повторный upsert тех же объектов не должен создавать дубликаты."""
    with tmp_db_manager.session_scope() as session:
        repo = SpaceRepository(session)
        src = repo.get_or_create_source(
            code="wiki",
            name="Wikipedia",
            base_url="https://en.wikipedia.org",
            source_type="html",
        )
        _, created1 = repo.upsert_asteroid(source_id=src.id, nasa_id="A-1", name="Test 1")
        _, created2 = repo.upsert_asteroid(source_id=src.id, nasa_id="A-1", name="Test 1 Updated")
        assert created1 is True
        assert created2 is False
        assert len(repo.list_asteroids()) == 1

        _, l1 = repo.upsert_launch(
            source_id=src.id, mission_name="Sputnik 1", launch_year=1957, country="Soviet Union"
        )
        _, l2 = repo.upsert_launch(
            source_id=src.id, mission_name="Sputnik 1", launch_year=1957, country="Soviet Union"
        )
        assert l1 is True
        assert l2 is False
        assert len(repo.list_launches()) == 1


def test_foreign_key_and_check_constraints_enforced(tmp_db_manager: DatabaseManager) -> None:
    """Проверяет целостность БД: внешние ключи (PRAGMA foreign_keys=ON) и CHECK-ограничения."""
    # Несуществующий source_id должен нарушать FK
    with pytest.raises(IntegrityError):
        with tmp_db_manager.session_scope() as session:
            session.add(Asteroid(source_id=99999, nasa_id="BAD-FK", name="Invalid"))

    # Отрицательное расстояние сближения должно нарушать CheckConstraint
    with tmp_db_manager.session_scope() as session:
        repo = SpaceRepository(session)
        src = repo.get_or_create_source(
            code="manual", name="Manual", base_url="local://", source_type="manual"
        )
        ast, _ = repo.upsert_asteroid(source_id=src.id, nasa_id="CHK-1", name="Check Ast")
        ast_id = ast.id

    with pytest.raises(IntegrityError):
        with tmp_db_manager.session_scope() as session:
            session.add(
                Approach(
                    asteroid_id=ast_id,
                    close_approach_date=date(2026, 6, 1),
                    relative_velocity_km_s=10.0,
                    miss_distance_km=-500.0,
                )
            )

    # Недопустимый год запуска должен нарушать CheckConstraint
    with pytest.raises(IntegrityError):
        with tmp_db_manager.session_scope() as session:
            session.add(
                Launch(
                    source_id=1,
                    mission_name="Too Old",
                    launch_year=1800,
                    country="Unknown",
                )
            )


def test_alembic_upgrade_and_downgrade(tmp_path: Path) -> None:
    """Проверяет корректность миграций Alembic (upgrade head и downgrade base)."""
    db_path = tmp_path / "alembic_test.db"
    alembic_cfg = AlembicConfig(str(PROJECT_ROOT / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(PROJECT_ROOT / "app" / "database" / "migrations"))
    alembic_cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")

    command.upgrade(alembic_cfg, "head")
    manager = DatabaseManager(f"sqlite:///{db_path.as_posix()}")
    try:
        tables = set(inspect(manager.engine).get_table_names())
        assert {
            "sources",
            "asteroids",
            "approaches",
            "launches",
            "data_updates",
            "apod_entries",
        }.issubset(tables)
    finally:
        manager.dispose()

    command.downgrade(alembic_cfg, "base")
    manager2 = DatabaseManager(f"sqlite:///{db_path.as_posix()}")
    try:
        tables_after = set(inspect(manager2.engine).get_table_names())
        assert "asteroids" not in tables_after
        assert "launches" not in tables_after
    finally:
        manager2.dispose()
