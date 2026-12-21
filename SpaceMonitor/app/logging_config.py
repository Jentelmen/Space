"""Настройка системы логирования приложения SpaceMonitor."""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

from app.config import AppConfig


def setup_logging(config: AppConfig, *, console: bool = True) -> logging.Logger:
    """Настраивает корневой логгер приложения с выводом в файл и консоль."""
    logger = logging.getLogger("spacemonitor")
    level = getattr(logging, config.logging.level.upper(), logging.INFO)
    logger.setLevel(level)

    # Избегаем дублирования обработчиков при повторной инициализации
    if logger.handlers:
        for handler in list(logger.handlers):
            handler.close()
            logger.removeHandler(handler)

    formatter = logging.Formatter(config.logging.format)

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
