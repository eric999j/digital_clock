"""覆蓋率邊界與介面轉送契約測試。"""
import stat
import subprocess
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import MagicMock, call, patch

from core.clock_logic_facade import ClockLogicFacade
from core.file_security import (
    _protected_dirs,
    is_overly_permissive,
    restrict_to_owner,
)
from services.calendar_sync_service import (
    _MAX_ICS_BYTES,
    CalendarSyncService,
    normalize_ics_url,
)
from services.pause_manager import PauseManager
from ui.calendar_sync_window import CalendarSyncWindow
from ui.countdown_window import CountdownWindow


class TestFileSecurityBoundaries(unittest.TestCase):
    """驗證權限收斂在不同平台與失敗情境下不會誤報成功。"""

    def setUp(self) -> None:
        _protected_dirs.clear()

    def tearDown(self) -> None:
        _protected_dirs.clear()

    @patch("core.file_security.os.name", "posix")
    @patch("core.file_security.os.chmod")
    def test_posix_restricts_and_reports_failures(self, chmod: MagicMock) -> None:
        path = MagicMock()
        self.assertTrue(restrict_to_owner(path))
        chmod.assert_called_once_with(path, 0o600)

        chmod.side_effect = OSError("denied")
        self.assertFalse(restrict_to_owner(path))

    @patch("core.file_security.getpass.getuser", return_value="clock-user")
    @patch("core.file_security.subprocess.run")
    @patch("core.file_security.os.name", "nt")
    def test_windows_restricts_each_directory_once(
        self,
        run: MagicMock,
        get_user: MagicMock,
    ) -> None:
        path = MagicMock()
        path.parent.resolve.return_value = "C:\\private"
        run.return_value.returncode = 0

        self.assertTrue(restrict_to_owner(path))
        self.assertTrue(restrict_to_owner(path))

        run.assert_called_once()
        self.assertIn("clock-user:(OI)(CI)F", run.call_args.args[0])
        get_user.assert_called_once()

    @patch("core.file_security.subprocess.run")
    @patch("core.file_security.os.name", "nt")
    def test_windows_restriction_failures_are_not_cached(self, run: MagicMock) -> None:
        path = MagicMock()
        path.parent.resolve.return_value = "C:\\private"

        run.side_effect = subprocess.TimeoutExpired("icacls", 10)
        self.assertFalse(restrict_to_owner(path))
        self.assertNotIn("C:\\private", _protected_dirs)

        run.side_effect = None
        run.return_value.returncode = 5
        self.assertFalse(restrict_to_owner(path))
        self.assertNotIn("C:\\private", _protected_dirs)

    @patch("core.file_security.os.name", "nt")
    def test_windows_skips_unix_permission_check(self) -> None:
        path = MagicMock()
        self.assertFalse(is_overly_permissive(path))
        path.stat.assert_not_called()

    @patch("core.file_security.os.name", "posix")
    def test_posix_permission_check_handles_inaccessible_paths(self) -> None:
        path = MagicMock()
        path.stat.return_value.st_mode = stat.S_IRUSR | stat.S_IWGRP
        self.assertTrue(is_overly_permissive(path))

        path.stat.return_value.st_mode = stat.S_IRUSR | stat.S_IWUSR
        self.assertFalse(is_overly_permissive(path))

        path.stat.side_effect = OSError("gone")
        self.assertFalse(is_overly_permissive(path))


class TestClockLogicFacadeBoundaries(unittest.TestCase):
    """驗證 UI 代理維持參數、回傳值與相容行為。"""

    def setUp(self) -> None:
        self.facade = ClockLogicFacade.__new__(ClockLogicFacade)
        self.facade.reminder_service = MagicMock()
        self.facade.countdown_service = MagicMock()
        self.facade.timezone_service = MagicMock()
        self.facade.check_coordinator = MagicMock()
        self.facade.hourly_service = MagicMock()
        self.facade.pause_manager = MagicMock()
        self.facade.vacation_schedule_service = MagicMock()
        self.facade.calendar_sync_service = MagicMock()
        self.facade.notification_center = MagicMock()
        self.facade.todo_service = MagicMock()
        self.facade.config_manager = MagicMock()

    def test_forwards_reminder_and_countdown_commands(self) -> None:
        reminder = {"message": "a"}
        self.facade.reminder_service.SNOOZE_OPTIONS_MINUTES = (5, 10)

        self.facade.add_reminder(
            "12:00", "訊息", ["MON"], reminder, "標題", True
        )
        self.facade.delete_reminder(reminder, notify=False)
        self.assertEqual(self.facade.get_snooze_options(), (5, 10))
        self.facade.snooze_reminder(reminder, 10)
        self.facade.start_countdown(60, "專注")
        self.facade.toggle_countdown_pause()
        self.facade.cancel_countdown()

        self.facade.reminder_service.add_reminder.assert_called_once_with(
            "12:00", "訊息", ["MON"], reminder, "標題", True
        )
        self.facade.reminder_service.delete_reminder.assert_called_once_with(
            reminder, False
        )
        self.facade.reminder_service.snooze_reminder.assert_called_once_with(
            reminder, 10
        )
        self.facade.countdown_service.start.assert_called_once_with(60, "專注")
        self.facade.countdown_service.toggle_pause.assert_called_once_with()
        self.facade.countdown_service.cancel.assert_called_once_with()

    def test_forwards_timezone_and_scheduling_queries(self) -> None:
        now = datetime(2026, 1, 2, 3, 4)
        config = {"timezones": ["UTC"]}
        zones = ({"UTC": "UTC"}, ["UTC"])
        self.facade.config_manager.load_config.return_value = config
        self.facade.timezone_service.get_zone_times.return_value = ["zone"]
        self.facade.timezone_service.available_zones.return_value = zones[0]
        self.facade.timezone_service.get_selected.return_value = zones[1]
        self.facade.timezone_service.toggle_zone.return_value = True

        self.assertEqual(self.facade.get_zone_times(now), ["zone"])
        self.assertTrue(self.facade.toggle_timezone("UTC"))
        self.assertEqual(self.facade.get_timezone_choices(), zones)
        self.facade.check_reminders(now)

        self.facade.config_manager.load_config.assert_called_once_with(
            read_only=True
        )
        self.facade.timezone_service.get_zone_times.assert_called_once_with(now, config)
        self.facade.check_coordinator.check.assert_called_once_with(now)

    def test_forwards_pause_vacation_and_hourly_commands(self) -> None:
        rules = [{"url": "https://example.invalid"}]
        schedule = {"start": "2026-01-01"}
        self.facade.pause_manager.get_pause_state.side_effect = [True, False, True]
        self.facade.vacation_schedule_service.list_schedules.return_value = [schedule]

        self.facade.update_hourly_web_reminder(rules, False)
        self.facade.toggle_hourly_web_pause()
        self.assertTrue(self.facade.is_hourly_web_paused())
        self.facade.toggle_reminder_pause()
        self.assertFalse(self.facade.is_reminder_paused())
        self.facade.toggle_vacation()
        self.assertTrue(self.facade.is_on_vacation())
        self.facade.add_vacation_schedule("2026-01-01", "2026-01-02", "休假")
        self.facade.delete_vacation_schedule(schedule)
        self.facade.update_vacation_schedule(
            schedule, "2026-01-03", "2026-01-04", "更新"
        )
        self.assertEqual(self.facade.list_vacation_schedules(), [schedule])

        self.facade.hourly_service.update_config.assert_called_once_with(rules, False)
        self.facade.pause_manager.toggle_pause.assert_has_calls(
            [call("hourly_web"), call("reminder")]
        )
        self.facade.pause_manager.toggle_vacation.assert_called_once_with()
        self.facade.pause_manager.get_pause_state.assert_has_calls(
            [call("hourly_web"), call("reminder"), call("vacation")]
        )
        self.facade.vacation_schedule_service.delete_schedule.assert_called_once_with(
            schedule
        )

    def test_forwards_calendar_notification_and_todo_settings(self) -> None:
        self.facade.calendar_sync_service.get_settings.return_value = {"enabled": True}
        self.facade.calendar_sync_service.test_connection.return_value = 3
        self.facade.notification_center.get_settings.return_value = {"quiet": True}
        self.facade.todo_service.is_remind_enabled.side_effect = [True, False]
        self.facade.todo_service.is_shown_in_info_bar.return_value = True

        self.assertEqual(
            self.facade.get_calendar_sync_settings(), {"enabled": True}
        )
        self.facade.update_calendar_sync_settings(
            True, "https://example.invalid/a.ics", 15, 10, False
        )
        self.assertEqual(
            self.facade.test_calendar_connection(
                "https://example.invalid/a.ics"
            ),
            3,
        )
        self.assertEqual(
            self.facade.get_notification_settings(), {"quiet": True}
        )
        self.facade.update_notification_settings(quiet=False)
        self.facade.toggle_todo_remind()
        self.assertFalse(self.facade.is_todo_remind_enabled())
        self.assertTrue(self.facade.is_todo_shown_in_info_bar())

        self.facade.calendar_sync_service.update_settings.assert_called_once_with(
            True, "https://example.invalid/a.ics", 15, 10, False
        )
        self.facade.notification_center.update_settings.assert_called_once_with(
            quiet=False
        )
        self.facade.todo_service.set_remind_enabled.assert_called_once_with(False)


class TestCalendarServiceBoundaries(unittest.TestCase):
    """驗證 URL、數值與快取邊界不影響既有同步狀態。"""

    def setUp(self) -> None:
        self.config = MagicMock()
        self.config.load_config.return_value = {
            "calendar_sync": {
                "enabled": True,
                "ics_url": "https://example.invalid/a.ics",
                "refresh_minutes": 15,
                "lead_minutes": 10,
            }
        }
        self.pause = MagicMock()
        self.notify = MagicMock()
        self.service = CalendarSyncService(
            self.config, self.notify, self.pause
        )

    def test_normalizes_webcal_and_clamps_invalid_numbers(self) -> None:
        self.assertEqual(
            normalize_ics_url("  webcal://example.invalid/a.ics  "),
            "https://example.invalid/a.ics",
        )
        self.assertEqual(normalize_ics_url(None), "")
        self.assertEqual(self.service._clamp("not-a-number", 15, 1, 1440), 15)
        self.assertEqual(self.service._clamp(-1, 15, 1, 1440), 1)
        self.assertEqual(self.service._clamp(2000, 15, 1, 1440), 1440)

    def test_fetch_rejects_invalid_url_and_oversized_content(self) -> None:
        with self.assertRaises(ValueError):
            self.service.fetch_events("http://example.invalid/a.ics")

        response = MagicMock()
        response.__enter__.return_value = response
        response.read.return_value = b"x" * (_MAX_ICS_BYTES + 1)
        with patch(
            "services.calendar_sync_service.urlopen", return_value=response
        ), self.assertRaises(ValueError):
            self.service.fetch_events("https://example.invalid/a.ics")

    def test_fetch_accepts_content_at_size_limit(self) -> None:
        payload = b"x" * _MAX_ICS_BYTES
        response = MagicMock()
        response.__enter__.return_value = response
        response.read.return_value = payload
        expected = [{"summary": "meeting"}]
        self.service.parse_events = MagicMock(return_value=expected)

        with patch(
            "services.calendar_sync_service.urlopen", return_value=response
        ):
            self.assertIs(
                self.service.fetch_events("webcal://example.invalid/a.ics"),
                expected,
            )

        response.read.assert_called_once_with(_MAX_ICS_BYTES + 1)
        self.service.parse_events.assert_called_once_with(payload, None)

    def test_sync_keeps_cached_events_on_failure_or_url_change(self) -> None:
        old_events = [{"summary": "old"}]
        self.service._events = old_events
        self.service._url = "https://example.invalid/a.ics"
        self.service.fetch_events = MagicMock(side_effect=OSError("offline"))

        self.service._sync(self.service._url)
        self.assertIs(self.service._events, old_events)

        self.service.fetch_events.side_effect = None

        def change_url(url: str) -> list[dict[str, str]]:
            self.service._url = "https://example.invalid/new.ics"
            return [{"summary": "stale"}]

        self.service.fetch_events.side_effect = change_url
        self.service._sync("https://example.invalid/a.ics")
        self.assertIs(self.service._events, old_events)

    def test_start_does_not_create_duplicate_worker(self) -> None:
        self.service._thread = MagicMock()
        self.service._thread.is_alive.return_value = True

        with patch("services.calendar_sync_service.threading.Thread") as thread:
            self.service.start()

        thread.assert_not_called()


class TestPauseManagerBoundaries(unittest.TestCase):
    """驗證未知鍵、空來源與只含自動休假來源的邊界。"""

    def setUp(self) -> None:
        self.config_manager = MagicMock()
        self.config_manager.load_config.return_value = {
            "reminder_paused": False,
            "hourly_web_reminder": {"paused": False},
            "on_vacation": False,
        }
        self.notify = MagicMock()
        self.manager = PauseManager(self.config_manager, self.notify)

    def test_invalid_pause_keys_are_noops(self) -> None:
        self.manager.set_pause_state("unknown", True)
        self.manager.toggle_pause("unknown")

        self.config_manager.save_config.assert_not_called()
        self.notify.assert_not_called()
        self.assertFalse(self.manager.is_manually_paused("unknown"))

    def test_blank_vacation_source_uses_manual_source(self) -> None:
        self.manager.set_vacation_source("   ", True)

        config = self.config_manager.load_config.return_value
        self.assertEqual(config["vacation_sources"], ["manual"])

    def test_manual_toggle_releases_all_automatic_holds(self) -> None:
        self.manager.set_vacation_source("calendar", True)
        self.manager.set_vacation_source("schedule", True)

        self.manager.toggle_vacation()

        self.assertFalse(
            self.manager.get_pause_state(
                "vacation", self.config_manager.load_config.return_value
            )
        )
        self.assertIsNone(
            self.manager.get_vacation_source(
                self.config_manager.load_config.return_value
            )
        )


class TestCountdownWindowBoundaries(unittest.TestCase):
    """不建立 Tk 視窗，直接驗證輸入值的邊界。"""

    @staticmethod
    def _window(
        hours: str = "0",
        minutes: str = "0",
        seconds: str = "0",
    ) -> SimpleNamespace:
        window = SimpleNamespace(
            hours_var=MagicMock(get=MagicMock(return_value=hours)),
            minutes_var=MagicMock(get=MagicMock(return_value=minutes)),
            seconds_var=MagicMock(get=MagicMock(return_value=seconds)),
            callback=MagicMock(),
            destroy=MagicMock(),
            label_entry=MagicMock(get=MagicMock(return_value="  名稱  ")),
            theme={},
        )
        window._read_seconds = lambda: CountdownWindow._read_seconds(window)
        return window

    def test_read_seconds_accepts_upper_valid_boundary(self) -> None:
        window = self._window("23", "59", "59")
        self.assertEqual(
            CountdownWindow._read_seconds(window),
            23 * 3600 + 59 * 60 + 59,
        )

    def test_read_seconds_rejects_negative_and_non_integer_values(self) -> None:
        for window in (
            self._window("-1", "0", "0"),
            self._window("0", "60", "0"),
            self._window("0", "0", "60"),
            self._window("x", "0", "0"),
        ):
            with self.subTest(window=window), self.assertRaises(ValueError):
                CountdownWindow._read_seconds(window)

    def test_submit_rejects_invalid_and_overlimit_without_callback(self) -> None:
        invalid = self._window("bad", "0", "0")
        zero = self._window()
        over_limit = self._window("24", "0", "1")

        with patch("ui.countdown_window.themed_error") as error:
            CountdownWindow.on_submit(invalid)
            CountdownWindow.on_submit(zero)
            CountdownWindow.on_submit(over_limit)

        self.assertEqual(error.call_count, 3)
        invalid.callback.assert_not_called()
        zero.callback.assert_not_called()
        over_limit.callback.assert_not_called()

    def test_submit_trims_label_and_closes_before_callback(self) -> None:
        window = self._window("0", "1", "0")
        CountdownWindow.on_submit(window)

        window.destroy.assert_called_once_with()
        window.callback.assert_called_once_with(60, "名稱")


class TestCalendarSyncWindowBoundaries(unittest.TestCase):
    """驗證行事曆設定視窗的輸入與非同步結果邊界。"""

    @staticmethod
    def _window() -> SimpleNamespace:
        window = SimpleNamespace(
            refresh_var=MagicMock(),
            lead_var=MagicMock(),
            enabled_var=MagicMock(),
            url_var=MagicMock(),
            show_in_meeting_var=MagicMock(),
            save_callback=MagicMock(),
            test_callback=MagicMock(),
            test_button=MagicMock(),
            after=MagicMock(),
            _show_test_result=MagicMock(),
            destroy=MagicMock(),
            theme={},
        )
        window._read_numbers = lambda: CalendarSyncWindow._read_numbers(window)
        return window

    def test_read_numbers_rejects_partial_non_integer_input(self) -> None:
        window = self._window()
        window.refresh_var.get.return_value = "15"
        window.lead_var.get.return_value = "ten"

        with self.assertRaisesRegex(ValueError, "必須是整數"):
            CalendarSyncWindow._read_numbers(window)

    def test_save_reports_callback_validation_error_and_keeps_window_open(self) -> None:
        window = self._window()
        window.refresh_var.get.return_value = "15"
        window.lead_var.get.return_value = "10"
        window.enabled_var.get.return_value = True
        window.url_var.get.return_value = "http://invalid"
        window.show_in_meeting_var.get.return_value = True
        window.save_callback.side_effect = ValueError("URL 無效")

        with patch("ui.calendar_sync_window.themed_error") as error:
            CalendarSyncWindow._on_save(window)

        error.assert_called_once_with(window, "URL 無效", window.theme)
        window.destroy.assert_not_called()

    def test_save_closes_after_valid_callback(self) -> None:
        window = self._window()
        window.refresh_var.get.return_value = "15"
        window.lead_var.get.return_value = "10"
        window.enabled_var.get.return_value = True
        window.url_var.get.return_value = "https://example.invalid/a.ics"
        window.show_in_meeting_var.get.return_value = False

        CalendarSyncWindow._on_save(window)

        window.save_callback.assert_called_once_with(
            True, "https://example.invalid/a.ics", 15, 10, False
        )
        window.destroy.assert_called_once_with()

    def test_empty_test_url_does_not_start_worker(self) -> None:
        window = self._window()
        window.url_var.get.return_value = "  "

        with patch(
            "ui.calendar_sync_window.threading.Thread"
        ) as thread, patch("ui.calendar_sync_window.themed_error") as error:
            CalendarSyncWindow._on_test(window)

        thread.assert_not_called()
        error.assert_called_once()

    def test_async_test_sanitizes_failures_and_restores_result_ui(self) -> None:
        window = self._window()
        window.url_var.get.return_value = " https://secret.invalid/a.ics "
        window.test_callback.side_effect = RuntimeError("secret")
        window.after.side_effect = lambda delay, callback: callback()
        captured: dict[str, object] = {}

        def capture_thread(**kwargs: object) -> MagicMock:
            captured.update(kwargs)
            return MagicMock(start=MagicMock(side_effect=kwargs["target"]))

        with patch(
            "ui.calendar_sync_window.threading.Thread",
            side_effect=capture_thread,
        ):
            CalendarSyncWindow._on_test(window)

        self.assertEqual(captured["name"], "calendar-test")
        window._show_test_result.assert_called_once_with(
            False, "連線失敗：RuntimeError"
        )
        self.assertNotIn("secret", window._show_test_result.call_args.args[1])


if __name__ == "__main__":
    unittest.main()
