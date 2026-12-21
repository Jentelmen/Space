"""Standalone Backend REST API SpaceMonitor с CORS и централизованным логированием ошибок."""

from __future__ import annotations

import csv
import io
import json
import time
import uuid
from datetime import date
from typing import Any, Literal, Optional

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, Field
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.analytics.analyzer import SpaceAnalyzer
from app.analytics.visualizer import SpaceVisualizer
from app.config import AppConfig, load_config
from app.database.connection import DatabaseManager
from app.database.repository import SpaceRepository
from app.logging_config import get_logger, read_recent_error_logs, setup_logging
from app.services.collector import ALL_SOURCES, DataCollectorService
from app.services.exporter import SUPPORTED_ENTITIES, DataExporterService
from app.services.notifier import NotificationCriteria, TelegramNotifier

logger = get_logger("api.server")
frontend_error_logger = get_logger("frontend.errors")

ALLOWED_REPORT_FILES: frozenset[str] = frozenset(
    {
        "launches_by_year.png",
        "asteroid_distances.png",
        "launches_moving_average.png",
    }
)


class AsteroidCreateRequest(BaseModel):
    """Схема запроса на ручное добавление астероида и опционального сближения."""

    nasa_id: str = Field(..., min_length=1, max_length=64)
    name: str = Field(..., min_length=1, max_length=255)
    absolute_magnitude_h: Optional[float] = None
    diameter_min_km: Optional[float] = Field(default=None, ge=0.0)
    diameter_max_km: Optional[float] = Field(default=None, ge=0.0)
    is_potentially_hazardous: bool = False
    nasa_jpl_url: Optional[str] = None
    approach_date: Optional[date] = None
    miss_distance_km: Optional[float] = Field(default=None, gt=0.0)
    relative_velocity_km_s: Optional[float] = Field(default=None, ge=0.0)
    orbiting_body: str = Field(default="Earth", max_length=64)


class LaunchCreateRequest(BaseModel):
    """Схема запроса на ручное добавление космического запуска."""

    mission_name: str = Field(..., min_length=1, max_length=255)
    launch_year: int = Field(..., ge=1940, le=2100)
    country: str = Field(default="Unknown", max_length=128)
    launch_date: Optional[date] = None
    rocket: Optional[str] = Field(default=None, max_length=255)
    launch_site: Optional[str] = Field(default=None, max_length=255)
    outcome: Optional[str] = Field(default="Success", max_length=128)
    notes: Optional[str] = None


class UpdateRequest(BaseModel):
    """Параметры запуска обновления внешних источников."""

    start_date: Optional[date] = None
    end_date: Optional[date] = None
    sources: Optional[list[str]] = None
    use_cache: bool = True


class ReportGenerateRequest(BaseModel):
    """Параметры генерации графиков matplotlib."""

    window: Optional[int] = Field(default=None, ge=1, le=20)
    start_year: Optional[int] = Field(default=None, ge=1940, le=2100)
    end_year: Optional[int] = Field(default=None, ge=1940, le=2100)


class NotifyRequest(BaseModel):
    """Параметры проверки и отправки уведомлений о сближениях."""

    max_distance_km: Optional[float] = Field(default=None, gt=0.0)
    min_diameter_km: Optional[float] = Field(default=None, ge=0.0)
    only_hazardous: bool = False
    include_notified: bool = False
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    send_telegram: bool = False
    dry_run: bool = True


class ClientErrorReport(BaseModel):
    """Отчёт об ошибке на стороне Frontend-сайта для централизованного логирования."""

    message: str = Field(..., min_length=1, max_length=1000)
    source: Optional[str] = Field(default=None, max_length=300)
    url: Optional[str] = Field(default=None, max_length=500)
    stack: Optional[str] = Field(default=None, max_length=4000)
    context: Optional[str] = Field(default=None, max_length=300)


def create_api_app(
    config: Optional[AppConfig] = None,
    db_manager: Optional[DatabaseManager] = None,
    *,
    collector: Optional[DataCollectorService] = None,
) -> FastAPI:
    """Создаёт отдельный FastAPI REST API сервер SpaceMonitor (без раздачи HTML-сайта)."""
    app_config = config or load_config()
    setup_logging(app_config, console=True)

    manager = db_manager or DatabaseManager(
        app_config.resolved_database_url(),
        echo=app_config.database.echo,
    )
    manager.create_tables()
    reports_dir = app_config.resolve_path(app_config.analytics.reports_dir)
    reports_dir.mkdir(parents=True, exist_ok=True)
    error_log_path = app_config.resolve_path(app_config.logging.error_file)

    app = FastAPI(
        title="SpaceMonitor REST API",
        description="Независимый Backend API для мониторинга, анализа и визуализации космических данных",
        version=app_config.version,
    )
    app.state.config = app_config
    app.state.db_manager = manager
    app.state.collector = collector

    # CORS для подключения отдельного Frontend-сайта
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(app_config.api.cors_origins),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Middleware логирования HTTP-запросов и ошибок
    @app.middleware("http")
    async def log_requests_middleware(request: Request, call_next: Any) -> Response:
        started = time.perf_counter()
        client_host = request.client.host if request.client else "unknown"
        try:
            response = await call_next(request)
        except Exception:
            duration_ms = (time.perf_counter() - started) * 1000.0
            error_id = uuid.uuid4().hex[:8]
            logger.exception(
                "[error_id=%s] Необработанное исключение %s %s от %s (%.1f ms)",
                error_id,
                request.method,
                request.url.path,
                client_host,
                duration_ms,
            )
            return JSONResponse(
                status_code=500,
                content={
                    "detail": "Внутренняя ошибка сервера. Подробности записаны в logs/errors.log.",
                    "error_id": error_id,
                },
            )

        duration_ms = (time.perf_counter() - started) * 1000.0
        if response.status_code >= 500:
            logger.error(
                "HTTP %d | %s %s | client=%s | %.1f ms",
                response.status_code,
                request.method,
                request.url.path,
                client_host,
                duration_ms,
            )
        elif response.status_code >= 400:
            logger.warning(
                "HTTP %d | %s %s | client=%s | %.1f ms",
                response.status_code,
                request.method,
                request.url.path,
                client_host,
                duration_ms,
            )
        else:
            logger.info(
                "HTTP %d | %s %s | %.1f ms",
                response.status_code,
                request.method,
                request.url.path,
                duration_ms,
            )
        return response

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        logger.error(
            "Ошибка валидации запроса %s %s: %s",
            request.method,
            request.url.path,
            exc.errors(),
        )
        return JSONResponse(status_code=422, content={"detail": exc.errors()})

    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(
        request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        if exc.status_code >= 500:
            logger.error(
                "HTTP-исключение %d на %s %s: %s",
                exc.status_code,
                request.method,
                request.url.path,
                exc.detail,
            )
        else:
            logger.error(
                "Ошибка запроса HTTP %d на %s %s: %s",
                exc.status_code,
                request.method,
                request.url.path,
                exc.detail,
            )
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        error_id = uuid.uuid4().hex[:8]
        logger.exception(
            "[error_id=%s] Необработанная ошибка на %s %s: %s",
            error_id,
            request.method,
            request.url.path,
            exc,
        )
        return JSONResponse(
            status_code=500,
            content={
                "detail": "Внутренняя ошибка сервера. Подробности записаны в logs/errors.log.",
                "error_id": error_id,
            },
        )

    @app.get("/")
    def api_root() -> dict[str, Any]:
        return {
            "service": "SpaceMonitor REST API",
            "version": app_config.version,
            "docs": "/docs",
            "health": "/api/health",
            "frontend_expected_origins": list(app_config.api.cors_origins),
        }

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {
            "status": "ok",
            "service": "spacemonitor-api",
            "app": app_config.name,
            "version": app_config.version,
        }

    @app.post("/api/client-errors", status_code=201)
    def report_client_error(report: ClientErrorReport) -> dict[str, str]:
        """Принимает и логирует ошибки, возникшие в браузере на Frontend-сайте."""
        error_id = uuid.uuid4().hex[:8]
        frontend_error_logger.error(
            "[FRONTEND error_id=%s] %s | source=%s | url=%s | context=%s | stack=%s",
            error_id,
            report.message,
            report.source or "-",
            report.url or "-",
            report.context or "-",
            (report.stack or "-").replace("\n", " \\n ")[:1500],
        )
        return {"status": "logged", "error_id": error_id}

    @app.get("/api/errors")
    def get_error_logs(limit: int = Query(default=50, ge=1, le=200)) -> dict[str, Any]:
        """Возвращает последние записи из выделенного файла ошибок logs/errors.log."""
        lines = read_recent_error_logs(error_log_path, limit=limit)
        return {
            "file": str(error_log_path),
            "count": len(lines),
            "lines": lines,
        }

    @app.get("/api/summary")
    def get_summary(
        window: Optional[int] = Query(default=None, ge=1, le=20),
        iqr_multiplier: Optional[float] = Query(default=None, gt=0.0, le=10.0),
        start_year: Optional[int] = Query(default=None, ge=1940, le=2100),
        end_year: Optional[int] = Query(default=None, ge=1940, le=2100),
    ) -> dict[str, Any]:
        with manager.session_scope() as session:
            analyzer = SpaceAnalyzer(session, app_config.analytics)
            summary = analyzer.build_summary(
                window=window,
                iqr_multiplier=iqr_multiplier,
                start_year=start_year,
                end_year=end_year,
            )
            approaches_df = analyzer.load_approaches_dataframe()
            approaches_series = [
                {
                    "asteroid_name": str(row["asteroid_name"]),
                    "nasa_id": str(row["nasa_id"]),
                    "date": str(row["close_approach_date"]),
                    "distance_km": round(float(row["miss_distance_km"]), 2),
                    "velocity_km_s": round(float(row["relative_velocity_km_s"]), 2),
                    "diameter_max_km": (
                        round(float(row["diameter_max_km"]), 4)
                        if row["diameter_max_km"] is not None
                        and row["diameter_max_km"] == row["diameter_max_km"]
                        else None
                    ),
                    "is_hazardous": bool(row["is_potentially_hazardous"]),
                }
                for _, row in approaches_df.sort_values("close_approach_date").iterrows()
            ]

            repo = SpaceRepository(session)
            apods = [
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
                for e in repo.list_apod_entries(limit=3)
            ]
            updates = [
                {
                    "id": u.id,
                    "source_code": u.source.code,
                    "source_name": u.source.name,
                    "status": u.status,
                    "records_fetched": u.records_fetched,
                    "records_saved": u.records_saved,
                    "started_at": u.started_at.isoformat(sep=" ", timespec="seconds"),
                    "finished_at": (
                        u.finished_at.isoformat(sep=" ", timespec="seconds")
                        if u.finished_at
                        else None
                    ),
                    "error_message": u.error_message,
                }
                for u in repo.list_data_updates(limit=10)
            ]

            available_reports = {
                name: (reports_dir / name).exists() for name in sorted(ALLOWED_REPORT_FILES)
            }

        summary["approaches_series"] = approaches_series
        summary["apod_entries"] = apods
        summary["recent_updates"] = updates
        summary["available_reports"] = available_reports
        summary["telegram_configured"] = bool(
            app_config.notifications.telegram_bot_token
            and app_config.notifications.telegram_chat_id
        )
        return summary

    @app.get("/api/asteroids")
    def list_asteroids(
        hazardous: bool = False,
        min_diameter: Optional[float] = Query(default=None, ge=0.0),
        search: Optional[str] = None,
        limit: int = Query(default=100, ge=1, le=500),
    ) -> dict[str, Any]:
        with manager.session_scope() as session:
            repo = SpaceRepository(session)
            rows = repo.list_asteroids(
                only_hazardous=hazardous,
                min_diameter_km=min_diameter,
                limit=None if search else limit,
            )
            query_text = (search or "").strip().lower()
            items: list[dict[str, Any]] = []
            for ast in rows:
                if query_text and (
                    query_text not in ast.name.lower() and query_text not in ast.nasa_id.lower()
                ):
                    continue
                closest = min(ast.approaches, key=lambda a: a.miss_distance_km, default=None)
                items.append(
                    {
                        "id": ast.id,
                        "nasa_id": ast.nasa_id,
                        "name": ast.name,
                        "absolute_magnitude_h": ast.absolute_magnitude_h,
                        "diameter_min_km": ast.diameter_min_km,
                        "diameter_max_km": ast.diameter_max_km,
                        "is_potentially_hazardous": ast.is_potentially_hazardous,
                        "nasa_jpl_url": ast.nasa_jpl_url,
                        "source_code": ast.source.code if ast.source else None,
                        "approaches_count": len(ast.approaches),
                        "closest_approach": (
                            {
                                "date": closest.close_approach_date.isoformat(),
                                "miss_distance_km": round(closest.miss_distance_km, 2),
                                "relative_velocity_km_s": round(closest.relative_velocity_km_s, 2),
                                "orbiting_body": closest.orbiting_body,
                            }
                            if closest
                            else None
                        ),
                    }
                )
                if len(items) >= limit:
                    break
        return {"count": len(items), "items": items}

    @app.post("/api/asteroids", status_code=201)
    def create_asteroid(payload: AsteroidCreateRequest) -> dict[str, Any]:
        if (
            payload.diameter_min_km is not None
            and payload.diameter_max_km is not None
            and payload.diameter_max_km < payload.diameter_min_km
        ):
            raise HTTPException(
                status_code=422,
                detail="Максимальный диаметр не может быть меньше минимального.",
            )
        if payload.approach_date is not None and payload.miss_distance_km is None:
            raise HTTPException(
                status_code=422,
                detail="При указании даты сближения необходимо задать дистанцию (км).",
            )

        with manager.session_scope() as session:
            repo = SpaceRepository(session)
            source = repo.get_or_create_source(
                code="manual",
                name="Ручной ввод (API/CLI)",
                base_url="local://api",
                source_type="manual",
            )
            asteroid, created = repo.upsert_asteroid(
                source_id=source.id,
                nasa_id=payload.nasa_id.strip(),
                name=payload.name.strip(),
                absolute_magnitude_h=payload.absolute_magnitude_h,
                diameter_min_km=payload.diameter_min_km,
                diameter_max_km=payload.diameter_max_km,
                is_potentially_hazardous=payload.is_potentially_hazardous,
                nasa_jpl_url=payload.nasa_jpl_url.strip() if payload.nasa_jpl_url else None,
            )
            approach_created = False
            if payload.approach_date is not None and payload.miss_distance_km is not None:
                _, approach_created = repo.upsert_approach(
                    asteroid_id=asteroid.id,
                    close_approach_date=payload.approach_date,
                    relative_velocity_km_s=payload.relative_velocity_km_s or 0.0,
                    miss_distance_km=payload.miss_distance_km,
                    miss_distance_lunar=round(payload.miss_distance_km / 384_400.0, 2),
                    orbiting_body=payload.orbiting_body,
                )

            return {
                "id": asteroid.id,
                "nasa_id": asteroid.nasa_id,
                "name": asteroid.name,
                "created": created,
                "approach_created": approach_created,
            }

    @app.get("/api/launches")
    def list_launches(
        year: Optional[int] = Query(default=None, ge=1940, le=2100),
        start_year: Optional[int] = Query(default=None, ge=1940, le=2100),
        end_year: Optional[int] = Query(default=None, ge=1940, le=2100),
        country: Optional[str] = None,
        search: Optional[str] = None,
        limit: int = Query(default=200, ge=1, le=1000),
    ) -> dict[str, Any]:
        with manager.session_scope() as session:
            repo = SpaceRepository(session)
            rows = repo.list_launches(
                year=year,
                start_year=start_year,
                end_year=end_year,
                country=country,
                limit=None if search else limit,
            )
            q = (search or "").strip().lower()
            items: list[dict[str, Any]] = []
            for row in rows:
                if q and (
                    q not in row.mission_name.lower()
                    and q not in row.country.lower()
                    and q not in (row.rocket or "").lower()
                ):
                    continue
                items.append(
                    {
                        "id": row.id,
                        "mission_name": row.mission_name,
                        "launch_date": row.launch_date.isoformat() if row.launch_date else None,
                        "launch_year": row.launch_year,
                        "country": row.country,
                        "rocket": row.rocket,
                        "launch_site": row.launch_site,
                        "outcome": row.outcome,
                        "notes": row.notes,
                    }
                )
                if len(items) >= limit:
                    break
        return {"count": len(items), "items": items}

    @app.post("/api/launches", status_code=201)
    def create_launch(payload: LaunchCreateRequest) -> dict[str, Any]:
        with manager.session_scope() as session:
            repo = SpaceRepository(session)
            source = repo.get_or_create_source(
                code="manual",
                name="Ручной ввод (API/CLI)",
                base_url="local://api",
                source_type="manual",
            )
            launch, created = repo.upsert_launch(
                source_id=source.id,
                mission_name=payload.mission_name,
                launch_year=payload.launch_year,
                country=payload.country,
                launch_date=payload.launch_date,
                rocket=payload.rocket,
                launch_site=payload.launch_site,
                outcome=payload.outcome,
                notes=payload.notes,
            )
            return {
                "id": launch.id,
                "mission_name": launch.mission_name,
                "launch_year": launch.launch_year,
                "created": created,
            }

    @app.get("/api/apod")
    def list_apod(limit: int = Query(default=10, ge=1, le=50)) -> dict[str, Any]:
        with manager.session_scope() as session:
            repo = SpaceRepository(session)
            rows = repo.list_apod_entries(limit=limit)
            items = [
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
                for e in rows
            ]
        return {"count": len(items), "items": items}

    @app.get("/api/updates")
    def list_updates(limit: int = Query(default=25, ge=1, le=100)) -> dict[str, Any]:
        with manager.session_scope() as session:
            repo = SpaceRepository(session)
            rows = repo.list_data_updates(limit=limit)
            items = [
                {
                    "id": u.id,
                    "source_code": u.source.code,
                    "source_name": u.source.name,
                    "status": u.status,
                    "records_fetched": u.records_fetched,
                    "records_saved": u.records_saved,
                    "started_at": u.started_at.isoformat(sep=" ", timespec="seconds"),
                    "finished_at": (
                        u.finished_at.isoformat(sep=" ", timespec="seconds")
                        if u.finished_at
                        else None
                    ),
                    "error_message": u.error_message,
                }
                for u in rows
            ]
        return {"count": len(items), "items": items}

    @app.post("/api/update")
    def trigger_update(payload: UpdateRequest) -> dict[str, Any]:
        if payload.sources:
            invalid = [s for s in payload.sources if s not in ALL_SOURCES]
            if invalid:
                raise HTTPException(
                    status_code=422,
                    detail=f"Неизвестные источники: {', '.join(invalid)}",
                )
        active_collector = app.state.collector or DataCollectorService(app_config, manager)
        results = active_collector.update_all(
            start_date=payload.start_date,
            end_date=payload.end_date,
            sources=payload.sources,
            use_cache=payload.use_cache,
        )
        return {
            "results": [
                {
                    "source_code": r.source_code,
                    "status": r.status,
                    "records_fetched": r.records_fetched,
                    "records_saved": r.records_saved,
                    "error_message": r.error_message,
                }
                for r in results
            ]
        }

    @app.post("/api/reports/generate")
    def generate_reports(payload: Optional[ReportGenerateRequest] = None) -> dict[str, Any]:
        req = payload or ReportGenerateRequest()
        with manager.session_scope() as session:
            analyzer = SpaceAnalyzer(session, app_config.analytics)
            visualizer = SpaceVisualizer(reports_dir)
            paths = visualizer.generate_all_reports(
                analyzer,
                window=req.window,
                start_year=req.start_year,
                end_year=req.end_year,
            )
        return {
            "reports": {
                key: f"/reports/{path.name}" for key, path in paths.items()
            }
        }

    @app.get("/reports/{filename}")
    def serve_report_image(filename: str) -> FileResponse:
        if filename not in ALLOWED_REPORT_FILES:
            raise HTTPException(status_code=404, detail="График не найден.")
        file_path = reports_dir / filename
        if not file_path.exists():
            with manager.session_scope() as session:
                analyzer = SpaceAnalyzer(session, app_config.analytics)
                SpaceVisualizer(reports_dir).generate_all_reports(analyzer)
        if not file_path.exists():
            raise HTTPException(status_code=404, detail="Файл графика отсутствует.")
        return FileResponse(file_path, media_type="image/png")

    @app.get("/api/export/{entity}")
    def export_download(
        entity: str,
        file_format: Literal["csv", "json"] = Query(default="csv"),
    ) -> Response:
        if entity not in SUPPORTED_ENTITIES:
            raise HTTPException(status_code=422, detail=f"Неподдерживаемая сущность: {entity}")
        with manager.session_scope() as session:
            exporter = DataExporterService(session)
            records = exporter.fetch_records(entity)

            if file_format == "json":
                content = json.dumps(records, ensure_ascii=False, indent=2)
                return Response(
                    content=content.encode("utf-8"),
                    media_type="application/json; charset=utf-8",
                    headers={
                        "Content-Disposition": f'attachment; filename="{entity}.json"'
                    },
                )

            fieldnames = (
                list(records[0].keys()) if records else exporter._default_fields(entity)
            )
            buf = io.StringIO()
            writer = csv.DictWriter(buf, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(records)
            return Response(
                content=buf.getvalue().encode("utf-8"),
                media_type="text/csv; charset=utf-8",
                headers={
                    "Content-Disposition": f'attachment; filename="{entity}.csv"'
                },
            )

    @app.post("/api/notify")
    def run_notify(payload: NotifyRequest) -> dict[str, Any]:
        criteria = NotificationCriteria(
            max_distance_km=payload.max_distance_km,
            min_diameter_km=payload.min_diameter_km,
            only_hazardous=payload.only_hazardous,
            only_unnotified=not payload.include_notified,
            start_date=payload.start_date,
            end_date=payload.end_date,
        )
        with manager.session_scope() as session:
            notifier = TelegramNotifier(session, app_config.notifications)
            res = notifier.check_and_notify(
                criteria,
                send_telegram=payload.send_telegram,
                dry_run=payload.dry_run,
            )
            return {
                "matched_count": res.matched_count,
                "sent_to_telegram": res.sent_to_telegram,
                "marked_notified": res.marked_notified,
                "messages": res.messages,
                "error": res.error,
            }

    return app
