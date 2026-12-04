"""提醒服務，負責管理和檢查提醒。"""
import copy
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

from core.typed_events import (
    ReminderAdded,
    ReminderDeleted,
    ReminderDue,
    ReminderSnoozed,
    ReminderUpdated,
    TypedEvent,
)
from services.config_service import ConfigManager
from services.config_store import persist_config
from strategies.reminder_strategy import ReminderStrategy


class ReminderService:
    """處理提醒的新增、刪除、檢查與過期清理。"""

    # 提醒彈窗提供的「稍後提醒」選項（分鐘）與可接受的上限（24 小時）
    SNOOZE_OPTIONS_MINUTES: tuple[int, ...] = (5, 10, 30, 60)
    MAX_SNOOZE_MINUTES: int = 24 * 60

    def __init__(self, config_manager: ConfigManager, notify_callback: Callable[[TypedEvent], None]):
        """
        初始化提醒服務。

        Args:
            config_manager: 設定管理器
            notify_callback: 型別化事件通知回調
        """
        self.config_manager = config_manager
        self.notify = notify_callback
        self.strategy = ReminderStrategy()
        self._last_weekly_minute_key: str = ""

    @property
    def config(self) -> dict[str, Any]:
        return self.config_manager.load_config()

    def add_reminder(
        self,
        time_data: Any,
        message: str,
        weekdays: list[str],
        original_reminder: dict[str, Any] | None = None,
        title: str = "",
        allow_during_quiet: bool = False,
    ) -> None:
        """新增或以單次設定寫入更新提醒。"""
        is_update = original_reminder is not None

        if weekdays:
            # 週期性提醒
            reminder_data = {
                "time": time_data,
                "message": message,
                "weekdays": weekdays,
                "title": title,
                "allow_during_quiet": bool(allow_during_quiet),
            }
        else:
            # 單次提醒
            reminder_data = {
                "datetime": time_data.strftime('%Y-%m-%d %H:%M:%S'),
                "message": message,
                "weekdays": [],
                "title": title,
                "allow_during_quiet": bool(allow_during_quiet),
            }

        config = self.config
        reminders = list(config.get('reminders', []))
        if is_update:
            try:
                reminders.remove(original_reminder)
            except ValueError:
                pass

        reminders.append(reminder_data)
        config['reminders'] = reminders
        config['reminders'] = sorted(
            config['reminders'],
            key=lambda r: str(r.get('datetime') or r.get('time') or '')
        )
        persist_config(self.config_manager, config)

        if is_update:
            self.notify(ReminderUpdated(reminder_data))
        else:
            self.notify(ReminderAdded(reminder_data))

    def delete_reminder(self, reminder_to_delete: dict[str, Any], notify: bool = True) -> None:
        """
        刪除提醒。

        以「全欄位相等」做比對，僅移除第一筆相符的提醒；如有多筆完全重複的提醒，
        其餘不會被誤刪。
        """
        config = self.config
        reminders = config.get('reminders', [])
        for idx, existing in enumerate(reminders):
            if existing == reminder_to_delete:
                del reminders[idx]
                self._save_config(config)
                if notify:
                    self.notify(ReminderDeleted(reminder_to_delete))
                return

    def snooze_reminder(
        self,
        reminder: dict[str, Any],
        minutes: int,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        """
        將已觸發的提醒延後，建立一筆 N 分鐘後觸發的單次提醒。

        Args:
            reminder: 已觸發的提醒（週期或單次皆可）
            minutes: 延後分鐘數，必須介於 1 與 ``MAX_SNOOZE_MINUTES`` 之間
            now: 可選的當前時間，便於測試

        Returns:
            新建立的單次提醒資料

        Raises:
            ValueError: 延後分鐘數超出允許範圍
        """
        if not isinstance(minutes, int) or isinstance(minutes, bool) or not 1 <= minutes <= self.MAX_SNOOZE_MINUTES:
            raise ValueError(f"延後分鐘數必須介於 1 到 {self.MAX_SNOOZE_MINUTES}")

        due = (now or datetime.now()).replace(microsecond=0) + timedelta(minutes=minutes)
        snoozed = {
            "datetime": due.strftime('%Y-%m-%d %H:%M:%S'),
            "message": reminder.get('message', ''),
            "weekdays": [],
            "title": reminder.get('title', ''),
        }
        if reminder.get('allow_during_quiet', False):
            snoozed['allow_during_quiet'] = True

        config = self.config
        config.setdefault('reminders', []).append(snoozed)
        config['reminders'] = sorted(
            config['reminders'],
            key=lambda r: r.get('datetime') or r.get('time') or ''
        )
        self._save_config(config)
        self.notify(ReminderSnoozed(snoozed, minutes))
        return snoozed

    def check_reminders(
        self,
        is_paused: bool,
        now: datetime | None = None,
        config: dict[str, Any] | None = None
    ) -> None:
        """
        檢查提醒。

        Args:
            is_paused: 是否暫停提醒
            now: 可選的當前時間快照
            config: 可選的設定快照；未提供時才從 ConfigManager 讀取
        """
        if is_paused:
            return

        current_time = now if now is not None else datetime.now()
        config_data = config if config is not None else self.config
        reminders = config_data.get('reminders', [])
        time_format = config_data.get('appearance', {}).get('time_formats', {}).get('24h', '%H:%M')
        triggered_reminders, self._last_weekly_minute_key = self.strategy.check(
            reminders, current_time, time_format=time_format,
            last_minute_key=self._last_weekly_minute_key,
        )

        reminders_to_delete = [reminder for reminder in triggered_reminders if not reminder.get('weekdays')]
        if reminders_to_delete:
            updated_config = copy.deepcopy(config_data) if config is not None else config_data
            for reminder in reminders_to_delete:
                if reminder in updated_config.get('reminders', []):
                    updated_config['reminders'].remove(reminder)
            self._save_config(updated_config)

        for reminder in triggered_reminders:
            self.notify(ReminderDue(reminder))

    def remove_expired_reminders(self) -> None:
        """移除過期提醒。"""
        now = datetime.now()
        config = self.config
        reminders = config.get('reminders', [])
        original_count = len(reminders)

        active_reminders = []
        for r in reminders:
            if r.get('weekdays'): # 保留週期性提醒
                active_reminders.append(r)
            elif 'datetime' in r:
                try:
                    reminder_time = datetime.strptime(r['datetime'], '%Y-%m-%d %H:%M:%S')
                except (TypeError, ValueError):
                    continue
                if reminder_time > now:
                    active_reminders.append(r)

        if len(active_reminders) < original_count:
            config['reminders'] = active_reminders
            self._save_config(config)

    def _save_config(self, config: dict[str, Any]) -> None:
        """儲存設定。"""
        persist_config(self.config_manager, config)
