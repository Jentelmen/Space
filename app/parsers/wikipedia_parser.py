"""HTML-парсер истории космических запусков со страницы Wikipedia (BeautifulSoup4)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from typing import Optional

from bs4 import BeautifulSoup, Tag

from app.config import WikipediaSourceConfig
from app.logging_config import get_logger
from app.parsers.http_client import InvalidResponseError, ResilientHttpClient

logger = get_logger("parsers.wikipedia")

CITATION_RE = re.compile(r"\[[^\]]*\]")
WHITESPACE_RE = re.compile(r"\s+")
YEAR_RE = re.compile(r"\b(19[4-9]\d|20\d{2})\b")

DATE_PATTERNS: tuple[str, ...] = (
    "%d %B %Y",
    "%B %d, %Y",
    "%d %b %Y",
    "%b %d, %Y",
    "%Y-%m-%d",
    "%d.%m.%Y",
)

COUNTRY_HINTS: tuple[tuple[str, str], ...] = (
    ("Soviet Union", "Soviet Union"),
    ("USSR", "Soviet Union"),
    ("Russia", "Russia"),
    ("United States", "United States"),
    ("USA", "United States"),
    ("NASA", "United States"),
    ("SpaceX", "United States"),
    ("China", "China"),
    ("CNSA", "China"),
    ("ESA", "ESA"),
    ("European Space Agency", "ESA"),
    ("Japan", "Japan"),
    ("JAXA", "Japan"),
    ("India", "India"),
    ("ISRO", "India"),
    ("France", "France"),
    ("Germany", "Germany"),
    ("United Kingdom", "United Kingdom"),
    ("Israel", "Israel"),
    ("Iran", "Iran"),
    ("South Korea", "South Korea"),
    ("North Korea", "North Korea"),
    ("United Arab Emirates", "United Arab Emirates"),
    ("Italy", "Italy"),
    ("Canada", "Canada"),
)


@dataclass(frozen=True)
class ParsedLaunch:
    """Структура данных о космическом запуске, извлечённая из HTML Wikipedia."""

    mission_name: str
    launch_year: int
    country: str = "Unknown"
    launch_date: Optional[date] = None
    rocket: Optional[str] = None
    launch_site: Optional[str] = None
    outcome: Optional[str] = None
    notes: Optional[str] = None


def clean_text(raw: str) -> str:
    """Удаляет сноски Wikipedia ([1], [a]), неразрывные пробелы и лишние переводы строк."""
    cleaned = CITATION_RE.sub("", raw.replace("\xa0", " "))
    return WHITESPACE_RE.sub(" ", cleaned).strip()


def parse_launch_date(raw_date: str) -> tuple[Optional[date], Optional[int]]:
    """Извлекает точную дату запуска (если доступна) и год запуска из текстового поля."""
    text = clean_text(raw_date)
    if not text:
        return None, None

    # Пробуем выделить стандартные форматы даты (например, "4 October 1957" или "1969-07-16")
    date_candidate_match = re.search(
        r"(\d{1,2}\s+[A-Za-z]+\s+\d{4}|[A-Za-z]+\s+\d{1,2},\s*\d{4}|\d{4}-\d{2}-\d{2}|\d{2}\.\d{2}\.\d{4})",
        text,
    )
    if date_candidate_match:
        candidate = date_candidate_match.group(1)
        for fmt in DATE_PATTERNS:
            try:
                dt = datetime.strptime(candidate, fmt).date()
                if 1940 <= dt.year <= 2100:
                    return dt, dt.year
            except ValueError:
                continue

    year_match = YEAR_RE.search(text)
    if year_match:
        return None, int(year_match.group(1))
    return None, None


def infer_country(raw_country: str, fallback_text: str = "") -> str:
    """Нормализует название страны/агентства из столбца или текста описания."""
    cleaned = clean_text(raw_country)
    if cleaned and cleaned not in {"-", "—", "N/A", "?"}:
        return cleaned[:128]
    for pattern, canonical in COUNTRY_HINTS:
        if re.search(rf"\b{re.escape(pattern)}\b", fallback_text, flags=re.IGNORECASE):
            return canonical
    return "Unknown"


class WikipediaLaunchParser:
    """Парсер страницы Wikipedia Timeline_of_spaceflight на базе BeautifulSoup4."""

    def __init__(self, config: WikipediaSourceConfig, http_client: ResilientHttpClient) -> None:
        self.config = config
        self.http_client = http_client

    def fetch_launches(
        self,
        *,
        use_cache: bool = True,
        limit: Optional[int] = None,
    ) -> list[ParsedLaunch]:
        """Загружает HTML-страницу Wikipedia и извлекает список космических запусков."""
        html = self.http_client.get_text(self.config.launches_url, use_cache=use_cache)
        launches = self.parse_html(html, limit=limit)
        logger.info("Wikipedia: извлечено %d записей о космических запусках", len(launches))
        return launches

    def parse_html(self, html: str, *, limit: Optional[int] = None) -> list[ParsedLaunch]:
        """Извлекает запуски из HTML-таблиц Wikipedia (wikitable), учитывая rowspan."""
        if not html or "<" not in html:
            raise InvalidResponseError("Получен некорректный HTML от Wikipedia.")

        soup = BeautifulSoup(html, "html.parser")
        tables = soup.find_all("table", class_=lambda cls: cls and "wikitable" in cls)
        if not tables:
            tables = soup.find_all("table")

        seen_keys: set[tuple[str, int, str]] = set()
        results: list[ParsedLaunch] = []

        for table in tables:
            table_launches = self._parse_table(table)
            for launch in table_launches:
                key = (launch.mission_name.lower(), launch.launch_year, launch.country.lower())
                if key in seen_keys:
                    continue
                seen_keys.add(key)
                results.append(launch)
                if limit is not None and len(results) >= limit:
                    return results

        if not results:
            raise InvalidResponseError(
                "В HTML-странице Wikipedia не найдено таблиц с данными о космических запусках."
            )
        return results

    def _parse_table(self, table: Tag) -> list[ParsedLaunch]:
        """Разбирает отдельную HTML-таблицу Wikipedia с поддержкой rowspan/colspan."""
        rows = table.find_all("tr")
        if len(rows) < 2:
            return []

        header_cells = rows[0].find_all(["th", "td"])
        headers = [clean_text(cell.get_text(" ", strip=True)).lower() for cell in header_cells]
        col_map = self._map_columns(headers)
        if "date" not in col_map or "mission" not in col_map:
            return []

        # Поддержка rowspan: храним остаточные значения для каждого столбца
        active_rowspans: dict[int, tuple[str, int]] = {}
        launches: list[ParsedLaunch] = []

        for row in rows[1:]:
            raw_cells = row.find_all(["td", "th"])
            if not raw_cells:
                continue

            expanded: list[str] = []
            cell_iter = iter(raw_cells)
            col_idx = 0
            total_cols = max(len(headers), len(raw_cells))

            while col_idx < total_cols or col_idx in active_rowspans:
                if col_idx in active_rowspans:
                    val, remaining = active_rowspans[col_idx]
                    expanded.append(val)
                    if remaining <= 1:
                        del active_rowspans[col_idx]
                    else:
                        active_rowspans[col_idx] = (val, remaining - 1)
                    col_idx += 1
                    continue

                cell = next(cell_iter, None)
                if cell is None:
                    break
                text = clean_text(cell.get_text(" ", strip=True))
                rowspan = self._parse_span(cell.get("rowspan"))
                colspan = self._parse_span(cell.get("colspan"))

                for offset in range(colspan):
                    target_col = col_idx + offset
                    expanded.append(text)
                    if rowspan > 1:
                        active_rowspans[target_col] = (text, rowspan - 1)
                col_idx += colspan

            launch = self._build_launch_from_row(expanded, col_map)
            if launch is not None:
                launches.append(launch)

        return launches

    @staticmethod
    def _parse_span(value: object) -> int:
        """Безопасно извлекает целое значение атрибута rowspan/colspan."""
        if value is None:
            return 1
        match = re.search(r"\d+", str(value))
        return max(1, int(match.group(0))) if match else 1

    @staticmethod
    def _map_columns(headers: list[str]) -> dict[str, int]:
        """Сопоставляет заголовки столбцов таблицы с логическими полями запуска."""
        col_map: dict[str, int] = {}
        for idx, title in enumerate(headers):
            if "date" in title or "year" in title:
                col_map.setdefault("date", idx)
            elif any(
                kw in title
                for kw in ("mission", "spacecraft", "event", "achievement", "first", "payload", "name")
            ):
                if "mission" not in col_map:
                    col_map["mission"] = idx
                elif "notes" not in col_map:
                    col_map["notes"] = idx
            elif any(kw in title for kw in ("country", "nation", "operator", "agency", "origin")):
                col_map.setdefault("country", idx)
            elif any(kw in title for kw in ("rocket", "vehicle", "launcher", "carrier")):
                col_map.setdefault("rocket", idx)
            elif any(kw in title for kw in ("site", "pad", "spaceport", "cosmodrome")):
                col_map.setdefault("launch_site", idx)
            elif any(kw in title for kw in ("outcome", "status", "result")):
                col_map.setdefault("outcome", idx)
            elif any(kw in title for kw in ("note", "remark", "description", "detail")):
                col_map.setdefault("notes", idx)
        return col_map

    @staticmethod
    def _build_launch_from_row(
        cells: list[str],
        col_map: dict[str, int],
    ) -> Optional[ParsedLaunch]:
        """Создаёт ParsedLaunch из одной развёрнутой строки HTML-таблицы."""
        def get_col(name: str) -> str:
            idx = col_map.get(name)
            if idx is None or idx >= len(cells):
                return ""
            return cells[idx]

        raw_date = get_col("date")
        mission = get_col("mission")
        if not raw_date or not mission:
            return None

        parsed_date, launch_year = parse_launch_date(raw_date)
        if launch_year is None:
            return None

        raw_country = get_col("country")
        notes = get_col("notes") or None
        country = infer_country(raw_country, fallback_text=f"{mission} {notes or ''}")

        return ParsedLaunch(
            mission_name=mission[:255],
            launch_year=launch_year,
            country=country,
            launch_date=parsed_date,
            rocket=get_col("rocket")[:255] or None,
            launch_site=get_col("launch_site")[:255] or None,
            outcome=get_col("outcome")[:128] or None,
            notes=notes,
        )
