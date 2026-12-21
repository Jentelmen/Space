"""Общие pytest-фикстуры для тестов SpaceMonitor (без обращений к внешним API)."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any, Iterator

import pytest
from sqlalchemy.orm import Session

from app.config import (
    AnalyticsConfig,
    AppConfig,
    CacheConfig,
    DatabaseConfig,
    HttpConfig,
    LoggingConfig,
    NasaSourceConfig,
    NotificationsConfig,
    SchedulerConfig,
    WikipediaSourceConfig,
)
from app.database.connection import DatabaseManager
from app.database.repository import SpaceRepository


@pytest.fixture
def tmp_db_manager(tmp_path: Path) -> Iterator[DatabaseManager]:
    """Создаёт изолированную файловую БД SQLite с таблицами для одного теста."""
    db_file = tmp_path / "test_spacemonitor.db"
    manager = DatabaseManager(f"sqlite:///{db_file.as_posix()}")
    manager.create_tables()
    yield manager
    manager.dispose()


@pytest.fixture
def db_session(tmp_db_manager: DatabaseManager) -> Iterator[Session]:
    """Предоставляет активную сессию SQLAlchemy."""
    with tmp_db_manager.session_scope() as session:
        yield session


@pytest.fixture
def test_config(tmp_path: Path) -> AppConfig:
    """Конфигурация приложения, полностью изолированная во временном каталоге."""
    db_path = tmp_path / "data" / "test.db"
    return AppConfig(
        name="SpaceMonitorTest",
        version="1.0.0",
        base_dir=tmp_path,
        database=DatabaseConfig(url=f"sqlite:///{db_path.as_posix()}", echo=False),
        logging=LoggingConfig(
            level="WARNING",
            file=str(tmp_path / "logs" / "test.log"),
            error_file=str(tmp_path / "logs" / "errors.log"),
        ),
        http=HttpConfig(
            timeout_seconds=5.0,
            max_retries=2,
            backoff_factor=0.01,
            retry_status_codes=(429, 500, 502, 503, 504),
            user_agent="SpaceMonitorTest/1.0",
        ),
        cache=CacheConfig(
            enabled=True,
            directory=str(tmp_path / "cache"),
            ttl_seconds=300,
        ),
        nasa=NasaSourceConfig(
            base_url="https://api.nasa.gov",
            neows_endpoint="/neo/rest/v1/feed",
            apod_endpoint="/planetary/apod",
            default_days_range=3,
            api_key="TEST_KEY",
        ),
        wikipedia=WikipediaSourceConfig(
            launches_url="https://en.wikipedia.org/wiki/Timeline_of_spaceflight"
        ),
        analytics=AnalyticsConfig(
            moving_average_window=3,
            iqr_multiplier=1.5,
            reports_dir=str(tmp_path / "reports"),
        ),
        notifications=NotificationsConfig(
            default_max_distance_km=10_000_000.0,
            default_min_diameter_km=0.0,
            only_hazardous=False,
            telegram_api_base="https://api.telegram.org",
            telegram_bot_token="fake-bot-token",
            telegram_chat_id="123456789",
        ),
        scheduler=SchedulerConfig(update_interval_minutes=30, notify_after_update=True),
    )


@pytest.fixture
def sample_neows_payload() -> dict[str, Any]:
    """Реалистичный mock-ответ NASA NeoWs feed API."""
    return {
        "element_count": 2,
        "near_earth_objects": {
            "2026-05-01": [
                {
                    "id": "3542519",
                    "name": "(2010 PK9)",
                    "absolute_magnitude_h": 21.8,
                    "nasa_jpl_url": "https://ssd.jpl.nasa.gov/tools/sbdb_lookup.html#/?sstr=3542519",
                    "is_potentially_hazardous_asteroid": True,
                    "estimated_diameter": {
                        "kilometers": {
                            "estimated_diameter_min": 0.115,
                            "estimated_diameter_max": 0.258,
                        }
                    },
                    "close_approach_data": [
                        {
                            "close_approach_date": "2026-05-01",
                            "close_approach_date_full": "2026-May-01 12:30",
                            "relative_velocity": {"kilometers_per_second": "18.45"},
                            "miss_distance": {
                                "kilometers": "4250000.5",
                                "lunar": "11.05",
                            },
                            "orbiting_body": "Earth",
                        }
                    ],
                },
                {
                    "id": "2000433",
                    "name": "433 Eros (A898 PA)",
                    "absolute_magnitude_h": 10.4,
                    "nasa_jpl_url": "https://ssd.jpl.nasa.gov/tools/sbdb_lookup.html#/?sstr=2000433",
                    "is_potentially_hazardous_asteroid": False,
                    "estimated_diameter": {
                        "kilometers": {
                            "estimated_diameter_min": 22.0,
                            "estimated_diameter_max": 49.0,
                        }
                    },
                    "close_approach_data": [
                        {
                            "close_approach_date": "2026-05-01",
                            "close_approach_date_full": "2026-May-01 20:15",
                            "relative_velocity": {"kilometers_per_second": "6.12"},
                            "miss_distance": {
                                "kilometers": "26700000.0",
                                "lunar": "69.45",
                            },
                            "orbiting_body": "Earth",
                        }
                    ],
                },
            ]
        },
    }


@pytest.fixture
def sample_apod_payload() -> dict[str, Any]:
    """Реалистичный mock-ответ NASA APOD API."""
    return {
        "date": "2026-05-01",
        "title": "Carina Nebula Cosmic Cliffs",
        "explanation": "A star-forming region captured in infrared light.",
        "url": "https://apod.nasa.gov/apod/image/carina.jpg",
        "hdurl": "https://apod.nasa.gov/apod/image/carina_hd.jpg",
        "media_type": "image",
        "copyright": "NASA/ESA/CSA",
    }


@pytest.fixture
def sample_wikipedia_html() -> str:
    """Реалистичный HTML-фрагмент страницы Wikipedia Timeline_of_spaceflight с rowspan и сносками."""
    return """
    <html>
      <body>
        <table class="wikitable">
          <tr>
            <th>Date</th>
            <th>Mission</th>
            <th>Country</th>
            <th>Rocket</th>
            <th>Outcome</th>
            <th>Notes</th>
          </tr>
          <tr>
            <td>4 October 1957[1]</td>
            <td>Sputnik 1[2]</td>
            <td>Soviet Union</td>
            <td>Sputnik 8K71PS</td>
            <td>Success</td>
            <td>First artificial Earth satellite</td>
          </tr>
          <tr>
            <td rowspan="2">12 April 1961</td>
            <td>Vostok 1</td>
            <td>Soviet Union</td>
            <td>Vostok-K</td>
            <td>Success</td>
            <td>First human spaceflight (Yuri Gagarin)</td>
          </tr>
          <tr>
            <td>Mercury-Redstone 3</td>
            <td>United States</td>
            <td>Redstone MRLV</td>
            <td>Success</td>
            <td>First American in space</td>
          </tr>
          <tr>
            <td>16 July 1969</td>
            <td>Apollo 11</td>
            <td>United States</td>
            <td>Saturn V</td>
            <td>Success</td>
            <td>First crewed Moon landing</td>
          </tr>
          <tr>
            <td>1971</td>
            <td>Salyut 1</td>
            <td>Soviet Union</td>
            <td>Proton-K</td>
            <td>Success</td>
            <td>First space station</td>
          </tr>
        </table>
      </body>
    </html>
    """


@pytest.fixture
def populated_db_manager(tmp_db_manager: DatabaseManager) -> DatabaseManager:
    """Заполняет тестовую БД реалистичными данными для тестов аналитики, экспорта и CLI."""
    with tmp_db_manager.session_scope() as session:
        repo = SpaceRepository(session)
        src_nasa = repo.get_or_create_source(
            code="nasa_neows",
            name="NASA NeoWs API",
            base_url="https://api.nasa.gov/neo/rest/v1/feed",
            source_type="api",
        )
        src_wiki = repo.get_or_create_source(
            code="wikipedia_launches",
            name="Wikipedia Timeline of Spaceflight",
            base_url="https://en.wikipedia.org/wiki/Timeline_of_spaceflight",
            source_type="html",
        )
        src_apod = repo.get_or_create_source(
            code="nasa_apod",
            name="NASA APOD API",
            base_url="https://api.nasa.gov/planetary/apod",
            source_type="api",
        )

        # 5 астероидов и сближений (с одним явным выбросом по расстоянию)
        asteroid_specs = [
            ("1001", "Apophis-Test", 0.31, 0.37, True, date(2026, 5, 1), 380_000.0, 12.5),
            ("1002", "Bennu-Test", 0.45, 0.52, True, date(2026, 5, 2), 4_500_000.0, 15.1),
            ("1003", "Ryugu-Test", 0.80, 0.92, False, date(2026, 5, 3), 5_100_000.0, 9.8),
            ("1004", "Eros-Test", 16.0, 17.5, False, date(2026, 5, 4), 5_800_000.0, 7.2),
            ("1005", "Distant-Outlier", 0.12, 0.25, False, date(2026, 5, 5), 65_000_000.0, 21.3),
        ]
        for nasa_id, name, dmin, dmax, haz, ap_date, dist, vel in asteroid_specs:
            ast, _ = repo.upsert_asteroid(
                source_id=src_nasa.id,
                nasa_id=nasa_id,
                name=name,
                diameter_min_km=dmin,
                diameter_max_km=dmax,
                is_potentially_hazardous=haz,
            )
            repo.upsert_approach(
                asteroid_id=ast.id,
                close_approach_date=ap_date,
                relative_velocity_km_s=vel,
                miss_distance_km=dist,
                miss_distance_lunar=round(dist / 384_400.0, 2),
                orbiting_body="Earth",
            )

        # Космические запуски по нескольким годам (с выбросом в 2024)
        yearly_counts = {
            1957: 2,
            1961: 3,
            1969: 4,
            1971: 3,
            2020: 5,
            2024: 25,
        }
        for year, count in yearly_counts.items():
            for idx in range(count):
                repo.upsert_launch(
                    source_id=src_wiki.id,
                    mission_name=f"Mission-{year}-{idx + 1}",
                    launch_year=year,
                    launch_date=date(year, 1, min(28, idx + 1)),
                    country="Soviet Union" if year < 1980 else "United States",
                    rocket="TestRocket",
                    outcome="Success",
                )

        repo.upsert_apod(
            source_id=src_apod.id,
            apod_date=date(2026, 5, 1),
            title="Test Nebula",
            explanation="Beautiful cosmic nebula.",
            url="https://apod.nasa.gov/test.jpg",
        )

    return tmp_db_manager
