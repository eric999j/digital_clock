"""整點啟動設定視窗：設定、匯入及匯出網頁或程式啟動規則。"""
import re
import tkinter as tk
import webbrowser
from collections.abc import Callable
from pathlib import Path
from tkinter import filedialog, ttk
from tkinter import font as tkfont
from typing import TYPE_CHECKING, Any

from core.launch_rules import (
    RULE_PROGRAM,
    RULE_URL,
    TRIGGER_STARTUP,
    decode_rules_backup,
    describe_rule,
    encode_rules_backup,
    is_rule_enabled,
    is_startup_rule,
    merge_rules,
    rule_target,
    rule_type,
)
from core.program_launcher import LaunchError, launch_program, program_exists
from core.program_safety import RuleCheck, check_program_rule
from core.task_xml_importer import ImportResult, TaskImportError, import_task_xml
from core.url_validator import is_safe_url
from ui.file_drop import enable_file_drop
from ui.theme_utils import (
    apply_themed_ttk_style,
    compute_brightness,
    compute_separator_color,
    get_mono_font_family,
    shift_color,
    themed_confirm,
    themed_error,
    themed_info,
)

if TYPE_CHECKING:
    from services.browser_service import BrowserService

_MIN_HEIGHT = 520
_TYPE_LABELS = {'網頁': RULE_URL, '程式': RULE_PROGRAM}
_TRIGGER_LABELS = {'整點時段': '', '程式啟動時': TRIGGER_STARTUP}
_EVERY_DAY = '每天'
_DEFAULT_TRIGGER = '整點時段'
_WEEKDAY_LABELS = ('週一', '週二', '週三', '週四', '週五', '週六', '週日')
_ALL_DAYS = list(range(7))
_INVALID_ROW_FG = '#E05A5A'
_CHECKED, _UNCHECKED = '☑', '☐'


def _ensure_min_height(geometry: str) -> str:
    """舊設定的視窗高度可能容不下程式規則表單，低於下限時補足。"""
    m = re.fullmatch(r'(\d+)x(\d+)', geometry)
    if not m:
        return geometry
    return f"{m.group(1)}x{max(int(m.group(2)), _MIN_HEIGHT)}"


class HourlyWebWindow(tk.Toplevel):
    """用於設定整點啟動（網頁／程式）的彈出視窗。"""

    def __init__(self, parent: tk.Tk, callback: Callable, theme: dict[str, str] | None = None,
                 current_config: dict[str, Any] | None = None, geometry: str = "560x520",
                 browser_service: 'BrowserService | None' = None) -> None:
        super().__init__(parent)
        self.callback = callback
        self._rules: list[dict[str, Any]] = []
        self._editing_index: int | None = None
        self.theme = theme or {'bg': '#F0F0F0', 'fg': '#000000'}
        self.current_config = current_config or {}
        self.browser_service = browser_service
        self._work_days_only = self.current_config.get('work_days_only', True)
        self._imported_work_days_only: bool | None = None
        self.transient(parent)
        self.title("整點啟動設定")
        self.geometry(_ensure_min_height(geometry))
        self.resizable(False, False)
        # 不使用 grab_set，讓主時鐘仍可接收拖曳事件

        try:
            self._setup_style()
            self._apply_theme()
            self._create_widgets()
            self._load_config()
        except Exception as e:
            themed_error(parent, f"無法建立設定視窗：{e}", self.theme, title="錯誤")
            self.destroy()

    def _apply_theme(self) -> None:
        """套用主題配色到視窗。"""
        self.config(bg=self.theme['bg'])

    def _show_error(self, msg: str, title: str = "錯誤") -> None:
        """以主題樣式顯示錯誤視窗。"""
        themed_error(self, msg, self.theme, title=title)

    def _setup_style(self) -> None:
        """套用共用主題化 ttk 樣式（以 ``HourlyWeb.`` 為前綴）。"""
        apply_themed_ttk_style('HourlyWeb', self.theme)

    def _create_widgets(self) -> None:
        outer = ttk.Frame(self, padding="12", style='HourlyWeb.TFrame')
        outer.pack(fill=tk.BOTH, expand=True)

        # 底部按鈕先 pack，確保永遠可見
        btn_frame = ttk.Frame(outer, style='HourlyWeb.TFrame')
        btn_frame.pack(fill=tk.X, side=tk.BOTTOM, pady=(8, 0))
        ttk.Button(btn_frame, text="取消", command=self.destroy,
                   style='HourlyWeb.TButton').pack(side=tk.RIGHT, padx=(4, 0))
        ttk.Button(btn_frame, text="儲存", command=self._on_submit,
                   style='HourlyWeb.TButton').pack(side=tk.RIGHT)

        self._create_add_form(outer)

        ttk.Label(
            outer,
            text="整點或程式啟動時自動開啟網頁／程式，可將規則備份或工作排程 XML 拖入清單。",
            wraplength=520, justify=tk.LEFT, style='HourlyWeb.TLabel',
        ).pack(fill=tk.X, pady=(0, 6))

        # 規則清單（佔剩餘空間）
        list_frame = ttk.LabelFrame(outer, text="啟動排程規則（☑ 啟用；可拖入檔案）", padding="6",
                                    style='HourlyWeb.TLabelframe')
        list_frame.pack(fill=tk.BOTH, expand=True)

        list_buttons = ttk.Frame(list_frame, style='HourlyWeb.TFrame')
        list_buttons.pack(fill=tk.X, side=tk.BOTTOM, pady=(4, 0))
        ttk.Button(list_buttons, text="匯入規則…", command=self._import_xml,
                   style='HourlyWeb.TButton').pack(side=tk.LEFT)
        ttk.Button(list_buttons, text="匯出規則…", command=self._export_rules,
               style='HourlyWeb.TButton').pack(side=tk.LEFT, padx=(4, 0))
        ttk.Button(list_buttons, text="刪除選取", command=self._remove_rule,
                   style='HourlyWeb.TButton').pack(side=tk.RIGHT)

        cols = ttk.Frame(list_frame, style='HourlyWeb.TFrame')
        cols.pack(fill=tk.BOTH, expand=True)
        cols.rowconfigure(0, weight=1)
        cols.columnconfigure(0, weight=1)
        list_font = (get_mono_font_family(), 9)
        self._rules_listbox = tk.Listbox(
            cols, height=5, selectmode=tk.SINGLE,
            bg='white', fg='black', font=list_font, activestyle='dotbox',
        )
        self._rules_listbox.grid(row=0, column=0, sticky='nsew')
        self._rules_listbox.bind('<Button-1>', self._on_rules_click)
        self._rules_listbox.bind('<Double-Button-1>', self._on_rules_double_click)
        self._rules_listbox.bind('<space>', self._toggle_selected_rule)
        self._rules_listbox.bind('<Shift-MouseWheel>', self._scroll_rules_horizontally)
        self._rules_listbox.bind('<Button-3>', self._show_rules_context_menu)
        sb = ttk.Scrollbar(cols, orient=tk.VERTICAL, command=self._rules_listbox.yview)
        sb.grid(row=0, column=1, sticky='ns')
        hsb = ttk.Scrollbar(cols, orient=tk.HORIZONTAL, command=self._rules_listbox.xview)
        hsb.grid(row=1, column=0, sticky='ew')
        self._rules_listbox.configure(yscrollcommand=sb.set, xscrollcommand=hsb.set)
        self._apply_rules_listbox_theme()
        self._checkbox_width = tkfont.Font(font=list_font).measure(f"{_CHECKED} ")
        self._file_drop_enabled = enable_file_drop([self, list_frame, self._rules_listbox], self._on_files_dropped)

        self._rules_menu = tk.Menu(self, tearoff=0)
        self._rules_menu.add_command(label="執行規則", command=self._open_selected_rule_url)
        self._rules_menu.add_command(label="編輯規則", command=self._edit_rule)
        self._rules_menu.add_command(label="啟用／停用", command=self._toggle_selected_rule)
        self._rules_menu.add_command(label="刪除此規則", command=self._remove_rule)
        self._rules_menu.configure(
            bg=self.theme.get('bg', '#F0F0F0'),
            fg=self.theme.get('fg', '#000000'),
            activebackground=shift_color(self.theme.get('bg', '#F0F0F0'), -20),
            activeforeground=self.theme.get('fg', '#000000'),
        )

    def _create_add_form(self, outer: ttk.Frame) -> None:
        """新增／編輯規則表單；程式專用欄位（參數）僅在類型為「程式」時顯示。"""
        add_frame = ttk.LabelFrame(outer, text="新增規則", padding="8", style='HourlyWeb.TLabelframe')
        self._form_frame = add_frame
        add_frame.pack(fill=tk.X, side=tk.BOTTOM, pady=(0, 6))
        add_frame.columnconfigure(1, weight=1)

        def label(row: int, text: str) -> ttk.Label:
            lbl = ttk.Label(add_frame, text=text, width=6, style='HourlyWeb.TLabel')
            lbl.grid(row=row, column=0, sticky='w', pady=2)
            return lbl

        label(0, "類型:")
        type_box = ttk.Frame(add_frame, style='HourlyWeb.TFrame')
        type_box.grid(row=0, column=1, sticky='w', pady=2)
        type_row = ttk.Frame(type_box, style='HourlyWeb.TFrame')
        type_row.pack(anchor='w')
        self._type_combo = ttk.Combobox(type_row, values=list(_TYPE_LABELS), width=7, state="readonly")
        self._type_combo.current(0)
        self._type_combo.pack(side=tk.LEFT, padx=(0, 12))
        self._type_combo.bind('<<ComboboxSelected>>', self._on_type_changed)
        ttk.Label(type_row, text="觸發:", style='HourlyWeb.TLabel').pack(side=tk.LEFT)
        self._trigger_combo = ttk.Combobox(type_row, values=[*_TRIGGER_LABELS, _EVERY_DAY, *_WEEKDAY_LABELS],
                                           width=9, state="readonly")
        self._trigger_combo.current(0)
        self._trigger_combo.pack(side=tk.LEFT, padx=4)
        self._trigger_combo.bind('<<ComboboxSelected>>', self._on_trigger_changed)
        self._trigger_note = ttk.Label(type_box, text="* 整點時段於工作日啟動", style='HourlyWeb.TLabel')
        self._trigger_note.pack(anchor='w', pady=(2, 0))

        self._target_label = label(1, "URL:")
        self._add_url_entry = ttk.Entry(add_frame, style='HourlyWeb.TEntry')
        self._add_url_entry.grid(row=1, column=1, sticky='ew', padx=(0, 4), pady=2)
        self._target_button = ttk.Button(add_frame, text="測試", command=self._test_target,
                                         style='HourlyWeb.TButton')
        self._target_button.grid(row=1, column=2, sticky='ew', pady=2)

        self._args_widgets = [label(2, "參數:")]
        self._add_args_entry = ttk.Entry(add_frame, style='HourlyWeb.TEntry')
        self._add_args_entry.grid(row=2, column=1, sticky='ew', padx=(0, 4), pady=2)
        test_btn = ttk.Button(add_frame, text="測試", command=self._test_target, style='HourlyWeb.TButton')
        test_btn.grid(row=2, column=2, sticky='ew', pady=2)
        self._args_widgets += [self._add_args_entry, test_btn]

        hour_row = ttk.Frame(add_frame, style='HourlyWeb.TFrame')
        hour_row.grid(row=3, column=0, columnspan=3, sticky='ew', pady=(4, 0))
        hours_values = [f"{h:02d}:00" for h in range(24)]
        self._hours_frame = ttk.Frame(hour_row, style='HourlyWeb.TFrame')
        self._hours_frame.pack(side=tk.LEFT)
        ttk.Label(self._hours_frame, text="時段:", width=6, style='HourlyWeb.TLabel').pack(side=tk.LEFT)
        ttk.Label(self._hours_frame, text="從", style='HourlyWeb.TLabel').pack(side=tk.LEFT)
        self._start_combo = ttk.Combobox(self._hours_frame, values=hours_values, width=7, state="readonly")
        self._start_combo.current(8)
        self._start_combo.pack(side=tk.LEFT, padx=4)
        ttk.Label(self._hours_frame, text="到", style='HourlyWeb.TLabel').pack(side=tk.LEFT)
        self._end_combo = ttk.Combobox(self._hours_frame, values=hours_values, width=7, state="readonly")
        self._end_combo.current(17)
        self._end_combo.pack(side=tk.LEFT, padx=4)
        ttk.Label(self._hours_frame, text="（含）", style='HourlyWeb.TLabel').pack(side=tk.LEFT)
        self._startup_hint = ttk.Label(hour_row, text="主程式啟動時立即執行一次，不限時段與星期",
                                       style='HourlyWeb.TLabel')
        self._submit_btn = ttk.Button(hour_row, text="新增 ＋", command=self._add_rule,
                                      style='HourlyWeb.TButton')
        self._submit_btn.pack(side=tk.RIGHT)
        self._cancel_edit_btn = ttk.Button(hour_row, text="取消編輯", command=self._end_edit,
                                           style='HourlyWeb.TButton')

        self._on_type_changed()

    def _current_type(self) -> str:
        return _TYPE_LABELS.get(self._type_combo.get(), RULE_URL)

    def _current_trigger(self) -> str:
        return _TRIGGER_LABELS.get(self._trigger_combo.get(), '')

    def _selected_weekdays(self) -> list[int] | None:
        """觸發選「每天」或「週一」至「週日」時回傳對應星期（0=週一），否則回傳 None。"""
        label = self._trigger_combo.get()
        if label == _EVERY_DAY:
            return list(_ALL_DAYS)
        return [_WEEKDAY_LABELS.index(label)] if label in _WEEKDAY_LABELS else None

    def _on_trigger_changed(self, _event: tk.Event | None = None) -> None:
        """「程式啟動時」規則不需要時段，改顯示說明文字；工作日註記僅在「整點時段」顯示。"""
        if self._trigger_combo.get() == _DEFAULT_TRIGGER:
            self._trigger_note.pack(anchor='w', pady=(2, 0))
        else:
            self._trigger_note.pack_forget()
        if self._current_trigger() == TRIGGER_STARTUP:
            self._hours_frame.pack_forget()
            self._startup_hint.pack(side=tk.LEFT)
        else:
            self._startup_hint.pack_forget()
            self._hours_frame.pack(side=tk.LEFT)

    def _on_type_changed(self, _event: tk.Event | None = None) -> None:
        """切換類型時更新欄位標籤，並顯示／隱藏程式專用欄位。"""
        is_program = self._current_type() == RULE_PROGRAM
        self._target_label.configure(text="程式:" if is_program else "URL:")
        self._target_button.configure(
            text="瀏覽…" if is_program else "測試",
            command=self._browse_program if is_program else self._test_target,
        )
        for widget in self._args_widgets:
            if is_program:
                widget.grid()
            else:
                widget.grid_remove()

    def _apply_rules_listbox_theme(self) -> None:
        """讓規則清單在亮/暗主題下都維持可讀對比。"""
        bg = self.theme.get('bg', '#F0F0F0')
        fg = self.theme.get('fg', '#000000')
        brightness = compute_brightness(bg)
        is_dark = brightness is not None and brightness < 128
        list_bg = shift_color(bg, 18 if is_dark else -6)
        select_bg = shift_color(bg, 34 if is_dark else -28)
        border = compute_separator_color(bg)

        self._rules_listbox.configure(
            bg=list_bg,
            fg=fg,
            selectbackground=select_bg,
            selectforeground=fg,
            highlightthickness=1,
            highlightbackground=border,
            highlightcolor=border,
        )

    def _load_config(self) -> None:
        url_rules: list[dict] = self.current_config.get('url_rules', [])
        # 自動遷移舊版單一 URL 設定
        if not url_rules:
            url = self.current_config.get('url', '').strip()
            if url:
                url_rules = [{
                    'url': url,
                    'start_hour': self.current_config.get('start_hour', 8),
                    'end_hour': self.current_config.get('end_hour', 17),
                }]
        self._refresh_listbox(url_rules)

    def _check_rule(self, rule: dict[str, Any]) -> RuleCheck:
        """驗證程式規則是否可執行。"""
        return check_program_rule(rule)

    @staticmethod
    def _row_text(rule: dict[str, Any]) -> str:
        return f"{_CHECKED if is_rule_enabled(rule) else _UNCHECKED} {describe_rule(rule)}"

    def _refresh_listbox(self, rules: list[dict]) -> None:
        self._rules: list[dict] = list(rules)
        self._rules_listbox.delete(0, tk.END)
        for i, r in enumerate(self._rules):
            self._rules_listbox.insert(tk.END, self._row_text(r))
            # 程式規則未通過設定驗證時以紅色標示，雙擊不會直接執行。
            if rule_type(r) == RULE_PROGRAM and not self._check_rule(r).ok:
                self._rules_listbox.itemconfig(i, foreground=_INVALID_ROW_FG, selectforeground=_INVALID_ROW_FG)

    def _refresh_keep_selection(self, rules: list[dict]) -> None:
        sel = self._rules_listbox.curselection()
        self._refresh_listbox(rules)
        if sel and sel[0] < len(self._rules):
            self._rules_listbox.selection_set(sel[0])
            self._rules_listbox.activate(sel[0])

    def _toggle_rule(self, index: int) -> None:
        if not 0 <= index < len(self._rules):
            return
        rule = self._rules[index]
        if is_rule_enabled(rule):
            self._set_rule_enabled(index, False)
            return
        if rule_type(rule) == RULE_PROGRAM:
            self._confirm_enable_program_rule(index, rule)
            return
        self._set_rule_enabled(index, True)

    def _set_rule_enabled(self, index: int, enabled: bool) -> None:
        """更新單一規則的啟用狀態，且不修改呼叫端持有的原 dict。"""
        rules = list(self._rules)
        rule = dict(rules[index])
        if enabled:
            rule.pop('enabled', None)
        else:
            rule['enabled'] = False
        rules[index] = rule
        self._refresh_listbox(rules)
        self._rules_listbox.selection_set(index)
        self._rules_listbox.activate(index)

    def _confirm_enable_program_rule(self, index: int, rule: dict[str, Any]) -> None:
        """啟用外部程式前展示完整命令，避免把 XML 視為可信任輸入。"""
        check = self._check_rule(rule)
        if check.errors:
            self._show_error(self._format_issues("此程式規則設定不正確，無法啟用：", check.errors))
            return
        lines = ["啟用後，程式會依規則自動執行。請確認：", "", f"程式：{rule_target(rule)}"]
        arguments = str(rule.get('arguments', '')).strip()
        working_dir = str(rule.get('working_dir', '')).strip()
        if arguments:
            lines.append(f"參數：{arguments}")
        if working_dir:
            lines.append(f"起始目錄：{working_dir}")
        themed_confirm(
            self, "\n".join(lines), lambda: self._set_rule_enabled(index, True), self.theme,
            title="確認啟用程式規則", yes_text="啟用", no_text="取消",
        )

    def _toggle_selected_rule(self, _event: tk.Event | None = None) -> str:
        sel = self._rules_listbox.curselection()
        if sel:
            self._toggle_rule(sel[0])
        return 'break'

    def _row_at(self, event: tk.Event) -> int | None:
        """回傳滑鼠所在的規則列索引；點在空白處回傳 None。"""
        if self._rules_listbox.size() == 0:
            return None
        index = self._rules_listbox.nearest(event.y)
        bbox = self._rules_listbox.bbox(index)
        if not bbox or not bbox[1] <= event.y <= bbox[1] + bbox[3]:
            return None
        return index

    def _is_checkbox_hit(self, event: tk.Event) -> bool:
        """點擊位置是否落在（可能已被水平捲動的）勾選方塊上。"""
        first, last = self._rules_listbox.xview()
        offset = first * self._rules_listbox.winfo_width() / (last - first) if last > first else 0
        return event.x + offset <= self._checkbox_width + 6

    def _on_rules_click(self, event: tk.Event) -> str | None:
        """點擊規則左側的勾選方塊切換啟用狀態；其餘位置維持一般選取。"""
        index = self._row_at(event)
        if index is None or not self._is_checkbox_hit(event):
            return None
        self._toggle_rule(index)
        return 'break'

    def _on_rules_double_click(self, event: tk.Event) -> str | None:
        if self._row_at(event) is not None and self._is_checkbox_hit(event):
            return self._on_rules_click(event)  # 連按兩下勾選方塊視為兩次切換，不觸發執行
        return self._open_selected_rule_url(event)

    def _scroll_rules_horizontally(self, event: tk.Event) -> str:
        self._rules_listbox.xview_scroll(-1 if event.delta > 0 else 1, 'units')
        return 'break'

    def _editing_rule(self) -> dict[str, Any] | None:
        """回傳正在編輯的原規則；非編輯模式回傳 None。"""
        idx = self._editing_index
        return self._rules[idx] if idx is not None and idx < len(self._rules) else None

    def _build_rule_from_form(self) -> dict[str, Any] | None:
        """依表單內容建立規則；目標欄位為空回傳 None，內容無效拋出 ValueError。

        編輯時會沿用表單未顯示的欄位（星期、名稱、起始目錄），匯入的規則才不會失真。
        """
        target = self._add_url_entry.get().strip()
        if not target:
            return None
        startup = self._current_trigger() == TRIGGER_STARTUP
        if startup:
            hours: dict[str, Any] = {'trigger': TRIGGER_STARTUP}
        else:
            start_hour = int(self._start_combo.get().split(':')[0])
            end_hour = int(self._end_combo.get().split(':')[0])
            if start_hour > end_hour:
                raise ValueError("結束時間不能早於開始時間。")
            hours = {'start_hour': start_hour, 'end_hour': end_hour}

        original = self._editing_rule() or {}
        kept: dict[str, Any] = {}
        selected_days = self._selected_weekdays()
        original_days = sorted(set(original.get('weekdays') or []))
        if selected_days is not None:
            kept['weekdays'] = selected_days
        elif not startup and len(original_days) > 1 and original_days != _ALL_DAYS:
            kept['weekdays'] = original['weekdays']
        if not is_rule_enabled(original):
            kept['enabled'] = False

        if self._current_type() == RULE_PROGRAM:
            command = target.strip('"')
            # 未改動的既有程式路徑不重驗，避免在沒有該程式的機器上無法調整時段
            unchanged = rule_type(original) == RULE_PROGRAM and rule_target(original) == command
            if not unchanged and not program_exists(command):
                raise ValueError(f"找不到程式：{command}")
            if rule_type(original) == RULE_PROGRAM:
                kept.update({k: original[k] for k in ('name', 'working_dir') if original.get(k)})
            rule = {
                'type': RULE_PROGRAM,
                'command': command,
                'arguments': self._add_args_entry.get().strip(),
                **kept,
                **hours,
            }
            return rule
        if not is_safe_url(target):
            raise ValueError("請使用以 http:// 或 https:// 開頭的有效網址。")
        return {'url': target, **kept, **hours}

    def _clear_form(self) -> None:
        for entry in (self._add_url_entry, self._add_args_entry):
            entry.delete(0, tk.END)

    def _set_editing(self, editing: bool) -> None:
        """切換表單的新增／編輯外觀。"""
        self._form_frame.configure(text="編輯規則" if editing else "新增規則")
        self._submit_btn.configure(text="更新 ✓" if editing else "新增 ＋")
        if editing:
            self._cancel_edit_btn.pack(side=tk.RIGHT, padx=(0, 4))
        else:
            self._cancel_edit_btn.pack_forget()

    def _end_edit(self) -> None:
        """離開編輯模式並清空表單。"""
        self._editing_index = None
        self._clear_form()
        self._set_editing(False)

    def _edit_rule(self) -> None:
        """把選取的規則載入表單進行編輯，按「更新」或「儲存」後生效。"""
        sel = self._rules_listbox.curselection()
        if not sel or sel[0] >= len(self._rules):
            return
        rule = self._rules[sel[0]]
        self._clear_form()
        self._editing_index = sel[0]
        is_program = rule_type(rule) == RULE_PROGRAM
        self._type_combo.set('程式' if is_program else '網頁')
        self._on_type_changed()
        self._add_url_entry.insert(0, rule_target(rule))
        if is_program:
            self._add_args_entry.insert(0, str(rule.get('arguments', '')))
        self._start_combo.set(f"{int(rule.get('start_hour', 0)):02d}:00")
        self._end_combo.set(f"{int(rule.get('end_hour', 23)):02d}:00")
        weekdays = sorted(set(rule.get('weekdays') or []))
        if is_startup_rule(rule):
            trigger_label = '程式啟動時'
        elif weekdays == _ALL_DAYS:
            trigger_label = _EVERY_DAY
        elif len(weekdays) == 1 and 0 <= weekdays[0] <= 6:
            trigger_label = _WEEKDAY_LABELS[weekdays[0]]
        else:
            trigger_label = '整點時段'
        self._trigger_combo.set(trigger_label)
        self._on_trigger_changed()
        self._set_editing(True)

    def _add_rule(self) -> None:
        """新增規則；編輯模式下則以表單內容取代被編輯的規則。"""
        try:
            rule = self._build_rule_from_form()
        except ValueError as e:
            self._show_error(str(e))
            return
        if rule is None:
            self._show_error("請輸入網址或程式路徑。")
            return
        self._apply_form_rule(rule)
        self._end_edit()

    def _apply_form_rule(self, rule: dict[str, Any]) -> None:
        rules = list(self._rules)
        if self._editing_rule() is not None:
            rules[self._editing_index] = rule
        else:
            rules.append(rule)
        self._refresh_listbox(rules)

    def _remove_rule(self) -> None:
        sel = self._rules_listbox.curselection()
        if not sel:
            return
        rules = list(self._rules)
        del rules[sel[0]]
        self._refresh_listbox(rules)
        if self._editing_index is not None:
            self._end_edit()

    def _show_rules_context_menu(self, event: tk.Event) -> None:
        """在規則列上按右鍵顯示刪除選單。"""
        if self._rules_listbox.size() == 0:
            return

        index = self._rules_listbox.nearest(event.y)
        bbox = self._rules_listbox.bbox(index)
        if not bbox:
            return
        item_top = bbox[1]
        item_bottom = item_top + bbox[3]
        if not (item_top <= event.y <= item_bottom):
            return

        self._rules_listbox.selection_clear(0, tk.END)
        self._rules_listbox.selection_set(index)
        self._rules_listbox.activate(index)

        try:
            self._rules_menu.tk_popup(event.x_root, event.y_root)
        finally:
            self._rules_menu.grab_release()

    def _open_selected_rule_url(self, _event: tk.Event | None = None) -> None:
        """執行選取的規則；程式須通過設定驗證並經使用者確認才執行。"""
        sel = self._rules_listbox.curselection()
        if not sel:
            return

        idx = sel[0]
        if idx >= len(self._rules):
            return
        if rule_type(self._rules[idx]) == RULE_PROGRAM:
            self._run_program_rule(self._rules[idx])
            return

        url = rule_target(self._rules[idx])
        if not is_safe_url(url):
            self._show_error("此規則的網址無效，請先編輯為 http:// 或 https:// 開頭。")
            return

        try:
            opened = (
                self.browser_service.open_url(url)
                if self.browser_service is not None
                else webbrowser.open(url)
            )
            if opened is False and self.browser_service is None:
                self._show_error("無法開啟網頁，請檢查瀏覽器設定。")
        except Exception as e:
            self._show_error(f"無法開啟網頁：{e}")

    @staticmethod
    def _format_issues(header: str, issues: tuple[str, ...]) -> str:
        return header + "\n" + "\n".join(f"- {issue}" for issue in issues)

    def _run_program_rule(self, rule: dict[str, Any]) -> None:
        """驗證規則並顯示完整命令，供使用者確認後手動執行。"""
        check = self._check_rule(rule)
        if check.errors:
            self._show_error(self._format_issues("此程式規則設定不正確，無法執行：", check.errors))
            return

        self._confirm_launch(rule, check)

    def _confirm_launch(self, rule: dict[str, Any], check: RuleCheck) -> None:
        command = rule_target(rule)
        arguments = str(rule.get('arguments', '')).strip()
        working_dir = str(rule.get('working_dir', '')).strip()
        lines = ["確定要執行以下程式嗎？", ""]
        title, yes_text = "確認執行", "執行"
        lines.append(f"程式：{command}")
        if arguments:
            lines.append(f"參數：{arguments}")
        if working_dir:
            lines.append(f"起始目錄：{working_dir}")
        if check.warnings:
            lines += ["", *(f"注意：{w}" for w in check.warnings)]
        themed_confirm(
            self, "\n".join(lines), lambda: self._launch_checked(rule), self.theme,
            title=title, yes_text=yes_text, no_text="取消",
        )

    def _launch_checked(self, rule: dict[str, Any]) -> None:
        try:
            launch_program(rule_target(rule), rule.get('arguments', ''), rule.get('working_dir', ''))
        except LaunchError as e:
            self._show_error(str(e))

    def _browse_program(self) -> None:
        path = filedialog.askopenfilename(
            parent=self, title="選擇程式",
            filetypes=[("可執行檔", "*.exe *.bat *.cmd *.com"), ("所有檔案", "*.*")],
        )
        if path:
            self._add_url_entry.delete(0, tk.END)
            self._add_url_entry.insert(0, path)

    def _test_target(self) -> None:
        target = self._add_url_entry.get().strip()
        if self._current_type() == RULE_PROGRAM:
            rule = {
                'type': RULE_PROGRAM,
                'command': target.strip('"'),
                'arguments': self._add_args_entry.get().strip(),
                'working_dir': (self._editing_rule() or {}).get('working_dir', ''),
            }
            self._run_program_rule(rule)
            return

        if not target:
            self._show_error("請先輸入網頁網址。")
            return
        if not is_safe_url(target):
            self._show_error("請使用以 http:// 或 https:// 開頭的有效網址。")
            return
        try:
            opened = (
                self.browser_service.open_url(target)
                if self.browser_service is not None
                else webbrowser.open(target)
            )
            if opened is False and self.browser_service is None:
                self._show_error("無法開啟網頁，請檢查瀏覽器設定。")
        except Exception as e:
            self._show_error(f"無法開啟網頁：{e}")

    def _import_xml(self) -> None:
        """以檔案對話框選擇規則備份或工作排程器 XML。"""
        path = filedialog.askopenfilename(
            parent=self, title="匯入規則",
            filetypes=[("規則備份與工作排程器 XML", "*.json *.xml"),
                       ("規則備份", "*.json"), ("工作排程器 XML", "*.xml"), ("所有檔案", "*.*")],
        )
        if path:
            self._import_files([path])

    def _export_rules(self) -> None:
        """匯出目前草稿與表單內容至使用者選擇的備份檔案。"""
        try:
            pending = self._build_rule_from_form()
            rules = list(self._rules)
            if pending is not None:
                if self._editing_rule() is not None:
                    rules[self._editing_index] = pending
                else:
                    rules.append(pending)
            text = encode_rules_backup(rules, self._work_days_only)
        except (ValueError, TypeError, RecursionError) as error:
            self._show_error(f"無法匯出規則：{error}")
            return
        path = filedialog.asksaveasfilename(
            parent=self, title="匯出規則", defaultextension=".json",
            initialfile="hourly-launch-rules.json", filetypes=[("規則備份", "*.json")],
        )
        if not path:
            return
        try:
            Path(path).write_text(text, encoding='utf-8')
        except (OSError, UnicodeError) as error:
            self._show_error(f"無法匯出規則：{error}")
            return
        themed_info(self, "規則已匯出。", self.theme, title="匯出完成", ok_text="確定")

    def _on_files_dropped(self, paths: list[str]) -> None:
        """檔案拖入規則區域時匯入。"""
        self._import_files(paths)

    def _import_files(self, paths: list[str]) -> None:
        """依副檔名分派備份與工作排程器檔案。"""
        if not paths:
            return
        if any(Path(path).suffix.lower() == '.json' for path in paths):
            if len(paths) != 1:
                self._show_error("規則備份請一次匯入一個檔案，不能與其他檔案一起匯入。")
                return
            self._import_backup(paths[0])
        else:
            self._import_xml_files(paths)

    def _import_backup(self, path: str) -> None:
        """驗證備份並在使用者確認後取代目前草稿。"""
        try:
            text = Path(path).read_text(encoding='utf-8-sig')
            rules, work_days_only = decode_rules_backup(text)
        except (OSError, UnicodeError, ValueError, RecursionError) as error:
            self._show_error(f"匯入失敗：{error}")
            return

        def apply_backup() -> None:
            self._end_edit()
            self._refresh_listbox(rules)
            self._work_days_only = work_days_only
            self._imported_work_days_only = work_days_only
            themed_info(self, f"已載入 {len(rules)} 條規則。程式規則均已停用；請按儲存套用設定。",
                        self.theme, title="匯入結果", ok_text="確定")

        themed_confirm(
            self, "這會取代目前規則及上班日設定，並清除尚未套用的表單內容。\n"
                  "匯入的程式規則一律停用，請確認後再啟用。按儲存後才會生效。",
            apply_backup, self.theme, title="確認匯入規則", yes_text="匯入", no_text="取消",
        )

    def _import_xml_files(self, paths: list[str]) -> None:
        """匯入工作排程器 XML，規則加入清單（按「儲存」後才寫入設定）。"""
        multiple = len(paths) > 1
        lines: list[str] = []
        failures: list[str] = []
        imported = False
        for path in paths:
            name = Path(path).name
            prefix = f"{name}：" if multiple else ""
            if Path(path).suffix.lower() != '.xml':
                failures.append(f"{prefix}不是 .xml 檔案")
                continue
            try:
                result = import_task_xml(path)
            except TaskImportError as e:
                failures.append(f"{prefix}{e}")
                continue
            imported = True
            lines += self._merge_imported(result, prefix)

        if not imported:
            self._show_error("匯入失敗：" + "\n".join(failures))
            return
        lines += [f"- 匯入失敗：{f}" for f in failures]
        themed_info(self, "\n".join(lines), self.theme, title="匯入結果", ok_text="確定")

    def _merge_imported(self, result: ImportResult, prefix: str = "") -> list[str]:
        """將匯入結果併入清單，回傳要顯示給使用者的摘要行。"""
        merged, added = merge_rules(self._rules, result.rules)
        self._refresh_listbox(merged)
        skipped = len(result.rules) - added
        summary = f"{prefix}已匯入 {added} 條規則"
        if skipped:
            summary += f"（{skipped} 條重複已略過）"
        lines = [summary + "；匯入的程式規則預設停用，請確認完整指令後再啟用。", *(f"- {w}" for w in result.warnings)]
        return lines

    def _on_submit(self) -> None:
        rules = list(self._rules)
        try:
            pending = self._build_rule_from_form()
        except ValueError as e:
            self._show_error(str(e))
            return
        if pending is not None:
            self._apply_form_rule(pending)
            rules = list(self._rules)
        if self._imported_work_days_only is None:
            self.callback(rules)
        else:
            self.callback(rules, self._imported_work_days_only)
        self.destroy()
