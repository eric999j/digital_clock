"""ClockLogic Observer 派發例外隔離測試。"""
import unittest
from queue import SimpleQueue
from unittest.mock import MagicMock

from core.observer import Observer
from core.typed_events import ReminderDue


class _FaultyObserver(Observer):
    """每次都拋例外的 observer。"""
    def __init__(self):
        self.calls = 0

    def update(self, event):
        self.calls += 1
        raise RuntimeError("observer boom")


class _GoodObserver(Observer):
    def __init__(self):
        self.events = []

    def update(self, event):
        self.events.append(event)


class _FakeUiScheduler:
    """測試 ClockLogic 延遲排程用的精簡 UI stub。"""

    def __init__(self):
        self.after_calls = []
        self.cancelled_ids = []

    def after(self, delay_ms, callback):
        self.after_calls.append((delay_ms, callback))
        return f"after-{len(self.after_calls)}"

    def after_cancel(self, after_id):
        self.cancelled_ids.append(after_id)


class TestObserverIsolation(unittest.TestCase):
    """確保 ClockLogic.notify_observers 不因單一 observer 失敗而中斷派發。"""

    def _make_logic_stub(self):
        """建立最精簡的 logic stub，只測 notify_observers 的隔離邏輯。"""
        from core.clock_logic import ClockLogic

        # 透過 __new__ 跳過 __init__（避免實際初始化所有 service）
        logic = ClockLogic.__new__(ClockLogic)
        logic._observers = []
        return logic

    def test_observer_exception_does_not_block_others(self):
        logic = self._make_logic_stub()
        faulty = _FaultyObserver()
        good = _GoodObserver()
        logic.add_observer(faulty)
        logic.add_observer(good)

        # 即使 faulty 拋例外，good 仍應被通知
        event = ReminderDue({"title": "提醒"})
        logic.notify_observers(event)

        self.assertEqual(faulty.calls, 1)
        self.assertEqual(good.events, [event])

    def test_observer_can_be_removed(self):
        logic = self._make_logic_stub()
        good = _GoodObserver()
        logic.add_observer(good)
        logic.remove_observer(good)
        logic.notify_observers(ReminderDue({"title": "提醒"}))
        self.assertEqual(good.events, [])

    def test_observer_must_implement_update(self):
        """Observer 是 abstract class，缺 update 應無法實例化。"""
        with self.assertRaises(TypeError):
            Observer()  # type: ignore[abstract]


class TestClockLogicScheduledSave(unittest.TestCase):
    """ClockLogic 延遲儲存流程測試。"""

    def _make_logic_stub(self):
        """建立只包含儲存排程狀態的 ClockLogic stub。"""
        from core.clock_logic import ClockLogic

        logic = ClockLogic.__new__(ClockLogic)
        logic.ui = _FakeUiScheduler()
        logic.config_manager = MagicMock()
        logic._save_delay_ms = 250
        logic._save_after_id = None
        logic._pending_config = None
        logic._pending_window_position = None
        logic._config_save_failures = SimpleQueue()
        logic._retry_close_save = False
        return logic

    def test_window_position_save_loads_config_only_when_flushed(self):
        """拖曳排程時不應立即載入 config，flush 時才合併最新設定。"""
        logic = self._make_logic_stub()
        latest_config = {
            'window': {'x': 1, 'y': 2},
            'reminders': [{'message': 'keep'}],
        }
        logic.config_manager.load_config.return_value = latest_config

        logic.schedule_window_position_save(10, 20)
        logic.schedule_window_position_save(30, 40)

        logic.config_manager.load_config.assert_not_called()
        self.assertEqual(logic.ui.cancelled_ids, ['after-1'])
        self.assertEqual(logic.ui.after_calls[-1][0], 250)

        logic._do_save()

        logic.config_manager.load_config.assert_called_once()
        logic.config_manager.save_config.assert_called_once()
        saved_config = logic.config_manager.save_config.call_args[0][0]
        self.assertEqual(saved_config['window']['x'], 30)
        self.assertEqual(saved_config['window']['y'], 40)
        self.assertEqual(saved_config['reminders'], [{'message': 'keep'}])

    def test_flush_pending_save_cancels_callback_and_writes_immediately(self):
        """關閉前沖刷延遲儲存，避免最後一次設定變更遺失。"""
        logic = self._make_logic_stub()
        latest_config = {'window': {'x': 1, 'y': 2}}
        logic.config_manager.load_config.return_value = latest_config

        logic.schedule_window_position_save(30, 40)
        logic.flush_pending_save()

        self.assertEqual(logic.ui.cancelled_ids, ['after-1'])
        logic.config_manager.load_config.assert_called_once()
        logic.config_manager.save_config.assert_called_once_with(latest_config)
        self.assertEqual(latest_config['window'], {'x': 30, 'y': 40})

    def test_close_is_cancelled_when_pending_save_flush_fails(self):
        """未保存設定失敗時不得銷毀視窗或停止後台服務。"""
        logic = self._make_logic_stub()
        logic.config_manager.flush_config_saves.return_value = False
        logic.keyboard_service = MagicMock()
        logic.pomodoro = MagicMock()
        logic.calendar_sync_service = MagicMock()
        logic.ui.root = MagicMock()
        logic.notify_observers = MagicMock()

        logic.on_close()

        logic.ui.root.destroy.assert_not_called()
        logic.keyboard_service.stop.assert_not_called()
        logic.pomodoro.stop.assert_not_called()
        logic.calendar_sync_service.stop.assert_not_called()
        self.assertEqual(
            logic.notify_observers.call_args.args[0].target,
            "設定",
        )

    def test_close_retains_pending_position_when_save_is_rejected(self) -> None:
        logic = self._make_logic_stub()
        logic.config_manager.load_config.return_value = {'window': {'x': 1, 'y': 2}}
        logic.config_manager.save_config.return_value = False
        logic.ui.destroy = MagicMock()
        logic.notify_observers = MagicMock()
        logic.schedule_window_position_save(30, 40)

        logic.on_close()

        logic.ui.destroy.assert_not_called()
        self.assertEqual(logic._pending_window_position, (30, 40))

    def test_pending_config_preserves_intervening_service_changes(self):
        """延遲 UI 儲存只寫回 UI 擁有區段，不覆蓋服務已寫入的業務欄位。"""
        logic = self._make_logic_stub()
        logic.config_manager.load_config.return_value = {
            'appearance': {'font_size': 56, 'theme': 'blue'},
            'window': {'x': 0, 'y': 0},
            'reminders': [{'message': 'service-added'}],
            'todo': {'remind_enabled': False, 'show_in_info_bar': True},
        }
        pending = {
            'appearance': {'font_size': 64, 'theme': 'blue'},
            'window': {'x': 12, 'y': 34},
            'reminders': [],
            'todo': {'remind_enabled': True, 'show_in_info_bar': False},
        }

        logic.schedule_save(pending)
        logic._do_save()

        saved = logic.config_manager.save_config.call_args.args[0]
        self.assertEqual(saved['appearance']['font_size'], 64)
        self.assertEqual(saved['window'], {'x': 12, 'y': 34})
        self.assertFalse(saved['todo']['remind_enabled'])
        self.assertTrue(saved['todo']['show_in_info_bar'])
        self.assertEqual(saved['reminders'], [{'message': 'service-added'}])

    def test_pending_config_preserves_key_deletions_in_ui_sections(self):
        """UI 區段（如 themes / appearance）刪除鍵會落盤，且不觸碰服務區段。"""
        logic = self._make_logic_stub()
        logic.config_manager.load_config.return_value = {
            'appearance': {'theme': 'green', 'custom': 'remove'},
            'themes': {'blue': {'name': '藍'}, 'custom_x': {'name': '收藏'}},
            'calendar_sync': {'enabled': True, 'ics_url': 'https://example.test/private.ics'},
        }
        pending = {
            'appearance': {'theme': 'dusk'},
            'themes': {'blue': {'name': '藍'}},
            'calendar_sync': {'enabled': False},
        }

        logic.schedule_save(pending)
        logic._do_save()

        saved = logic.config_manager.save_config.call_args.args[0]
        self.assertNotIn('custom', saved['appearance'])
        self.assertNotIn('custom_x', saved['themes'])
        self.assertEqual(saved['appearance']['theme'], 'dusk')
        self.assertTrue(saved['calendar_sync']['enabled'])
        self.assertEqual(saved['calendar_sync']['ics_url'], 'https://example.test/private.ics')


class TestClockLogicScreenshotDispatch(unittest.TestCase):
    """確保背景鍵盤執行緒只排程 UI 事件，不直接操作觀察者。"""

    def test_screenshot_event_is_dispatched_via_ui_scheduler(self):
        from core.clock_logic import ClockLogic
        from core.typed_events import ScreenshotTriggered

        logic = ClockLogic.__new__(ClockLogic)
        logic.ui = MagicMock()
        logic.notify_observers = MagicMock()

        logic._on_screenshot_triggered()

        logic.ui.root.after.assert_called_once()
        delay, callback = logic.ui.root.after.call_args.args
        self.assertEqual(delay, 0)
        callback()
        event = logic.notify_observers.call_args.args[0]
        self.assertIsInstance(event, ScreenshotTriggered)

    def test_config_save_failure_is_reported_without_calling_tk_from_writer(self) -> None:
        from core.clock_logic import ClockLogic
        from core.typed_events import PersistenceFailed

        logic = ClockLogic.__new__(ClockLogic)
        logic.ui = MagicMock()
        logic.notify_observers = MagicMock()
        logic._config_save_failures = SimpleQueue()

        logic._on_config_save_failed("磁碟已滿")

        logic.ui.root.after.assert_not_called()
        logic.notify_observers.assert_not_called()
        logic.report_config_save_failure()
        logic.report_config_save_failure()
        logic.notify_observers.assert_called_once_with(PersistenceFailed("設定", "磁碟已滿"))


if __name__ == '__main__':
    unittest.main()
