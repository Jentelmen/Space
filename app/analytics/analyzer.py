"""Модуль статистической аналитики данных SpaceMonitor на базе pandas."""

from __future__ import annotations

from typing import Any, Optional

import pandas as pd
from sqlalchemy.orm import Session

from app.config import AnalyticsConfig
from app.database.repository import SpaceRepository


def detect_iqr_outliers(
    series: pd.Series,
    *,
    multiplier: float = 1.5,
) -> dict[str, Any]:
    """Определяет статистические выбросы в числовом ряде методом межквартильного размаха (IQR)."""
    clean = pd.to_numeric(series, errors="coerce").dropna()
    if clean.empty:
        return {
            "q1": None,
            "q3": None,
            "iqr": None,
            "lower_bound": None,
            "upper_bound": None,
            "outlier_count": 0,
            "outlier_indices": [],
            "outlier_values": [],
        }

    q1 = float(clean.quantile(0.25))
    q3 = float(clean.quantile(0.75))
    iqr = q3 - q1
    lower_bound = q1 - multiplier * iqr
    upper_bound = q3 + multiplier * iqr

    mask = (clean < lower_bound) | (clean > upper_bound)
    outliers = clean[mask]

    return {
        "q1": round(q1, 4),
        "q3": round(q3, 4),
        "iqr": round(iqr, 4),
        "lower_bound": round(lower_bound, 4),
        "upper_bound": round(upper_bound, 4),
        "outlier_count": int(outliers.shape[0]),
        "outlier_indices": [
            int(idx) if isinstance(idx, (int,)) else str(idx) for idx in outliers.index.tolist()
        ],
        "outlier_values": [round(float(val), 4) for val in outliers.tolist()],
    }


def calculate_moving_average(series: pd.Series, *, window: int = 3) -> pd.Series:
    """Вычисляет скользящее среднее числового ряда с заданным окном."""
    if window < 1:
        raise ValueError("Размер окна скользящего среднего (window) должен быть >= 1.")
    if series.empty:
        return pd.Series(dtype="float64")
    numeric = pd.to_numeric(series, errors="coerce")
    return numeric.rolling(window=window, min_periods=1).mean()


def analyze_launches_by_year(
    launches_df: pd.DataFrame,
    *,
    window: int = 3,
    iqr_multiplier: float = 1.5,
    start_year: Optional[int] = None,
    end_year: Optional[int] = None,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Анализирует частоту космических запусков по годам, скользящее среднее и выбросы."""
    if launches_df.empty:
        empty_df = pd.DataFrame(columns=["year", "launch_count", "moving_average"])
        return empty_df, {
            "total_launches": 0,
            "years_covered": 0,
            "min_year": None,
            "max_year": None,
            "peak_year": None,
            "peak_count": 0,
            "mean_per_year": 0.0,
            "top_countries": {},
            "moving_average_window": window,
            "outliers": detect_iqr_outliers(pd.Series(dtype="float64"), multiplier=iqr_multiplier),
        }

    filtered = launches_df.copy()
    if start_year is not None:
        filtered = filtered[filtered["launch_year"] >= start_year]
    if end_year is not None:
        filtered = filtered[filtered["launch_year"] <= end_year]

    if filtered.empty:
        empty_df = pd.DataFrame(columns=["year", "launch_count", "moving_average"])
        return empty_df, {
            "total_launches": 0,
            "years_covered": 0,
            "min_year": None,
            "max_year": None,
            "peak_year": None,
            "peak_count": 0,
            "mean_per_year": 0.0,
            "top_countries": {},
            "moving_average_window": window,
            "outliers": detect_iqr_outliers(pd.Series(dtype="float64"), multiplier=iqr_multiplier),
        }

    yearly = (
        filtered.groupby("launch_year", as_index=False)
        .size()
        .rename(columns={"launch_year": "year", "size": "launch_count"})
        .sort_values("year")
        .reset_index(drop=True)
    )
    yearly["moving_average"] = calculate_moving_average(yearly["launch_count"], window=window)

    count_series = yearly.set_index("year")["launch_count"]
    outliers = detect_iqr_outliers(count_series, multiplier=iqr_multiplier)

    peak_row = yearly.loc[yearly["launch_count"].idxmax()]
    top_countries = {
        str(k): int(v) for k, v in filtered["country"].value_counts().head(5).items()
    }

    stats: dict[str, Any] = {
        "total_launches": int(filtered.shape[0]),
        "years_covered": int(yearly.shape[0]),
        "min_year": int(yearly["year"].min()),
        "max_year": int(yearly["year"].max()),
        "peak_year": int(peak_row["year"]),
        "peak_count": int(peak_row["launch_count"]),
        "mean_per_year": round(float(yearly["launch_count"].mean()), 2),
        "top_countries": top_countries,
        "moving_average_window": window,
        "outliers": outliers,
    }
    return yearly, stats


def analyze_asteroid_approaches(
    approaches_df: pd.DataFrame,
    *,
    iqr_multiplier: float = 1.5,
) -> dict[str, Any]:
    """Анализирует количество сближений, минимальную дистанцию до Земли и выбросы."""
    if approaches_df.empty:
        return {
            "total_approaches": 0,
            "unique_asteroids": 0,
            "hazardous_approaches": 0,
            "min_distance_km": None,
            "max_distance_km": None,
            "mean_distance_km": None,
            "median_distance_km": None,
            "closest_approach": None,
            "approaches_by_date": {},
            "distance_outliers": detect_iqr_outliers(
                pd.Series(dtype="float64"), multiplier=iqr_multiplier
            ),
        }

    df = approaches_df.copy()
    closest_idx = df["miss_distance_km"].idxmin()
    closest_row = df.loc[closest_idx]

    distance_series = df.set_index("asteroid_name")["miss_distance_km"]
    distance_outliers = detect_iqr_outliers(distance_series, multiplier=iqr_multiplier)

    by_date_series = df.groupby("close_approach_date").size().sort_index()
    approaches_by_date = {str(k): int(v) for k, v in by_date_series.items()}

    return {
        "total_approaches": int(df.shape[0]),
        "unique_asteroids": int(df["nasa_id"].nunique()),
        "hazardous_approaches": int(df["is_potentially_hazardous"].sum()),
        "min_distance_km": round(float(df["miss_distance_km"].min()), 2),
        "max_distance_km": round(float(df["miss_distance_km"].max()), 2),
        "mean_distance_km": round(float(df["miss_distance_km"].mean()), 2),
        "median_distance_km": round(float(df["miss_distance_km"].median()), 2),
        "closest_approach": {
            "asteroid_name": str(closest_row["asteroid_name"]),
            "nasa_id": str(closest_row["nasa_id"]),
            "close_approach_date": str(closest_row["close_approach_date"]),
            "miss_distance_km": round(float(closest_row["miss_distance_km"]), 2),
            "relative_velocity_km_s": round(float(closest_row["relative_velocity_km_s"]), 2),
            "is_potentially_hazardous": bool(closest_row["is_potentially_hazardous"]),
        },
        "approaches_by_date": approaches_by_date,
        "distance_outliers": distance_outliers,
    }


class SpaceAnalyzer:
    """Сервис аналитики поверх базы данных SQLite SpaceMonitor."""

    def __init__(self, session: Session, config: Optional[AnalyticsConfig] = None) -> None:
        self.repo = SpaceRepository(session)
        self.config = config or AnalyticsConfig()

    def load_launches_dataframe(
        self,
        *,
        start_year: Optional[int] = None,
        end_year: Optional[int] = None,
    ) -> pd.DataFrame:
        """Выгружает космические запуски из SQLite в pandas.DataFrame."""
        rows = self.repo.list_launches(start_year=start_year, end_year=end_year)
        if not rows:
            return pd.DataFrame(
                columns=["id", "mission_name", "launch_date", "launch_year", "country", "rocket"]
            )
        return pd.DataFrame(
            [
                {
                    "id": r.id,
                    "mission_name": r.mission_name,
                    "launch_date": r.launch_date.isoformat() if r.launch_date else None,
                    "launch_year": r.launch_year,
                    "country": r.country,
                    "rocket": r.rocket,
                }
                for r in rows
            ]
        )

    def load_approaches_dataframe(self) -> pd.DataFrame:
        """Выгружает сближения астероидов (с атрибутами астероида) в pandas.DataFrame."""
        rows = self.repo.list_approaches()
        if not rows:
            return pd.DataFrame(
                columns=[
                    "id",
                    "asteroid_id",
                    "nasa_id",
                    "asteroid_name",
                    "is_potentially_hazardous",
                    "diameter_max_km",
                    "close_approach_date",
                    "relative_velocity_km_s",
                    "miss_distance_km",
                    "miss_distance_lunar",
                    "orbiting_body",
                ]
            )
        return pd.DataFrame(
            [
                {
                    "id": ap.id,
                    "asteroid_id": ap.asteroid_id,
                    "nasa_id": ap.asteroid.nasa_id,
                    "asteroid_name": ap.asteroid.name,
                    "is_potentially_hazardous": ap.asteroid.is_potentially_hazardous,
                    "diameter_max_km": ap.asteroid.diameter_max_km,
                    "close_approach_date": ap.close_approach_date.isoformat(),
                    "relative_velocity_km_s": ap.relative_velocity_km_s,
                    "miss_distance_km": ap.miss_distance_km,
                    "miss_distance_lunar": ap.miss_distance_lunar,
                    "orbiting_body": ap.orbiting_body,
                }
                for ap in rows
            ]
        )

    def build_summary(
        self,
        *,
        window: Optional[int] = None,
        iqr_multiplier: Optional[float] = None,
        start_year: Optional[int] = None,
        end_year: Optional[int] = None,
    ) -> dict[str, Any]:
        """Формирует полную аналитическую сводку по запускам и астероидам."""
        ma_window = window if window is not None else self.config.moving_average_window
        iqr_k = iqr_multiplier if iqr_multiplier is not None else self.config.iqr_multiplier

        launches_df = self.load_launches_dataframe(start_year=start_year, end_year=end_year)
        approaches_df = self.load_approaches_dataframe()

        yearly_df, launches_stats = analyze_launches_by_year(
            launches_df,
            window=ma_window,
            iqr_multiplier=iqr_k,
            start_year=start_year,
            end_year=end_year,
        )
        approaches_stats = analyze_asteroid_approaches(approaches_df, iqr_multiplier=iqr_k)

        yearly_records = [
            {
                "year": int(row["year"]),
                "launch_count": int(row["launch_count"]),
                "moving_average": round(float(row["moving_average"]), 2),
            }
            for _, row in yearly_df.iterrows()
        ]

        return {
            "launches": launches_stats,
            "launches_by_year": yearly_records,
            "approaches": approaches_stats,
            "table_counts": self.repo.get_table_counts(),
        }

    @staticmethod
    def format_summary_text(summary: dict[str, Any]) -> str:
        """Форматирует аналитическую сводку в читаемый текстовый отчёт для консоли."""
        launches = summary["launches"]
        approaches = summary["approaches"]
        lines = [
            "================ АНАЛИТИЧЕСКАЯ СВОДКА SPACEMONITOR ================",
            "",
            "[1] Космические запуски:",
            f"  Всего запусков в выборке: {launches['total_launches']}",
            f"  Охвачено лет: {launches['years_covered']} "
            f"({launches['min_year']} - {launches['max_year']})"
            if launches["years_covered"]
            else "  Охвачено лет: 0",
            f"  Среднее число запусков в год: {launches['mean_per_year']}",
            f"  Пиковый год: {launches['peak_year']} ({launches['peak_count']} запусков)"
            if launches["peak_year"] is not None
            else "  Пиковый год: нет данных",
            f"  Окно скользящего среднего: {launches['moving_average_window']} г.",
            f"  Выбросы по годам (IQR): {launches['outliers']['outlier_count']} "
            f"(границы: {launches['outliers']['lower_bound']} .. {launches['outliers']['upper_bound']})",
        ]
        if launches["top_countries"]:
            top_str = ", ".join(f"{k}: {v}" for k, v in launches["top_countries"].items())
            lines.append(f"  Топ стран/операторов: {top_str}")

        lines.extend(
            [
                "",
                "[2] Сближения околоземных астероидов:",
                f"  Всего сближений: {approaches['total_approaches']}",
                f"  Уникальных астероидов: {approaches['unique_asteroids']}",
                f"  Потенциально опасных сближений: {approaches['hazardous_approaches']}",
            ]
        )

        closest = approaches["closest_approach"]
        if closest is not None:
            lines.extend(
                [
                    f"  Минимальное расстояние до Земли: {approaches['min_distance_km']:,.2f} км",
                    f"  Среднее / медианное расстояние: {approaches['mean_distance_km']:,.2f} / "
                    f"{approaches['median_distance_km']:,.2f} км",
                    f"  Ближайший объект: {closest['asteroid_name']} (NASA ID: {closest['nasa_id']}), "
                    f"дата: {closest['close_approach_date']}, скорость: {closest['relative_velocity_km_s']} км/с",
                    f"  Выбросы по расстоянию (IQR): {approaches['distance_outliers']['outlier_count']}",
                ]
            )
        else:
            lines.append("  Данные о сближениях отсутствуют.")

        lines.append("===================================================================")
        return "\n".join(lines)
