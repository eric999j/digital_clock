import sys
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from core.launch_rules import decode_rules_backup, encode_rules_backup
from tests.test_task_xml_importer import _EXEC, _WEEKDAY_TRIGGER, _task_xml, _utf16
from ui.hourly_web_window import HourlyWebWindow, _ensure_min_height


class TestEnsureMinHeight(unittest.TestCase):
    def test_raises_small_height_only(self):
        self.assertEqual(_ensure_min_height("560x430"), "560x520")
        self.assertEqual(_ensure_min_height("560x600"), "560x600")
        self.assertEqual(_ensure_min_height("bad"), "bad")


class TestHourlyLaunchWindow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError as e:
            raise unittest.SkipTest(f"無可用顯示器: {e}") from e
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def setUp(self):
        self.callback = MagicMock()
        self.window = HourlyWebWindow(self.root, self.callback, {'bg': '#1C1C1C', 'fg': '#FFBF00'}, {})
        self.errors: list[str] = []
        self.window._show_error = lambda msg, title="錯誤": self.errors.append(msg)

    def tearDown(self):
        if self.window.winfo_exists():
            self.window.destroy()

    def _select_type(self, label: str) -> None:
        self.window._type_combo.set(label)
        self.window._on_type_changed()

    def test_program_fields_only_visible_for_program_type(self):
        self.window.update_idletasks()
        self.assertFalse(self.window._add_args_entry.winfo_manager())
        self._select_type('程式')
        self.assertTrue(self.window._add_args_entry.winfo_manager())
        self.assertEqual(self.window._target_label.cget('text'), '程式:')
        self._select_type('網頁')
        self.assertFalse(self.window._add_args_entry.winfo_manager())

    def test_add_url_rule_keeps_legacy_shape(self):
        self.window._add_url_entry.insert(0, 'https://a.example')
        self.window._add_rule()
        self.assertEqual(self.window._rules, [{'url': 'https://a.example', 'start_hour': 8, 'end_hour': 17}])

    def test_add_program_rule(self):
        import sys
        self._select_type('程式')
        self.window._add_url_entry.insert(0, sys.executable)
        self.window._add_args_entry.insert(0, 'job.py')
        self.window._add_rule()
        rule = self.window._rules[0]
        self.assertEqual((rule['type'], rule['command'], rule['arguments']), ('program', sys.executable, 'job.py'))
        self.assertEqual(self.window._add_url_entry.get(), '')
        self.assertIn('[程式]', self.window._rules_listbox.get(0))

    def test_test_url_uses_selected_browser_service(self):
        browser = MagicMock()
        browser.open_url.return_value = True
        self.window.browser_service = browser
        self.window._add_url_entry.insert(0, 'https://manual.example')

        self.window._test_target()

        browser.open_url.assert_called_once_with('https://manual.example')

    def test_selected_browser_failure_relies_on_shared_error_event(self):
        browser = MagicMock()
        browser.open_url.return_value = False
        self.window.browser_service = browser
        self.window._add_url_entry.insert(0, 'https://manual.example')

        self.window._test_target()

        self.assertEqual(self.errors, [])

    def test_invalid_inputs_show_error_and_add_nothing(self):
        self.window._add_rule()  # 空白
        self.window._add_url_entry.insert(0, 'file:///etc/passwd')
        self.window._add_rule()  # 不安全 URL
        self.window._add_url_entry.delete(0, tk.END)
        self._select_type('程式')
        self.window._add_url_entry.insert(0, 'definitely_missing_tool_xyz')
        self.window._add_rule()  # 找不到程式
        self.assertEqual(len(self.errors), 3)
        self.assertEqual(self.window._rules, [])

    def test_import_xml_adds_rules_and_skips_duplicates_on_reimport(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'task.xml'
            path.write_bytes(_utf16(_task_xml(_WEEKDAY_TRIGGER, _EXEC)))
            with patch('ui.hourly_web_window.filedialog.askopenfilename', return_value=str(path)), \
                    patch('ui.hourly_web_window.themed_info') as info:
                self.window._import_xml()
                self.window._import_xml()

        self.assertEqual(len(self.window._rules), 1)
        first_msg, second_msg = (c.args[1] for c in info.call_args_list)
        self.assertIn('已匯入 1 條規則', first_msg)
        self.assertIn('1 條重複已略過', second_msg)
        self.assertIn('週一至週五', self.window._rules_listbox.get(0))
        self.callback.assert_not_called()  # 未按儲存前不寫入設定

    def test_import_invalid_xml_shows_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'bad.xml'
            path.write_text('<html/>', encoding='utf-8')
            with patch('ui.hourly_web_window.filedialog.askopenfilename', return_value=str(path)):
                self.window._import_xml()
        self.assertEqual(len(self.errors), 1)
        self.assertEqual(self.window._rules, [])

    def test_import_cancelled_does_nothing(self):
        with patch('ui.hourly_web_window.filedialog.askopenfilename', return_value=''):
            self.window._import_xml()
        self.assertEqual(self.errors, [])

    def test_export_includes_pending_form_without_changing_draft(self):
        original = {'url': 'https://a.example', 'start_hour': 8, 'end_hour': 9}
        self.window._refresh_listbox([original])
        self.window._add_url_entry.insert(0, 'https://pending.example')
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'backup.json'
            with patch('ui.hourly_web_window.filedialog.asksaveasfilename', return_value=str(path)), \
                    patch('ui.hourly_web_window.themed_info'):
                self.window._export_rules()
            rules, work_days_only = decode_rules_backup(path.read_text(encoding='utf-8'))
        self.assertEqual([rule['url'] for rule in rules], ['https://a.example', 'https://pending.example'])
        self.assertTrue(work_days_only)
        self.assertEqual(self.window._rules, [original])
        self.callback.assert_not_called()

    def test_export_includes_pending_edit(self):
        original = {'url': 'https://a.example', 'start_hour': 8, 'end_hour': 9}
        self.window._refresh_listbox([original])
        self._edit()
        self.window._add_url_entry.delete(0, tk.END)
        self.window._add_url_entry.insert(0, 'https://edited.example')
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'backup.json'
            with patch('ui.hourly_web_window.filedialog.asksaveasfilename', return_value=str(path)), \
                    patch('ui.hourly_web_window.themed_info'):
                self.window._export_rules()
            rules, _ = decode_rules_backup(path.read_text(encoding='utf-8'))
        self.assertEqual(rules[0]['url'], 'https://edited.example')
        self.assertEqual(self.window._rules, [original])

    def test_export_cancel_invalid_form_and_write_error(self):
        with patch('ui.hourly_web_window.filedialog.asksaveasfilename', return_value=''):
            self.window._export_rules()
        self.assertEqual(self.errors, [])
        self.window._add_url_entry.insert(0, 'invalid')
        with patch('ui.hourly_web_window.filedialog.asksaveasfilename') as dialog:
            self.window._export_rules()
        dialog.assert_not_called()
        self.assertEqual(len(self.errors), 1)
        self.window._add_url_entry.delete(0, tk.END)
        with patch('ui.hourly_web_window.filedialog.asksaveasfilename', return_value='missing/backup.json'):
            self.window._export_rules()
        self.assertEqual(len(self.errors), 2)
        self.callback.assert_not_called()

    def test_backup_import_requires_confirmation_and_saves_together(self):
        old = {'url': 'https://old.example', 'start_hour': 8, 'end_hour': 9}
        url = {'url': 'https://new.example', 'start_hour': 9, 'end_hour': 10, 'enabled': False}
        program = {'type': 'program', 'command': 'missing.exe', 'trigger': 'startup', 'name': '工作'}
        self.window._refresh_listbox([old])
        self._edit()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'backup.json'
            path.write_text(encode_rules_backup([url, program, url], False), encoding='utf-8')
            with patch('ui.hourly_web_window.filedialog.askopenfilename', return_value=str(path)), \
                    patch('ui.hourly_web_window.themed_confirm') as confirm, \
                    patch('ui.hourly_web_window.themed_info'):
                self.window._import_xml()
                self.assertEqual(self.window._rules, [old])
                self.callback.assert_not_called()
                confirm.assert_called_once()
                confirm.call_args.args[2]()
        expected = [url, {**program, 'enabled': False}, url]
        self.assertEqual(self.window._rules, expected)
        self.assertIsNone(self.window._editing_index)
        self.assertEqual(self.window._add_url_entry.get(), '')
        self.callback.assert_not_called()
        self.window._on_submit()
        self.callback.assert_called_once_with(expected, False)

    def test_backup_cancel_invalid_file_and_mixed_drop_leave_draft_unchanged(self):
        old = {'url': 'https://old.example', 'start_hour': 8, 'end_hour': 9}
        self.window._refresh_listbox([old])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'backup.json'
            path.write_text(encode_rules_backup([], False), encoding='utf-8')
            with patch('ui.hourly_web_window.themed_confirm') as confirm:
                self.window._on_files_dropped([str(path)])
                confirm.assert_called_once()
            self.assertEqual(self.window._rules, [old])
            self.assertIsNone(self.window._imported_work_days_only)
            self.window._on_files_dropped([str(path), 'task.xml'])
            path.write_text('{', encoding='utf-8')
            self.window._on_files_dropped([str(path)])
            self.window._on_files_dropped([str(path.with_name('missing.json'))])
        self.assertEqual(len(self.errors), 3)
        self.assertEqual(self.window._rules, [old])
        self.callback.assert_not_called()

    def test_backup_import_cancel_window_does_not_save(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'backup.json'
            path.write_text(encode_rules_backup([], False), encoding='utf-8')
            with patch('ui.hourly_web_window.themed_confirm') as confirm, \
                    patch('ui.hourly_web_window.themed_info'):
                self.window._on_files_dropped([str(path)])
                confirm.call_args.args[2]()
        self.window.destroy()
        self.callback.assert_not_called()

    def test_import_export_buttons_fit_in_default_window(self):
        self.window.transient('')
        self.window.deiconify()
        self.window.update()
        outer = self.window.winfo_children()[0]
        list_frame = next(widget for widget in outer.winfo_children()
                          if widget.winfo_class() == 'TLabelframe' and '啟動排程規則' in widget.cget('text'))
        button_frame = next(widget for widget in list_frame.winfo_children()
                            if any(child.winfo_class() == 'TButton' for child in widget.winfo_children()))
        buttons = button_frame.winfo_children()
        self.assertEqual([button.cget('text') for button in buttons], ['匯入規則…', '匯出規則…', '刪除選取'])
        for button in buttons:
            self.assertGreater(button.winfo_width(), 1)
            self.assertLessEqual(button.winfo_rootx() + button.winfo_width(),
                                 self.window.winfo_rootx() + self.window.winfo_width())
            self.assertLessEqual(button.winfo_rooty() + button.winfo_height(),
                                 self.window.winfo_rooty() + self.window.winfo_height())

    def test_submit_includes_pending_form_rule_and_closes(self):
        self.window._add_url_entry.insert(0, 'https://pending.example')
        self.window._on_submit()
        self.callback.assert_called_once()
        self.assertEqual(self.callback.call_args.args[0][0]['url'], 'https://pending.example')

    def _double_click_rule(self, rule: dict):
        self.window._refresh_listbox([rule])
        self.window._rules_listbox.selection_set(0)
        with patch('ui.hourly_web_window.webbrowser.open') as web, \
                patch('ui.hourly_web_window.launch_program') as launch, \
                patch('ui.hourly_web_window.themed_confirm') as confirm:
            self.window._open_selected_rule_url(None)
        web.assert_not_called()
        return launch, confirm

    def test_double_click_misconfigured_program_shows_error_and_does_not_launch(self):
        launch, confirm = self._double_click_rule(
            {'type': 'program', 'command': 'x_missing.exe', 'start_hour': 9, 'end_hour': 9})
        launch.assert_not_called()
        confirm.assert_not_called()
        self.assertIn('設定不正確', self.errors[0])

    @unittest.skipUnless(sys.platform == 'win32', '依賴 Windows 的 shutdown.exe')
    def test_double_click_program_requires_explicit_confirmation(self):
        launch, confirm = self._double_click_rule(
            {'type': 'program', 'command': 'shutdown.exe', 'arguments': '/s', 'start_hour': 9, 'end_hour': 9})
        launch.assert_not_called()
        self.assertEqual(self.errors, [])
        confirm.assert_called_once()
        self.assertIn('shutdown.exe', confirm.call_args.args[1])
        self.assertEqual(confirm.call_args.kwargs['yes_text'], '執行')

    def test_double_click_valid_program_launches_only_after_user_confirms(self):
        import sys
        launch, confirm = self._double_click_rule(
            {'type': 'program', 'command': sys.executable, 'arguments': '-V', 'start_hour': 9, 'end_hour': 9})
        self.assertEqual(self.errors, [])
        launch.assert_not_called()  # 確認前不會執行
        confirm.assert_called_once()
        self.assertIn(sys.executable, confirm.call_args.args[1])

        with patch('ui.hourly_web_window.launch_program') as launch_after:
            confirm.call_args.args[2]()  # 使用者按下「執行」
        launch_after.assert_called_once_with(sys.executable, '-V', '')

    def test_invalid_program_rows_are_highlighted(self):
        import sys
        self.window._refresh_listbox([
            {'type': 'program', 'command': 'x_missing.exe', 'start_hour': 9, 'end_hour': 9},
            {'type': 'program', 'command': sys.executable, 'start_hour': 9, 'end_hour': 9},
            {'url': 'https://a.example', 'start_hour': 9, 'end_hour': 9},
        ])
        colors = [self.window._rules_listbox.itemcget(i, 'foreground') for i in range(3)]
        self.assertTrue(colors[0])
        self.assertEqual((colors[1], colors[2]), ('', ''))

    def test_test_button_runs_same_checks(self):
        self._select_type('程式')
        self.window._add_url_entry.insert(0, 'x_missing.exe')
        with patch('ui.hourly_web_window.launch_program') as launch, \
                patch('ui.hourly_web_window.themed_confirm') as confirm:
            self.window._test_target()
        launch.assert_not_called()
        confirm.assert_not_called()
        self.assertEqual(len(self.errors), 1)

    def _imported_rule(self) -> dict:
        return {'type': 'program', 'command': 'C:\\missing\\python.exe', 'arguments': 'job.py',
                'working_dir': 'C:\\Daily', 'start_hour': 9, 'end_hour': 9,
                'weekdays': [0, 1, 2, 3, 4], 'name': '最新公告'}

    def _edit(self, index: int = 0) -> None:
        self.window._rules_listbox.selection_set(index)
        self.window._edit_rule()

    def test_form_has_no_working_dir_field(self):
        self.assertFalse(hasattr(self.window, '_add_cwd_entry'))

    def test_edit_loads_rule_into_form(self):
        self.window._refresh_listbox([self._imported_rule()])
        self._edit()
        self.assertEqual(self.window._add_url_entry.get(), 'C:\\missing\\python.exe')
        self.assertEqual(self.window._add_args_entry.get(), 'job.py')
        self.assertEqual((self.window._start_combo.get(), self.window._end_combo.get()), ('09:00', '09:00'))
        self.assertEqual(self.window._submit_btn.cget('text'), '更新 ✓')

    def test_edit_imported_rule_preserves_hidden_fields(self):
        self.window._refresh_listbox([self._imported_rule()])
        self._edit()
        self.window._end_combo.set('10:00')
        self.window._add_args_entry.delete(0, tk.END)
        self.window._add_args_entry.insert(0, 'new.py')
        self.window._add_rule()

        self.assertEqual(self.errors, [])  # 未更動的缺少程式路徑不應擋下編輯
        self.assertEqual(self.window._rules, [{**self._imported_rule(), 'arguments': 'new.py', 'end_hour': 10}])
        self.assertIsNone(self.window._editing_index)
        self.assertEqual(self.window._submit_btn.cget('text'), '新增 ＋')

    def test_edit_changed_missing_program_is_rejected(self):
        self.window._refresh_listbox([self._imported_rule()])
        self._edit()
        self.window._add_url_entry.delete(0, tk.END)
        self.window._add_url_entry.insert(0, 'definitely_missing_tool_xyz')
        self.window._add_rule()
        self.assertEqual(len(self.errors), 1)
        self.assertEqual(self.window._rules[0]['command'], 'C:\\missing\\python.exe')

    def test_edit_url_rule_keeps_weekdays_and_saves_via_submit(self):
        self.window._refresh_listbox([{'url': 'https://a.example', 'start_hour': 8, 'end_hour': 9,
                                       'weekdays': [5, 6]}])
        self._edit()
        self.window._add_url_entry.delete(0, tk.END)
        self.window._add_url_entry.insert(0, 'https://b.example')
        self.window._on_submit()
        self.callback.assert_called_once_with(
            [{'url': 'https://b.example', 'weekdays': [5, 6], 'start_hour': 8, 'end_hour': 9}])

    def test_edit_type_change_drops_program_only_fields(self):
        self.window._refresh_listbox([self._imported_rule()])
        self._edit()
        self._select_type('網頁')
        self.window._add_url_entry.delete(0, tk.END)
        self.window._add_url_entry.insert(0, 'https://a.example')
        self.window._add_rule()
        self.assertEqual(self.window._rules, [{'url': 'https://a.example', 'weekdays': [0, 1, 2, 3, 4],
                                               'start_hour': 9, 'end_hour': 9}])

    def test_cancel_edit_and_remove_leave_edit_mode(self):
        self.window._refresh_listbox([self._imported_rule()])
        self._edit()
        self.window._end_edit()
        self.assertEqual(self.window._add_url_entry.get(), '')
        self.assertEqual(len(self.window._rules), 1)
        self._edit()
        self.window._remove_rule()
        self.assertIsNone(self.window._editing_index)
        self.assertEqual(self.window._rules, [])

    def test_context_menu_has_edit_entry(self):
        menu = self.window._rules_menu
        labels = [menu.entrycget(i, 'label') for i in range(menu.index(tk.END) + 1)]
        self.assertEqual(labels, ['執行規則', '編輯規則', '啟用／停用', '刪除此規則'])

    def test_context_menu_run_executes_selected_rule_like_double_click(self):
        import sys
        self.window._refresh_listbox([
            {'type': 'program', 'command': sys.executable, 'arguments': '-V', 'start_hour': 9, 'end_hour': 9}])
        self.window._rules_listbox.selection_set(0)
        menu = self.window._rules_menu
        self.assertEqual(menu.entrycget(0, 'label'), '執行規則')
        with patch('ui.hourly_web_window.themed_confirm') as confirm, \
                patch('ui.hourly_web_window.launch_program') as launch:
            menu.invoke(0)
        confirm.assert_called_once()
        launch.assert_not_called()  # 仍需使用者確認

    def test_enabling_imported_program_requires_confirmation(self):
        import sys
        rule = {'type': 'program', 'command': sys.executable, 'arguments': '-V',
                'start_hour': 9, 'end_hour': 9, 'enabled': False}
        self.window._refresh_listbox([rule])
        with patch('ui.hourly_web_window.themed_confirm') as confirm:
            self.window._toggle_rule(0)
        self.assertFalse(self.window._rules[0]['enabled'])
        confirm.assert_called_once()
        self.assertIn(sys.executable, confirm.call_args.args[1])
        confirm.call_args.args[2]()
        self.assertNotIn('enabled', self.window._rules[0])

    def test_toggle_rule_checkbox_does_not_mutate_source_rule(self):
        source = {'url': 'https://a.example', 'start_hour': 8, 'end_hour': 9}
        self.window._refresh_listbox([source])
        self.assertTrue(self.window._rules_listbox.get(0).startswith('☑'))
        self.window._toggle_rule(0)
        self.assertEqual(self.window._rules[0]['enabled'], False)
        self.assertTrue(self.window._rules_listbox.get(0).startswith('☐'))
        self.assertNotIn('enabled', source)
        self.window._toggle_rule(0)
        self.assertNotIn('enabled', self.window._rules[0])

    @unittest.skipUnless(sys.platform == 'win32', '無視窗管理員時 event_generate 不可靠')
    def test_click_on_checkbox_toggles_but_text_click_does_not(self):
        self.window._refresh_listbox([{'url': 'https://a.example', 'start_hour': 8, 'end_hour': 9}])
        self.window.deiconify()
        self.window.update()
        listbox = self.window._rules_listbox
        y = listbox.bbox(0)[1] + 2
        listbox.event_generate('<Button-1>', x=self.window._checkbox_width - 2, y=y)
        self.assertFalse(self.window._rules[0].get('enabled', True))
        listbox.event_generate('<Button-1>', x=self.window._checkbox_width + 80, y=y)
        self.assertFalse(self.window._rules[0].get('enabled', True))

    def test_startup_trigger_builds_rule_without_hours(self):
        self._select_type('程式')
        self.window._trigger_combo.set('程式啟動時')
        self.window._on_trigger_changed()
        import sys
        self.window._add_url_entry.insert(0, sys.executable)
        self.window._add_rule()
        rule = self.window._rules[0]
        self.assertEqual(rule['trigger'], 'startup')
        self.assertNotIn('start_hour', rule)
        self.assertIn('程式啟動時', self.window._rules_listbox.get(0))

    def test_trigger_options_and_workday_note(self):
        self.assertEqual(list(self.window._trigger_combo.cget('values')), [
            '整點時段', '程式啟動時', '每天', '週一', '週二', '週三', '週四', '週五', '週六', '週日'])
        self.assertEqual(self.window._trigger_note.cget('text'), '* 整點時段於工作日啟動')

    def test_workday_note_only_shown_for_default_trigger(self):
        for trigger, visible in (('整點時段', True), ('程式啟動時', False), ('每天', False),
                                 ('週日', False), ('整點時段', True)):
            with self.subTest(trigger=trigger):
                self.window._trigger_combo.set(trigger)
                self.window._on_trigger_changed()
                self.assertEqual(bool(self.window._trigger_note.winfo_manager()), visible)

    def test_edit_updates_workday_note_visibility(self):
        self.window._refresh_listbox([{'url': 'https://a.example', 'start_hour': 8, 'end_hour': 9,
                                       'weekdays': [6]}])
        self._edit()
        self.assertFalse(self.window._trigger_note.winfo_manager())

    def _save_with_trigger(self, rule: dict, trigger: str) -> dict:
        self.window._refresh_listbox([rule])
        self._edit()
        self.window._trigger_combo.set(trigger)
        self.window._add_rule()
        return self.window._rules[0]

    def test_default_trigger_saves_no_weekdays(self):
        self.window._add_url_entry.insert(0, 'https://a.example')
        self.window._add_rule()
        self.assertNotIn('weekdays', self.window._rules[0])

    def test_weekday_and_every_day_triggers_save_weekdays(self):
        base = {'url': 'https://a.example', 'start_hour': 8, 'end_hour': 9}
        self.assertEqual(self._save_with_trigger(base, '週日')['weekdays'], [6])
        self.assertEqual(self._save_with_trigger(base, '每天')['weekdays'], list(range(7)))

    def test_edit_shows_matching_trigger_label(self):
        base = {'url': 'https://a.example', 'start_hour': 8, 'end_hour': 9}
        for weekdays, label in (([6], '週日'), (list(range(7)), '每天'), ([0, 1, 2, 3, 4], '整點時段'),
                                (None, '整點時段')):
            with self.subTest(weekdays=weekdays):
                rule = {**base, 'weekdays': weekdays} if weekdays else base
                self.window._refresh_listbox([rule])
                self._edit()
                self.assertEqual(self.window._trigger_combo.get(), label)

    def test_back_to_default_trigger_drops_single_day_and_every_day(self):
        base = {'url': 'https://a.example', 'start_hour': 8, 'end_hour': 9}
        for weekdays in ([6], list(range(7))):
            with self.subTest(weekdays=weekdays):
                self.assertNotIn('weekdays', self._save_with_trigger({**base, 'weekdays': weekdays}, '整點時段'))

    def test_default_trigger_keeps_partial_multi_day_weekdays(self):
        rule = {'url': 'https://a.example', 'start_hour': 8, 'end_hour': 9, 'weekdays': [0, 2]}
        self.assertEqual(self._save_with_trigger(rule, '整點時段')['weekdays'], [0, 2])

    def test_editing_disabled_rule_keeps_it_disabled(self):
        self.window._refresh_listbox([{'url': 'https://a.example', 'start_hour': 8, 'end_hour': 9,
                                       'enabled': False}])
        self._edit()
        self.window._add_rule()
        self.assertFalse(self.window._rules[0]['enabled'])

    def test_dropped_xml_files_are_imported_and_non_xml_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            xml = Path(tmp) / 'task.xml'
            xml.write_bytes(_utf16(_task_xml(_WEEKDAY_TRIGGER, _EXEC)))
            txt = Path(tmp) / 'a.txt'
            txt.write_text('x')
            with patch('ui.hourly_web_window.themed_info') as info:
                self.window._on_files_dropped([str(xml), str(txt)])
            self.assertEqual(len(self.window._rules), 1)
            self.assertIn('不是 .xml 檔案', info.call_args.args[1])

            self.window._on_files_dropped([str(txt)])
            self.assertIn('匯入失敗', self.errors[0])

    def test_loads_legacy_single_url_config(self):
        window = HourlyWebWindow(self.root, self.callback, None,
                                 {'url': 'https://old.example', 'start_hour': 7, 'end_hour': 9})
        try:
            self.assertEqual(window._rules, [{'url': 'https://old.example', 'start_hour': 7, 'end_hour': 9}])
        finally:
            window.destroy()


if __name__ == '__main__':
    unittest.main()
