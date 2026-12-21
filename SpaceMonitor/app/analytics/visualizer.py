"""Построение аналитических графиков matplotlib и сохранение в reports/."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

import matplotlib

# Используем headless-бэкенд Agg для работы без GUI (CLI, Docker, pytest)
matplotlib.use("Agg")

import matplotlib.pyplot as plt
import pandas as pd

from app.analytics.analyzer import SpaceAnalyzer, analyze_launches_by_year
from app.logging_config import get_logger

logger = get_logger("analytics.visualizer")


class SpaceVisualizer:
    """Генератор трёх обязательных графиков SpaceMonitor в формате PNG."""

    def __init__(self, reports_dir: Path) -> None:
        self.reports_dir = reports_dir
        self.reports_dir.mkdir(parents=True, exist_ok=True)

    def plot_launches_by_year(
        self,
        yearly_df: pd.DataFrame,
        *,
        filename: str = "launches_by_year.png",
    ) -> Path:
        """Строит столбчатую диаграмму частоты космических запусков по годам."""
        output_path = self.reports_dir / filename
        fig, ax = plt.subplots(figsize=(12, 6), dpi=130)

        if yearly_df.empty:
            ax.text(
                0.5,
                0.5,
                "Нет данных о космических запусках",
                ha="center",
                va="center",
                fontsize=13,
            )
            ax.set_axis_off()
        else:
            years = yearly_df["year"].astype(int).tolist()
            counts = yearly_df["launch_count"].astype(int).tolist()
            ax.bar(years, counts, color="#2E86AB", edgecolor="#1B4F72", width=0.75)
            ax.set_title("Частота космических запусков по годам", fontsize=14, fontweight="bold")
            ax.set_xlabel("Год запуска", fontsize=11)
            ax.set_ylabel("Количество запусков", fontsize=11)
            ax.grid(axis="y", linestyle="--", alpha=0.5)
            if len(years) <= 25:
                ax.set_xticks(years)
                ax.tick_params(axis="x", rotation=45)

        fig.tight_layout()
        fig.savefig(output_path)
        plt.close(fig)
        logger.info("Сохранён график запусков по годам: %s", output_path)
        return output_path

    def plot_asteroid_distances(
        self,
        approaches_df: pd.DataFrame,
        *,
        filename: str = "asteroid_distances.png",
    ) -> Path:
        """Строит график расстояний астероидов до Земли с выделением опасных объектов."""
        output_path = self.reports_dir / filename
        fig, ax = plt.subplots(figsize=(12, 6), dpi=130)

        if approaches_df.empty:
            ax.text(
                0.5,
                0.5,
                "Нет данных о сближениях астероидов",
                ha="center",
                va="center",
                fontsize=13,
            )
            ax.set_axis_off()
        else:
            df = approaches_df.sort_values("close_approach_date").reset_index(drop=True)
            x_positions = list(range(len(df)))
            distances_mln_km = df["miss_distance_km"] / 1_000_000.0
            hazardous = df["is_potentially_hazardous"].astype(bool)

            safe_mask = ~hazardous
            if safe_mask.any():
                ax.scatter(
                    [x_positions[i] for i in df.index[safe_mask]],
                    distances_mln_km[safe_mask],
                    c="#1F77B4",
                    s=70,
                    alpha=0.85,
                    label="Безопасные астероиды",
                )
            if hazardous.any():
                ax.scatter(
                    [x_positions[i] for i in df.index[hazardous]],
                    distances_mln_km[hazardous],
                    c="#D62728",
                    marker="^",
                    s=95,
                    alpha=0.9,
                    label="Потенциально опасные (PHA)",
                )

            min_idx = int(distances_mln_km.idxmin())
            min_dist = float(distances_mln_km.iloc[min_idx])
            min_name = str(df.iloc[min_idx]["asteroid_name"])
            x_offset = 18 if min_idx < len(df) / 2 else -120
            ax.annotate(
                f"Мин: {min_name}\n({min_dist:.2f} млн км)",
                xy=(min_idx, min_dist),
                xytext=(x_offset, 24),
                textcoords="offset points",
                arrowprops={"arrowstyle": "->", "color": "#333333"},
                fontsize=8.5,
                bbox={"boxstyle": "round,pad=0.3", "fc": "#FFF9C4", "ec": "#FBC02D", "alpha": 0.92},
            )

            ax.set_title("Расстояния сближения астероидов с Землёй", fontsize=14, fontweight="bold")
            ax.set_xlabel("События сближения (упорядочены по дате)", fontsize=11)
            ax.set_ylabel("Дистанция пролёта (млн км)", fontsize=11)
            ax.grid(True, linestyle="--", alpha=0.5)
            ax.legend(loc="upper right")

            if len(df) <= 20:
                labels = [
                    f"{row['asteroid_name'][:14]}\n{row['close_approach_date']}"
                    for _, row in df.iterrows()
                ]
                ax.set_xticks(x_positions)
                ax.set_xticklabels(labels, rotation=45, ha="right", fontsize=8)

        fig.tight_layout()
        fig.savefig(output_path)
        plt.close(fig)
        logger.info("Сохранён график расстояний астероидов: %s", output_path)
        return output_path

    def plot_launches_moving_average(
        self,
        yearly_df: pd.DataFrame,
        *,
        window: int = 3,
        filename: str = "launches_moving_average.png",
    ) -> Path:
        """Строит линейный график скользящего среднего количества запусков по годам."""
        output_path = self.reports_dir / filename
        fig, ax = plt.subplots(figsize=(12, 6), dpi=130)

        if yearly_df.empty:
            ax.text(
                0.5,
                0.5,
                "Нет данных для расчёта скользящего среднего",
                ha="center",
                va="center",
                fontsize=13,
            )
            ax.set_axis_off()
        else:
            years = yearly_df["year"].astype(int).tolist()
            counts = yearly_df["launch_count"].astype(float).tolist()
            moving_avg = yearly_df["moving_average"].astype(float).tolist()

            ax.plot(
                years,
                counts,
                color="#A0C4DF",
                linestyle="--",
                marker="o",
                markersize=4,
                label="Фактическое число запусков",
            )
            ax.plot(
                years,
                moving_avg,
                color="#E63946",
                linewidth=2.5,
                marker="s",
                markersize=5,
                label=f"Скользящее среднее (окно = {window})",
            )
            ax.set_title(
                f"Динамика и скользящее среднее космических запусков (окно {window})",
                fontsize=14,
                fontweight="bold",
            )
            ax.set_xlabel("Год", fontsize=11)
            ax.set_ylabel("Количество запусков", fontsize=11)
            ax.grid(True, linestyle="--", alpha=0.5)
            ax.legend(loc="upper left")

        fig.tight_layout()
        fig.savefig(output_path)
        plt.close(fig)
        logger.info("Сохранён график скользящего среднего запусков: %s", output_path)
        return output_path

    def generate_all_reports(
        self,
        analyzer: SpaceAnalyzer,
        *,
        window: Optional[int] = None,
        start_year: Optional[int] = None,
        end_year: Optional[int] = None,
    ) -> dict[str, Path]:
        """Строит все три аналитических графика и возвращает словарь путей к файлам."""
        ma_window = window if window is not None else analyzer.config.moving_average_window
        launches_df = analyzer.load_launches_dataframe(start_year=start_year, end_year=end_year)
        approaches_df = analyzer.load_approaches_dataframe()
        yearly_df, _ = analyze_launches_by_year(
            launches_df,
            window=ma_window,
            start_year=start_year,
            end_year=end_year,
        )

        return {
            "launches_by_year": self.plot_launches_by_year(yearly_df),
            "asteroid_distances": self.plot_asteroid_distances(approaches_df),
            "launches_moving_average": self.plot_launches_moving_average(
                yearly_df, window=ma_window
            ),
        }
