"""Отказоустойчивый HTTP-клиент с повторными попытками, таймаутами и файловым кэшем."""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any, Callable, Optional

import requests

from app.config import CacheConfig, HttpConfig
from app.logging_config import get_logger

logger = get_logger("parsers.http_client")

SENSITIVE_PARAM_KEYS: frozenset[str] = frozenset({"api_key", "token", "key", "secret"})


class ParserError(Exception):
    """Базовое исключение подсистемы сбора и парсинга данных."""


class NetworkError(ParserError):
    """Ошибка сетевого взаимодействия с внешним источником."""


class RequestTimeoutError(NetworkError):
    """Превышен таймаут ожидания ответа внешнего сервера."""


class HttpStatusError(NetworkError):
    """Внешний сервер вернул HTTP-статус ошибки."""

    def __init__(self, message: str, status_code: int) -> None:
        super().__init__(message)
        self.status_code = status_code


class InvalidResponseError(ParserError):
    """Некорректный формат ответа (повреждённый JSON, пустой или невалидный HTML)."""


def sanitize_params(params: Optional[dict[str, Any]]) -> dict[str, Any]:
    """Скрывает секретные параметры (например, api_key) перед логированием."""
    if not params:
        return {}
    return {
        k: ("***" if k.lower() in SENSITIVE_PARAM_KEYS else v)
        for k, v in params.items()
    }


class FileCache:
    """Файловый JSON-кэш с поддержкой TTL для снижения нагрузки на внешние API."""

    def __init__(
        self,
        cache_dir: Path,
        *,
        ttl_seconds: int = 3600,
        enabled: bool = True,
        time_func: Callable[[], float] = time.time,
    ) -> None:
        self.cache_dir = cache_dir
        self.ttl_seconds = ttl_seconds
        self.enabled = enabled
        self._time = time_func
        if self.enabled:
            self.cache_dir.mkdir(parents=True, exist_ok=True)

    def _make_key(self, url: str, params: Optional[dict[str, Any]], response_type: str) -> str:
        """Вычисляет детерминированный SHA-256 ключ кэша без сохранения секретов."""
        normalized_params = sorted(
            (str(k), str(v))
            for k, v in (params or {}).items()
            if k.lower() not in SENSITIVE_PARAM_KEYS
        )
        raw = json.dumps(
            {"url": url, "params": normalized_params, "type": response_type},
            ensure_ascii=False,
            sort_keys=True,
        )
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def _entry_path(self, key: str) -> Path:
        return self.cache_dir / f"{key}.json"

    def get(
        self,
        url: str,
        params: Optional[dict[str, Any]],
        response_type: str,
    ) -> Optional[Any]:
        """Возвращает валидное значение из кэша или None, если его нет / истёк TTL."""
        if not self.enabled:
            return None
        path = self._entry_path(self._make_key(url, params, response_type))
        if not path.exists():
            return None

        try:
            with path.open("r", encoding="utf-8") as fh:
                entry = json.load(fh)
            timestamp = float(entry["timestamp"])
            if self._time() - timestamp > self.ttl_seconds:
                logger.debug("Срок действия кэша истёк для %s", url)
                return None
            logger.info("Кэш-попадание (cache hit) для %s", url)
            return entry["payload"]
        except (OSError, ValueError, KeyError, TypeError) as exc:
            logger.warning("Повреждённый файл кэша %s (%s); будет перезаписан.", path, exc)
            return None

    def set(
        self,
        url: str,
        params: Optional[dict[str, Any]],
        response_type: str,
        payload: Any,
    ) -> None:
        """Сохраняет ответ внешнего источника в файловый кэш."""
        if not self.enabled:
            return
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        path = self._entry_path(self._make_key(url, params, response_type))
        entry = {"timestamp": self._time(), "payload": payload}
        try:
            with path.open("w", encoding="utf-8") as fh:
                json.dump(entry, fh, ensure_ascii=False)
        except OSError as exc:
            logger.warning("Не удалось записать файл кэша %s: %s", path, exc)

    def clear(self) -> int:
        """Очищает все файлы кэша и возвращает количество удалённых файлов."""
        if not self.cache_dir.exists():
            return 0
        removed = 0
        for file_path in self.cache_dir.glob("*.json"):
            try:
                file_path.unlink()
                removed += 1
            except OSError as exc:
                logger.warning("Не удалось удалить файл кэша %s: %s", file_path, exc)
        return removed


class ResilientHttpClient:
    """HTTP-клиент с обработкой таймаутов, ретраями (exponential backoff) и кэшем."""

    def __init__(
        self,
        http_config: HttpConfig,
        cache_config: Optional[CacheConfig] = None,
        *,
        cache_dir: Optional[Path] = None,
        session: Optional[requests.Session] = None,
        sleep_func: Callable[[float], None] = time.sleep,
        time_func: Callable[[], float] = time.time,
    ) -> None:
        self.http_config = http_config
        self.session = session or requests.Session()
        self.session.headers.setdefault("User-Agent", http_config.user_agent)
        self._sleep = sleep_func

        resolved_cache_dir = cache_dir or Path(cache_config.directory if cache_config else "data/cache")
        self.cache = FileCache(
            cache_dir=resolved_cache_dir,
            ttl_seconds=cache_config.ttl_seconds if cache_config else 3600,
            enabled=cache_config.enabled if cache_config else True,
            time_func=time_func,
        )

    def get_json(
        self,
        url: str,
        *,
        params: Optional[dict[str, Any]] = None,
        use_cache: bool = True,
    ) -> Any:
        """Выполняет GET-запрос и возвращает разобранный JSON."""
        if use_cache:
            cached = self.cache.get(url, params, "json")
            if cached is not None:
                return cached

        response = self._request_with_retries(url, params=params)
        try:
            payload = response.json()
        except ValueError as exc:
            logger.error("Некорректный JSON в ответе от %s: %s", url, exc)
            raise InvalidResponseError(f"Некорректный JSON от {url}: {exc}") from exc

        if use_cache:
            self.cache.set(url, params, "json", payload)
        return payload

    def get_text(
        self,
        url: str,
        *,
        params: Optional[dict[str, Any]] = None,
        use_cache: bool = True,
    ) -> str:
        """Выполняет GET-запрос и возвращает непустой текст ответа (например, HTML)."""
        if use_cache:
            cached = self.cache.get(url, params, "text")
            if isinstance(cached, str) and cached.strip():
                return cached

        response = self._request_with_retries(url, params=params)
        text = response.text
        if not text or not text.strip():
            logger.error("Пустой текстовый ответ от %s", url)
            raise InvalidResponseError(f"Пустой ответ от {url}")

        if use_cache:
            self.cache.set(url, params, "text", text)
        return text

    def _request_with_retries(
        self,
        url: str,
        *,
        params: Optional[dict[str, Any]] = None,
    ) -> requests.Response:
        """Выполняет HTTP GET с ограниченным числом повторных попыток при временных сбоях."""
        max_attempts = max(1, self.http_config.max_retries + 1)
        safe_params = sanitize_params(params)

        for attempt in range(1, max_attempts + 1):
            try:
                logger.info(
                    "HTTP GET %s (params=%s, попытка %d/%d)",
                    url,
                    safe_params,
                    attempt,
                    max_attempts,
                )
                response = self.session.get(
                    url,
                    params=params,
                    timeout=self.http_config.timeout_seconds,
                )
            except requests.Timeout as exc:
                logger.warning(
                    "Таймаут запроса %s (попытка %d/%d): %s",
                    url,
                    attempt,
                    max_attempts,
                    exc,
                )
                if attempt < max_attempts:
                    self._wait_before_retry(attempt)
                    continue
                raise RequestTimeoutError(
                    f"Превышен таймаут ({self.http_config.timeout_seconds}с) при запросе к {url}"
                ) from exc
            except requests.RequestException as exc:
                logger.warning(
                    "Сетевая ошибка при запросе %s (попытка %d/%d): %s",
                    url,
                    attempt,
                    max_attempts,
                    exc,
                )
                if attempt < max_attempts:
                    self._wait_before_retry(attempt)
                    continue
                raise NetworkError(f"Сетевая ошибка при запросе к {url}: {exc}") from exc

            status = response.status_code
            if status in self.http_config.retry_status_codes:
                logger.warning(
                    "Временный HTTP-статус %d от %s (попытка %d/%d)",
                    status,
                    url,
                    attempt,
                    max_attempts,
                )
                if attempt < max_attempts:
                    self._wait_before_retry(attempt)
                    continue
                raise HttpStatusError(
                    f"Сервер {url} вернул временную ошибку HTTP {status} после {max_attempts} попыток",
                    status_code=status,
                )

            if status >= 400:
                logger.error("HTTP-ошибка %d от %s", status, url)
                raise HttpStatusError(
                    f"Сервер {url} вернул HTTP {status}: {response.text[:200]}",
                    status_code=status,
                )

            logger.info("Успешный ответ HTTP %d от %s", status, url)
            return response

        raise NetworkError(f"Не удалось выполнить запрос к {url}")

    def _wait_before_retry(self, attempt: int) -> None:
        """Экспоненциальная пауза перед повторным запросом."""
        delay = self.http_config.backoff_factor * (2 ** (attempt - 1))
        logger.debug("Ожидание %.2fс перед следующей попыткой...", delay)
        self._sleep(delay)
