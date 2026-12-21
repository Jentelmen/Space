"""Парсер открытых API NASA: NeoWs (околоземные астероиды) и APOD (фото дня)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, Optional

from app.config import NasaSourceConfig
from app.logging_config import get_logger
from app.parsers.http_client import InvalidResponseError, ResilientHttpClient

logger = get_logger("parsers.nasa")

MAX_NEOWS_SPAN_DAYS: int = 7


@dataclass(frozen=True)
class ParsedApproach:
    """Структура данных о сближении астероида, полученная из NASA NeoWs."""

    close_approach_date: date
    close_approach_datetime: Optional[str]
    relative_velocity_km_s: float
    miss_distance_km: float
    miss_distance_lunar: Optional[float]
    orbiting_body: str = "Earth"


@dataclass
class ParsedAsteroid:
    """Структура данных об астероиде, полученная из NASA NeoWs."""

    nasa_id: str
    name: str
    absolute_magnitude_h: Optional[float]
    diameter_min_km: Optional[float]
    diameter_max_km: Optional[float]
    is_potentially_hazardous: bool
    nasa_jpl_url: Optional[str]
    approaches: list[ParsedApproach] = field(default_factory=list)


@dataclass(frozen=True)
class ParsedApod:
    """Структура данных NASA Astronomy Picture of the Day (APOD)."""

    apod_date: date
    title: str
    explanation: str
    url: str
    hdurl: Optional[str]
    media_type: str
    copyright: Optional[str]


def _safe_float(value: Any) -> Optional[float]:
    """Безопасно преобразует значение к float или возвращает None."""
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _parse_iso_date(raw: Any) -> Optional[date]:
    """Безопасно парсит дату формата YYYY-MM-DD."""
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        return date.fromisoformat(raw.strip()[:10])
    except ValueError:
        return None


class NasaParser:
    """Клиент-парсер для NASA NeoWs API и NASA APOD API."""

    def __init__(self, config: NasaSourceConfig, http_client: ResilientHttpClient) -> None:
        self.config = config
        self.http_client = http_client

    def fetch_asteroids(
        self,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
        *,
        use_cache: bool = True,
    ) -> list[ParsedAsteroid]:
        """Загружает околоземные астероиды и их сближения за указанный период.

        Учитывает ограничение NASA NeoWs API (не более 7 дней на один запрос),
        автоматически разбивая длинные интервалы на последовательные фрагменты.
        """
        resolved_end = end_date or date.today()
        default_delta = max(0, min(self.config.default_days_range - 1, MAX_NEOWS_SPAN_DAYS - 1))
        resolved_start = start_date or (resolved_end - timedelta(days=default_delta))

        if resolved_start > resolved_end:
            raise ValueError("Начальная дата (start_date) не может быть позже конечной (end_date).")

        asteroids_by_id: dict[str, ParsedAsteroid] = {}
        chunk_start = resolved_start
        url = f"{self.config.base_url}{self.config.neows_endpoint}"

        while chunk_start <= resolved_end:
            chunk_end = min(chunk_start + timedelta(days=MAX_NEOWS_SPAN_DAYS - 1), resolved_end)
            params = {
                "start_date": chunk_start.isoformat(),
                "end_date": chunk_end.isoformat(),
                "api_key": self.config.api_key,
            }
            payload = self.http_client.get_json(url, params=params, use_cache=use_cache)
            parsed_chunk = self.parse_neows_payload(payload)

            for asteroid in parsed_chunk:
                existing = asteroids_by_id.get(asteroid.nasa_id)
                if existing is None:
                    asteroids_by_id[asteroid.nasa_id] = asteroid
                else:
                    existing_keys = {
                        (a.close_approach_date, a.orbiting_body) for a in existing.approaches
                    }
                    for approach in asteroid.approaches:
                        key = (approach.close_approach_date, approach.orbiting_body)
                        if key not in existing_keys:
                            existing.approaches.append(approach)
                            existing_keys.add(key)

            chunk_start = chunk_end + timedelta(days=1)

        logger.info(
            "NASA NeoWs: получено %d уникальных астероидов за период %s..%s",
            len(asteroids_by_id),
            resolved_start.isoformat(),
            resolved_end.isoformat(),
        )
        return list(asteroids_by_id.values())

    def parse_neows_payload(self, payload: Any) -> list[ParsedAsteroid]:
        """Разбирает JSON-ответ NASA NeoWs feed в список объектов ParsedAsteroid."""
        if not isinstance(payload, dict) or "near_earth_objects" not in payload:
            raise InvalidResponseError(
                "Ответ NASA NeoWs не содержит ожидаемого поля 'near_earth_objects'."
            )

        neo_map = payload["near_earth_objects"]
        if not isinstance(neo_map, dict):
            raise InvalidResponseError("Поле 'near_earth_objects' имеет некорректный тип.")

        results: dict[str, ParsedAsteroid] = {}
        for day_key, items in neo_map.items():
            if not isinstance(items, list):
                logger.warning("Пропущен некорректный блок даты %s в ответе NeoWs.", day_key)
                continue

            for item in items:
                parsed = self._parse_single_asteroid(item)
                if parsed is None:
                    continue
                if parsed.nasa_id not in results:
                    results[parsed.nasa_id] = parsed
                else:
                    known_keys = {
                        (ap.close_approach_date, ap.orbiting_body)
                        for ap in results[parsed.nasa_id].approaches
                    }
                    for ap in parsed.approaches:
                        key = (ap.close_approach_date, ap.orbiting_body)
                        if key not in known_keys:
                            results[parsed.nasa_id].approaches.append(ap)
                            known_keys.add(key)

        return list(results.values())

    def _parse_single_asteroid(self, item: Any) -> Optional[ParsedAsteroid]:
        """Разбирает одну запись астероида из массива NASA NeoWs."""
        if not isinstance(item, dict):
            return None

        nasa_id = str(item.get("id") or "").strip()
        name = str(item.get("name") or "").strip()
        if not nasa_id or not name:
            logger.warning("Пропущен астероид без id или name: %s", item)
            return None

        diameters = (item.get("estimated_diameter") or {}).get("kilometers") or {}
        d_min = _safe_float(diameters.get("estimated_diameter_min"))
        d_max = _safe_float(diameters.get("estimated_diameter_max"))
        if d_min is not None and d_max is not None and d_max < d_min:
            d_min, d_max = d_max, d_min

        approaches: list[ParsedApproach] = []
        raw_approaches = item.get("close_approach_data") or []
        if isinstance(raw_approaches, list):
            for raw_ap in raw_approaches:
                parsed_ap = self._parse_single_approach(raw_ap)
                if parsed_ap is not None:
                    approaches.append(parsed_ap)

        return ParsedAsteroid(
            nasa_id=nasa_id,
            name=name,
            absolute_magnitude_h=_safe_float(item.get("absolute_magnitude_h")),
            diameter_min_km=d_min,
            diameter_max_km=d_max,
            is_potentially_hazardous=bool(item.get("is_potentially_hazardous_asteroid", False)),
            nasa_jpl_url=str(item["nasa_jpl_url"]) if item.get("nasa_jpl_url") else None,
            approaches=approaches,
        )

    @staticmethod
    def _parse_single_approach(raw_ap: Any) -> Optional[ParsedApproach]:
        """Разбирает одну запись сближения астероида."""
        if not isinstance(raw_ap, dict):
            return None

        ap_date = _parse_iso_date(raw_ap.get("close_approach_date"))
        velocity = _safe_float((raw_ap.get("relative_velocity") or {}).get("kilometers_per_second"))
        miss_km = _safe_float((raw_ap.get("miss_distance") or {}).get("kilometers"))
        miss_lunar = _safe_float((raw_ap.get("miss_distance") or {}).get("lunar"))

        if ap_date is None or velocity is None or miss_km is None or miss_km <= 0 or velocity < 0:
            logger.warning("Пропущена некорректная запись сближения: %s", raw_ap)
            return None

        orbiting_body = str(raw_ap.get("orbiting_body") or "Earth").strip() or "Earth"
        full_dt = raw_ap.get("close_approach_date_full")

        return ParsedApproach(
            close_approach_date=ap_date,
            close_approach_datetime=str(full_dt) if full_dt else None,
            relative_velocity_km_s=velocity,
            miss_distance_km=miss_km,
            miss_distance_lunar=miss_lunar,
            orbiting_body=orbiting_body,
        )

    def fetch_apod(
        self,
        *,
        apod_date: Optional[date] = None,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
        use_cache: bool = True,
    ) -> list[ParsedApod]:
        """Загружает данные NASA APOD (за конкретную дату, диапазон или текущий день)."""
        url = f"{self.config.base_url}{self.config.apod_endpoint}"
        params: dict[str, Any] = {"api_key": self.config.api_key}
        if apod_date is not None:
            params["date"] = apod_date.isoformat()
        elif start_date is not None:
            params["start_date"] = start_date.isoformat()
            if end_date is not None:
                params["end_date"] = end_date.isoformat()

        payload = self.http_client.get_json(url, params=params, use_cache=use_cache)
        entries = self.parse_apod_payload(payload)
        logger.info("NASA APOD: получено записей: %d", len(entries))
        return entries

    def parse_apod_payload(self, payload: Any) -> list[ParsedApod]:
        """Разбирает JSON-ответ NASA APOD (одиночный объект или список объектов)."""
        if isinstance(payload, dict):
            raw_items = [payload]
        elif isinstance(payload, list):
            raw_items = payload
        else:
            raise InvalidResponseError("Ответ NASA APOD имеет неожиданный формат.")

        results: list[ParsedApod] = []
        for item in raw_items:
            if not isinstance(item, dict):
                continue
            parsed_date = _parse_iso_date(item.get("date"))
            title = str(item.get("title") or "").strip()
            explanation = str(item.get("explanation") or "").strip()
            url = str(item.get("url") or "").strip()
            if parsed_date is None or not title or not url:
                continue
            results.append(
                ParsedApod(
                    apod_date=parsed_date,
                    title=title,
                    explanation=explanation or title,
                    url=url,
                    hdurl=str(item["hdurl"]).strip() if item.get("hdurl") else None,
                    media_type=str(item.get("media_type") or "image").strip(),
                    copyright=str(item["copyright"]).strip() if item.get("copyright") else None,
                )
            )

        if not results:
            raise InvalidResponseError("В ответе NASA APOD не найдено ни одной валидной записи.")
        return results
