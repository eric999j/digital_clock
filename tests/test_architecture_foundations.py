"""公開架構契約測試：型別事件、設定持久化與背景寫入。"""
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from core import typed_events
from core.clock_logic import ClockLogic
from core.events import Events
from core.typed_events import OpenNotificationCenter, PomodoroTick, TypedEvent
from services.config_service import ConfigManager
from services.config_store import persist_config
from services.config_writer import ConfigWriter
from ui.event_router import build_event_handlers


class TestPublicEventContracts(unittest.TestCase):
    """驗證事件型別、UI 路由與公開命令的行為契約。"""

    def test_typed_event_exposes_name_and_ordered_payload(self) -> None:
        event = PomodoroTick("FOCUS", 30)

        self.assertIsInstance(event, TypedEvent)
        self.assertEqual(event.name, Events.POMODORO_TICK)
        self.assertEqual(event.args, ("FOCUS", 30))

    def test_open_notification_center_publishes_typed_request(self) -> None:
        logic = ClockLogic.__new__(ClockLogic)
        logic._observers = []
        observer = MagicMock()
        logic.add_observer(observer)

        logic.open_notification_center()

        observer.update.assert_called_once()
        self.assertIsInstance(observer.update.call_args.args[0], OpenNotificationCenter)

    def test_ui_event_router_maps_public_event_name(self) -> None:
        handler = MagicMock()
        ui = MagicMock()
        ui._on_pomodoro_tick = handler
        routes = build_event_handlers(ui)

        routes[Events.POMODORO_TICK]("FOCUS", 30)

        handler.assert_called_once_with("FOCUS", 30)

    def test_every_public_event_has_typed_contract(self) -> None:
        event_names = {
            value
            for key, value in vars(Events).items()
            if key.isupper()
        }
        typed_names = {
            value.name
            for value in vars(typed_events).values()
            if isinstance(value, type)
            and issubclass(value, TypedEvent)
            and value is not TypedEvent
        }

        self.assertEqual(typed_names, event_names)


class TestPersistConfig(unittest.TestCase):
    """persist_config 統一背景與測試同步寫入契約。"""

    def setUp(self) -> None:
        self.manager = MagicMock()

    def test_plain_manager_uses_synchronous_save(self) -> None:
        config = {'appearance': {'font_size': 56}}

        persist_config(self.manager, config)

        self.manager.save_config.assert_called_once_with(config)

    def test_manager_scheduling_capability_uses_background_path(self) -> None:
        scheduled = MagicMock()

        class ScheduledManager:
            schedule_config_save = scheduled

            def save_config(self, config: dict) -> None:
                raise AssertionError("should not save synchronously")

        manager = ScheduledManager()
        config = {'window': {'x': 1}}

        persist_config(manager, config)

        scheduled.assert_called_once_with(manager, config)


class TestConfigWriter(unittest.TestCase):
    """背景 writer 在不同執行緒寫入且 flush 等待完成。"""

    def test_submit_writes_snapshot_on_worker(self) -> None:
        manager = MagicMock()
        thread_ids: list[int] = []

        def save(config: dict) -> None:
            thread_ids.append(threading.get_ident())

        manager.save_config.side_effect = save
        writer = ConfigWriter(manager)
        writer.submit({'window': {'x': 99}, 'service': 1})
        self.assertTrue(writer.flush(timeout=2))
        writer.close()

        self.assertNotEqual(thread_ids, [threading.get_ident()])
        saved = manager.save_config.call_args.args[0]
        self.assertEqual(saved['window']['x'], 99)
        self.assertEqual(saved['service'], 1)

    def test_real_manager_flush_persists_file(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir, patch.object(
            Path,
            "home",
            return_value=Path(temp_dir),
        ):
            manager = ConfigManager()
            writer = ConfigWriter(manager)
            config = manager.load_config()
            config['window']['x'] = 123
            writer.submit(config)
            writer.close()

            self.assertEqual(manager.load_config()['window']['x'], 123)

    def test_manager_serializes_app_and_service_updates(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir, patch.object(
            Path,
            "home",
            return_value=Path(temp_dir),
        ):
            manager = ConfigManager()
            first = manager.load_config()
            first['window']['x'] = 1
            manager.schedule_config_save(first)
            second = manager.load_config()
            second['window']['x'] = 2
            second['appearance']['theme'] = 'green'
            manager.schedule_config_save(second)
            manager.close_config_writer()

            persisted = ConfigManager().load_config()
            self.assertEqual(persisted['window']['x'], 2)
            self.assertEqual(persisted['appearance']['theme'], 'green')


if __name__ == '__main__':
    unittest.main()
