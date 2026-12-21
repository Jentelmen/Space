"""Сервис экспорта данных из SQLite в форматы CSV и JSON."""

from __future__ import annotations

import csv
import json
from datetime import date
from pathlib import Path
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.database.repository import SpaceRepository
from app.logging_config import get_logger

logger = get_logger("services.exporter")

SUPPORTED_ENTITIES: tuple[str, ...] = ("asteroids", "approaches", "launches", "apod")
SUPPORTED_FORMATS: tuple[str, ...] = ("csv", "json")


class DataExporterService:
    """Экспортирует таблицы SpaceMonitor в файлы CSV и JSON."""

    def __init__(self, session: Session) -> None:
        self.repo = SpaceRepository(session)

    def fetch_records(
        self,
        entity: str,
        *,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
        start_year: Optional[int] = None,
        end_year: Optional[int] = None,
    ) -> list[dict[str, Any]]:
        """Формирует список плоских словарей для выбранной сущности."""
        if entity == "asteroids":
            rows = self.repo.list_asteroids()
            return [
                {
                    "id": a.id,
                    "nasa_id": a.nasa_id,
                    "name": a.name,
                    "absolute_magnitude_h": a.absolute_magnitude_h,
                    "diameter_min_km": a.diameter_min_km,
                    "diameter_max_km": a.diameter_max_km,
                    "is_potentially_hazardous": a.is_potentially_hazardous,
                    "nasa_jpl_url": a.nasa_jpl_url,
                    "approaches_count": len(a.approaches),
                }
                for a in rows
            ]

        if entity == "approaches":
            rows_ap = self.repo.list_approaches(start_date=start_date, end_date=end_date)
            return [
                {
                    "id": ap.id,
                    "asteroid_id": ap.asteroid_id,
                    "nasa_id": ap.asteroid.nasa_id,
                    "asteroid_name": ap.asteroid.name,
                    "is_potentially_hazardous": ap.asteroid.is_potentially_hazardous,
                    "close_approach_date": ap.close_approach_date.isoformat(),
                    "close_approach_datetime": ap.close_approach_datetime,
                    "relative_velocity_km_s": ap.relative_velocity_km_s,
                    "miss_distance_km": ap.miss_distance_km,
                    "miss_distance_lunar": ap.miss_distance_lunar,
                    "orbiting_body": ap.orbiting_body,
                    "notified": ap.notified,
                }
                for ap in rows_ap
            ]

        if entity == "launches":
            rows_l = self.repo.list_launches(start_year=start_year, end_year=end_year)
            return [
                {
                    "id": l.id,
                    "mission_name": l.mission_name,
                    "launch_date": l.launch_date.isoformat() if l.launch_date else None,
                    "launch_year": l.launch_year,
                    "country": l.country,
                    "rocket": l.rocket,
                    "launch_site": l.launch_site,
                    "outcome": l.outcome,
                    "notes": l.notes,
                }
                for l in rows_l
            ]

        if entity == "apod":
            rows_apod = self.repo.list_apod_entries()
            return [
                {
                    "id": e.id,
                    "apod_date": e.apod_date.isoformat(),
                    "title": e.title,
                    "explanation": e.explanation,
                    "url": e.url,
                    "hdurl": e.hdurl,
                    "media_type": e.media_type,
                    "copyright": e.copyright,
                }
                for e in rows_apod
            ]

        raise ValueError(
            f"Неподдерживаемая сущность '{entity}'. Допустимые: {', '.join(SUPPORTED_ENTITIES)}."
        )

    def export_data(
        self,
        *,
        entity: str,
        file_format: str,
        output_path: Path,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
        start_year: Optional[int] = None,
        end_year: Optional[int] = None,
    ) -> tuple[Path, int]:
        """Экспортирует данные выбранной сущности в CSV или JSON по указанному пути."""
        fmt = file_format.lower().strip()
        if fmt not in SUPPORTED_FORMATS:
            raise ValueError(
                f"Неподдерживаемый формат экспорта '{file_format}'. Допустимые: csv, json."
            )

        records = self.fetch_records(
            entity,
            start_date=start_date,
            end_date=end_date,
            start_year=start_year,
            end_year=end_year,
        )
        output_path.parent.mkdir(parents=True, exist_ok=True)

        if fmt == "json":
            with output_path.open("w", encoding="utf-8") as fh:
                json.dump(records, fh, ensure_ascii=False, indent=2)
        else:
            fieldnames = list(records[0].keys()) if records else self._default_fields(entity)
            with output_path.open("w", encoding="utf-8", newline="") as fh:
                writer = csv.DictWriter(fh, fieldnames=fieldnames)
                writer.writeheader()
                writer.writerows(records)

        logger.info("Экспортировано %d записей (%s) в %s", len(records), entity, output_path)
        return output_path, len(records)

    @staticmethod
    def _default_fields(entity: str) -> list[str]:
        """Возвращает стандартные заголовки CSV, если выборка пуста."""
        defaults = {
            "asteroids": [
                "id",
                "nasa_id",
                "name",
                "absolute_magnitude_h",
                "diameter_min_km",
                "diameter_max_km",
                "is_potentially_hazardous",
                "nasa_jpl_url",
                "approaches_count",
            ],
            "approaches": [
                "id",
                "asteroid_id",
                "nasa_id",
                "asteroid_name",
                "is_potentially_hazardous",
                "close_approach_date",
                "close_approach_datetime",
                "relative_velocity_km_s",
                "miss_distance_km",
                "miss_distance_lunar",
                "orbiting_body",
                "notified",
            ],
            "launches": [
                "id",
                "mission_name",
                "launch_date",
                "launch_year",
                "country",
                "rocket",
                "launch_site",
                "outcome",
                "notes",
            ],
            "apod": [
                "id",
                "apod_date",
                "title",
                "explanation",
                "url",
                "hdurl",
                "media_type",
                "copyright",
            ],
        }
        return defaults.get(entity, [])
