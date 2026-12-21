"""Управление подключением к SQLite через SQLAlchemy и сессиями."""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


class Base(DeclarativeBase):
    """Базовый класс для всех ORM-моделей SQLAlchemy."""


def _ensure_sqlite_dir(database_url: str) -> None:
    """Создаёт родительский каталог для файловой базы SQLite при необходимости."""
    prefix = "sqlite:///"
    if database_url.startswith(prefix) and database_url != "sqlite:///:memory:":
        db_path = Path(database_url[len(prefix):])
        if str(db_path):
            db_path.parent.mkdir(parents=True, exist_ok=True)


def create_db_engine(database_url: str, *, echo: bool = False) -> Engine:
    """Создаёт SQLAlchemy Engine с включённой проверкой внешних ключей SQLite."""
    _ensure_sqlite_dir(database_url)
    connect_args: dict[str, Any] = {}
    if database_url.startswith("sqlite"):
        connect_args["check_same_thread"] = False

    engine = create_engine(
        database_url,
        echo=echo,
        future=True,
        connect_args=connect_args,
    )

    if database_url.startswith("sqlite"):
        @event.listens_for(engine, "connect")
        def _enable_sqlite_foreign_keys(dbapi_connection: Any, _connection_record: Any) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    return engine


class DatabaseManager:
    """Обёртка над SQLAlchemy Engine и фабрикой сессий."""

    def __init__(self, database_url: str, *, echo: bool = False) -> None:
        self.database_url = database_url
        self.engine: Engine = create_db_engine(database_url, echo=echo)
        self.session_factory: sessionmaker[Session] = sessionmaker(
            bind=self.engine,
            autoflush=False,
            expire_on_commit=False,
            class_=Session,
        )

    def create_tables(self) -> None:
        """Создаёт все таблицы в базе данных на основе метаданных ORM."""
        # Импортируем модели, чтобы зарегистрировать их в Base.metadata
        from app.database import models  # noqa: F401

        Base.metadata.create_all(bind=self.engine)

    @contextmanager
    def session_scope(self) -> Iterator[Session]:
        """Контекстный менеджер транзакционной сессии с автоматическим commit/rollback."""
        session: Session = self.session_factory()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def dispose(self) -> None:
        """Закрывает пул соединений движка SQLAlchemy."""
        self.engine.dispose()
