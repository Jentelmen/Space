"""Репозиторий для безопасного чтения и записи данных в SQLite без дублирования."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Optional

from sqlalchemy import Select, select
from sqlalchemy.orm import Session, joinedload

from app.database.models import ApodEntry, Approach, Asteroid, DataUpdate, Launch, Source, utcnow


class SpaceRepository:
    """Слой доступа к данным (DAO / Repository) для моделей SpaceMonitor."""

    def __init__(self, session: Session) -> None:
        self.session = session

    # ------------------------------------------------------------------
    # Sources
    # ------------------------------------------------------------------
    def get_or_create_source(
        self,
        *,
        code: str,
        name: str,
        base_url: str,
        source_type: str = "api",
    ) -> Source:
        """Возвращает существующий источник по code или создаёт новый."""
        stmt = select(Source).where(Source.code == code)
        source = self.session.execute(stmt).scalar_one_or_none()
        if source is None:
            source = Source(
                code=code,
                name=name,
                base_url=base_url,
                source_type=source_type,
            )
            self.session.add(source)
            self.session.flush()
        return source

    def list_sources(self) -> list[Source]:
        """Возвращает все зарегистрированные источники данных."""
        return list(self.session.execute(select(Source).order_by(Source.id)).scalars().all())

    # ------------------------------------------------------------------
    # Asteroids & Approaches
    # ------------------------------------------------------------------
    def upsert_asteroid(
        self,
        *,
        source_id: int,
        nasa_id: str,
        name: str,
        absolute_magnitude_h: Optional[float] = None,
        diameter_min_km: Optional[float] = None,
        diameter_max_km: Optional[float] = None,
        is_potentially_hazardous: bool = False,
        nasa_jpl_url: Optional[str] = None,
    ) -> tuple[Asteroid, bool]:
        """Добавляет астероид или обновляет существующую запись по nasa_id.

        Возвращает кортеж (объект Asteroid, флаг created).
        """
        stmt = select(Asteroid).where(Asteroid.nasa_id == nasa_id)
        existing = self.session.execute(stmt).scalar_one_or_none()
        if existing is not None:
            existing.name = name
            existing.absolute_magnitude_h = absolute_magnitude_h
            existing.diameter_min_km = diameter_min_km
            existing.diameter_max_km = diameter_max_km
            existing.is_potentially_hazardous = is_potentially_hazardous
            existing.nasa_jpl_url = nasa_jpl_url
            existing.updated_at = utcnow()
            self.session.flush()
            return existing, False

        asteroid = Asteroid(
            source_id=source_id,
            nasa_id=nasa_id,
            name=name,
            absolute_magnitude_h=absolute_magnitude_h,
            diameter_min_km=diameter_min_km,
            diameter_max_km=diameter_max_km,
            is_potentially_hazardous=is_potentially_hazardous,
            nasa_jpl_url=nasa_jpl_url,
        )
        self.session.add(asteroid)
        self.session.flush()
        return asteroid, True

    def upsert_approach(
        self,
        *,
        asteroid_id: int,
        close_approach_date: date,
        relative_velocity_km_s: float,
        miss_distance_km: float,
        orbiting_body: str = "Earth",
        close_approach_datetime: Optional[str] = None,
        miss_distance_lunar: Optional[float] = None,
    ) -> tuple[Approach, bool]:
        """Добавляет или обновляет сближение астероида без дублирования."""
        stmt = select(Approach).where(
            Approach.asteroid_id == asteroid_id,
            Approach.close_approach_date == close_approach_date,
            Approach.orbiting_body == orbiting_body,
        )
        existing = self.session.execute(stmt).scalar_one_or_none()
        if existing is not None:
            existing.relative_velocity_km_s = relative_velocity_km_s
            existing.miss_distance_km = miss_distance_km
            existing.close_approach_datetime = close_approach_datetime
            existing.miss_distance_lunar = miss_distance_lunar
            self.session.flush()
            return existing, False

        approach = Approach(
            asteroid_id=asteroid_id,
            close_approach_date=close_approach_date,
            close_approach_datetime=close_approach_datetime,
            relative_velocity_km_s=relative_velocity_km_s,
            miss_distance_km=miss_distance_km,
            miss_distance_lunar=miss_distance_lunar,
            orbiting_body=orbiting_body,
        )
        self.session.add(approach)
        self.session.flush()
        return approach, True

    def list_asteroids(
        self,
        *,
        only_hazardous: bool = False,
        min_diameter_km: Optional[float] = None,
        limit: Optional[int] = None,
    ) -> list[Asteroid]:
        """Возвращает список астероидов с предзагруженными сближениями."""
        stmt: Select[tuple[Asteroid]] = (
            select(Asteroid)
            .options(joinedload(Asteroid.approaches), joinedload(Asteroid.source))
            .order_by(Asteroid.id.desc())
        )
        if only_hazardous:
            stmt = stmt.where(Asteroid.is_potentially_hazardous.is_(True))
        if min_diameter_km is not None:
            stmt = stmt.where(Asteroid.diameter_max_km >= min_diameter_km)
        if limit is not None and limit > 0:
            stmt = stmt.limit(limit)
        return list(self.session.execute(stmt).unique().scalars().all())

    def list_approaches(
        self,
        *,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
        max_distance_km: Optional[float] = None,
        only_hazardous: bool = False,
        only_unnotified: bool = False,
        min_diameter_km: Optional[float] = None,
        limit: Optional[int] = None,
    ) -> list[Approach]:
        """Возвращает сближения астероидов с фильтрацией по дате, дистанции и статусу."""
        stmt: Select[tuple[Approach]] = (
            select(Approach)
            .join(Asteroid, Approach.asteroid_id == Asteroid.id)
            .options(joinedload(Approach.asteroid))
            .order_by(Approach.close_approach_date.asc(), Approach.miss_distance_km.asc())
        )
        if start_date is not None:
            stmt = stmt.where(Approach.close_approach_date >= start_date)
        if end_date is not None:
            stmt = stmt.where(Approach.close_approach_date <= end_date)
        if max_distance_km is not None:
            stmt = stmt.where(Approach.miss_distance_km <= max_distance_km)
        if only_hazardous:
            stmt = stmt.where(Asteroid.is_potentially_hazardous.is_(True))
        if only_unnotified:
            stmt = stmt.where(Approach.notified.is_(False))
        if min_diameter_km is not None and min_diameter_km > 0:
            stmt = stmt.where(Asteroid.diameter_max_km >= min_diameter_km)
        if limit is not None and limit > 0:
            stmt = stmt.limit(limit)
        return list(self.session.execute(stmt).unique().scalars().all())

    def mark_approaches_notified(self, approach_ids: list[int]) -> int:
        """Отмечает указанные сближения как уже отправленные в уведомлениях."""
        if not approach_ids:
            return 0
        stmt = select(Approach).where(Approach.id.in_(approach_ids))
        rows = list(self.session.execute(stmt).scalars().all())
        for row in rows:
            row.notified = True
        self.session.flush()
        return len(rows)

    # ------------------------------------------------------------------
    # Launches
    # ------------------------------------------------------------------
    def upsert_launch(
        self,
        *,
        source_id: int,
        mission_name: str,
        launch_year: int,
        country: str = "Unknown",
        launch_date: Optional[date] = None,
        rocket: Optional[str] = None,
        launch_site: Optional[str] = None,
        outcome: Optional[str] = None,
        notes: Optional[str] = None,
    ) -> tuple[Launch, bool]:
        """Добавляет или обновляет запись о космическом запуске без дублирования."""
        clean_mission = mission_name.strip()[:255]
        clean_country = (country.strip() or "Unknown")[:128]
        stmt = select(Launch).where(
            Launch.mission_name == clean_mission,
            Launch.launch_year == launch_year,
            Launch.country == clean_country,
        )
        existing = self.session.execute(stmt).scalar_one_or_none()
        if existing is not None:
            if launch_date is not None:
                existing.launch_date = launch_date
            if rocket:
                existing.rocket = rocket[:255]
            if launch_site:
                existing.launch_site = launch_site[:255]
            if outcome:
                existing.outcome = outcome[:128]
            if notes:
                existing.notes = notes
            self.session.flush()
            return existing, False

        launch = Launch(
            source_id=source_id,
            mission_name=clean_mission,
            launch_date=launch_date,
            launch_year=launch_year,
            country=clean_country,
            rocket=rocket[:255] if rocket else None,
            launch_site=launch_site[:255] if launch_site else None,
            outcome=outcome[:128] if outcome else None,
            notes=notes,
        )
        self.session.add(launch)
        self.session.flush()
        return launch, True

    def list_launches(
        self,
        *,
        year: Optional[int] = None,
        start_year: Optional[int] = None,
        end_year: Optional[int] = None,
        country: Optional[str] = None,
        limit: Optional[int] = None,
    ) -> list[Launch]:
        """Возвращает космические запуски с фильтрацией по году и стране."""
        stmt: Select[tuple[Launch]] = select(Launch).order_by(
            Launch.launch_year.asc(), Launch.launch_date.asc(), Launch.id.asc()
        )
        if year is not None:
            stmt = stmt.where(Launch.launch_year == year)
        if start_year is not None:
            stmt = stmt.where(Launch.launch_year >= start_year)
        if end_year is not None:
            stmt = stmt.where(Launch.launch_year <= end_year)
        if country:
            stmt = stmt.where(Launch.country.ilike(f"%{country.strip()}%"))
        if limit is not None and limit > 0:
            stmt = stmt.limit(limit)
        return list(self.session.execute(stmt).scalars().all())

    # ------------------------------------------------------------------
    # APOD entries
    # ------------------------------------------------------------------
    def upsert_apod(
        self,
        *,
        source_id: int,
        apod_date: date,
        title: str,
        explanation: str,
        url: str,
        hdurl: Optional[str] = None,
        media_type: str = "image",
        copyright_text: Optional[str] = None,
    ) -> tuple[ApodEntry, bool]:
        """Добавляет или обновляет запись NASA APOD по дате."""
        stmt = select(ApodEntry).where(ApodEntry.apod_date == apod_date)
        existing = self.session.execute(stmt).scalar_one_or_none()
        if existing is not None:
            existing.title = title[:255]
            existing.explanation = explanation
            existing.url = url[:1024]
            existing.hdurl = hdurl[:1024] if hdurl else None
            existing.media_type = media_type[:32]
            existing.copyright = copyright_text[:255] if copyright_text else None
            self.session.flush()
            return existing, False

        entry = ApodEntry(
            source_id=source_id,
            apod_date=apod_date,
            title=title[:255],
            explanation=explanation,
            url=url[:1024],
            hdurl=hdurl[:1024] if hdurl else None,
            media_type=media_type[:32],
            copyright=copyright_text[:255] if copyright_text else None,
        )
        self.session.add(entry)
        self.session.flush()
        return entry, True

    def list_apod_entries(self, *, limit: Optional[int] = None) -> list[ApodEntry]:
        """Возвращает сохранённые записи NASA APOD в порядке убывания даты."""
        stmt: Select[tuple[ApodEntry]] = select(ApodEntry).order_by(ApodEntry.apod_date.desc())
        if limit is not None and limit > 0:
            stmt = stmt.limit(limit)
        return list(self.session.execute(stmt).scalars().all())

    # ------------------------------------------------------------------
    # Data updates history
    # ------------------------------------------------------------------
    def record_data_update(
        self,
        *,
        source_id: int,
        status: str,
        records_fetched: int,
        records_saved: int,
        started_at: datetime,
        finished_at: Optional[datetime] = None,
        error_message: Optional[str] = None,
    ) -> DataUpdate:
        """Фиксирует результат обновления источника в таблице data_updates."""
        update_row = DataUpdate(
            source_id=source_id,
            started_at=started_at,
            finished_at=finished_at or utcnow(),
            status=status,
            records_fetched=records_fetched,
            records_saved=records_saved,
            error_message=error_message,
        )
        self.session.add(update_row)
        self.session.flush()
        return update_row

    def list_data_updates(self, *, limit: int = 20) -> list[DataUpdate]:
        """Возвращает последние записи истории обновлений источников."""
        stmt = (
            select(DataUpdate)
            .options(joinedload(DataUpdate.source))
            .order_by(DataUpdate.started_at.desc(), DataUpdate.id.desc())
            .limit(limit)
        )
        return list(self.session.execute(stmt).unique().scalars().all())

    def get_table_counts(self) -> dict[str, int]:
        """Возвращает количество записей в каждой таблице базы данных."""
        counts: dict[str, int] = {}
        for label, model in (
            ("sources", Source),
            ("asteroids", Asteroid),
            ("approaches", Approach),
            ("launches", Launch),
            ("data_updates", DataUpdate),
            ("apod_entries", ApodEntry),
        ):
            rows: list[Any] = list(self.session.execute(select(model.id)).scalars().all())
            counts[label] = len(rows)
        return counts
