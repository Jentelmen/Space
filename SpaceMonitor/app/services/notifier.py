"""Сервис проверки порогов сближения астероидов и отправки уведомлений в Telegram."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Optional

import requests
from sqlalchemy.orm import Session

from app.config import NotificationsConfig
from app.database.models import Approach
from app.database.repository import SpaceRepository
from app.logging_config import get_logger

logger = get_logger("services.notifier")


@dataclass(frozen=True)
class NotificationCriteria:
    """Пользовательские критерии отбора сближений для уведомлений."""

    max_distance_km: Optional[float] = None
    min_diameter_km: Optional[float] = None
    only_hazardous: bool = False
    only_unnotified: bool = True
    start_date: Optional[date] = None
    end_date: Optional[date] = None


@dataclass
class NotificationResult:
    """Результат проверки и отправки уведомлений."""

    matched_count: int
    sent_to_telegram: int = 0
    marked_notified: int = 0
    messages: list[str] = field(default_factory=list)
    error: Optional[str] = None


class TelegramNotifier:
    """Формирует и отправляет уведомления о сближениях астероидов через Telegram Bot API."""

    def __init__(
        self,
        session: Session,
        config: NotificationsConfig,
        *,
        http_session: Optional[requests.Session] = None,
        timeout_seconds: float = 10.0,
    ) -> None:
        self.repo = SpaceRepository(session)
        self.config = config
        self.http_session = http_session or requests.Session()
        self.timeout_seconds = timeout_seconds

    def find_matching_approaches(self, criteria: NotificationCriteria) -> list[Approach]:
        """Возвращает список сближений, удовлетворяющих пороговым параметрам."""
        max_dist = (
            criteria.max_distance_km
            if criteria.max_distance_km is not None
            else self.config.default_max_distance_km
        )
        min_diam = (
            criteria.min_diameter_km
            if criteria.min_diameter_km is not None
            else self.config.default_min_diameter_km
        )
        only_haz = criteria.only_hazardous or self.config.only_hazardous

        return self.repo.list_approaches(
            start_date=criteria.start_date,
            end_date=criteria.end_date,
            max_distance_km=max_dist,
            min_diameter_km=min_diam if min_diam > 0 else None,
            only_hazardous=only_haz,
            only_unnotified=criteria.only_unnotified,
        )

    @staticmethod
    def format_approach_alert(approach: Approach) -> str:
        """Форматирует сообщение об одном сближении астероида."""
        ast = approach.asteroid
        hazard_flag = "ОПАСНЫЙ (PHA)" if ast.is_potentially_hazardous else "обычный"
        diam_str = (
            f"{ast.diameter_max_km:.3f} км" if ast.diameter_max_km is not None else "н/д"
        )
        lunar_str = (
            f" ({approach.miss_distance_lunar:.2f} LD)"
            if approach.miss_distance_lunar is not None
            else ""
        )
        return (
            f"[SpaceMonitor] Сближение астероида {ast.name} (NASA ID: {ast.nasa_id})\n"
            f"Дата: {approach.close_approach_date.isoformat()} | Статус: {hazard_flag}\n"
            f"Дистанция до {approach.orbiting_body}: {approach.miss_distance_km:,.1f} км{lunar_str}\n"
            f"Относительная скорость: {approach.relative_velocity_km_s:.2f} км/с | "
            f"Макс. диаметр: {diam_str}"
        )

    def send_telegram_message(self, text: str) -> bool:
        """Отправляет текстовое уведомление в Telegram Bot API."""
        token = self.config.telegram_bot_token
        chat_id = self.config.telegram_chat_id
        if not token or not chat_id:
            raise ValueError(
                "Не заданы переменные окружения TELEGRAM_BOT_TOKEN и/или TELEGRAM_CHAT_ID."
            )

        url = f"{self.config.telegram_api_base}/bot{token}/sendMessage"
        payload = {"chat_id": chat_id, "text": text}
        response = self.http_session.post(url, json=payload, timeout=self.timeout_seconds)
        if response.status_code >= 400:
            raise requests.HTTPError(
                f"Telegram API вернул HTTP {response.status_code}: {response.text[:200]}"
            )
        logger.info("Уведомление успешно отправлено в Telegram (chat_id=%s).", chat_id)
        return True

    def check_and_notify(
        self,
        criteria: Optional[NotificationCriteria] = None,
        *,
        send_telegram: bool = False,
        dry_run: bool = False,
    ) -> NotificationResult:
        """Находит подходящие сближения, формирует тексты и при необходимости шлёт в Telegram."""
        effective_criteria = criteria or NotificationCriteria()
        approaches = self.find_matching_approaches(effective_criteria)
        messages = [self.format_approach_alert(ap) for ap in approaches]

        result = NotificationResult(
            matched_count=len(approaches),
            messages=messages,
        )
        if not approaches or dry_run:
            return result

        notified_ids: list[int] = []
        if send_telegram:
            for ap, msg in zip(approaches, messages):
                try:
                    self.send_telegram_message(msg)
                    result.sent_to_telegram += 1
                    notified_ids.append(ap.id)
                except Exception as exc:
                    logger.error("Ошибка отправки уведомления в Telegram: %s", exc)
                    result.error = str(exc)
                    break
        else:
            notified_ids = [ap.id for ap in approaches]

        result.marked_notified = self.repo.mark_approaches_notified(notified_ids)
        return result
