"""UI 事件路由測試。"""
import unittest
from unittest.mock import MagicMock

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
    VacationScheduleAdded,
    VacationScheduleDeleted,
    VacationScheduleUpdated,
    VacationToggled,
)
from ui.event_router import build_event_handlers


class TestEventRouter(unittest.TestCase):
    def test_routes_all_observed_events_by_concrete_type(self) -> None:
        controller = MagicMock()
        handlers = build_event_handlers(controller)

        self.assertEqual(
            set(handlers),
            {
                PomodoroPhaseChanged,
                PomodoroTick,
                PomodoroPhaseCompleted,
                PomodoroPauseToggled,
                ReminderDue,
                ReminderSnoozed,
                CountdownStarted,
                CountdownTick,
                CountdownPauseToggled,
                CountdownCancelled,
                CountdownFinished,
                TimezonesUpdated,
                ReminderAdded,
                ReminderUpdated,
                ReminderDeleted,
                HourlyWebUpdated,
                HourlyWebPauseToggled,
                ReminderPauseToggled,
                VacationToggled,
                VacationScheduleAdded,
                VacationScheduleDeleted,
                VacationScheduleUpdated,
                NotificationsChanged,
                NotificationsReleased,
                TodoUpdated,
                TodoDue,
                TodoRemindToggled,
                CalendarEventUpcoming,
                CalendarEventStarted,
                CalendarEventEnded,
                ScreenshotTriggered,
                PersistenceFailed,
                BrowserPreferenceUpdated,
                BrowserOpenFailed,
            },
        )
        event = ReminderDue({'message': 'hello'})
        handlers[type(event)](event)
        controller.on_reminder_due.assert_called_once_with(event)

    def test_routes_persistence_failure(self) -> None:
        controller = MagicMock()
        event = PersistenceFailed("設定", "無法儲存")

        build_event_handlers(controller)[PersistenceFailed](event)

        controller.on_persistence_failed.assert_called_once_with(event)


if __name__ == '__main__':
    unittest.main()
