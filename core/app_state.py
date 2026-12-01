"""跨模組應用程式狀態：由事件彙整番茄鐘、倒數、勿擾、暫停、待辦與行事曆的即時狀態。"""
import logging
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any

from core.observer import Observer
from core.typed_events import (
    AppStateChanged,
    CalendarEventEnded,
    CalendarEventStarted,
    CountdownCancelled,
    CountdownFinished,
    CountdownPauseToggled,
    CountdownStarted,
    HourlyWebPauseToggled,
    PomodoroPauseToggled,
    PomodoroPhaseChanged,
    ReminderPauseToggled,
    TodoUpdated,
    TypedEvent,
    VacationToggled,
)

logger = logging.getLogger(__name__)

POMODORO_IDLE = "IDLE"


@dataclass(frozen=True)
class AppStateSnapshot:
    """某一時刻的跨模組狀態（不可變，可直接比較是否改變）。"""

    pomodoro_phase: str = POMODORO_IDLE
    pomodoro_paused: bool = False
    countdown_active: bool = False
    countdown_paused: bool = False
    on_vacation: bool = False
    reminders_paused: bool = False
    hourly_web_paused: bool = False
    todo_pending: int = 0
    in_meeting: bool = False

    @property
    def is_focusing(self) -> bool:
        """是否正在專注（番茄鐘專注階段且未暫停）。"""
        return self.pomodoro_phase == "FOCUS" and not self.pomodoro_paused

    @property
    def is_quiet(self) -> bool:
        """使用者是否不宜被打擾：勿擾、會議中或專注中。"""
        return self.on_vacation or self.in_meeting or self.is_focusing


class AppState(Observer):
    """單一狀態來源：訂閱事件更新快照，快照改變時才發出 ``APP_STATE_CHANGED``。

    倒數／番茄鐘的 tick 不會改變快照，因此不會造成事件洪水。
    """

    def __init__(self, notify_callback: Callable[[TypedEvent], None]) -> None:
        """
        Args:
            notify_callback: 型別化事件通知回調，通常為 ``ClockLogic.notify_observers``
        """
        self.notify = notify_callback
        self._snapshot = AppStateSnapshot()

    @property
    def snapshot(self) -> AppStateSnapshot:
        return self._snapshot

    def sync(self, **fields: Any) -> None:
        """以權威來源直接設定欄位（啟動時用既有設定初始化）。"""
        self._apply(**fields)

    def update(self, event: TypedEvent) -> None:
        """依事件更新狀態；不認得的事件（含自己發出的）一律忽略。"""
        changes = self._changes_for(event)
        if changes:
            self._apply(**changes)

    @staticmethod
    def _changes_for(event: TypedEvent) -> dict[str, Any]:
        if isinstance(event, PomodoroPhaseChanged):
            return {'pomodoro_phase': str(event.phase or POMODORO_IDLE),
                    'pomodoro_paused': False}
        if isinstance(event, PomodoroPauseToggled):
            return {'pomodoro_paused': bool(event.is_paused)}
        if isinstance(event, CountdownStarted):
            return {'countdown_active': True, 'countdown_paused': False}
        if isinstance(event, CountdownPauseToggled):
            return {'countdown_active': True, 'countdown_paused': bool(event.is_paused)}
        if isinstance(event, CountdownCancelled | CountdownFinished):
            return {'countdown_active': False, 'countdown_paused': False}
        if isinstance(event, VacationToggled):
            return {'on_vacation': bool(event.active)}
        if isinstance(event, ReminderPauseToggled):
            return {'reminders_paused': bool(event.is_paused)}
        if isinstance(event, HourlyWebPauseToggled):
            return {'hourly_web_paused': bool(event.is_paused)}
        if isinstance(event, TodoUpdated):
            return {'todo_pending': max(event.pending_count, 0)}
        if isinstance(event, CalendarEventStarted):
            return {'in_meeting': True}
        if isinstance(event, CalendarEventEnded):
            return {'in_meeting': False}
        return {}

    def _apply(self, **fields: Any) -> None:
        updated = replace(self._snapshot, **fields)
        if updated == self._snapshot:
            return
        self._snapshot = updated
        self.notify(AppStateChanged(updated))
