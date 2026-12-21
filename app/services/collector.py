"""Сервис централизованного сбора данных с изоляцией ошибок по источникам."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Optional, Sequence

from app.config import AppConfig
from app.database.connection import DatabaseManager
from app.database.models import utcnow
from app.database.repository import SpaceRepository
from app.logging_config import get_logger
from app.parsers.http_client import ParserError, ResilientHttpClient
from app.parsers.nasa_parser import NasaParser
from app.parsers.wikipedia_parser import WikipediaLaunchParser

logger = get_logger("services.collector")

ALL_SOURCES: tuple[str, ...] = ("nasa_neows", "nasa_apod", "wikipedia_launches")


@dataclass(frozen=True)
class SourceUpdateResult:
    """Результат обновления одного источника данных."""

    source_code: str
    status: str
    records_fetched: int
    records_saved: int
    error_message: Optional[str] = None


class DataCollectorService:
    """Оркестратор загрузки данных из NASA API и Wikipedia в базу SQLite."""

    def __init__(
        self,
        config: AppConfig,
        db_manager: DatabaseManager,
        *,
        http_client: Optional[ResilientHttpClient] = None,
        nasa_parser: Optional[NasaParser] = None,
        wikipedia_parser: Optional[WikipediaLaunchParser] = None,
    ) -> None:
        self.config = config
        self.db_manager = db_manager
        self.http_client = http_client or ResilientHttpClient(
            config.http,
            config.cache,
            cache_dir=config.resolve_path(config.cache.directory),
        )
        self.nasa_parser = nasa_parser or NasaParser(config.nasa, self.http_client)
        self.wikipedia_parser = wikipedia_parser or WikipediaLaunchParser(
            config.wikipedia, self.http_client
        )

    def update_all(
        self,
        *,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
        sources: Optional[Sequence[str]] = None,
        use_cache: bool = True,
    ) -> list[SourceUpdateResult]:
        """Обновляет выбранные источники. Ошибка одного источника не прерывает остальные."""
        selected = tuple(sources) if sources else ALL_SOURCES
        results: list[SourceUpdateResult] = []

        for source_code in selected:
            if source_code == "nasa_neows":
                results.append(
                    self._update_nasa_neows(
                        start_date=start_date, end_date=end_date, use_cache=use_cache
                    )
                )
            elif source_code == "nasa_apod":
                results.append(
                    self._update_nasa_apod(
                        start_date=start_date, end_date=end_date, use_cache=use_cache
                    )
                )
            elif source_code == "wikipedia_launches":
                results.append(self._update_wikipedia_launches(use_cache=use_cache))
            else:
                logger.warning("Неизвестный код источника '%s' — пропущен.", source_code)

        return results

    def _update_nasa_neows(
        self,
        *,
        start_date: Optional[date],
        end_date: Optional[date],
        use_cache: bool,
    ) -> SourceUpdateResult:
        started_at = utcnow()
        source_url = f"{self.config.nasa.base_url}{self.config.nasa.neows_endpoint}"
        try:
            asteroids = self.nasa_parser.fetch_asteroids(
                start_date=start_date,
                end_date=end_date,
                use_cache=use_cache,
            )
            fetched_count = len(asteroids) + sum(len(a.approaches) for a in asteroids)
            saved_count = 0

            with self.db_manager.session_scope() as session:
                repo = SpaceRepository(session)
                source = repo.get_or_create_source(
                    code="nasa_neows",
                    name="NASA NeoWs API",
                    base_url=source_url,
                    source_type="api",
                )
                for item in asteroids:
                    asteroid_row, created_ast = repo.upsert_asteroid(
                        source_id=source.id,
                        nasa_id=item.nasa_id,
                        name=item.name,
                        absolute_magnitude_h=item.absolute_magnitude_h,
                        diameter_min_km=item.diameter_min_km,
                        diameter_max_km=item.diameter_max_km,
                        is_potentially_hazardous=item.is_potentially_hazardous,
                        nasa_jpl_url=item.nasa_jpl_url,
                    )
                    if created_ast:
                        saved_count += 1
                    for ap in item.approaches:
                        _, created_ap = repo.upsert_approach(
                            asteroid_id=asteroid_row.id,
                            close_approach_date=ap.close_approach_date,
                            close_approach_datetime=ap.close_approach_datetime,
                            relative_velocity_km_s=ap.relative_velocity_km_s,
                            miss_distance_km=ap.miss_distance_km,
                            miss_distance_lunar=ap.miss_distance_lunar,
                            orbiting_body=ap.orbiting_body,
                        )
                        if created_ap:
                            saved_count += 1

                repo.record_data_update(
                    source_id=source.id,
                    status="success",
                    records_fetched=fetched_count,
                    records_saved=saved_count,
                    started_at=started_at,
                )

            return SourceUpdateResult(
                source_code="nasa_neows",
                status="success",
                records_fetched=fetched_count,
                records_saved=saved_count,
            )
        except (ParserError, ValueError, Exception) as exc:
            logger.error("Ошибка обновления источника nasa_neows: %s", exc)
            self._record_failure(
                code="nasa_neows",
                name="NASA NeoWs API",
                base_url=source_url,
                source_type="api",
                started_at=started_at,
                error_message=str(exc),
            )
            return SourceUpdateResult(
                source_code="nasa_neows",
                status="failed",
                records_fetched=0,
                records_saved=0,
                error_message=str(exc),
            )

    def _update_nasa_apod(
        self,
        *,
        start_date: Optional[date],
        end_date: Optional[date],
        use_cache: bool,
    ) -> SourceUpdateResult:
        started_at = utcnow()
        source_url = f"{self.config.nasa.base_url}{self.config.nasa.apod_endpoint}"
        try:
            entries = self.nasa_parser.fetch_apod(
                start_date=start_date,
                end_date=end_date,
                use_cache=use_cache,
            )
            saved_count = 0
            with self.db_manager.session_scope() as session:
                repo = SpaceRepository(session)
                source = repo.get_or_create_source(
                    code="nasa_apod",
                    name="NASA APOD API",
                    base_url=source_url,
                    source_type="api",
                )
                for entry in entries:
                    _, created = repo.upsert_apod(
                        source_id=source.id,
                        apod_date=entry.apod_date,
                        title=entry.title,
                        explanation=entry.explanation,
                        url=entry.url,
                        hdurl=entry.hdurl,
                        media_type=entry.media_type,
                        copyright_text=entry.copyright,
                    )
                    if created:
                        saved_count += 1

                repo.record_data_update(
                    source_id=source.id,
                    status="success",
                    records_fetched=len(entries),
                    records_saved=saved_count,
                    started_at=started_at,
                )

            return SourceUpdateResult(
                source_code="nasa_apod",
                status="success",
                records_fetched=len(entries),
                records_saved=saved_count,
            )
        except (ParserError, ValueError, Exception) as exc:
            logger.error("Ошибка обновления источника nasa_apod: %s", exc)
            self._record_failure(
                code="nasa_apod",
                name="NASA APOD API",
                base_url=source_url,
                source_type="api",
                started_at=started_at,
                error_message=str(exc),
            )
            return SourceUpdateResult(
                source_code="nasa_apod",
                status="failed",
                records_fetched=0,
                records_saved=0,
                error_message=str(exc),
            )

    def _update_wikipedia_launches(self, *, use_cache: bool) -> SourceUpdateResult:
        started_at = utcnow()
        source_url = self.config.wikipedia.launches_url
        try:
            launches = self.wikipedia_parser.fetch_launches(use_cache=use_cache)
            saved_count = 0
            with self.db_manager.session_scope() as session:
                repo = SpaceRepository(session)
                source = repo.get_or_create_source(
                    code="wikipedia_launches",
                    name="Wikipedia Timeline of Spaceflight",
                    base_url=source_url,
                    source_type="html",
                )
                for item in launches:
                    _, created = repo.upsert_launch(
                        source_id=source.id,
                        mission_name=item.mission_name,
                        launch_year=item.launch_year,
                        country=item.country,
                        launch_date=item.launch_date,
                        rocket=item.rocket,
                        launch_site=item.launch_site,
                        outcome=item.outcome,
                        notes=item.notes,
                    )
                    if created:
                        saved_count += 1

                repo.record_data_update(
                    source_id=source.id,
                    status="success",
                    records_fetched=len(launches),
                    records_saved=saved_count,
                    started_at=started_at,
                )

            return SourceUpdateResult(
                source_code="wikipedia_launches",
                status="success",
                records_fetched=len(launches),
                records_saved=saved_count,
            )
        except (ParserError, ValueError, Exception) as exc:
            logger.error("Ошибка обновления источника wikipedia_launches: %s", exc)
            self._record_failure(
                code="wikipedia_launches",
                name="Wikipedia Timeline of Spaceflight",
                base_url=source_url,
                source_type="html",
                started_at=started_at,
                error_message=str(exc),
            )
            return SourceUpdateResult(
                source_code="wikipedia_launches",
                status="failed",
                records_fetched=0,
                records_saved=0,
                error_message=str(exc),
            )

    def _record_failure(
        self,
        *,
        code: str,
        name: str,
        base_url: str,
        source_type: str,
        started_at,
        error_message: str,
    ) -> None:
        """Сохраняет запись о неудачном обновлении источника в таблице data_updates."""
        try:
            with self.db_manager.session_scope() as session:
                repo = SpaceRepository(session)
                source = repo.get_or_create_source(
                    code=code,
                    name=name,
                    base_url=base_url,
                    source_type=source_type,
                )
                repo.record_data_update(
                    source_id=source.id,
                    status="failed",
                    records_fetched=0,
                    records_saved=0,
                    started_at=started_at,
                    error_message=error_message[:2000],
                )
        except Exception as db_exc:
            logger.error("Не удалось записать ошибку обновления в БД (%s): %s", code, db_exc)
