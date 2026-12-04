import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from services.config_service import CONFIG_SCHEMA_VERSION, ConfigManager


class TestConfigManager(unittest.TestCase):
    def setUp(self):
        # Create a temporary directory needed for the tests
        self.test_dir = tempfile.mkdtemp()
        self.patcher = patch('pathlib.Path.home', return_value=Path(self.test_dir))
        self.mock_home = self.patcher.start()


    def tearDown(self):
        self.patcher.stop()
        shutil.rmtree(self.test_dir)

    def test_instances_are_independent(self):
        conf1 = ConfigManager()
        conf2 = ConfigManager()
        self.assertIsNot(conf1, conf2)

    def test_default_values(self):
        conf_mgr = ConfigManager()
        config = conf_mgr.load_config()

        self.assertIn('window', config)
        self.assertIn('appearance', config)
        self.assertIn('ui_behavior', config)
        self.assertIn('animation', config['ui_behavior'])
        self.assertIn('relaxed_idle_refresh_ms', config['ui_behavior']['animation'])
        self.assertIn('relax_after_ms', config['ui_behavior']['animation'])
        self.assertIn('system', config)
        self.assertIn('performance_monitor', config['system'])
        self.assertFalse(config['system']['performance_monitor']['enabled'])
        self.assertTrue(config['system']['log_auto_clear_enabled'])
        self.assertIsNone(config['system']['log_last_cleared_at'])
        self.assertEqual(config['version'], "1.0")

    def test_todo_defaults(self):
        config = ConfigManager().load_config()

        self.assertEqual(config['todo'], {
            'remind_enabled': True, 'start_hour': 9, 'end_hour': 17,
            'work_days_only': True, 'show_in_info_bar': True,
        })
        self.assertEqual(config['ui_behavior']['todo_window_geometry'], "760x560")

    def test_load_save_config(self):
        conf_mgr = ConfigManager()
        config = conf_mgr.load_config()
        # Modify config
        config['window']['width'] = 999
        conf_mgr.save_config(config)

        new_mgr = ConfigManager()
        new_config = new_mgr.load_config()

        self.assertEqual(new_config['window']['width'], 999)

    def test_merge_deep_structure(self):
        # Create a partial config file
        conf_mgr = ConfigManager()
        config = conf_mgr.load_config()
        conf_mgr.save_config(config) # Create default

        # Manually corrupt/change the file to miss some keys
        with open(conf_mgr.config_file, 'w', encoding='utf-8') as f:
            json.dump({"new_key": "new_value", "window": {"x": 100}}, f)

        new_mgr = ConfigManager()
        new_config = new_mgr.load_config()

        # 'x' should be 100
        self.assertEqual(new_config['window']['x'], 100)
        # 'width' should be restored from default (200) because it was missing
        self.assertEqual(new_config['window']['width'], 200)
        # 'new_key' should be preserved
        self.assertEqual(new_config['new_key'], "new_value")

    def test_load_returns_independent_copy_for_defaults(self):
        conf_mgr = ConfigManager()
        config = conf_mgr.load_config()
        config['window']['width'] = 777

        reloaded = conf_mgr.load_config()
        self.assertEqual(reloaded['window']['width'], 200)

    def test_load_uses_cache_when_file_unchanged(self):
        conf_mgr = ConfigManager()
        conf_mgr.save_config(conf_mgr.load_config())

        with patch('builtins.open', side_effect=AssertionError("cache miss")):
            cached = conf_mgr.load_config()

        self.assertEqual(cached['version'], "1.0")

    def test_load_reloads_after_external_file_change(self):
        conf_mgr = ConfigManager()
        config = conf_mgr.load_config()
        conf_mgr.save_config(config)

        with open(conf_mgr.config_file, encoding='utf-8') as f:
            raw = json.load(f)
        raw['window']['width'] = 321
        with open(conf_mgr.config_file, 'w', encoding='utf-8') as f:
            json.dump(raw, f, ensure_ascii=False, indent=4)

        prev_mtime = conf_mgr.config_file.stat().st_mtime
        future_mtime = prev_mtime + 5
        os.utime(conf_mgr.config_file, (future_mtime, future_mtime))
        reloaded = conf_mgr.load_config()
        self.assertEqual(reloaded['window']['width'], 321)

    def test_missing_schema_version_is_migrated(self):
        conf_mgr = ConfigManager()
        conf_mgr.config_dir.mkdir(parents=True, exist_ok=True)
        conf_mgr.config_file.write_text(json.dumps({"version": "1.0"}), encoding='utf-8')
        self.assertEqual(conf_mgr.load_config()['schema_version'], CONFIG_SCHEMA_VERSION)

    def test_newer_schema_version_is_kept(self):
        conf_mgr = ConfigManager()
        conf_mgr.config_dir.mkdir(parents=True, exist_ok=True)
        conf_mgr.config_file.write_text(json.dumps({"schema_version": 99}), encoding='utf-8')
        self.assertEqual(conf_mgr.load_config()['schema_version'], 99)
        self.assertTrue(conf_mgr.protection_message)

    def test_newer_schema_version_blocks_save_and_reports_failure(self):
        conf_mgr = ConfigManager()
        conf_mgr.config_dir.mkdir(parents=True, exist_ok=True)
        original = json.dumps({"schema_version": 99, "future": {"keep": True}})
        conf_mgr.config_file.write_text(original, encoding='utf-8')
        conf_mgr.load_config()
        failures = []
        conf_mgr.set_save_failure_callback(failures.append)

        self.assertFalse(conf_mgr.save_config(conf_mgr.load_config()))

        self.assertEqual(conf_mgr.config_file.read_text(encoding='utf-8'), original)
        self.assertTrue(failures)

    def test_save_restricts_permissions(self):
        conf_mgr = ConfigManager()
        with patch('services.config_service.restrict_to_owner') as restrict:
            conf_mgr.save_config(conf_mgr.load_config())
        restrict.assert_called_once()

    def test_save_failure_returns_false_and_reports_callback(self):
        conf_mgr = ConfigManager()
        failures = []
        conf_mgr.set_save_failure_callback(failures.append)

        with patch(
            'services.config_service.restrict_to_owner',
            return_value=False,
        ):
            self.assertFalse(conf_mgr.save_config(conf_mgr.load_config()))

        self.assertTrue(failures)

    def test_save_keeps_previous_file_when_permission_restriction_fails(self):
        conf_mgr = ConfigManager()
        original = conf_mgr.load_config()
        conf_mgr.save_config(original)
        updated = conf_mgr.load_config()
        updated['window']['width'] = 999

        with patch(
            'services.config_service.restrict_to_owner',
            return_value=False,
        ):
            conf_mgr.save_config(updated)

        self.assertEqual(
            ConfigManager().load_config()['window']['width'],
            200,
        )
        self.assertFalse(
            conf_mgr.config_file.with_name('config.json.tmp').exists()
        )

    @unittest.skipIf(os.name == 'nt', 'POSIX permission bits only')
    def test_saved_file_mode_is_600(self):
        conf_mgr = ConfigManager()
        conf_mgr.save_config(conf_mgr.load_config())
        self.assertEqual(conf_mgr.config_file.stat().st_mode & 0o777, 0o600)

if __name__ == '__main__':
    unittest.main()
