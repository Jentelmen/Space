"""Загрузка и валидация конфигурации приложения из config.yaml и переменных окружения."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv

PROJECT_ROOT: Path = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH: Path = PROJECT_ROOT / "config.yaml"


@dataclass(frozen=True)
class DatabaseConfig:
    """Настройки подключения к базе данных SQLite."""

    url: str = "sqlite:///data/spacemonitor.db"
    echo: bool = False


@dataclass(frozen=True)
class LoggingConfig:
    """Настройки логирования (общий журнал и отдельный журнал ошибок)."""

    level: str = "INFO"
    file: str = "logs/spacemonitor.log"
    error_file: str = "logs/errors.log"
    format: str = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"


@dataclass(frozen=True)
class ApiServerConfig:
    """Настройки отдельного Backend REST API сервера."""

    host: str = "127.0.0.1"
    port: int = 8000
    cors_origins: tuple[str, ...] = ("http://127.0.0.1:3000", "http://localhost:3000")


@dataclass(frozen=True)
class FrontendConfig:
    """Настройки отдельного Frontend-сайта."""

    host: str = "127.0.0.1"
    port: int = 3000
    api_base_url: str = "http://127.0.0.1:8000"


@dataclass(frozen=True)
class HttpConfig:
    """Настройки HTTP-клиента, таймаутов и повторных попыток."""

    timeout_seconds: float = 15.0
    max_retries: int = 3
    backoff_factor: float = 1.5
    retry_status_codes: tuple[int, ...] = (429, 500, 502, 503, 504)
    user_agent: str = "SpaceMonitor/1.0 (educational project)"


@dataclass(frozen=True)
class CacheConfig:
    """Настройки файлового кэширования ответов внешних источников."""

    enabled: bool = True
    directory: str = "data/cache"
    ttl_seconds: int = 3600


@dataclass(frozen=True)
class NasaSourceConfig:
    """Настройки NASA Open API."""

    base_url: str = "https://api.nasa.gov"
    neows_endpoint: str = "/neo/rest/v1/feed"
    apod_endpoint: str = "/planetary/apod"
    default_days_range: int = 7
    api_key: str = "DEMO_KEY"


@dataclass(frozen=True)
class WikipediaSourceConfig:
    """Настройки источника Wikipedia."""

    launches_url: str = "https://en.wikipedia.org/wiki/Timeline_of_spaceflight"


@dataclass(frozen=True)
class AnalyticsConfig:
    """Настройки модуля аналитики и генерации графиков."""

    moving_average_window: int = 3
    iqr_multiplier: float = 1.5
    reports_dir: str = "reports"


@dataclass(frozen=True)
class NotificationsConfig:
    """Настройки уведомлений и интеграции с Telegram Bot API."""

    default_max_distance_km: float = 15_000_000.0
    default_min_diameter_km: float = 0.0
    only_hazardous: bool = False
    telegram_api_base: str = "https://api.telegram.org"
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""


@dataclass(frozen=True)
class SchedulerConfig:
    """Настройки планировщика автоматических обновлений."""

    update_interval_minutes: int = 60
    notify_after_update: bool = True


@dataclass(frozen=True)
class AppConfig:
    """Корневая конфигурация SpaceMonitor."""

    name: str = "SpaceMonitor"
    version: str = "1.0.0"
    base_dir: Path = field(default_factory=lambda: PROJECT_ROOT)
    database: DatabaseConfig = field(default_factory=DatabaseConfig)
    logging: LoggingConfig = field(default_factory=LoggingConfig)
    http: HttpConfig = field(default_factory=HttpConfig)
    cache: CacheConfig = field(default_factory=CacheConfig)
    nasa: NasaSourceConfig = field(default_factory=NasaSourceConfig)
    wikipedia: WikipediaSourceConfig = field(default_factory=WikipediaSourceConfig)
    analytics: AnalyticsConfig = field(default_factory=AnalyticsConfig)
    notifications: NotificationsConfig = field(default_factory=NotificationsConfig)
    scheduler: SchedulerConfig = field(default_factory=SchedulerConfig)
    api: ApiServerConfig = field(default_factory=ApiServerConfig)
    frontend: FrontendConfig = field(default_factory=FrontendConfig)

    def resolve_path(self, raw_path: str | Path) -> Path:
        """Возвращает абсолютный путь, разрешая относительный относительно base_dir."""
        path = Path(raw_path)
        if path.is_absolute():
            return path
        return (self.base_dir / path).resolve()

    def resolved_database_url(self) -> str:
        """Возвращает URL БД с разрешённым путём для файловой SQLite."""
        url = self.database.url
        prefix = "sqlite:///"
        if url.startswith(prefix) and url != "sqlite:///:memory:":
            raw_file = url[len(prefix):]
            if not Path(raw_file).is_absolute():
                abs_path = self.resolve_path(raw_file).as_posix()
                return f"{prefix}{abs_path}"
        return url


def _read_yaml_config(config_path: Path) -> dict[str, Any]:
    """Читает YAML-файл конфигурации, возвращая пустой словарь при его отсутствии."""
    if not config_path.exists():
        return {}
    with config_path.open("r", encoding="utf-8") as fh:
        loaded = yaml.safe_load(fh)
    if loaded is None:
        return {}
    if not isinstance(loaded, dict):
        raise ValueError(f"Некорректный формат конфигурации в {config_path}: ожидался словарь.")
    return loaded


def load_config(
    config_path: str | Path | None = None,
    *,
    load_env_file: bool = True,
) -> AppConfig:
    """Загружает конфигурацию из config.yaml и переопределяет секреты из переменных окружения."""
    if load_env_file:
        load_dotenv(PROJECT_ROOT / ".env", override=False)

    env_config_path = os.getenv("SPACEMONITOR_CONFIG")
    resolved_path = Path(config_path or env_config_path or DEFAULT_CONFIG_PATH)
    raw = _read_yaml_config(resolved_path)

    app_sec = raw.get("app", {}) or {}
    db_sec = raw.get("database", {}) or {}
    log_sec = raw.get("logging", {}) or {}
    http_sec = raw.get("http", {}) or {}
    cache_sec = raw.get("cache", {}) or {}
    sources_sec = raw.get("sources", {}) or {}
    nasa_sec = sources_sec.get("nasa", {}) or {}
    wiki_sec = sources_sec.get("wikipedia", {}) or {}
    analytics_sec = raw.get("analytics", {}) or {}
    notif_sec = raw.get("notifications", {}) or {}
    sched_sec = raw.get("scheduler", {}) or {}
    api_sec = raw.get("api", {}) or {}
    front_sec = raw.get("frontend", {}) or {}

    db_url = os.getenv("SPACEMONITOR_DB_URL") or str(db_sec.get("url", "sqlite:///data/spacemonitor.db"))
    log_level = os.getenv("SPACEMONITOR_LOG_LEVEL") or str(log_sec.get("level", "INFO"))
    nasa_api_key = os.getenv("NASA_API_KEY", "DEMO_KEY").strip() or "DEMO_KEY"
    telegram_token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    telegram_chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()

    retry_codes_raw = http_sec.get("retry_status_codes", [429, 500, 502, 503, 504])
    retry_codes = tuple(int(code) for code in retry_codes_raw)

    cors_raw = api_sec.get("cors_origins", ["http://127.0.0.1:3000", "http://localhost:3000"])
    cors_origins = tuple(str(origin) for origin in cors_raw)

    base_dir = resolved_path.resolve().parent if resolved_path.exists() else PROJECT_ROOT

    return AppConfig(
        name=str(app_sec.get("name", "SpaceMonitor")),
        version=str(app_sec.get("version", "1.0.0")),
        base_dir=base_dir,
        database=DatabaseConfig(
            url=db_url,
            echo=bool(db_sec.get("echo", False)),
        ),
        logging=LoggingConfig(
            level=log_level.upper(),
            file=str(log_sec.get("file", "logs/spacemonitor.log")),
            error_file=str(log_sec.get("error_file", "logs/errors.log")),
            format=str(log_sec.get("format", "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s")),
        ),
        http=HttpConfig(
            timeout_seconds=float(http_sec.get("timeout_seconds", 15.0)),
            max_retries=int(http_sec.get("max_retries", 3)),
            backoff_factor=float(http_sec.get("backoff_factor", 1.5)),
            retry_status_codes=retry_codes,
            user_agent=str(http_sec.get("user_agent", "SpaceMonitor/1.0 (educational project)")),
        ),
        cache=CacheConfig(
            enabled=bool(cache_sec.get("enabled", True)),
            directory=str(cache_sec.get("directory", "data/cache")),
            ttl_seconds=int(cache_sec.get("ttl_seconds", 3600)),
        ),
        nasa=NasaSourceConfig(
            base_url=str(nasa_sec.get("base_url", "https://api.nasa.gov")).rstrip("/"),
            neows_endpoint=str(nasa_sec.get("neows_endpoint", "/neo/rest/v1/feed")),
            apod_endpoint=str(nasa_sec.get("apod_endpoint", "/planetary/apod")),
            default_days_range=int(nasa_sec.get("default_days_range", 7)),
            api_key=nasa_api_key,
        ),
        wikipedia=WikipediaSourceConfig(
            launches_url=str(
                wiki_sec.get("launches_url", "https://en.wikipedia.org/wiki/Timeline_of_spaceflight")
            ),
        ),
        analytics=AnalyticsConfig(
            moving_average_window=int(analytics_sec.get("moving_average_window", 3)),
            iqr_multiplier=float(analytics_sec.get("iqr_multiplier", 1.5)),
            reports_dir=str(analytics_sec.get("reports_dir", "reports")),
        ),
        notifications=NotificationsConfig(
            default_max_distance_km=float(notif_sec.get("default_max_distance_km", 15_000_000.0)),
            default_min_diameter_km=float(notif_sec.get("default_min_diameter_km", 0.0)),
            only_hazardous=bool(notif_sec.get("only_hazardous", False)),
            telegram_api_base=str(notif_sec.get("telegram_api_base", "https://api.telegram.org")).rstrip("/"),
            telegram_bot_token=telegram_token,
            telegram_chat_id=telegram_chat_id,
        ),
        scheduler=SchedulerConfig(
            update_interval_minutes=int(sched_sec.get("update_interval_minutes", 60)),
            notify_after_update=bool(sched_sec.get("notify_after_update", True)),
        ),
        api=ApiServerConfig(
            host=os.getenv("SPACEMONITOR_API_HOST") or str(api_sec.get("host", "127.0.0.1")),
            port=int(os.getenv("SPACEMONITOR_API_PORT") or api_sec.get("port", 8000)),
            cors_origins=cors_origins,
        ),
        frontend=FrontendConfig(
            host=os.getenv("SPACEMONITOR_FRONTEND_HOST") or str(front_sec.get("host", "127.0.0.1")),
            port=int(os.getenv("SPACEMONITOR_FRONTEND_PORT") or front_sec.get("port", 3000)),
            api_base_url=(
                os.getenv("SPACEMONITOR_API_BASE_URL")
                or str(front_sec.get("api_base_url", "http://127.0.0.1:8000"))
            ).rstrip("/"),
        ),
    )
