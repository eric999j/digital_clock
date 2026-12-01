"""型別化 Observer 事件契約。"""
from __future__ import annotations

from dataclasses import dataclass, fields
from typing import Any, ClassVar

from core.events import Events


class TypedEvent:
    """所有 Observer 事件的基底；子類別以欄位定義強型別 payload。"""

    name: ClassVar[str]

    @property
    def args(self) -> tuple[Any, ...]:
        """依宣告順序回傳 payload，供單一 UI handler 路由。"""
        return tuple(getattr(self, field.name) for field in fields(self))


@dataclass(frozen=True)
class PomodoroPhaseChanged(TypedEvent):
    """番茄鐘階段改變。"""

    phase: str
    name: ClassVar[str] = Events.POMODORO_PHASE_CHANGE


@dataclass(frozen=True)
class PomodoroTick(TypedEvent):
    """番茄鐘每秒更新。"""

    phase: str
    remaining_seconds: int
    name: ClassVar[str] = Events.POMODORO_TICK


@dataclass(frozen=True)
class PomodoroPhaseCompleted(TypedEvent):
    """番茄鐘階段完成。"""

    new_phase: str
    name: ClassVar[str] = Events.POMODORO_PHASE_COMPLETE


@dataclass(frozen=True)
class PomodoroPauseToggled(TypedEvent):
    """番茄鐘暫停狀態改變。"""

    is_paused: bool
    name: ClassVar[str] = Events.POMODORO_PAUSE_TOGGLED


@dataclass(frozen=True)
class ReminderDue(TypedEvent):
    """提醒到期。"""

    reminder: dict[str, Any]
    name: ClassVar[str] = Events.REMINDER_DUE


@dataclass(frozen=True)
class ReminderAdded(TypedEvent):
    """新增提醒。"""

    reminder: dict[str, Any]
    name: ClassVar[str] = Events.REMINDER_ADDED


@dataclass(frozen=True)
class ReminderDeleted(TypedEvent):
    """刪除提醒。"""

    reminder: dict[str, Any]
    name: ClassVar[str] = Events.REMINDER_DELETED


@dataclass(frozen=True)
class ReminderUpdated(TypedEvent):
    """更新提醒。"""

    reminder: dict[str, Any]
    name: ClassVar[str] = Events.REMINDER_UPDATED


@dataclass(frozen=True)
class ReminderPauseToggled(TypedEvent):
    """一般提醒暫停狀態改變。"""

    is_paused: bool
    name: ClassVar[str] = Events.REMINDER_PAUSE_TOGGLED


@dataclass(frozen=True)
class ReminderSnoozed(TypedEvent):
    """提醒延後。"""

    reminder: dict[str, Any]
    minutes: int
    name: ClassVar[str] = Events.REMINDER_SNOOZED


@dataclass(frozen=True)
class CountdownStarted(TypedEvent):
    """倒數開始。"""

    seconds: int
    label: str
    name: ClassVar[str] = Events.COUNTDOWN_STARTED


@dataclass(frozen=True)
class CountdownTick(TypedEvent):
    """倒數每秒更新。"""

    remaining_seconds: int
    label: str
    name: ClassVar[str] = Events.COUNTDOWN_TICK


@dataclass(frozen=True)
class CountdownPauseToggled(TypedEvent):
    """倒數暫停狀態改變。"""

    is_paused: bool
    remaining_seconds: int
    label: str
    name: ClassVar[str] = Events.COUNTDOWN_PAUSE_TOGGLED


@dataclass(frozen=True)
class CountdownFinished(TypedEvent):
    """倒數完成。"""

    label: str
    total_seconds: int
    name: ClassVar[str] = Events.COUNTDOWN_FINISHED


@dataclass(frozen=True)
class CountdownCancelled(TypedEvent):
    """倒數取消。"""

    label: str
    name: ClassVar[str] = Events.COUNTDOWN_CANCELLED


@dataclass(frozen=True)
class TimezonesUpdated(TypedEvent):
    """已選時區更新。"""

    selected: list[str]
    name: ClassVar[str] = Events.TIMEZONES_UPDATED


@dataclass(frozen=True)
class HourlyWebDue(TypedEvent):
    """整點啟動目標已執行。"""

    target: str
    name: ClassVar[str] = Events.HOURLY_WEB_DUE


@dataclass(frozen=True)
class HourlyWebUpdated(TypedEvent):
    """整點啟動設定更新。"""

    name: ClassVar[str] = Events.HOURLY_WEB_UPDATED


@dataclass(frozen=True)
class HourlyWebPauseToggled(TypedEvent):
    """整點啟動暫停狀態改變。"""

    is_paused: bool
    name: ClassVar[str] = Events.HOURLY_WEB_PAUSE_TOGGLED


@dataclass(frozen=True)
class TodoUpdated(TypedEvent):
    """待辦數量更新。"""

    pending_count: int
    name: ClassVar[str] = Events.TODO_UPDATED


@dataclass(frozen=True)
class TodoDue(TypedEvent):
    """待辦到期提醒。"""

    items: list[dict[str, Any]]
    name: ClassVar[str] = Events.TODO_DUE


@dataclass(frozen=True)
class TodoRemindToggled(TypedEvent):
    """整點待辦提醒開關改變。"""

    enabled: bool
    name: ClassVar[str] = Events.TODO_REMIND_TOGGLED


@dataclass(frozen=True)
class VacationToggled(TypedEvent):
    """勿擾休假狀態改變。"""

    active: bool
    name: ClassVar[str] = Events.VACATION_TOGGLED


@dataclass(frozen=True)
class VacationScheduleAdded(TypedEvent):
    """新增勿擾排程。"""

    schedule: dict[str, Any]
    name: ClassVar[str] = Events.VACATION_SCHEDULE_ADDED


@dataclass(frozen=True)
class VacationScheduleDeleted(TypedEvent):
    """刪除勿擾排程。"""

    schedule: dict[str, Any]
    name: ClassVar[str] = Events.VACATION_SCHEDULE_DELETED


@dataclass(frozen=True)
class VacationScheduleUpdated(TypedEvent):
    """更新勿擾排程。"""

    schedule: dict[str, Any] | list[dict[str, Any]]
    name: ClassVar[str] = Events.VACATION_SCHEDULE_UPDATED


@dataclass(frozen=True)
class CalendarEventUpcoming(TypedEvent):
    """行事曆事件即將開始。"""

    summary: str
    minutes: int
    name: ClassVar[str] = Events.CALENDAR_EVENT_UPCOMING


@dataclass(frozen=True)
class CalendarEventStarted(TypedEvent):
    """行事曆事件已開始。"""

    summary: str
    name: ClassVar[str] = Events.CALENDAR_EVENT_STARTED


@dataclass(frozen=True)
class CalendarEventEnded(TypedEvent):
    """行事曆事件已結束。"""

    name: ClassVar[str] = Events.CALENDAR_EVENT_ENDED


@dataclass(frozen=True)
class OpenReminderWindow(TypedEvent):
    """要求 UI 開啟提醒設定視窗。"""

    reminder: dict[str, Any] | None = None
    name: ClassVar[str] = Events.OPEN_REMINDER_WINDOW


@dataclass(frozen=True)
class OpenHourlyWebWindow(TypedEvent):
    """要求 UI 開啟整點啟動設定視窗。"""

    name: ClassVar[str] = Events.OPEN_HOURLY_WEB_WINDOW


@dataclass(frozen=True)
class OpenVacationScheduleWindow(TypedEvent):
    """要求 UI 開啟勿擾排程視窗。"""

    schedule: dict[str, Any] | None = None
    name: ClassVar[str] = Events.OPEN_VACATION_SCHEDULE_WINDOW


@dataclass(frozen=True)
class OpenCountdownWindow(TypedEvent):
    """要求 UI 開啟倒數視窗。"""

    name: ClassVar[str] = Events.OPEN_COUNTDOWN_WINDOW


@dataclass(frozen=True)
class OpenCalendarSyncWindow(TypedEvent):
    """要求 UI 開啟行事曆同步設定視窗。"""

    name: ClassVar[str] = Events.OPEN_CALENDAR_SYNC_WINDOW


@dataclass(frozen=True)
class OpenTodoWindow(TypedEvent):
    """要求 UI 開啟待辦視窗。"""

    name: ClassVar[str] = Events.OPEN_TODO_WINDOW


@dataclass(frozen=True)
class ScreenshotTriggered(TypedEvent):
    """使用者觸發截圖快捷鍵。"""

    name: ClassVar[str] = Events.SCREENSHOT_TRIGGERED


@dataclass(frozen=True)
class AppStateChanged(TypedEvent):
    """跨模組應用狀態更新。"""

    snapshot: Any
    name: ClassVar[str] = Events.APP_STATE_CHANGED


@dataclass(frozen=True)
class NotificationAdded(TypedEvent):
    """通知中心新增一則通知。"""

    item: Any
    name: ClassVar[str] = Events.NOTIFICATION_ADDED


@dataclass(frozen=True)
class NotificationsChanged(TypedEvent):
    """通知未讀數更新。"""

    unread_count: int
    name: ClassVar[str] = Events.NOTIFICATIONS_CHANGED


@dataclass(frozen=True)
class NotificationsReleased(TypedEvent):
    """安靜狀態結束後釋出通知摘要。"""

    summaries: list[dict[str, Any]]
    name: ClassVar[str] = Events.NOTIFICATIONS_RELEASED


@dataclass(frozen=True)
class OpenNotificationCenter(TypedEvent):
    """要求 UI 開啟通知中心。"""

    name: ClassVar[str] = Events.OPEN_NOTIFICATION_CENTER
