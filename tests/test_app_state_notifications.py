"""AppState 跨模組狀態與 NotificationCenter 統一通知中心測試，並驗證兩者在 ClockLogic 派發下協同運作。"""
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import MagicMock

from core.app_state import AppState, AppStateSnapshot
from core.clock_logic import ClockLogic
from core.events import Events
from core.observer import Observer
from core.typed_events import (
    AppStateChanged,
    CalendarEventEnded,
    CalendarEventStarted,
    CalendarEventUpcoming,
    CountdownFinished,
    CountdownPauseToggled,
    CountdownStarted,
    HourlyWebPauseToggled,
    NotificationAdded,
    NotificationsChanged,
    NotificationsReleased,
    PomodoroPauseToggled,
    PomodoroPhaseChanged,
    PomodoroPhaseCompleted,
    PomodoroTick,
    ReminderDue,
    ReminderPauseToggled,
    TodoDue,
    TodoUpdated,
    VacationToggled,
)
from services.notification_center import (
    SOURCE_CALENDAR,
    SOURCE_COUNTDOWN,
    SOURCE_POMODORO,
    SOURCE_REMINDER,
    SOURCE_TODO,
    NotificationCenter,
)
from ui.notification_window import NotificationWindow


class TestAppState(unittest.TestCase):
    def setUp(self) -> None:
        self.notify = MagicMock()
        self.state = AppState(self.notify)

    def test_defaults_are_idle(self) -> None:
        self.assertEqual(self.state.snapshot, AppStateSnapshot())
        self.assertFalse(self.state.snapshot.is_quiet)

    def test_pomodoro_focus_is_quiet_until_paused_or_stopped(self) -> None:
        self.state.update(PomodoroPhaseChanged("FOCUS"))
        self.assertTrue(self.state.snapshot.is_focusing)
        self.assertTrue(self.state.snapshot.is_quiet)
        self.state.update(PomodoroPauseToggled(True))
        self.assertFalse(self.state.snapshot.is_quiet)
        self.state.update(PomodoroPauseToggled(False))
        self.state.update(PomodoroPhaseChanged("IDLE"))
        self.assertFalse(self.state.snapshot.is_quiet)

    def test_countdown_lifecycle(self) -> None:
        self.state.update(CountdownStarted(60, "x"))
        self.assertTrue(self.state.snapshot.countdown_active)
        self.state.update(CountdownPauseToggled(True, 30, "x"))
        self.assertTrue(self.state.snapshot.countdown_paused)
        self.state.update(CountdownFinished("x", 60))
        self.assertEqual((self.state.snapshot.countdown_active, self.state.snapshot.countdown_paused),
                         (False, False))

    def test_vacation_pause_todo_and_meeting(self) -> None:
        self.state.update(VacationToggled(True))
        self.state.update(ReminderPauseToggled(True))
        self.state.update(HourlyWebPauseToggled(True))
        self.state.update(TodoUpdated(4))
        self.state.update(CalendarEventStarted("會議"))
        snap = self.state.snapshot
        self.assertEqual((snap.on_vacation, snap.reminders_paused, snap.hourly_web_paused, snap.todo_pending,
                          snap.in_meeting), (True, True, True, 4, True))
        self.state.update(CalendarEventEnded())
        self.assertFalse(self.state.snapshot.in_meeting)

    def test_notifies_only_when_snapshot_changes(self) -> None:
        self.state.update(TodoUpdated(2))
        self.state.update(TodoUpdated(2))
        self.state.update(PomodoroTick("FOCUS", 10))
        self.state.update(AppStateChanged(self.state.snapshot))
        self.notify.assert_called_once()
        emitted = self.notify.call_args.args[0]
        self.assertIsInstance(emitted, AppStateChanged)
        self.assertEqual(emitted.snapshot.todo_pending, 2)

    def test_ignores_events_without_state_changes(self) -> None:
        self.state.update(PomodoroTick("FOCUS", 10))
        self.state.update(ReminderDue({"title": "提醒"}))
        self.assertEqual(self.state.snapshot.todo_pending, 0)

    def test_sync_seeds_initial_state(self) -> None:
        self.state.sync(on_vacation=True, todo_pending=3)
        self.assertTrue(self.state.snapshot.on_vacation)
        self.assertEqual(self.state.snapshot.todo_pending, 3)


class TestNotificationCenter(unittest.TestCase):
    def setUp(self) -> None:
        self.notify = MagicMock()
        self.now = datetime(2026, 11, 12, 9, 0, 0)
        self.center = NotificationCenter(self.notify, max_items=3, clock=lambda: self.now)

    def test_collects_all_four_module_sources(self) -> None:
        self.center.update(PomodoroPhaseCompleted("SHORT_BREAK"))
        self.center.update(ReminderDue({'title': '喝水', 'message': ''}))
        self.center.update(TodoDue([{'status': 'overdue', 'text': '秘密'}, {'status': 'today'}]))
        self.center.update(CalendarEventUpcoming("週會", 5))
        items = self.center.items()
        self.assertEqual([i.source for i in items], [SOURCE_CALENDAR, SOURCE_TODO, SOURCE_REMINDER, SOURCE_POMODORO]
                         [:3])  # max_items=3 丟棄最舊
        self.assertIn("5 分鐘", items[0].message)
        self.assertEqual(items[1].message, "逾期 1 項、今日到期 1 項")
        self.assertNotIn("秘密", items[1].message)  # 待辦文字不進通知中心

    def test_countdown_and_pomodoro_text(self) -> None:
        self.center.update(PomodoroPhaseCompleted("FOCUS"))
        self.center.update(CountdownFinished("泡麵", 180))
        countdown, pomodoro = self.center.items()
        self.assertEqual(countdown.source, SOURCE_COUNTDOWN)
        self.assertIn("泡麵", countdown.message)
        self.assertEqual(pomodoro.source, SOURCE_POMODORO)
        self.assertIn("專注", pomodoro.message)

    def test_unread_and_mark_read_and_clear(self) -> None:
        self.center.update(ReminderDue({'title': 'a'}))
        self.center.update(ReminderDue({'title': 'b'}))
        self.assertEqual(self.center.unread_count(), 2)
        self.notify.reset_mock()
        self.center.mark_all_read()
        self.notify.assert_called_once_with(NotificationsChanged(0))
        self.notify.reset_mock()
        self.center.mark_all_read()  # 已全讀：不重複通知
        self.notify.assert_not_called()
        self.center.clear()
        self.assertEqual(self.center.items(), [])

    def test_emits_added_and_changed_and_ignores_other_events(self) -> None:
        self.center.update(TodoUpdated(5))
        self.center.update(NotificationAdded(object()))
        self.notify.assert_not_called()
        self.center.update(CountdownFinished("", 10))
        events = [c.args[0] for c in self.notify.call_args_list]
        self.assertEqual([type(event) for event in events], [NotificationAdded, NotificationsChanged])

    def test_source_filter_and_history_cap(self) -> None:
        for i in range(5):
            self.center.update(ReminderDue({'title': str(i)}))
        self.assertEqual([i.title for i in self.center.items(SOURCE_REMINDER)], ["4", "3", "2"])
        self.assertEqual(self.center.items(SOURCE_TODO), [])
        self.assertEqual(self.center.get_item(3).title, "2")
        self.assertIsNone(self.center.get_item(999))

    def test_quiet_period_defers_and_releases_grouped_summary(self) -> None:
        state = SimpleNamespace(is_quiet=True)
        center = NotificationCenter(
            self.notify,
            state_getter=lambda: state,
        )

        center.update(ReminderDue({'title': '喝水'}))
        center.update(ReminderDue({'title': '休息'}))
        center.update(TodoDue([{'status': 'today', 'priority': 'normal'}]))

        self.assertTrue(all(item.deferred for item in center.items()))
        state.is_quiet = False
        center.update(AppStateChanged(state))

        released = next(
            call.args[0].summaries
            for call in self.notify.call_args_list
            if isinstance(call.args[0], NotificationsReleased)
        )
        self.assertEqual(
            {(item['source'], item['count']) for item in released},
            {(SOURCE_REMINDER, 2), (SOURCE_TODO, 1)},
        )
        self.assertTrue(all(not item.deferred for item in center.items()))

    def test_quiet_period_allows_configured_urgent_exceptions(self) -> None:
        state = SimpleNamespace(is_quiet=True)
        center = NotificationCenter(
            self.notify,
            state_getter=lambda: state,
        )

        self.assertFalse(center.should_defer(ReminderDue({'allow_during_quiet': True})))
        self.assertFalse(center.should_defer(TodoDue([{'priority': 'high'}])))
        self.assertTrue(center.should_defer(ReminderDue({'allow_during_quiet': False})))

    def test_queue_can_be_disabled_in_settings(self) -> None:
        config = {
            'notifications': {
                'queue_during_quiet': False,
                'allow_high_priority_todo': True,
                'allow_reminder_override': True,
            },
        }
        manager = MagicMock()
        manager.load_config.return_value = config
        center = NotificationCenter(
            self.notify,
            config_manager=manager,
            state_getter=lambda: SimpleNamespace(is_quiet=True),
        )

        self.assertFalse(center.should_defer(CountdownFinished('', 60)))
        settings = center.update_settings(queue_during_quiet=True)
        self.assertTrue(settings['queue_during_quiet'])
        manager.save_config.assert_called_once()


class TestNotificationWindow(unittest.TestCase):
    def test_double_click_opens_view_only_popup_without_snooze(self) -> None:
        notification = MagicMock(id=7, title="喝水", message="記得喝水")
        window = NotificationWindow.__new__(NotificationWindow)
        window.tree = MagicMock()
        window.tree.identify_row.return_value = "7"
        window.center = MagicMock()
        window.center.get_item.return_value = notification
        window.theme = {'bg': '#123456', 'fg': '#ffffff'}

        with unittest.mock.patch(
            'ui.notification_window.show_reminder_popup_window',
        ) as show_popup:
            window._on_double_click(SimpleNamespace(y=42))

        show_popup.assert_called_once_with(
            window,
            "記得喝水",
            window.theme,
            title="喝水",
            ok_text="關閉",
        )


class _Recorder(Observer):
    def __init__(self) -> None:
        self.events: list[str] = []

    def update(self, event) -> None:
        self.events.append(event.name)


class TestClockLogicIntegration(unittest.TestCase):
    def _logic(self) -> ClockLogic:
        logic = ClockLogic.__new__(ClockLogic)
        logic._observers = []
        logic.app_state = AppState(logic.notify_observers)
        logic.notification_center = NotificationCenter(logic.notify_observers)
        logic.add_observer(logic.app_state)
        logic.add_observer(logic.notification_center)
        return logic

    def test_one_event_updates_state_and_center_without_loops(self) -> None:
        logic = self._logic()
        recorder = _Recorder()
        logic.add_observer(recorder)

        logic.notify_observers(CalendarEventStarted("週會"))

        self.assertTrue(logic.app_state.snapshot.in_meeting)
        self.assertEqual(logic.notification_center.items()[0].source, SOURCE_CALENDAR)
        self.assertEqual(recorder.events.count(Events.APP_STATE_CHANGED), 1)
        self.assertEqual(recorder.events.count(Events.NOTIFICATION_ADDED), 1)
        self.assertEqual(recorder.events.count(Events.NOTIFICATIONS_CHANGED), 1)

    def test_open_notification_center_dispatches_event(self) -> None:
        logic = self._logic()
        recorder = _Recorder()
        logic.add_observer(recorder)
        logic.open_notification_center()
        self.assertEqual(recorder.events, [Events.OPEN_NOTIFICATION_CENTER])


if __name__ == '__main__':
    unittest.main()
