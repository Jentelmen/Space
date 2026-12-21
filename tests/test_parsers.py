"""Тесты парсеров NASA API (NeoWs, APOD) и Wikipedia HTML с использованием mock."""

from __future__ import annotations

from datetime import date
from unittest.mock import MagicMock

import pytest

from app.config import NasaSourceConfig, WikipediaSourceConfig
from app.parsers.http_client import InvalidResponseError, ResilientHttpClient
from app.parsers.nasa_parser import NasaParser
from app.parsers.wikipedia_parser import WikipediaLaunchParser, parse_launch_date


def test_nasa_neows_parser_extracts_asteroids_and_approaches(sample_neows_payload) -> None:
    """Проверяет корректный разбор астероидов и сближений из NASA NeoWs API."""
    http_client = MagicMock(spec=ResilientHttpClient)
    http_client.get_json.return_value = sample_neows_payload

    parser = NasaParser(NasaSourceConfig(api_key="TEST"), http_client)
    asteroids = parser.fetch_asteroids(start_date=date(2026, 5, 1), end_date=date(2026, 5, 1))

    assert len(asteroids) == 2
    by_id = {a.nasa_id: a for a in asteroids}
    assert by_id["3542519"].is_potentially_hazardous is True
    assert by_id["3542519"].diameter_min_km == pytest.approx(0.115)
    assert by_id["3542519"].approaches[0].miss_distance_km == pytest.approx(4250000.5)
    assert by_id["2000433"].is_potentially_hazardous is False


def test_nasa_neows_chunks_long_date_ranges(sample_neows_payload) -> None:
    """Проверяет автоматическое разбиение периода > 7 дней на запросы по 7 дней."""
    http_client = MagicMock(spec=ResilientHttpClient)
    http_client.get_json.return_value = sample_neows_payload

    parser = NasaParser(NasaSourceConfig(api_key="TEST"), http_client)
    asteroids = parser.fetch_asteroids(start_date=date(2026, 5, 1), end_date=date(2026, 5, 10))

    assert http_client.get_json.call_count == 2  # 1..7 мая и 8..10 мая
    assert len(asteroids) == 2  # Дедупликация по nasa_id


def test_nasa_neows_rejects_invalid_payload() -> None:
    """Проверяет генерацию InvalidResponseError при некорректной структуре JSON NeoWs."""
    http_client = MagicMock(spec=ResilientHttpClient)
    http_client.get_json.return_value = {"unexpected": []}
    parser = NasaParser(NasaSourceConfig(api_key="TEST"), http_client)

    with pytest.raises(InvalidResponseError):
        parser.fetch_asteroids(start_date=date(2026, 5, 1), end_date=date(2026, 5, 1))


def test_nasa_apod_parser_extracts_entry(sample_apod_payload) -> None:
    """Проверяет разбор фотографии дня из NASA APOD API."""
    http_client = MagicMock(spec=ResilientHttpClient)
    http_client.get_json.return_value = sample_apod_payload

    parser = NasaParser(NasaSourceConfig(api_key="TEST"), http_client)
    entries = parser.fetch_apod(apod_date=date(2026, 5, 1))

    assert len(entries) == 1
    assert entries[0].title == "Carina Nebula Cosmic Cliffs"
    assert entries[0].apod_date == date(2026, 5, 1)
    assert entries[0].media_type == "image"


def test_wikipedia_parser_extracts_launches_with_rowspan(sample_wikipedia_html: str) -> None:
    """Проверяет парсинг таблицы Wikipedia с очисткой сносок и обработкой rowspan."""
    http_client = MagicMock(spec=ResilientHttpClient)
    http_client.get_text.return_value = sample_wikipedia_html

    parser = WikipediaLaunchParser(WikipediaSourceConfig(), http_client)
    launches = parser.fetch_launches()

    assert len(launches) == 5
    by_mission = {item.mission_name: item for item in launches}
    assert by_mission["Sputnik 1"].launch_date == date(1957, 10, 4)
    assert by_mission["Sputnik 1"].country == "Soviet Union"
    # Проверяем rowspan для 12 April 1961
    assert by_mission["Mercury-Redstone 3"].launch_date == date(1961, 4, 12)
    assert by_mission["Mercury-Redstone 3"].country == "United States"
    # Проверяем запись, где указан только год
    assert by_mission["Salyut 1"].launch_year == 1971
    assert by_mission["Salyut 1"].launch_date is None


def test_wikipedia_parser_rejects_invalid_html() -> None:
    """Проверяет генерацию InvalidResponseError при повреждённом HTML без таблиц."""
    http_client = MagicMock(spec=ResilientHttpClient)
    http_client.get_text.return_value = "<html><body><p>No tables here</p></body></html>"
    parser = WikipediaLaunchParser(WikipediaSourceConfig(), http_client)

    with pytest.raises(InvalidResponseError):
        parser.fetch_launches()

    assert parse_launch_date("October 4, 1957") == (date(1957, 10, 4), 1957)
    assert parse_launch_date("no date here") == (None, None)
