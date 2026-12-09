import tkinter as tk
import tkinter.font as tkfont
from tkinter import BooleanVar, Menu
from typing import TYPE_CHECKING

from services.browser_service import SYSTEM_BROWSER_ID
from ui.menus.countdown_menu import CountdownMenu
from ui.menus.pomodoro_menu import PomodoroMenu
from ui.menus.timezone_menu import TimezoneMenu
from ui.theme_utils import BUTTON_BG, BUTTON_FG

if TYPE_CHECKING:
    # 避免循環引用，只在型別檢查時匯入
    from ..main_window import DigitalClock

class ContextMenu(Menu):
    """主右鍵選單。"""

    def __init__(self, ui: 'DigitalClock', **kwargs):
        super().__init__(ui.root, tearoff=0, **kwargs)
        self.ui = ui
        self.logic = ui.logic
        self._build_menu()

    def _build_menu(self) -> None:
        """建立選單項目。"""
        # 休假模式 (cascade) — 由 main_window 在建立 VacationMenu 後掛入
        # 這裡先留空 cascade，label 固定「休假模式」；子項與狀態由 VacationMenu 管理
        # 為避免 main_window 需要重新排序，直接在此加入 placeholder cascade
        placeholder = Menu(self, tearoff=0)
        placeholder.add_command(label="載入中…", state="disabled")
        self.add_cascade(label="勿擾模式", menu=placeholder)
        self._vacation_placeholder = placeholder
        self.add_separator()

        # 週期提醒 (由 ReminderMenu 處理，這裡預留或由外部掛載)
        # 為了架構清晰，我們這裡還是保留結構，但在 main_window 中組合
        # 提醒選單由 main_window 插入至此位置，避免依賴硬編碼索引
        self.reminder_insert_index: int = self.index('end') + 1
        # self.add_cascade(label="週期提醒", menu=reminder_menu) # Will be added by main window

        # 整點啟動（網頁／程式）
        self.hourly_web_menu = Menu(self, tearoff=0)
        self.hourly_web_menu.add_command(label="設定", command=self.ui.window_controller.open_hourly)
        pause_label = "啟動" if self.logic.is_hourly_web_paused() else "暫停"
        self.hourly_web_menu.add_command(label=pause_label, command=self.logic.toggle_hourly_web_pause)
        self.add_cascade(label="整點啟動", menu=self.hourly_web_menu)
        self.add_separator()

        # 待辦事項（整點啟動與效率提升之間）
        self.todo_menu = Menu(self, tearoff=0)
        self.todo_menu.add_command(label="開啟待辦事項…", command=self.ui.window_controller.open_todo)
        self.todo_remind_var = BooleanVar(master=self, value=self.logic.is_todo_remind_enabled())
        self.todo_menu.add_checkbutton(
            label="整點提醒到期待辦", variable=self.todo_remind_var, command=self.logic.toggle_todo_remind,
        )
        self.add_cascade(label="待辦事項", menu=self.todo_menu)
        self.add_separator()

        # 通知中心（標籤顯示未讀數，開啟選單時刷新）
        self.add_command(label="通知中心…", command=self.ui.window_controller.open_notification_center)
        notification_settings = self.logic.get_notification_settings()
        notification_menu = Menu(self, tearoff=0)
        self.notification_queue_var = BooleanVar(
            master=self,
            value=notification_settings.get("queue_during_quiet", True),
        )
        self.notification_todo_var = BooleanVar(
            master=self,
            value=notification_settings.get("allow_high_priority_todo", True),
        )
        self.notification_reminder_var = BooleanVar(
            master=self,
            value=notification_settings.get("allow_reminder_override", True),
        )
        notification_menu.add_checkbutton(
            label="專注／勿擾期間延後一般通知",
            variable=self.notification_queue_var,
            command=lambda: self.logic.update_notification_settings(
                queue_during_quiet=self.notification_queue_var.get(),
            ),
        )
        notification_menu.add_checkbutton(
            label="高優先待辦可立即提醒",
            variable=self.notification_todo_var,
            command=lambda: self.logic.update_notification_settings(
                allow_high_priority_todo=self.notification_todo_var.get(),
            ),
        )
        notification_menu.add_checkbutton(
            label="允許個別提醒設為立即顯示",
            variable=self.notification_reminder_var,
            command=lambda: self.logic.update_notification_settings(
                allow_reminder_override=self.notification_reminder_var.get(),
            ),
        )
        self.add_cascade(label="智慧通知", menu=notification_menu)
        self.add_separator()

        # 效率提升（待辦事項下方）：收納番茄鐘與倒數計時
        productivity_menu = Menu(self, tearoff=0)

        # 番茄鐘（內容隨狀態變化，開啟右鍵選單時由 DigitalClock 刷新）
        self.pomodoro_menu = PomodoroMenu(productivity_menu, self.ui)
        productivity_menu.add_cascade(label="番茄鐘", menu=self.pomodoro_menu)

        # 倒數計時（內容隨狀態變化，開啟右鍵選單時由 DigitalClock 刷新）
        self.countdown_menu = CountdownMenu(productivity_menu, self.ui)
        productivity_menu.add_cascade(label="倒數計時", menu=self.countdown_menu)

        self.add_cascade(label="效率提升", menu=productivity_menu)
        self.add_separator()

        # 時鐘設定
        self._add_clock_settings_menu()
        self.add_separator()

        self.add_command(label="離開", command=self.logic.on_close)

    def refresh_notification_menu(self) -> None:
        """在選單標籤顯示通知中心未讀數（開啟右鍵選單時呼叫）。"""
        unread = self.logic.notification_center.unread_count()
        label = f"通知中心（{unread} 則未讀）…" if unread else "通知中心…"
        self.entryconfigure(self.index("通知中心*"), label=label)

    def refresh_todo_menu(self) -> None:
        """同步「整點提醒到期待辦」勾選狀態（開啟右鍵選單時呼叫）。"""
        self.todo_remind_var.set(self.logic.is_todo_remind_enabled())

    def refresh_browser_menu(self) -> None:
        """重新偵測系統瀏覽器並同步目前選項。"""
        end = self.browser_menu.index('end')
        if end is not None:
            self.browser_menu.delete(0, end)
        selected = self.logic.browser_service.selected_browser_id()
        self.ui.browser_var.set(selected)
        self.browser_menu.add_radiobutton(
            label="系統預設",
            variable=self.ui.browser_var,
            value=SYSTEM_BROWSER_ID,
            command=lambda: self.ui.change_browser(SYSTEM_BROWSER_ID),
        )
        browsers = self.logic.browser_service.available_browsers()
        for browser in browsers:
            self.browser_menu.add_radiobutton(
                label=browser.name,
                variable=self.ui.browser_var,
                value=browser.browser_id,
                command=lambda browser_id=browser.browser_id: self.ui.change_browser(browser_id),
            )
        if not browsers:
            self.browser_menu.add_separator()
            self.browser_menu.add_command(
                label="未偵測到已安裝瀏覽器",
                state="disabled",
            )

    def refresh_theme_menu(self) -> None:
        """更新開啟中的配色清單。"""
        window = getattr(self, '_theme_window', None)
        if window is None or not window.winfo_exists():
            return
        self._theme_keys = [
            key for key in self.ui.config['themes'] if key != '__random__'
        ]
        self._theme_list.delete(0, tk.END)
        for key in self._theme_keys:
            self._theme_list.insert(tk.END, self.ui.config['themes'][key]['name'])
        current = self.ui.config['appearance']['theme']
        if current in self._theme_keys:
            self._theme_list.selection_set(self._theme_keys.index(current))
        theme = self.ui._get_current_theme()
        if theme:
            window.configure(bg=theme['bg'])
            self._theme_button_bar.configure(bg=theme['bg'])
            for button in (self._save_theme_button, self._random_theme_button):
                button.configure(bg=theme['bg'], fg=theme['fg'])
            self._theme_list.configure(bg=theme['bg'], fg=theme['fg'],
                                       selectbackground=theme['fg'], selectforeground=theme['bg'])

    def open_theme_menu(self) -> None:
        """開啟支援項目右鍵的配色清單。"""
        window = getattr(self, '_theme_window', None)
        if window is not None and window.winfo_exists():
            window.lift()
            return
        self._theme_window = tk.Toplevel(self.ui.root)
        self._theme_window.title('配色方案')
        self._theme_window.transient(self.ui.root)
        self._theme_context_menu = Menu(self._theme_window, tearoff=0)
        self._theme_context_menu.add_command(label="刪除配色")
        self._theme_list = tk.Listbox(self._theme_window, exportselection=False, height=10, width=28)
        scrollbar = tk.Scrollbar(self._theme_window, command=self._theme_list.yview)
        self._theme_list.configure(yscrollcommand=scrollbar.set)
        self._theme_button_bar = tk.Frame(self._theme_window)
        self._theme_button_bar.pack(side=tk.BOTTOM, fill=tk.X, padx=6, pady=6)
        self._save_theme_button = tk.Button(
            self._theme_button_bar,
            text='儲存目前配色…',
            bg=BUTTON_BG,
            fg=BUTTON_FG,
            command=self.ui.save_current_theme,
        )
        self._save_theme_button.pack(side=tk.LEFT)
        self._random_theme_button = tk.Button(
            self._theme_button_bar,
            text='隨機配色',
            bg=BUTTON_BG,
            fg=BUTTON_FG,
            command=self.ui.apply_random_theme,
        )
        self._random_theme_button.pack(side=tk.LEFT, padx=(6, 0))
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        self._theme_list.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(6, 0), pady=6)
        self._theme_list.bind('<ButtonRelease-1>', self._on_theme_left_click)
        self._theme_list.bind('<Button-3>', self._on_theme_right_click)
        self._theme_list.bind('<Return>', self._on_theme_enter)
        self._theme_window.bind('<Escape>', lambda _event: self._theme_window.destroy())
        self.refresh_theme_menu()

    def _theme_key_at(self, y: int) -> str | None:
        """取得指標下的配色項目。"""
        index = self._theme_list.nearest(y)
        bounds = self._theme_list.bbox(index)
        if bounds is None or not bounds[1] <= y < bounds[1] + bounds[3]:
            return None
        return self._theme_keys[index]

    def _on_theme_left_click(self, event: tk.Event) -> None:
        key = self._theme_key_at(event.y)
        self._select_theme(key)

    def _on_theme_enter(self, event: tk.Event) -> None:
        selection = self._theme_list.curselection()
        if selection:
            self._select_theme(self._theme_keys[selection[0]])

    def _select_theme(self, key: str | None) -> None:
        if key is not None:
            self.ui.apply_theme(key)
        self.refresh_theme_menu()

    def _on_theme_right_click(self, event: tk.Event) -> str:
        """在配色項目上顯示刪除選單。"""
        key = self._theme_key_at(event.y)
        if key is None or key not in self.ui.config['themes']:
            return 'break'
        menu = self._theme_context_menu
        theme = self.ui._get_current_theme()
        if theme:
            menu.configure(bg=theme['bg'], fg=theme['fg'])
        menu.entryconfigure(0, command=lambda: self.ui.root.after_idle(
            lambda: self.ui.confirm_delete_theme(key)
        ))
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()
        return 'break'

    def _add_clock_settings_menu(self) -> None:
        """新增時鐘設定選單。"""
        clock_settings_menu = Menu(self, tearoff=0)

        # 多時區（第一項；內容隨選擇狀態變化，開啟右鍵選單時由 DigitalClock 刷新）
        self.timezone_menu = TimezoneMenu(clock_settings_menu, self.ui)
        clock_settings_menu.add_cascade(label="多時區", menu=self.timezone_menu)
        clock_settings_menu.add_separator()


        # 字型
        font_menu = Menu(clock_settings_menu, tearoff=0)
        available_fonts = set(tkfont.families())
        for font in self.ui.RECOMMENDED_FONTS:
            if font in available_fonts:
                font_menu.add_radiobutton(label=font, variable=self.ui.font_var, value=font,
                                          command=lambda f=font: self.ui.change_font(f))
        clock_settings_menu.add_cascade(label="字型選擇", menu=font_menu)
        clock_settings_menu.add_separator()

        # 字型大小
        font_size_menu = Menu(clock_settings_menu, tearoff=0)
        for size in (32, 40, 48, 56, 64, 72):
            font_size_menu.add_radiobutton(
                label=f"{size} px",
                variable=self.ui.font_size_var,
                value=size,
                command=lambda selected_size=size: self.ui.change_font_size(selected_size),
            )
        clock_settings_menu.add_cascade(label="字型大小", menu=font_size_menu)
        clock_settings_menu.add_separator()

        # 配色
        clock_settings_menu.add_command(
            label="配色方案", command=lambda: self.ui.root.after_idle(self.open_theme_menu),
        )
        clock_settings_menu.add_separator()

        # 時間格式
        time_format_menu = Menu(clock_settings_menu, tearoff=0)
        time_format_menu.add_radiobutton(label="24小時制", variable=self.ui.time_format_var, value="24h",
                                         command=lambda: self.ui.change_time_format("24h"))
        time_format_menu.add_radiobutton(label="12小時制", variable=self.ui.time_format_var, value="12h",
                                         command=lambda: self.ui.change_time_format("12h"))
        clock_settings_menu.add_cascade(label="時間格式", menu=time_format_menu)
        clock_settings_menu.add_separator()

        # 日期格式
        date_format_menu = Menu(clock_settings_menu, tearoff=0)
        date_format_menu.add_radiobutton(
            label="完整日期",
            variable=self.ui.date_format_var,
            value="full",
            command=lambda: self.ui.change_date_format("full"),
        )
        date_format_menu.add_radiobutton(
            label="簡短日期",
            variable=self.ui.date_format_var,
            value="short",
            command=lambda: self.ui.change_date_format("short"),
        )
        clock_settings_menu.add_cascade(label="日期格式", menu=date_format_menu)
        clock_settings_menu.add_separator()

        # 透明度
        focused_alpha_menu = Menu(clock_settings_menu, tearoff=0)
        unfocused_alpha_menu = Menu(clock_settings_menu, tearoff=0)
        for percent in (100, 90, 80, 70, 60):
            alpha = percent / 100
            focused_alpha_menu.add_radiobutton(
                label=f"{percent}%",
                variable=self.ui.alpha_focused_var,
                value=alpha,
                command=lambda selected_alpha=alpha: self.ui.change_window_alpha(True, selected_alpha),
            )
            unfocused_alpha_menu.add_radiobutton(
                label=f"{percent}%",
                variable=self.ui.alpha_unfocused_var,
                value=alpha,
                command=lambda selected_alpha=alpha: self.ui.change_window_alpha(False, selected_alpha),
            )
        transparency_menu = Menu(clock_settings_menu, tearoff=0)
        transparency_menu.add_cascade(label="聚焦時", menu=focused_alpha_menu)
        transparency_menu.add_cascade(label="未聚焦時", menu=unfocused_alpha_menu)
        clock_settings_menu.add_cascade(label="透明度", menu=transparency_menu)
        clock_settings_menu.add_separator()

        # 圓角
        corner_radius_menu = Menu(clock_settings_menu, tearoff=0)
        for radius in (0, 12, 20, 30, 40):
            corner_radius_menu.add_radiobutton(
                label=f"{radius} px",
                variable=self.ui.corner_radius_var,
                value=radius,
                command=lambda selected_radius=radius: self.ui.change_corner_radius(selected_radius),
            )
        clock_settings_menu.add_cascade(label="圓角", menu=corner_radius_menu)
        clock_settings_menu.add_separator()

        # 瀏覽器選擇
        self.browser_menu = Menu(clock_settings_menu, tearoff=0)
        self.refresh_browser_menu()
        clock_settings_menu.add_cascade(label="瀏覽器選擇", menu=self.browser_menu)
        clock_settings_menu.add_separator()

        # 日誌清理
        log_menu = Menu(clock_settings_menu, tearoff=0)
        log_menu.add_checkbutton(
            label="每月自動清除",
            variable=self.ui.log_auto_clear_var,
            command=self.ui.change_log_auto_clear,
        )
        log_menu.add_command(label="立即清空日誌…", command=self.ui.confirm_clear_log)
        clock_settings_menu.add_cascade(label="日誌清理", menu=log_menu)

        self.add_cascade(label="時鐘設定", menu=clock_settings_menu)
