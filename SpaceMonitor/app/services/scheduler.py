"""Планировщик автоматического обновления данных и отправки уведомлений по расписанию."""

from __future__ import annotations

import time
from typing import Callable, Optional

import schedule

from app.config import AppConfig
from app.database.connection import DatabaseManager
from app.logging_config import get_logger
from app.services.collector import DataCollectorService, SourceUpdateResult
from app.services.notifier import NotificationCriteria, NotificationResult, TelegramNotifier

logger = get_logger("services.scheduler")


class SpaceMonitorScheduler:
    """Выполняет регулярное обновление источников и проверку уведомлений."""

    def __init__(
        self,
        config: AppConfig,
        db_manager: DatabaseManager,
        *,
        collector: Optional[DataCollectorService] = None,
        sleep_func: Callable[[float], None] = time.sleep,
    ) -> None:
        self.config = config
        self.db_manager = db_manager
        self.collector = collector or DataCollectorService(config, db_manager)
        self._sleep = sleep_func
        self._scheduler = schedule.Scheduler()

    def run_cycle(
        self,
        *,
        send_telegram: bool = False,
        use_cache: bool = False,
    ) -> tuple[list[SourceUpdateResult], Optional[NotificationResult]]:
        """Выполняет один цикл: обновление всех источников и (опционально) уведомления."""
        logger.info("Планировщик: запуск цикла обновления данных...")
        update_results = self.collector.update_all(use_cache=use_cache)

        notif_result: Optional[NotificationResult] = None
        if self.config.scheduler.notify_after_update:
            with self.db_manager.session_scope() as session:
                notifier = TelegramNotifier(session, self.config.notifications)
                can_send = send_telegram and bool(
                    self.config.notifications.telegram_bot_token
                    and self.config.notifications.telegram_chat_id
                )
                notif_result = notifier.check_and_notify(
                    NotificationCriteria(only_unnotified=True),
                    send_telegram=can_send,
                )
                logger.info(
                    "Планировщик: найдено %d новых сближений, отправлено в Telegram: %d",
                    notif_result.matched_count,
                    notif_result.sent_to_telegram,
                )

        return update_results, notif_result

    def start(
        self,
        *,
        interval_minutes: Optional[int] = None,
        send_telegram: bool = False,
        run_immediately: bool = True,
        max_cycles: Optional[int] = None,
        poll_seconds: float = 1.0,
    ) -> int:
        """Запускает цикл планировщика. Параметр max_cycles удобен для тестов и отладки."""
        interval = max(1, interval_minutes or self.config.scheduler.update_interval_minutes)
        cycles_done = 0

        def _job() -> None:
            nonlocal cycles_done
            self.run_cycle(send_telegram=send_telegram, use_cache=False)
            cycles_done += 1

        self._scheduler.clear()
        self._scheduler.every(interval).minutes.do(_job)
        logger.info("Планировщик запущен с интервалом %d мин.", interval)

        try:
            if run_immediately:
                _job()
                if max_cycles is not None and cycles_done >= max_cycles:
                    return cycles_done

            while max_cycles is None or cycles_done < max_cycles:
                self._scheduler.run_pending()
                if max_cycles is not None and cycles_done >= max_cycles:
                    break
                self._sleep(poll_seconds)
        except KeyboardInterrupt:
            logger.info("Планировщик остановлен пользователем (KeyboardInterrupt).")

        return cycles_done
