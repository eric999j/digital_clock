"""數位時鐘 UI 事件路由。"""
from collections.abc import Callable
from typing import TYPE_CHECKING

from core.typed_events import (
    BrowserOpenFailed,
    BrowserPreferenceUpdated,
    CalendarEventEnded,
    CalendarEventStarted,
    CalendarEventUpcoming,
    CountdownCancelled,
    CountdownFinished,
    CountdownPauseToggled,
    CountdownStarted,
    CountdownTick,
    HourlyWebPauseToggled,
    HourlyWebUpdated,
    NotificationsChanged,
    NotificationsReleased,
    PersistenceFailed,
    PomodoroPauseToggled,
    PomodoroPhaseChanged,
    PomodoroPhaseCompleted,
    PomodoroTick,
    ReminderAdded,
    ReminderDeleted,
    ReminderDue,
    ReminderPauseToggled,
    ReminderSnoozed,
    ReminderUpdated,
    ScreenshotTriggered,
    TimezonesUpdated,
    TodoDue,
    TodoRemindToggled,
    TodoUpdated,
    TypedEvent,
    VacationScheduleAdded,
    VacationScheduleDeleted,
    VacationScheduleUpdated,
    VacationToggled,
)

if TYPE_CHECKING:
    from ui.feature_event_controller import FeatureEventController

EventHandler = Callable[[TypedEvent], None]


def build_event_handlers(
    controller: "FeatureEventController",
) -> dict[type[TypedEvent], EventHandler]:
    """建立具體 TypedEvent 類別與 UI 事件處理器的路由表。"""
    return {
        PomodoroPhaseChanged: controller.on_pomodoro_phase_change,
        PomodoroTick: controller.on_pomodoro_tick,
        PomodoroPhaseCompleted: controller.on_pomodoro_phase_complete,
        PomodoroPauseToggled: controller.on_pomodoro_pause_toggled,
        ReminderDue: controller.on_reminder_due,
        ReminderSnoozed: controller.on_reminder_snoozed,
        CountdownStarted: controller.on_countdown_changed,
        CountdownTick: controller.on_countdown_changed,
        CountdownPauseToggled: controller.on_countdown_changed,
        CountdownCancelled: controller.on_countdown_changed,
        CountdownFinished: controller.on_countdown_finished,
        TimezonesUpdated: controller.on_timezones_updated,
        ReminderAdded: controller.on_reminder_added,
        ReminderUpdated: controller.on_reminder_updated,
        ReminderDeleted: controller.on_reminder_deleted,
        HourlyWebUpdated: controller.on_hourly_web_updated,
        HourlyWebPauseToggled: controller.on_hourly_web_pause_toggled,
        ReminderPauseToggled: controller.on_reminder_pause_toggled,
        VacationToggled: controller.on_vacation_toggled,
        VacationScheduleAdded: controller.on_vacation_schedule_added,
        VacationScheduleDeleted: controller.on_vacation_schedule_deleted,
        VacationScheduleUpdated: controller.on_vacation_schedule_updated,
        NotificationsChanged: controller.on_notifications_changed,
        NotificationsReleased: controller.on_notifications_released,
        TodoUpdated: controller.on_todo_updated,
        TodoDue: controller.on_todo_due,
        TodoRemindToggled: controller.on_todo_remind_toggled,
        CalendarEventUpcoming: controller.on_calendar_event_upcoming,
        CalendarEventStarted: controller.on_calendar_event_started,
        CalendarEventEnded: controller.on_calendar_event_ended,
        ScreenshotTriggered: controller.on_screenshot_triggered,
        PersistenceFailed: controller.on_persistence_failed,
        BrowserPreferenceUpdated: controller.on_browser_preference_updated,
        BrowserOpenFailed: controller.on_browser_open_failed,
    }
