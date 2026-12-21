"""Настройка системы логирования SpaceMonitor: общий журнал и отдельный журнал ошибок."""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

from app.config import AppConfig


def setup_logging(config: AppConfig, *, console: bool = True) -> logging.Logger:
    """Настраивает корневой логгер с записью в общий лог, отдельный файл ошибок и консоль."""
    logger = logging.getLogger("spacemonitor")
    level = getattr(logging, config.logging.level.upper(), logging.INFO)
    logger.setLevel(level)

    if logger.handlers:
        for handler in list(logger.handlers):
            handler.close()
            logger.removeHandler(handler)

    formatter = logging.Formatter(config.logging.format)

    # 1. Общий лог-файл (INFO и выше)
    log_file: Path = config.resolve_path(config.logging.file)
    log_file.parent.mkdir(parents=True, exist_ok=True)
    file_handler = RotatingFileHandler(
        log_file,
        maxBytes=5 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8",
    )
    file_handler.setLevel(level)
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)

    # 2. Выделенный лог-файл ошибок (ERROR и CRITICAL со стектрейсами)
    error_file: Path = config.resolve_path(config.logging.error_file)
    error_file.parent.mkdir(parents=True, exist_ok=True)
    error_handler = RotatingFileHandler(
        error_file,
        maxBytes=5 * 1024 * 1024,
        backupCount=5,
        encoding="utf-8",
    )
    error_handler.setLevel(logging.ERROR)
    error_handler.setFormatter(formatter)
    logger.addHandler(error_handler)

    # 3. Консольный вывод
    if console:
        stream_handler = logging.StreamHandler()
        stream_handler.setLevel(level)
        stream_handler.setFormatter(formatter)
        logger.addHandler(stream_handler)

    logger.propagate = False
    return logger


def get_logger(name: str) -> logging.Logger:
    """Возвращает дочерний логгер в пространстве имён spacemonitor."""
    if name.startswith("spacemonitor"):
        return logging.getLogger(name)
    return logging.getLogger(f"spacemonitor.{name}")


def read_recent_error_logs(error_log_path: Path, *, limit: int = 50) -> list[str]:
    """Читает последние строки из выделенного файла ошибок logs/errors.log."""
    if not error_log_path.exists():
        return []
    try:
        lines = error_log_path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    return lines[-max(1, limit) :][::-1]
