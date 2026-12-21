"""Тесты сервисов: сборщик с изоляцией сбоев, экспорт CSV/JSON, Telegram и планировщик."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from unittest.mock import MagicMock

import requests

from app.config import AppConfig
from app.database.connection import DatabaseManager
from app.database.repository import SpaceRepository
from app.parsers.http_client import NetworkError
from app.parsers.nasa_parser import NasaParser
from app.parsers.wikipedia_parser import WikipediaLaunchParser
from app.services.collector import DataCollectorService
from app.services.exporter import DataExporterService
from app.services.notifier import NotificationCriteria, TelegramNotifier
from app.services.scheduler import SpaceMonitorScheduler


def test_collector_isolates_source_failures(
    test_config: AppConfig,
    tmp_db_manager: DatabaseManager,
    sample_neows_payload,
    sample_apod_payload,
) -> None:
    """Сбой одного источника (Wikipedia) не должен ломать обновление NASA NeoWs и APOD."""
    mock_http = MagicMock()
    mock_http.get_json.side_effect = [sample_neows_payload, sample_apod_payload]
    mock_http.get_text.side_effect = NetworkError("Wikipedia unreachable")

    collector = DataCollectorService(
        test_config,
        tmp_db_manager,
        http_client=mock_http,
        nasa_parser=NasaParser(test_config.nasa, mock_http),
        wikipedia_parser=WikipediaLaunchParser(test_config.wikipedia, mock_http),
    )

    results = collector.update_all(use_cache=False)
    by_source = {r.source_code: r for r in results}

    assert by_source["nasa_neows"].status == "success"
    assert by_source["nasa_apod"].status == "success"
    assert by_source["wikipedia_launches"].status == "failed"
    assert "Wikipedia unreachable" in (by_source["wikipedia_launches"].error_message or "")

    with tmp_db_manager.session_scope() as session:
        repo = SpaceRepository(session)
        assert len(repo.list_asteroids()) == 2
        assert len(repo.list_apod_entries()) == 1
        updates = repo.list_data_updates()
        assert len(updates) == 3
        statuses = {u.source.code: u.status for u in updates}
        assert statuses["wikipedia_launches"] == "failed"
        assert statuses["nasa_neows"] == "success"


def test_exporter_writes_valid_csv_and_json(
    populated_db_manager: DatabaseManager,
    tmp_path: Path,
) -> None:
    """Проверяет экспорт данных в форматы CSV и JSON."""
    csv_path = tmp_path / "out" / "asteroids.csv"
    json_path = tmp_path / "out" / "launches.json"

    with populated_db_manager.session_scope() as session:
        exporter = DataExporterService(session)
        _, csv_count = exporter.export_data(
            entity="asteroids", file_format="csv", output_path=csv_path
        )
        _, json_count = exporter.export_data(
            entity="launches",
            file_format="json",
            output_path=json_path,
            start_year=2020,
        )

    assert csv_count == 5
    with csv_path.open("r", encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 5
    assert {r["nasa_id"] for r in rows} == {"1001", "1002", "1003", "1004", "1005"}

    assert json_count == 30  # 5 в 2020 + 25 в 2024
    loaded = json.loads(json_path.read_text(encoding="utf-8"))
    assert len(loaded) == 30
    assert all(item["launch_year"] >= 2020 for item in loaded)


def test_telegram_notifier_filters_and_sends_alerts(
    test_config: AppConfig,
    populated_db_manager: DatabaseManager,
) -> None:
    """Проверяет фильтрацию по порогам, отправку в Telegram и пометку notified=True."""
    mock_session = MagicMock(spec=requests.Session)
    mock_resp = MagicMock(spec=requests.Response)
    mock_resp.status_code = 200
    mock_resp.text = '{"ok": true}'
    mock_session.post.return_value = mock_resp

    with populated_db_manager.session_scope() as session:
        notifier = TelegramNotifier(session, test_config.notifications, http_session=mock_session)
        result = notifier.check_and_notify(
            NotificationCriteria(max_distance_km=5_000_000.0, only_hazardous=True),
            send_telegram=True,
        )

    assert result.matched_count == 2  # Apophis-Test и Bennu-Test
    assert result.sent_to_telegram == 2
    assert result.marked_notified == 2
    assert mock_session.post.call_count == 2

    # Повторный запуск с only_unnotified=True не должен дублировать уведомления
    with populated_db_manager.session_scope() as session:
        notifier2 = TelegramNotifier(session, test_config.notifications, http_session=mock_session)
        second = notifier2.check_and_notify(
            NotificationCriteria(max_distance_km=5_000_000.0, only_hazardous=True),
            send_telegram=True,
        )
    assert second.matched_count == 0


def test_scheduler_executes_single_cycle(
    test_config: AppConfig,
    populated_db_manager: DatabaseManager,
) -> None:
    """Проверяет работу планировщика в детерминированном режиме (max_cycles=1)."""
    mock_collector = MagicMock(spec=DataCollectorService)
    mock_collector.update_all.return_value = []

    scheduler = SpaceMonitorScheduler(
        test_config,
        populated_db_manager,
        collector=mock_collector,
        sleep_func=lambda _: None,
    )
    cycles = scheduler.start(interval_minutes=1, send_telegram=False, max_cycles=1)

    assert cycles == 1
    assert mock_collector.update_all.call_count == 1
