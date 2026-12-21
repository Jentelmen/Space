"""Тесты отдельного Backend REST API, CORS, Frontend-сервера и логирования ошибок."""

from __future__ import annotations

import threading
import urllib.request
from unittest.mock import MagicMock

from fastapi.testclient import TestClient

from app.api.server import create_api_app
from app.config import AppConfig
from app.database.connection import DatabaseManager
from app.services.collector import DataCollectorService, SourceUpdateResult
from frontend.serve import create_frontend_server


def test_api_is_separate_from_frontend_and_supports_cors(
    test_config: AppConfig,
    populated_db_manager: DatabaseManager,
) -> None:
    """Backend API возвращает JSON на '/' (не HTML сайта) и выставляет CORS для фронтенда."""
    app = create_api_app(config=test_config, db_manager=populated_db_manager)
    client = TestClient(app)

    resp_root = client.get("/", headers={"Origin": "http://127.0.0.1:3000"})
    assert resp_root.status_code == 200
    assert resp_root.headers["content-type"].startswith("application/json")
    assert resp_root.headers.get("access-control-allow-origin") == "http://127.0.0.1:3000"
    assert resp_root.json()["service"] == "SpaceMonitor REST API"

    resp_health = client.get("/api/health")
    assert resp_health.status_code == 200
    assert resp_health.json()["status"] == "ok"


def test_api_summary_asteroids_and_launches(
    test_config: AppConfig,
    populated_db_manager: DatabaseManager,
) -> None:
    """Проверяет сводку аналитики, фильтрацию и создание астероидов и запусков."""
    app = create_api_app(config=test_config, db_manager=populated_db_manager)
    client = TestClient(app)

    summary = client.get("/api/summary?window=3")
    assert summary.status_code == 200
    body = summary.json()
    assert body["approaches"]["total_approaches"] == 5
    assert body["launches"]["total_launches"] == 42
    assert len(body["approaches_series"]) == 5

    create_ast = client.post(
        "/api/asteroids",
        json={
            "nasa_id": "API-999",
            "name": "API Test Asteroid",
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

    found = client.get("/api/asteroids?search=API-999&hazardous=true")
    assert found.status_code == 200
    assert found.json()["count"] == 1
    assert found.json()["items"][0]["name"] == "API Test Asteroid"

    create_launch = client.post(
        "/api/launches",
        json={
            "mission_name": "API Artemis Test",
            "launch_year": 2026,
            "country": "United States",
            "rocket": "SLS",
        },
    )
    assert create_launch.status_code == 201
    assert client.get("/api/launches?search=Artemis").json()["count"] == 1


def test_api_reports_export_notify_and_update(
    test_config: AppConfig,
    populated_db_manager: DatabaseManager,
) -> None:
    """Проверяет генерацию PNG-графиков, экспорт CSV/JSON, уведомления и /api/update."""
    mock_collector = MagicMock(spec=DataCollectorService)
    mock_collector.update_all.return_value = [
        SourceUpdateResult("nasa_neows", "success", 4, 2),
        SourceUpdateResult("wikipedia_launches", "failed", 0, 0, "Network error"),
    ]

    app = create_api_app(
        config=test_config,
        db_manager=populated_db_manager,
        collector=mock_collector,
    )
    client = TestClient(app)

    gen = client.post("/api/reports/generate", json={"window": 3})
    assert gen.status_code == 200
    assert "asteroid_distances" in gen.json()["reports"]

    img_resp = client.get("/reports/asteroid_distances.png")
    assert img_resp.status_code == 200
    assert img_resp.headers["content-type"] == "image/png"
    assert len(img_resp.content) > 1000

    assert client.get("/reports/secret.txt").status_code == 404

    csv_resp = client.get("/api/export/asteroids?file_format=csv")
    assert csv_resp.status_code == 200
    assert "nasa_id" in csv_resp.text

    json_resp = client.get("/api/export/launches?file_format=json")
    assert json_resp.status_code == 200
    assert len(json_resp.json()) == 42

    notif = client.post(
        "/api/notify",
        json={"max_distance_km": 5000000, "only_hazardous": True, "dry_run": True},
    )
    assert notif.status_code == 200
    assert notif.json()["matched_count"] == 2

    upd = client.post("/api/update", json={"sources": ["nasa_neows", "wikipedia_launches"]})
    assert upd.status_code == 200
    assert len(upd.json()["results"]) == 2


def test_error_logging_captures_backend_validation_unhandled_and_frontend_errors(
    test_config: AppConfig,
    populated_db_manager: DatabaseManager,
) -> None:
    """Проверяет запись ошибок (422, 404, 500 со стектрейсом и Frontend-ошибок) в logs/errors.log."""
    app = create_api_app(config=test_config, db_manager=populated_db_manager)

    @app.get("/api/test-boom")
    def trigger_unhandled_error() -> None:
        raise RuntimeError("Simulated backend crash")

    client = TestClient(app, raise_server_exceptions=False)

    # 1. Ошибка валидации 422
    r422 = client.post("/api/asteroids", json={"nasa_id": ""})
    assert r422.status_code == 422

    # 2. HTTP 404
    r404 = client.get("/reports/nonexistent.png")
    assert r404.status_code == 404

    # 3. Необработанное исключение 500
    r500 = client.get("/api/test-boom")
    assert r500.status_code == 500
    assert "error_id" in r500.json()

    # 4. Ошибка с Frontend-сайта
    r_front = client.post(
        "/api/client-errors",
        json={
            "message": "TypeError: Cannot read properties of null",
            "source": "app.js:42",
            "url": "http://127.0.0.1:3000/",
            "context": "window.error",
        },
    )
    assert r_front.status_code == 201
    assert r_front.json()["status"] == "logged"

    # 5. Проверяем, что все ошибки записались в logs/errors.log и отдаются через GET /api/errors
    error_log_path = test_config.resolve_path(test_config.logging.error_file)
    assert error_log_path.exists()
    content = error_log_path.read_text(encoding="utf-8")
    assert "Ошибка валидации запроса" in content
    assert "Simulated backend crash" in content
    assert "[FRONTEND error_id=" in content
    assert "TypeError: Cannot read properties of null" in content

    logs_resp = client.get("/api/errors?limit=20")
    assert logs_resp.status_code == 200
    assert logs_resp.json()["count"] >= 4


def test_standalone_frontend_server_serves_html_and_dynamic_config() -> None:
    """Проверяет, что отдельный Frontend-сервер раздаёт index.html и динамический /config.js."""
    server = create_frontend_server(
        host="127.0.0.1",
        port=0,
        api_base_url="http://127.0.0.1:8123",
    )
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/") as resp_html:
            html = resp_html.read().decode("utf-8")
            assert resp_html.status == 200
            assert "SpaceMonitor" in html

        with urllib.request.urlopen(f"http://127.0.0.1:{port}/config.js") as resp_cfg:
            js = resp_cfg.read().decode("utf-8")
            assert resp_cfg.status == 200
            assert 'window.SPACEMONITOR_API_BASE = "http://127.0.0.1:8123";' in js
    finally:
        server.shutdown()
        server.server_close()
