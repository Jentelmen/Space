"""Тесты аналитического модуля (pandas) и генерации графиков (matplotlib)."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from app.analytics.analyzer import (
    SpaceAnalyzer,
    calculate_moving_average,
    detect_iqr_outliers,
)
from app.analytics.visualizer import SpaceVisualizer
from app.database.connection import DatabaseManager


def test_detect_iqr_outliers_identifies_extreme_values() -> None:
    """Проверяет выявление статистических выбросов методом IQR."""
    series = pd.Series([10, 11, 12, 13, 12, 11, 100], index=[2018, 2019, 2020, 2021, 2022, 2023, 2024])
    result = detect_iqr_outliers(series, multiplier=1.5)

    assert result["outlier_count"] == 1
    assert result["outlier_values"] == [100.0]
    assert result["outlier_indices"] == [2024]
    assert result["iqr"] > 0


def test_calculate_moving_average_computes_expected_window() -> None:
    """Проверяет расчёт скользящего среднего и валидацию размера окна."""
    series = pd.Series([2.0, 4.0, 6.0, 8.0, 10.0])
    ma = calculate_moving_average(series, window=3)

    assert ma.tolist() == pytest.approx([2.0, 3.0, 4.0, 6.0, 8.0])

    with pytest.raises(ValueError):
        calculate_moving_average(series, window=0)


def test_space_analyzer_builds_full_summary(populated_db_manager: DatabaseManager) -> None:
    """Проверяет аналитическую сводку: запуски по годам, сближения, мин. дистанция и выбросы."""
    with populated_db_manager.session_scope() as session:
        analyzer = SpaceAnalyzer(session)
        summary = analyzer.build_summary(window=3)
        report_text = analyzer.format_summary_text(summary)

    assert summary["launches"]["total_launches"] == 42
    assert summary["launches"]["peak_year"] == 2024
    assert summary["launches"]["peak_count"] == 25
    assert summary["launches"]["outliers"]["outlier_count"] >= 1

    assert summary["approaches"]["total_approaches"] == 5
    assert summary["approaches"]["hazardous_approaches"] == 2
    assert summary["approaches"]["min_distance_km"] == pytest.approx(380_000.0)
    assert summary["approaches"]["closest_approach"]["asteroid_name"] == "Apophis-Test"
    assert summary["approaches"]["distance_outliers"]["outlier_count"] >= 1

    assert "АНАЛИТИЧЕСКАЯ СВОДКА SPACEMONITOR" in report_text
    assert "Apophis-Test" in report_text


def test_space_visualizer_generates_three_png_charts(
    populated_db_manager: DatabaseManager,
    tmp_path: Path,
) -> None:
    """Проверяет построение и сохранение трёх отдельных графиков в каталог reports/."""
    reports_dir = tmp_path / "reports"
    with populated_db_manager.session_scope() as session:
        analyzer = SpaceAnalyzer(session)
        visualizer = SpaceVisualizer(reports_dir)
        paths = visualizer.generate_all_reports(analyzer, window=3)

    assert set(paths.keys()) == {
        "launches_by_year",
        "asteroid_distances",
        "launches_moving_average",
    }
    for chart_path in paths.values():
        assert chart_path.exists()
        assert chart_path.suffix == ".png"
        assert chart_path.stat().st_size > 1000
