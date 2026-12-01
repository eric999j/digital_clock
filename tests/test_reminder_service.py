import unittest
from datetime import datetime, timedelta
from unittest.mock import MagicMock

from core.typed_events import ReminderDue
from services.reminder_service import ReminderService


class TestReminderService(unittest.TestCase):
    def setUp(self):
        self.mock_config_mgr = MagicMock()
        # Setup initial empty config with minimal appearance for check_reminders
        self.config_data = {
            'reminders': [],
            'appearance': {
                'time_formats': {'24h': '%H:%M'}
            }
        }
        self.mock_config_mgr.load_config.return_value = self.config_data
        self.mock_config_mgr.config = self.config_data # Access direct property if used

        self.mock_notify = MagicMock()
        self.service = ReminderService(self.mock_config_mgr, self.mock_notify)

    def test_add_reminder_one_time(self):
        dt = datetime(2025, 12, 25, 10, 0, 0)
        self.service.add_reminder(
            dt,
            "Test Message",
            [],
            title="Test Title",
            allow_during_quiet=True,
        )

        self.mock_config_mgr.save_config.assert_called()
        self.assertEqual(len(self.config_data['reminders']), 1)
        r = self.config_data['reminders'][0]
        self.assertEqual(r['message'], "Test Message")
        self.assertEqual(r['title'], "Test Title")
        self.assertTrue(r['allow_during_quiet'])
        self.assertIn("2025-12-25", r['datetime'])

    def test_add_reminder_weekly(self):
        self.service.add_reminder("10:00", "Weekly Msg", ["週一", "週五"], title="Weekly")

        self.assertEqual(len(self.config_data['reminders']), 1)
        r = self.config_data['reminders'][0]
        self.assertEqual(r['weekdays'], ["週一", "週五"])
        self.assertEqual(r['time'], "10:00")

    def test_update_reminder_uses_single_config_save(self):
        original = {
            'datetime': '2025-12-25 10:00:00',
            'message': 'Old',
            'weekdays': [],
            'title': 'Old title',
        }
        self.config_data['reminders'] = [original]

        self.service.add_reminder(
            datetime(2025, 12, 25, 11, 0),
            'Updated',
            [],
            original,
            title='New title',
        )

        self.mock_config_mgr.save_config.assert_called_once()
        self.assertEqual(len(self.config_data['reminders']), 1)
        self.assertEqual(self.config_data['reminders'][0]['message'], 'Updated')

    def test_delete_reminder(self):
        # Setup existing reminder
        reminder = {
            "datetime": "2025-12-25 10:00:00",
            "message": "To Delete",
            "weekdays": [],
            "title": "Delete Me"
        }
        self.config_data['reminders'].append(reminder)

        self.service.delete_reminder(reminder)

        self.assertEqual(len(self.config_data['reminders']), 0)
        self.mock_config_mgr.save_config.assert_called()

    def test_check_reminders(self):
        # Mock strategy
        self.service.strategy = MagicMock()

        reminder = {
            "datetime": "2025-12-25 10:00:00",
            "message": "Due",
            "weekdays": []
        }
        self.service.strategy.check.return_value = ([reminder], "2025-12-25 10:00")
        self.config_data['reminders'] = [reminder]

        # Act
        self.service.check_reminders(is_paused=False)

        # Assert
        # Should notify
        self.mock_notify.assert_called()
        self.mock_notify.assert_called_once_with(ReminderDue(reminder))

        # Should delete (since it's one-time)
        self.assertEqual(len(self.config_data['reminders']), 0)
        self.mock_config_mgr.save_config.assert_called()

    def test_one_time_reminder_is_persisted_before_due_notification(self):
        reminder = {
            "datetime": "2025-12-25 10:00:00",
            "message": "Due",
            "weekdays": [],
        }
        self.config_data['reminders'] = [reminder]
        self.service.strategy = MagicMock()
        self.service.strategy.check.return_value = ([reminder], "")

        def assert_removed(*_args):
            self.mock_config_mgr.save_config.assert_called_once_with(self.config_data)
            self.assertNotIn(reminder, self.config_data['reminders'])

        self.mock_notify.side_effect = assert_removed

        self.service.check_reminders(is_paused=False)

        self.mock_notify.assert_called_once()

    def test_check_reminders_uses_provided_config_without_load(self):
        self.service.strategy = MagicMock()
        provided_config = {
            'reminders': [],
            'appearance': {
                'time_formats': {'24h': '%H:%M'}
            }
        }
        now = datetime(2025, 1, 1, 10, 0, 0)

        self.mock_config_mgr.load_config.side_effect = AssertionError("should not read config manager")
        self.service.strategy.check.return_value = ([], "")

        self.service.check_reminders(is_paused=False, now=now, config=provided_config)
        self.service.strategy.check.assert_called_once_with([], now, time_format='%H:%M', last_minute_key="")

    def test_remove_expired_reminders_drops_invalid_onetime_data(self):
        future = (datetime.now() + timedelta(days=1)).strftime('%Y-%m-%d %H:%M:%S')
        valid_future = {'datetime': future, 'message': 'future', 'weekdays': []}
        weekly = {'time': '10:00', 'message': 'weekly', 'weekdays': ['週一']}
        invalid = {'datetime': 'not-a-date', 'message': 'bad', 'weekdays': []}
        self.config_data['reminders'] = [invalid, valid_future, weekly]

        self.service.remove_expired_reminders()

        self.assertEqual(self.config_data['reminders'], [valid_future, weekly])
        self.mock_config_mgr.save_config.assert_called_once_with(self.config_data)

if __name__ == '__main__':
    unittest.main()
