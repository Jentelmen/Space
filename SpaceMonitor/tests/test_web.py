"""Тесты FastAPI веб-интерфейса и REST API SpaceMonitor."""

from __future__ import annotations

from unittest.mock import MagicMock

from fastapi.testclient import TestClient

from app.config import AppConfig
from app.database.connection import DatabaseManager
from app.services.collector import DataCollectorService, SourceUpdateResult
from app.web.server import create_app


def test_web_index_and_health(
    test_config: AppConfig,
    populated_db_manager: DatabaseManager,
) -> None:
    """Проверяет главную HTML-страницу сайта и endpoint /api/health."""
    app = create_app(config=test_config, db_manager=populated_db_manager)
    client = TestClient(app)

    resp_index = client.get("/")
    assert resp_index.status_code == 200
    assert "SpaceMonitor" in resp_index.text

    resp_health = client.get("/api/health")
    assert resp_health.status_code == 200
    assert resp_health.json()["status"] == "ok"


def test_web_summary_asteroids_and_launches(
    test_config: AppConfig,
    populated_db_manager: DatabaseManager,
) -> None:
    """Проверяет выдачу сводки аналитики, фильтрацию и создание астероидов и запусков."""
    app = create_app(config=test_config, db_manager=populated_db_manager)
    client = TestClient(app)

    summary = client.get("/api/summary?window=3")
    assert summary.status_code == 200
    body = summary.json()
    assert body["approaches"]["total_approaches"] == 5
    assert body["launches"]["total_launches"] == 42
    assert len(body["approaches_series"]) == 5

    # Добавление астероида через POST /api/asteroids
    create_ast = client.post(
        "/api/asteroids",
        json={
            "nasa_id": "WEB-999",
            "name": "Web Test Asteroid",
            "diameter_min_km": 0.2,
            "diameter_max_km": 0.5,
            "is_potentially_hazardous": True,
            "approach_date": "2027-01-15",
            "miss_distance_km": 250000.0,
            "relative_velocity_km_s": 11.2,
        },
    )
    assert create_ast.status_code == 201
    assert create_ast.json()["created"] is True
    assert create_ast.json()["approach_created"] is True

    # Поиск созданного астероида
    found = client.get("/api/asteroids?search=WEB-999&hazardous=true")
    assert found.status_code == 200
    assert found.json()["count"] == 1
    assert found.json()["items"][0]["name"] == "Web Test Asteroid"

    # Добавление запуска через POST /api/launches
    create_launch = client.post(
        "/api/launches",
        json={
            "mission_name": "Web Artemis Test",
            "launch_year": 2026,
            "country": "United States",
            "rocket": "SLS",
        },
    )
    assert create_launch.status_code == 201
    assert client.get("/api/launches?search=Artemis").json()["count"] == 1


def test_web_reports_export_notify_and_update(
    test_config: AppConfig,
    populated_db_manager: DatabaseManager,
) -> None:
    """Проверяет генерацию PNG-графиков, экспорт CSV/JSON, уведомления и /api/update."""
    mock_collector = MagicMock(spec=DataCollectorService)
    mock_collector.update_all.return_value = [
        SourceUpdateResult("nasa_neows", "success", 4, 2),
        SourceUpdateResult("wikipedia_launches", "failed", 0, 0, "Network error"),
    ]

    app = create_app(
        config=test_config,
        db_manager=populated_db_manager,
        collector=mock_collector,
    )
    client = TestClient(app)

    # Генерация и отдача PNG-графиков
    gen = client.post("/api/reports/generate", json={"window": 3})
    assert gen.status_code == 200
    assert "asteroid_distances" in gen.json()["reports"]

    img_resp = client.get("/reports/asteroid_distances.png")
    assert img_resp.status_code == 200
    assert img_resp.headers["content-type"] == "image/png"
    assert len(img_resp.content) > 1000

    # Защита от произвольных путей в /reports/
    assert client.get("/reports/secret.txt").status_code == 404

    # Экспорт CSV и JSON
    csv_resp = client.get("/api/export/asteroids?file_format=csv")
    assert csv_resp.status_code == 200
    assert "nasa_id" in csv_resp.text

    json_resp = client.get("/api/export/launches?file_format=json")
    assert json_resp.status_code == 200
    assert len(json_resp.json()) == 42

    # Уведомления (dry-run)
    notif = client.post(
        "/api/notify",
        json={"max_distance_km": 5000000, "only_hazardous": True, "dry_run": True},
    )
    assert notif.status_code == 200
    assert notif.json()["matched_count"] == 2

    # Обновление через POST /api/update (mock)
    upd = client.post("/api/update", json={"sources": ["nasa_neows", "wikipedia_launches"]})
    assert upd.status_code == 200
    assert len(upd.json()["results"]) == 2
