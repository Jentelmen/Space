"""Тесты HTTP-клиента: сетевые ошибки, таймауты, ретраи, некорректные ответы и кэш."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import pytest
import requests

from app.config import CacheConfig, HttpConfig
from app.parsers.http_client import (
    HttpStatusError,
    InvalidResponseError,
    NetworkError,
    RequestTimeoutError,
    ResilientHttpClient,
    sanitize_params,
)


def _make_response(status_code: int = 200, *, json_data=None, text: str = "", json_error: bool = False):
    resp = MagicMock(spec=requests.Response)
    resp.status_code = status_code
    resp.text = text
    if json_error:
        resp.json.side_effect = ValueError("Invalid JSON")
    else:
        resp.json.return_value = json_data
    return resp


def test_http_client_retries_on_transient_status_then_succeeds(tmp_path: Path) -> None:
    """Проверяет повторные попытки при временных ошибках (503, 429) и итоговый успех."""
    session = MagicMock(spec=requests.Session)
    session.headers = {}
    session.get.side_effect = [
        _make_response(503, text="Service Unavailable"),
        _make_response(429, text="Too Many Requests"),
        _make_response(200, json_data={"ok": True}),
    ]
    sleeps: list[float] = []
    client = ResilientHttpClient(
        HttpConfig(timeout_seconds=5.0, max_retries=3, backoff_factor=0.5),
        CacheConfig(enabled=False, directory=str(tmp_path / "cache")),
        cache_dir=tmp_path / "cache",
        session=session,
        sleep_func=sleeps.append,
    )

    data = client.get_json("https://api.nasa.gov/test", use_cache=False)
    assert data == {"ok": True}
    assert session.get.call_count == 3
    assert sleeps == [0.5, 1.0]


def test_http_client_handles_network_error_with_retry_limit(tmp_path: Path) -> None:
    """Проверяет обработку сетевых ошибок и строгое ограничение числа повторных попыток."""
    session = MagicMock(spec=requests.Session)
    session.headers = {}
    session.get.side_effect = requests.ConnectionError("DNS resolution failed")
    sleeps: list[float] = []

    client = ResilientHttpClient(
        HttpConfig(timeout_seconds=3.0, max_retries=2, backoff_factor=0.1),
        CacheConfig(enabled=False, directory=str(tmp_path / "cache")),
        cache_dir=tmp_path / "cache",
        session=session,
        sleep_func=sleeps.append,
    )

    with pytest.raises(NetworkError):
        client.get_json("https://api.nasa.gov/unreachable", use_cache=False)

    assert session.get.call_count == 3  # 1 основная + 2 повторные
    assert len(sleeps) == 2


def test_http_client_handles_timeout_error(tmp_path: Path) -> None:
    """Проверяет обработку таймаутов с генерацией RequestTimeoutError."""
    session = MagicMock(spec=requests.Session)
    session.headers = {}
    session.get.side_effect = requests.Timeout("Read timed out")

    client = ResilientHttpClient(
        HttpConfig(timeout_seconds=2.0, max_retries=1, backoff_factor=0.01),
        CacheConfig(enabled=False, directory=str(tmp_path / "cache")),
        cache_dir=tmp_path / "cache",
        session=session,
        sleep_func=lambda _: None,
    )

    with pytest.raises(RequestTimeoutError):
        client.get_text("https://en.wikipedia.org/wiki/Timeline_of_spaceflight", use_cache=False)

    assert session.get.call_count == 2


def test_http_client_does_not_retry_permanent_404(tmp_path: Path) -> None:
    """Постоянные ошибки 4xx (например, 404) не должны вызывать повторные попытки."""
    session = MagicMock(spec=requests.Session)
    session.headers = {}
    session.get.return_value = _make_response(404, text="Not Found")

    client = ResilientHttpClient(
        HttpConfig(timeout_seconds=5.0, max_retries=3, backoff_factor=0.1),
        CacheConfig(enabled=False, directory=str(tmp_path / "cache")),
        cache_dir=tmp_path / "cache",
        session=session,
        sleep_func=lambda _: None,
    )

    with pytest.raises(HttpStatusError) as exc_info:
        client.get_json("https://api.nasa.gov/missing", use_cache=False)

    assert exc_info.value.status_code == 404
    assert session.get.call_count == 1


def test_http_client_handles_invalid_json_and_empty_text(tmp_path: Path) -> None:
    """Проверяет обработку некорректного JSON и пустого текстового ответа."""
    session = MagicMock(spec=requests.Session)
    session.headers = {}
    session.get.return_value = _make_response(200, text="not-json", json_error=True)

    client = ResilientHttpClient(
        HttpConfig(timeout_seconds=5.0, max_retries=1),
        CacheConfig(enabled=False, directory=str(tmp_path / "cache")),
        cache_dir=tmp_path / "cache",
        session=session,
        sleep_func=lambda _: None,
    )

    with pytest.raises(InvalidResponseError):
        client.get_json("https://api.nasa.gov/broken-json", use_cache=False)

    session.get.return_value = _make_response(200, text="   ")
    with pytest.raises(InvalidResponseError):
        client.get_text("https://en.wikipedia.org/empty", use_cache=False)


def test_http_client_file_cache_hit_and_ttl_expiration(tmp_path: Path) -> None:
    """Проверяет кэширование успешных ответов и истечение срока действия (TTL)."""
    now = [1000.0]
    session = MagicMock(spec=requests.Session)
    session.headers = {}
    session.get.side_effect = [
        _make_response(200, json_data={"value": 1}),
        _make_response(200, json_data={"value": 2}),
    ]

    client = ResilientHttpClient(
        HttpConfig(timeout_seconds=5.0, max_retries=1),
        CacheConfig(enabled=True, directory=str(tmp_path / "cache"), ttl_seconds=60),
        cache_dir=tmp_path / "cache",
        session=session,
        time_func=lambda: now[0],
    )

    first = client.get_json("https://api.nasa.gov/cached", params={"api_key": "SECRET"})
    second = client.get_json("https://api.nasa.gov/cached", params={"api_key": "SECRET"})
    assert first == {"value": 1}
    assert second == {"value": 1}
    assert session.get.call_count == 1  # Второй запрос обслужен из кэша

    # Проверяем, что секретный ключ не попал в файлы кэша
    cache_files = list((tmp_path / "cache").glob("*.json"))
    assert len(cache_files) == 1
    assert "SECRET" not in cache_files[0].read_text(encoding="utf-8")

    # Истекаем TTL -> выполняется повторный сетевой запрос
    now[0] += 120.0
    third = client.get_json("https://api.nasa.gov/cached", params={"api_key": "SECRET"})
    assert third == {"value": 2}
    assert session.get.call_count == 2
    assert client.cache.clear() == 1


def test_sanitize_params_masks_secrets() -> None:
    """Проверяет маскировку api_key и token при логировании параметров."""
    sanitized = sanitize_params({"start_date": "2026-05-01", "api_key": "MY_SECRET", "token": "ABC"})
    assert sanitized == {"start_date": "2026-05-01", "api_key": "***", "token": "***"}
