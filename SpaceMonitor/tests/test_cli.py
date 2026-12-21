"""Интеграционные тесты всех CLI-команд SpaceMonitor (argparse)."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

from app.cli.commands import run_cli
from app.services.collector import SourceUpdateResult


def test_cli_add_asteroid_and_list_asteroids(tmp_path: Path, capsys) -> None:
    """Проверяет команды add-asteroid и asteroids."""
    db_url = f"sqlite:///{(tmp_path / 'cli.db').as_posix()}"

    rc_add = run_cli(
        [
            "--quiet",
            "--db-url",
            db_url,
            "add-asteroid",
            "--nasa-id",
            "99942",
            "--name",
            "99942 Apophis",
            "--diameter-min",
            "0.31",
            "--diameter-max",
            "0.37",
            "--hazardous",
            "--approach-date",
            "2029-04-13",
            "--distance-km",
            "38012.0",
            "--velocity-km-s",
            "7.42",
        ]
    )
    assert rc_add == 0
    out_add = capsys.readouterr().out
    assert "99942 Apophis" in out_add
    assert "Добавлено сближение" in out_add

    rc_list = run_cli(["--quiet", "--db-url", db_url, "asteroids", "--hazardous"])
    assert rc_list == 0
    out_list = capsys.readouterr().out
    assert "99942" in out_list
    assert "ДА" in out_list


def test_cli_update_command_with_mocked_collector(tmp_path: Path, capsys) -> None:
    """Проверяет команду update без реальных сетевых вызовов."""
    db_url = f"sqlite:///{(tmp_path / 'cli_upd.db').as_posix()}"
    fake_results = [
        SourceUpdateResult("nasa_neows", "success", 10, 8),
        SourceUpdateResult("nasa_apod", "success", 1, 1),
        SourceUpdateResult("wikipedia_launches", "failed", 0, 0, "Timeout"),
    ]

    with patch("app.cli.commands.DataCollectorService.update_all", return_value=fake_results):
        rc = run_cli(["--quiet", "--db-url", db_url, "update", "--no-cache"])

    assert rc == 0
    output = capsys.readouterr().out
    assert "[OK]" in output
    assert "[ERROR]" in output
    assert "wikipedia_launches" in output


def test_cli_launches_analyze_report_export_notify_and_apod(
    populated_db_manager,
    tmp_path: Path,
    capsys,
) -> None:
    """Проверяет независимую работу команд launches, analyze, report, export, notify и apod."""
    db_url = populated_db_manager.database_url
    summary_json = tmp_path / "summary.json"
    reports_dir = tmp_path / "charts"
    export_csv = tmp_path / "exports" / "approaches.csv"
    export_json = tmp_path / "exports" / "launches.json"

    # launches
    assert run_cli(["--quiet", "--db-url", db_url, "launches", "--year", "2024", "--limit", "5"]) == 0
    assert "Mission-2024" in capsys.readouterr().out

    # analyze
    assert (
        run_cli(
            [
                "--quiet",
                "--db-url",
                db_url,
                "analyze",
                "--window",
                "3",
                "--output-json",
                str(summary_json),
            ]
        )
        == 0
    )
    assert summary_json.exists()
    parsed_summary = json.loads(summary_json.read_text(encoding="utf-8"))
    assert parsed_summary["approaches"]["total_approaches"] == 5

    # report
    assert (
        run_cli(["--quiet", "--db-url", db_url, "report", "--output-dir", str(reports_dir)]) == 0
    )
    assert (reports_dir / "launches_by_year.png").exists()
    assert (reports_dir / "asteroid_distances.png").exists()
    assert (reports_dir / "launches_moving_average.png").exists()

    # export CSV & JSON
    assert (
        run_cli(
            [
                "--quiet",
                "--db-url",
                db_url,
                "export",
                "--entity",
                "approaches",
                "--format",
                "csv",
                "--output",
                str(export_csv),
            ]
        )
        == 0
    )
    assert export_csv.exists()

    assert (
        run_cli(
            [
                "--quiet",
                "--db-url",
                db_url,
                "export",
                "--entity",
                "launches",
                "--format",
                "json",
                "--output",
                str(export_json),
            ]
        )
        == 0
    )
    assert export_json.exists()

    # notify (dry-run)
    capsys.readouterr()
    assert (
        run_cli(
            [
                "--quiet",
                "--db-url",
                db_url,
                "notify",
                "--max-distance-km",
                "5000000",
                "--only-hazardous",
                "--dry-run",
            ]
        )
        == 0
    )
    out_notify = capsys.readouterr().out
    assert "Apophis-Test" in out_notify
    assert "--dry-run" in out_notify

    # apod
    assert run_cli(["--quiet", "--db-url", db_url, "apod", "--limit", "3"]) == 0
    assert "Test Nebula" in capsys.readouterr().out
