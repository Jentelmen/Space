"""ORM-модели SQLAlchemy для базы данных SpaceMonitor."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Optional

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.connection import Base


def utcnow() -> datetime:
    """Возвращает текущее время в UTC (naive для совместимости с SQLite)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Source(Base):
    """Справочник источников данных (NASA NeoWs, NASA APOD, Wikipedia, ручной ввод)."""

    __tablename__ = "sources"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    base_url: Mapped[str] = mapped_column(String(512), nullable=False)
    source_type: Mapped[str] = mapped_column(String(32), nullable=False, default="api")
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)

    asteroids: Mapped[list["Asteroid"]] = relationship("Asteroid", back_populates="source")
    launches: Mapped[list["Launch"]] = relationship("Launch", back_populates="source")
    data_updates: Mapped[list["DataUpdate"]] = relationship("DataUpdate", back_populates="source")
    apod_entries: Mapped[list["ApodEntry"]] = relationship("ApodEntry", back_populates="source")

    __table_args__ = (
        CheckConstraint("source_type IN ('api', 'html', 'manual')", name="ck_sources_type"),
    )

    def __repr__(self) -> str:
        return f"<Source(id={self.id}, code='{self.code}')>"


class Asteroid(Base):
    """Информация об околоземных астероидах."""

    __tablename__ = "asteroids"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("sources.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    nasa_id: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    absolute_magnitude_h: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    diameter_min_km: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    diameter_max_km: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    is_potentially_hazardous: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    nasa_jpl_url: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow, onupdate=utcnow
    )

    source: Mapped["Source"] = relationship("Source", back_populates="asteroids")
    approaches: Mapped[list["Approach"]] = relationship(
        "Approach",
        back_populates="asteroid",
        cascade="all, delete-orphan",
        order_by="Approach.close_approach_date",
    )

    __table_args__ = (
        UniqueConstraint("nasa_id", name="uq_asteroids_nasa_id"),
        CheckConstraint(
            "diameter_min_km IS NULL OR diameter_min_km >= 0",
            name="ck_asteroids_diameter_min_non_negative",
        ),
        CheckConstraint(
            "diameter_max_km IS NULL OR diameter_max_km >= 0",
            name="ck_asteroids_diameter_max_non_negative",
        ),
        CheckConstraint(
            "diameter_min_km IS NULL OR diameter_max_km IS NULL OR diameter_max_km >= diameter_min_km",
            name="ck_asteroids_diameter_range",
        ),
    )

    @property
    def avg_diameter_km(self) -> Optional[float]:
        """Возвращает средний оценочный диаметр астероида в километрах."""
        if self.diameter_min_km is not None and self.diameter_max_km is not None:
            return (self.diameter_min_km + self.diameter_max_km) / 2.0
        return self.diameter_max_km if self.diameter_max_km is not None else self.diameter_min_km

    def __repr__(self) -> str:
        return f"<Asteroid(id={self.id}, nasa_id='{self.nasa_id}', name='{self.name}')>"


class Approach(Base):
    """События сближения астероидов с Землёй (или другим небесным телом)."""

    __tablename__ = "approaches"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    asteroid_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("asteroids.id", ondelete="CASCADE"), nullable=False, index=True
    )
    close_approach_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    close_approach_datetime: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    relative_velocity_km_s: Mapped[float] = mapped_column(Float, nullable=False)
    miss_distance_km: Mapped[float] = mapped_column(Float, nullable=False, index=True)
    miss_distance_lunar: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    orbiting_body: Mapped[str] = mapped_column(String(64), nullable=False, default="Earth")
    notified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)

    asteroid: Mapped["Asteroid"] = relationship("Asteroid", back_populates="approaches")

    __table_args__ = (
        UniqueConstraint(
            "asteroid_id",
            "close_approach_date",
            "orbiting_body",
            name="uq_approaches_asteroid_date_body",
        ),
        CheckConstraint(
            "relative_velocity_km_s >= 0",
            name="ck_approaches_velocity_non_negative",
        ),
        CheckConstraint(
            "miss_distance_km > 0",
            name="ck_approaches_distance_positive",
        ),
    )

    def __repr__(self) -> str:
        return (
            f"<Approach(id={self.id}, asteroid_id={self.asteroid_id}, "
            f"date={self.close_approach_date}, dist_km={self.miss_distance_km:.1f})>"
        )


class Launch(Base):
    """Исторические и современные космические запуски (данные Wikipedia)."""

    __tablename__ = "launches"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("sources.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    mission_name: Mapped[str] = mapped_column(String(255), nullable=False)
    launch_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True, index=True)
    launch_year: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    country: Mapped[str] = mapped_column(String(128), nullable=False, default="Unknown")
    rocket: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    launch_site: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    outcome: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)

    source: Mapped["Source"] = relationship("Source", back_populates="launches")

    __table_args__ = (
        UniqueConstraint(
            "mission_name",
            "launch_year",
            "country",
            name="uq_launches_mission_year_country",
        ),
        CheckConstraint(
            "launch_year >= 1940 AND launch_year <= 2100",
            name="ck_launches_valid_year",
        ),
        Index("ix_launches_year_country", "launch_year", "country"),
    )

    def __repr__(self) -> str:
        return (
            f"<Launch(id={self.id}, mission='{self.mission_name}', "
            f"year={self.launch_year}, country='{self.country}')>"
        )


class DataUpdate(Base):
    """Журнал обновлений данных из внешних источников."""

    __tablename__ = "data_updates"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("sources.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    started_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="success")
    records_fetched: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    records_saved: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    source: Mapped["Source"] = relationship("Source", back_populates="data_updates")

    __table_args__ = (
        CheckConstraint(
            "status IN ('success', 'partial', 'failed')",
            name="ck_data_updates_status",
        ),
        CheckConstraint(
            "records_fetched >= 0 AND records_saved >= 0",
            name="ck_data_updates_counts_non_negative",
        ),
    )

    def __repr__(self) -> str:
        return (
            f"<DataUpdate(id={self.id}, source_id={self.source_id}, "
            f"status='{self.status}', saved={self.records_saved})>"
        )


class ApodEntry(Base):
    """Астрономические фотографии дня (NASA APOD API)."""

    __tablename__ = "apod_entries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("sources.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    apod_date: Mapped[date] = mapped_column(Date, nullable=False, unique=True, index=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    url: Mapped[str] = mapped_column(String(1024), nullable=False)
    hdurl: Mapped[Optional[str]] = mapped_column(String(1024), nullable=True)
    media_type: Mapped[str] = mapped_column(String(32), nullable=False, default="image")
    copyright: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)

    source: Mapped["Source"] = relationship("Source", back_populates="apod_entries")

    __table_args__ = (UniqueConstraint("apod_date", name="uq_apod_entries_date"),)

    def __repr__(self) -> str:
        return f"<ApodEntry(id={self.id}, date={self.apod_date}, title='{self.title}')>"
