"""Интерфейс командной строки (CLI) SpaceMonitor на базе argparse."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Optional, Sequence

from app.analytics.analyzer import SpaceAnalyzer
from app.analytics.visualizer import SpaceVisualizer
from app.config import AppConfig, load_config
from app.database.connection import DatabaseManager
from app.database.repository import SpaceRepository
from app.logging_config import get_logger, setup_logging
from app.services.collector import ALL_SOURCES, DataCollectorService
from app.services.exporter import SUPPORTED_ENTITIES, DataExporterService
from app.services.notifier import NotificationCriteria, TelegramNotifier
from app.services.scheduler import SpaceMonitorScheduler

logger = get_logger("cli")


def parse_iso_date_arg(value: str) -> date:
    """Валидатор аргумента даты формата YYYY-MM-DD для argparse."""
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            f"Некорректный формат даты '{value}'. Ожидается YYYY-MM-DD."
        ) from exc


def build_parser() -> argparse.ArgumentParser:
    """Создаёт корневой парсер аргументов CLI со всеми подкомандами."""
    parser = argparse.ArgumentParser(
        prog="spacemonitor",
        description="SpaceMonitor — сервис мониторинга, анализа и визуализации космических данных.",
    )
    parser.add_argument(
        "--config",
        type=str,
        default=None,
        help="Путь к файлу конфигурации config.yaml.",
    )
    parser.add_argument(
        "--db-url",
        type=str,
        default=None,
        help="Переопределить URL базы данных SQLite (например, sqlite:///data/custom.db).",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="Отключить вывод логов в консоль (логи продолжают писаться в файл).",
    )

    subparsers = parser.add_subparsers(dest="command", required=True, metavar="<command>")

    # 1. add-asteroid
    p_add = subparsers.add_parser(
        "add-asteroid",
        help="Добавить астероид вручную (опционально с данными о сближении).",
    )
    p_add.add_argument("--nasa-id", required=True, help="Уникальный идентификатор астероида.")
    p_add.add_argument("--name", required=True, help="Название астероида.")
    p_add.add_argument("--magnitude", type=float, default=None, help="Абсолютная звёздная величина H.")
    p_add.add_argument("--diameter-min", type=float, default=None, help="Мин. диаметр (км).")
    p_add.add_argument("--diameter-max", type=float, default=None, help="Макс. диаметр (км).")
    p_add.add_argument(
        "--hazardous",
        action="store_true",
        help="Отметить астероид как потенциально опасный (PHA).",
    )
    p_add.add_argument("--jpl-url", type=str, default=None, help="Ссылка на NASA JPL.")
    p_add.add_argument(
        "--approach-date",
        type=parse_iso_date_arg,
        default=None,
        help="Дата сближения (YYYY-MM-DD).",
    )
    p_add.add_argument("--distance-km", type=float, default=None, help="Дистанция сближения (км).")
    p_add.add_argument(
        "--velocity-km-s",
        type=float,
        default=None,
        help="Относительная скорость (км/с).",
    )
    p_add.add_argument(
        "--orbiting-body",
        type=str,
        default="Earth",
        help="Небесное тело сближения (по умолчанию Earth).",
    )

    # 2. update
    p_upd = subparsers.add_parser(
        "update",
        help="Обновить данные из всех внешних источников (NASA NeoWs, NASA APOD, Wikipedia).",
    )
    p_upd.add_argument(
        "--start-date",
        type=parse_iso_date_arg,
        default=None,
        help="Начальная дата выборки NASA (YYYY-MM-DD).",
    )
    p_upd.add_argument(
        "--end-date",
        type=parse_iso_date_arg,
        default=None,
        help="Конечная дата выборки NASA (YYYY-MM-DD).",
    )
    p_upd.add_argument(
        "--sources",
        nargs="+",
        choices=ALL_SOURCES,
        default=None,
        help="Ограничить обновление конкретными источниками.",
    )
    p_upd.add_argument(
        "--no-cache",
        action="store_true",
        help="Игнорировать файловый кэш и выполнить свежие HTTP-запросы.",
    )

    # 3. asteroids
    p_ast = subparsers.add_parser("asteroids", help="Просмотреть астероиды из базы данных.")
    p_ast.add_argument(
        "--hazardous",
        action="store_true",
        help="Показать только потенциально опасные астероиды.",
    )
    p_ast.add_argument(
        "--min-diameter",
        type=float,
        default=None,
        help="Минимальный максимальный диаметр астероида (км).",
    )
    p_ast.add_argument("--limit", type=int, default=20, help="Максимальное число строк (по умолчанию 20).")

    # 4. launches
    p_lch = subparsers.add_parser("launches", help="Просмотреть космические запуски из базы данных.")
    p_lch.add_argument("--year", type=int, default=None, help="Фильтр по конкретному году.")
    p_lch.add_argument("--start-year", type=int, default=None, help="Начальный год.")
    p_lch.add_argument("--end-year", type=int, default=None, help="Конечный год.")
    p_lch.add_argument("--country", type=str, default=None, help="Фильтр по стране/оператору.")
    p_lch.add_argument("--limit", type=int, default=25, help="Максимальное число строк (по умолчанию 25).")

    # 5. analyze
    p_anl = subparsers.add_parser("analyze", help="Запустить статистическую аналитику данных.")
    p_anl.add_argument("--window", type=int, default=None, help="Окно скользящего среднего (годы).")
    p_anl.add_argument(
        "--iqr-multiplier",
        type=float,
        default=None,
        help="Коэффициент IQR для поиска выбросов (по умолчанию 1.5).",
    )
    p_anl.add_argument("--start-year", type=int, default=None, help="Начальный год анализа запусков.")
    p_anl.add_argument("--end-year", type=int, default=None, help="Конечный год анализа запусков.")
    p_anl.add_argument(
        "--output-json",
        type=str,
        default=None,
        help="Путь к JSON-файлу для сохранения аналитической сводки.",
    )

    # 6. report
    p_rep = subparsers.add_parser("report", help="Построить 3 аналитических графика в папку reports/.")
    p_rep.add_argument(
        "--output-dir",
        type=str,
        default=None,
        help="Каталог для сохранения графиков (по умолчанию из config.yaml).",
    )
    p_rep.add_argument("--window", type=int, default=None, help="Окно скользящего среднего.")
    p_rep.add_argument("--start-year", type=int, default=None, help="Начальный год.")
    p_rep.add_argument("--end-year", type=int, default=None, help="Конечный год.")

    # 7. export
    p_exp = subparsers.add_parser("export", help="Экспортировать данные в CSV или JSON.")
    p_exp.add_argument(
        "--entity",
        choices=(*SUPPORTED_ENTITIES, "all"),
        default="asteroids",
        help="Сущность для экспорта (asteroids, approaches, launches, apod, all).",
    )
    p_exp.add_argument(
        "--format",
        dest="file_format",
        choices=("csv", "json"),
        default="csv",
        help="Формат экспорта: csv или json.",
    )
    p_exp.add_argument(
        "--output",
        type=str,
        default=None,
        help="Путь к выходному файлу (или каталогу при --entity all).",
    )
    p_exp.add_argument("--start-date", type=parse_iso_date_arg, default=None, help="Начальная дата.")
    p_exp.add_argument("--end-date", type=parse_iso_date_arg, default=None, help="Конечная дата.")
    p_exp.add_argument("--start-year", type=int, default=None, help="Начальный год запусков.")
    p_exp.add_argument("--end-year", type=int, default=None, help="Конечный год запусков.")

    # 8. notify
    p_not = subparsers.add_parser(
        "notify",
        help="Проверить сближения астероидов по порогам и отправить уведомления.",
    )
    p_not.add_argument(
        "--max-distance-km",
        type=float,
        default=None,
        help="Максимальное расстояние до Земли (км) для срабатывания уведомления.",
    )
    p_not.add_argument(
        "--min-diameter-km",
        type=float,
        default=None,
        help="Минимальный диаметр астероида (км).",
    )
    p_not.add_argument(
        "--only-hazardous",
        action="store_true",
        help="Уведомлять только о потенциально опасных астероидах (PHA).",
    )
    p_not.add_argument(
        "--include-notified",
        action="store_true",
        help="Включать сближения, по которым уведомления уже отправлялись.",
    )
    p_not.add_argument("--start-date", type=parse_iso_date_arg, default=None, help="Начальная дата.")
    p_not.add_argument("--end-date", type=parse_iso_date_arg, default=None, help="Конечная дата.")
    p_not.add_argument(
        "--send-telegram",
        action="store_true",
        help="Отправить уведомления через Telegram Bot API (требуются TELEGRAM_BOT_TOKEN и TELEGRAM_CHAT_ID).",
    )
    p_not.add_argument(
        "--dry-run",
        action="store_true",
        help="Вывести уведомления без отправки в Telegram и без пометки в БД.",
    )

    # 9. apod (просмотр сохранённых фото дня NASA)
    p_apod = subparsers.add_parser("apod", help="Просмотреть сохранённые записи NASA APOD.")
    p_apod.add_argument("--limit", type=int, default=5, help="Количество последних записей.")

    # 10. schedule (автоматическое обновление по расписанию)
    p_sch = subparsers.add_parser(
        "schedule",
        help="Запустить автоматическое периодическое обновление данных и уведомления.",
    )
    p_sch.add_argument(
        "--interval-minutes",
        type=int,
        default=None,
        help="Интервал обновления в минутах (по умолчанию из config.yaml).",
    )
    p_sch.add_argument(
        "--send-telegram",
        action="store_true",
        help="Отправлять уведомления о новых сближениях в Telegram.",
    )
    p_sch.add_argument(
        "--max-cycles",
        type=int,
        default=None,
        help="Ограничить число циклов работы планировщика (полезно для проверки).",
    )

    # 11. api (отдельный Backend REST API)
    p_api = subparsers.add_parser(
        "api",
        help="Запустить отдельный Backend REST API SpaceMonitor (FastAPI + Uvicorn).",
    )
    p_api.add_argument(
        "--host",
        type=str,
        default=None,
        help="Адрес для привязки API-сервера (по умолчанию из config.yaml: 127.0.0.1).",
    )
    p_api.add_argument(
        "--port",
        type=int,
        default=None,
        help="Порт API-сервера (по умолчанию из config.yaml: 8000).",
    )

    # 12. frontend (отдельный Frontend-сайт)
    p_front = subparsers.add_parser(
        "frontend",
        help="Запустить отдельный Frontend-сайт SpaceMonitor (статический HTTP-сервер).",
    )
    p_front.add_argument(
        "--host",
        type=str,
        default=None,
        help="Адрес для привязки сайта (по умолчанию из config.yaml: 127.0.0.1).",
    )
    p_front.add_argument(
        "--port",
        type=int,
        default=None,
        help="Порт сайта (по умолчанию из config.yaml: 3000).",
    )
    p_front.add_argument(
        "--api-url",
        type=str,
        default=None,
        help="URL отдельного Backend REST API (по умолчанию http://127.0.0.1:8000).",
    )
    p_front.add_argument(
        "--open-browser",
        action="store_true",
        help="Автоматически открыть сайт в браузере после запуска.",
    )

    return parser


def _prepare_runtime(args: argparse.Namespace) -> tuple[AppConfig, DatabaseManager]:
    """Инициализирует конфигурацию, логирование и подключение к БД."""
    config = load_config(args.config)
    if args.db_url:
        config = replace(config, database=replace(config.database, url=args.db_url))

    setup_logging(config, console=not args.quiet)
    db_manager = DatabaseManager(config.resolved_database_url(), echo=config.database.echo)
    db_manager.create_tables()
    return config, db_manager


def _cmd_add_asteroid(args: argparse.Namespace, db_manager: DatabaseManager) -> int:
    if args.diameter_min is not None and args.diameter_min < 0:
        print("Ошибка: --diameter-min не может быть отрицательным.", file=sys.stderr)
        return 2
    if args.diameter_max is not None and args.diameter_max < 0:
        print("Ошибка: --diameter-max не может быть отрицательным.", file=sys.stderr)
        return 2
    if (
        args.diameter_min is not None
        and args.diameter_max is not None
        and args.diameter_max < args.diameter_min
    ):
        print("Ошибка: --diameter-max не может быть меньше --diameter-min.", file=sys.stderr)
        return 2

    with db_manager.session_scope() as session:
        repo = SpaceRepository(session)
        source = repo.get_or_create_source(
            code="manual",
            name="Ручной ввод CLI",
            base_url="local://cli",
            source_type="manual",
        )
        asteroid, created = repo.upsert_asteroid(
            source_id=source.id,
            nasa_id=args.nasa_id,
            name=args.name,
            absolute_magnitude_h=args.magnitude,
            diameter_min_km=args.diameter_min,
            diameter_max_km=args.diameter_max,
            is_potentially_hazardous=args.hazardous,
            nasa_jpl_url=args.jpl_url,
        )
        action = "Добавлен" if created else "Обновлён"
        print(
            f"{action} астероид: id={asteroid.id}, nasa_id={asteroid.nasa_id}, "
            f"name='{asteroid.name}', hazardous={asteroid.is_potentially_hazardous}"
        )

        if args.approach_date is not None:
            if args.distance_km is None or args.distance_km <= 0:
                print(
                    "Ошибка: при указании --approach-date необходимо задать положительный --distance-km.",
                    file=sys.stderr,
                )
                return 2
            velocity = args.velocity_km_s if args.velocity_km_s is not None else 0.0
            if velocity < 0:
                print("Ошибка: --velocity-km-s не может быть отрицательной.", file=sys.stderr)
                return 2
            approach, ap_created = repo.upsert_approach(
                asteroid_id=asteroid.id,
                close_approach_date=args.approach_date,
                relative_velocity_km_s=velocity,
                miss_distance_km=args.distance_km,
                orbiting_body=args.orbiting_body,
            )
            ap_action = "Добавлено" if ap_created else "Обновлено"
            print(
                f"{ap_action} сближение: date={approach.close_approach_date.isoformat()}, "
                f"distance={approach.miss_distance_km:,.1f} км, velocity={approach.relative_velocity_km_s:.2f} км/с"
            )
    return 0


def _cmd_update(args: argparse.Namespace, config: AppConfig, db_manager: DatabaseManager) -> int:
    collector = DataCollectorService(config, db_manager)
    results = collector.update_all(
        start_date=args.start_date,
        end_date=args.end_date,
        sources=args.sources,
        use_cache=not args.no_cache,
    )
    success_count = 0
    print("Результаты обновления источников данных:")
    for res in results:
        if res.status == "success":
            success_count += 1
            print(
                f"  [OK]    {res.source_code:<20} | получено: {res.records_fetched:<5} | "
                f"новых сохранено: {res.records_saved}"
            )
        else:
            print(f"  [ERROR] {res.source_code:<20} | ошибка: {res.error_message}")

    return 0 if success_count > 0 else 1


def _cmd_asteroids(args: argparse.Namespace, db_manager: DatabaseManager) -> int:
    with db_manager.session_scope() as session:
        repo = SpaceRepository(session)
        asteroids = repo.list_asteroids(
            only_hazardous=args.hazardous,
            min_diameter_km=args.min_diameter,
            limit=args.limit,
        )
        if not asteroids:
            print("Астероиды по заданным условиям не найдены.")
            return 0

        print(f"{'NASA ID':<14} | {'Название':<26} | {'Диаметр (км)':<15} | {'Опасен':<6} | {'Сближ.':<6}")
        print("-" * 79)
        for ast in asteroids:
            d_range = (
                f"{ast.diameter_min_km:.3f}-{ast.diameter_max_km:.3f}"
                if ast.diameter_min_km is not None and ast.diameter_max_km is not None
                else "н/д"
            )
            haz = "ДА" if ast.is_potentially_hazardous else "нет"
            print(
                f"{ast.nasa_id:<14} | {ast.name[:26]:<26} | {d_range:<15} | {haz:<6} | {len(ast.approaches):<6}"
            )
    return 0


def _cmd_launches(args: argparse.Namespace, db_manager: DatabaseManager) -> int:
    with db_manager.session_scope() as session:
        repo = SpaceRepository(session)
        launches = repo.list_launches(
            year=args.year,
            start_year=args.start_year,
            end_year=args.end_year,
            country=args.country,
            limit=args.limit,
        )
        if not launches:
            print("Космические запуски по заданным условиям не найдены.")
            return 0

        print(f"{'Год':<6} | {'Дата':<12} | {'Страна':<18} | {'Миссия'}")
        print("-" * 80)
        for row in launches:
            dt_str = row.launch_date.isoformat() if row.launch_date else "—"
            print(f"{row.launch_year:<6} | {dt_str:<12} | {row.country[:18]:<18} | {row.mission_name[:45]}")
    return 0


def _cmd_analyze(args: argparse.Namespace, config: AppConfig, db_manager: DatabaseManager) -> int:
    with db_manager.session_scope() as session:
        analyzer = SpaceAnalyzer(session, config.analytics)
        summary = analyzer.build_summary(
            window=args.window,
            iqr_multiplier=args.iqr_multiplier,
            start_year=args.start_year,
            end_year=args.end_year,
        )
        print(analyzer.format_summary_text(summary))

        if args.output_json:
            out_path = Path(args.output_json)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            with out_path.open("w", encoding="utf-8") as fh:
                json.dump(summary, fh, ensure_ascii=False, indent=2)
            print(f"Аналитическая сводка сохранена в JSON: {out_path}")
    return 0


def _cmd_report(args: argparse.Namespace, config: AppConfig, db_manager: DatabaseManager) -> int:
    reports_dir = Path(args.output_dir) if args.output_dir else config.resolve_path(config.analytics.reports_dir)
    with db_manager.session_scope() as session:
        analyzer = SpaceAnalyzer(session, config.analytics)
        visualizer = SpaceVisualizer(reports_dir)
        generated = visualizer.generate_all_reports(
            analyzer,
            window=args.window,
            start_year=args.start_year,
            end_year=args.end_year,
        )
        print("Сформированы аналитические графики:")
        for chart_name, path in generated.items():
            print(f"  - {chart_name}: {path}")
    return 0


def _cmd_export(args: argparse.Namespace, config: AppConfig, db_manager: DatabaseManager) -> int:
    reports_dir = config.resolve_path(config.analytics.reports_dir)
    with db_manager.session_scope() as session:
        exporter = DataExporterService(session)
        if args.entity == "all":
            target_dir = Path(args.output) if args.output else reports_dir
            for ent in SUPPORTED_ENTITIES:
                out_file = target_dir / f"{ent}.{args.file_format}"
                path, count = exporter.export_data(
                    entity=ent,
                    file_format=args.file_format,
                    output_path=out_file,
                    start_date=args.start_date,
                    end_date=args.end_date,
                    start_year=args.start_year,
                    end_year=args.end_year,
                )
                print(f"Экспортировано {count} записей ({ent}) -> {path}")
        else:
            out_file = (
                Path(args.output)
                if args.output
                else reports_dir / f"{args.entity}.{args.file_format}"
            )
            path, count = exporter.export_data(
                entity=args.entity,
                file_format=args.file_format,
                output_path=out_file,
                start_date=args.start_date,
                end_date=args.end_date,
                start_year=args.start_year,
                end_year=args.end_year,
            )
            print(f"Экспортировано {count} записей ({args.entity}) -> {path}")
    return 0


def _cmd_notify(args: argparse.Namespace, config: AppConfig, db_manager: DatabaseManager) -> int:
    criteria = NotificationCriteria(
        max_distance_km=args.max_distance_km,
        min_diameter_km=args.min_diameter_km,
        only_hazardous=args.only_hazardous,
        only_unnotified=not args.include_notified,
        start_date=args.start_date,
        end_date=args.end_date,
    )
    with db_manager.session_scope() as session:
        notifier = TelegramNotifier(session, config.notifications)
        result = notifier.check_and_notify(
            criteria,
            send_telegram=args.send_telegram,
            dry_run=args.dry_run,
        )
        if result.matched_count == 0:
            print("Подходящих сближений для уведомлений не найдено.")
            return 0

        print(f"Найдено сближений по заданным критериям: {result.matched_count}")
        for idx, msg in enumerate(result.messages, start=1):
            print(f"\n--- Уведомление #{idx} ---")
            print(msg)

        if args.dry_run:
            print("\nРежим --dry-run: отправка и обновление статуса в БД пропущены.")
            return 0

        if args.send_telegram:
            print(f"\nОтправлено в Telegram: {result.sent_to_telegram}/{result.matched_count}")
            if result.error:
                print(f"Ошибка Telegram API: {result.error}", file=sys.stderr)
                return 1
        else:
            print(f"\nОтмечено как обработанные в БД: {result.marked_notified}")
    return 0


def _cmd_apod(args: argparse.Namespace, db_manager: DatabaseManager) -> int:
    with db_manager.session_scope() as session:
        repo = SpaceRepository(session)
        entries = repo.list_apod_entries(limit=args.limit)
        if not entries:
            print("Записи NASA APOD в базе данных отсутствуют.")
            return 0
        for item in entries:
            print(f"[{item.apod_date.isoformat()}] {item.title} ({item.media_type})")
            print(f"  URL: {item.url}")
            snippet = item.explanation[:220] + ("..." if len(item.explanation) > 220 else "")
            print(f"  Описание: {snippet}\n")
    return 0


def _cmd_schedule(args: argparse.Namespace, config: AppConfig, db_manager: DatabaseManager) -> int:
    scheduler = SpaceMonitorScheduler(config, db_manager)
    cycles = scheduler.start(
        interval_minutes=args.interval_minutes,
        send_telegram=args.send_telegram,
        run_immediately=True,
        max_cycles=args.max_cycles,
    )
    print(f"Планировщик завершил работу. Выполнено циклов: {cycles}")
    return 0


def _cmd_api(args: argparse.Namespace, config: AppConfig, db_manager: DatabaseManager) -> int:
    import uvicorn
    from app.api.server import create_api_app

    host = args.host or config.api.host
    port = args.port or config.api.port
    api_app = create_api_app(config=config, db_manager=db_manager)
    url = f"http://{host}:{port}"
    print(f"SpaceMonitor Backend API запущен: {url} (Swagger: {url}/docs)")
    print(f"Журнал ошибок: {config.resolve_path(config.logging.error_file)}")
    print("Для остановки сервера нажмите Ctrl+C.")

    uvicorn.run(api_app, host=host, port=port, log_level="info")
    return 0


def _cmd_frontend(args: argparse.Namespace, config: AppConfig) -> int:
    from frontend.serve import run_frontend

    host = args.host or config.frontend.host
    port = args.port or config.frontend.port
    api_url = args.api_url or config.frontend.api_base_url
    run_frontend(
        host=host,
        port=port,
        api_base_url=api_url,
        open_browser=args.open_browser,
    )
    return 0


def run_cli(argv: Optional[Sequence[str]] = None) -> int:
    """Точка входа CLI: разбирает аргументы и запускает соответствующую команду."""
    parser = build_parser()
    args = parser.parse_args(argv)
    config, db_manager = _prepare_runtime(args)

    try:
        if args.command == "add-asteroid":
            return _cmd_add_asteroid(args, db_manager)
        if args.command == "update":
            return _cmd_update(args, config, db_manager)
        if args.command == "asteroids":
            return _cmd_asteroids(args, db_manager)
        if args.command == "launches":
            return _cmd_launches(args, db_manager)
        if args.command == "analyze":
            return _cmd_analyze(args, config, db_manager)
        if args.command == "report":
            return _cmd_report(args, config, db_manager)
        if args.command == "export":
            return _cmd_export(args, config, db_manager)
        if args.command == "notify":
            return _cmd_notify(args, config, db_manager)
        if args.command == "apod":
            return _cmd_apod(args, db_manager)
        if args.command == "schedule":
            return _cmd_schedule(args, config, db_manager)
        if args.command == "api":
            return _cmd_api(args, config, db_manager)
        if args.command == "frontend":
            return _cmd_frontend(args, config)

        parser.print_help()
        return 2
    except Exception as exc:
        logger.exception("Необработанная ошибка при выполнении команды '%s'", args.command)
        print(f"Ошибка выполнения команды '{args.command}': {exc}", file=sys.stderr)
        return 1
    finally:
        db_manager.dispose()
