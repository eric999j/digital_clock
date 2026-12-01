"""DigitalClock 功能事件協調控制器。"""
import logging
import tkinter as tk
from typing import TYPE_CHECKING, Any

from core.typed_events import (
    CalendarEventEnded,
    CalendarEventStarted,
    CalendarEventUpcoming,
    CountdownFinished,
    HourlyWebPauseToggled,
    HourlyWebUpdated,
    NotificationsChanged,
    NotificationsReleased,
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
    TypedEvent,
    VacationScheduleAdded,
    VacationScheduleDeleted,
    VacationScheduleUpdated,
    VacationToggled,
)
from core.url_validator import is_safe_url
from services.countdown_service import CountdownService

if TYPE_CHECKING:
    from ui.main_window import DigitalClock

logger = logging.getLogger(__name__)


def format_todo_due_message(
    items: list[dict[str, Any]],
    limit: int = 15,
) -> str:
    """將到期待辦組成 Markdown 訊息。"""
    plain = str.maketrans(
        {
            "*": "＊",
            "_": "＿",
            "`": "｀",
            "[": "［",
            "]": "］",
        }
    )

    def line(item: dict[str, Any]) -> str:
        text = str(item.get("text", "")).translate(plain)
        if is_safe_url(item.get("link")):
            text = f"[{text}]({item['link']})"
        return f"- {text}（截止 {item.get('due_date', '')}）"

    sections: list[str] = []
    shown = 0
    for status, title in (
        ("overdue", "逾期"),
        ("today", "今日到期"),
    ):
        group = [i for i in items if i.get("status") == status]
        if not group:
            continue
        lines = [f"**{title}（{len(group)} 項）**"]
        for item in group:
            if shown >= limit:
                break
            lines.append(line(item))
            shown += 1
        sections.append("\n".join(lines))
    if len(items) > shown:
        sections.append(f"…還有 {len(items) - shown} 項，請到待辦視窗查看")
    return "\n\n".join(sections)


class FeatureEventController:
    """以組合方式處理功能服務送入 UI 的型別化事件。"""

    def __init__(self, ui: "DigitalClock") -> None:
        self.ui = ui
        self._reminder_popups: list[tk.Toplevel] = []
        self._reminder_menu_after_id: str | None = None
        self._calendar_popup_after_id: str | None = None
        self._calendar_popup: tk.Toplevel | None = None

    def on_pomodoro_phase_change(self, event: PomodoroPhaseChanged) -> None:
        self.ui.update_pomodoro_display(event.phase, None)

    def on_pomodoro_tick(self, event: PomodoroTick) -> None:
        self.ui.update_pomodoro_display(event.phase, event.remaining_seconds)

    def on_pomodoro_pause_toggled(self, event: PomodoroPauseToggled) -> None:
        self.ui.update_pomodoro_display(self.ui.logic.pomodoro.phase, None)

    def on_pomodoro_phase_complete(self, event: PomodoroPhaseCompleted) -> None:
        from ui.popup_utils import show_reminder_popup_window

        if self._notification_should_defer(event):
            return
        phase_map = {
            "FOCUS": "專注",
            "SHORT_BREAK": "短休息",
            "LONG_BREAK": "長休息",
            "IDLE": "就緒",
        }
        phase_text = phase_map.get(event.new_phase, event.new_phase)
        theme = self.ui._get_current_theme()
        self.ui.root.after_idle(
            lambda: show_reminder_popup_window(
                self.ui.root,
                f"階段結束，進入 {phase_text}",
                theme,
                title="番茄鐘",
                ok_text="確定",
            )
        )

    def on_reminder_due(self, event: ReminderDue) -> None:
        from ui.popup_utils import show_reminder_popup_window

        reminder = event.reminder
        self.ui.config["reminders"] = self.ui.logic.get_config().get("reminders", [])
        if self._notification_should_defer(event):
            return
        display_text = (
            reminder.get("message")
            or reminder.get("title", "")
            or "提醒時間到了"
        )
        reminder_title = reminder.get("title") or "提醒"
        theme = self.ui._get_current_theme()
        popup = show_reminder_popup_window(
            self.ui.root,
            display_text,
            theme,
            title=reminder_title,
            snooze_minutes=self.ui.logic.get_snooze_options(),
            on_snooze=lambda minutes, r=reminder: self.ui.logic.snooze_reminder(
                r, minutes
            ),
        )
        if popup is not None:
            self._reminder_popups.append(popup)
            popup.bind(
                "<Destroy>",
                lambda e, window=popup: self._forget_reminder_popup(window),
                add="+",
            )
            while len(self._reminder_popups) > 5:
                oldest = self._reminder_popups.pop(0)
                if oldest.winfo_exists():
                    oldest.destroy()

    def _forget_reminder_popup(self, popup: tk.Toplevel) -> None:
        """從目前的提醒視窗清單移除已關閉的視窗。"""
        if popup in self._reminder_popups:
            self._reminder_popups.remove(popup)

    def on_reminder_snoozed(self, event: ReminderSnoozed) -> None:
        """稍後提醒後同步提醒清單並刷新選單。"""
        self.ui.config["reminders"] = self.ui.logic.get_config().get("reminders", [])
        self._schedule_reminder_menu_update()

    def on_countdown_changed(self, event: TypedEvent) -> None:
        """倒數狀態變更時刷新資訊列。"""
        self.ui._refresh_info_lines()

    def on_countdown_finished(self, event: CountdownFinished) -> None:
        """倒數結束後響鈴並顯示提醒。"""
        from ui.popup_utils import show_reminder_popup_window

        self.ui._refresh_info_lines()
        if self._notification_should_defer(event):
            return
        try:
            self.ui.root.bell()
        except tk.TclError:
            logger.debug("Bell is not available")
        name = f"「{event.label}」" if event.label else ""
        duration = CountdownService.format_remaining(event.total_seconds)
        theme = self.ui._get_current_theme()
        self.ui.root.after_idle(
            lambda: show_reminder_popup_window(
                self.ui.root,
                f"{name}倒數 {duration} 結束了",
                theme,
                title="倒數計時",
                ok_text="確定",
            )
        )

    def on_timezones_updated(self, event: TimezonesUpdated) -> None:
        """同步多時區設定並刷新資訊列。"""
        self.ui.config["timezones"] = self.ui.logic.get_config().get("timezones", {})
        self.ui._refresh_info_lines()

    def on_screenshot_triggered(self, event: ScreenshotTriggered) -> None:
        """截圖時暫時隱藏時鐘。"""
        if self.ui.logic.is_hidden:
            return

        self.ui.logic.is_hidden = True
        self.ui.root.withdraw()
        hide_duration = self.ui.config.get("system", {}).get(
            "hide_duration_ms", 2000
        )
        try:
            duration_ms = max(100, int(hide_duration))
        except (TypeError, ValueError):
            duration_ms = 2000
        self.ui.root.after(duration_ms, self._restore_after_screenshot)

    def _restore_after_screenshot(self) -> None:
        """恢復截圖前隱藏的時鐘。"""
        try:
            self.ui.root.deiconify()
            self.ui.root.attributes("-topmost", True)
            self.ui.logic.is_hidden = False
        except tk.TclError:
            logger.debug(
                "Clock window was already destroyed before screenshot restore"
            )

    def on_reminder_added(self, event: ReminderAdded) -> None:
        self.ui.config["reminders"] = self.ui.logic.get_config().get("reminders", [])
        self.ui._show_themed_info("提醒已設定成功！")
        self._schedule_reminder_menu_update()

    def on_reminder_updated(self, event: ReminderUpdated) -> None:
        self.ui.config["reminders"] = self.ui.logic.get_config().get("reminders", [])
        self.ui._show_themed_info("提醒已更新！")
        self._schedule_reminder_menu_update()

    def on_reminder_deleted(self, event: ReminderDeleted) -> None:
        self.ui.config["reminders"] = self.ui.logic.get_config().get("reminders", [])
        self.ui._show_themed_info("提醒已刪除。")
        self._schedule_reminder_menu_update()

    def _schedule_reminder_menu_update(self) -> None:
        """稍後合併重建提醒選單，避免儲存 callback 被 Tk 選單操作阻塞。"""
        if self._reminder_menu_after_id is not None:
            return

        def refresh() -> None:
            self._reminder_menu_after_id = None
            self.ui._update_reminder_menu()

        try:
            self._reminder_menu_after_id = self.ui.root.after(50, refresh)
        except tk.TclError:
            self._reminder_menu_after_id = None
            logger.debug("Clock window closed before reminder menu refresh")

    def on_hourly_web_updated(self, event: HourlyWebUpdated) -> None:
        fresh = self.ui.logic.get_config()
        self.ui.config["hourly_web_reminder"] = fresh.get(
            "hourly_web_reminder", {}
        )
        self.ui.config["reminders"] = fresh.get("reminders", [])
        self.ui.config["vacation_schedules"] = fresh.get(
            "vacation_schedules", []
        )
        self.ui._show_themed_info("整點啟動設定已更新！")

    def on_hourly_web_pause_toggled(self, event: HourlyWebPauseToggled) -> None:
        self._sync_pause_config()
        label = "啟動" if event.is_paused else "暫停"
        try:
            self.ui.hourly_web_menu.entryconfigure(1, label=label)
        except Exception as e:
            logger.warning("Error updating hourly web menu: %s", e)

    def on_reminder_pause_toggled(self, event: ReminderPauseToggled) -> None:
        self._sync_pause_config()
        label = "啟動" if event.is_paused else "暫停"
        try:
            self.ui.reminder_menu.entryconfigure(1, label=label)
        except Exception as e:
            logger.warning("Error updating reminder menu: %s", e)

    def _sync_pause_config(self) -> None:
        """同步服務直接儲存的暫停狀態。"""
        fresh = self.ui.logic.get_config()
        for key in (
            "pause_sources",
            "vacation_sources",
            "reminder_paused",
            "on_vacation",
            "on_vacation_source",
            "vacation_previous_state",
        ):
            if key in fresh:
                self.ui.config[key] = fresh[key]
            else:
                self.ui.config.pop(key, None)
        self.ui.config["hourly_web_reminder"] = fresh.get(
            "hourly_web_reminder", {}
        )

    def on_vacation_toggled(self, event: VacationToggled) -> None:
        fresh = self.ui.logic.get_config()
        for key in (
            "on_vacation",
            "on_vacation_source",
            "vacation_previous_state",
            "reminder_paused",
            "hourly_web_reminder",
        ):
            if key in fresh:
                self.ui.config[key] = fresh[key]
            else:
                self.ui.config.pop(key, None)
        self.ui._update_vacation_menu()

    def on_vacation_schedule_added(self, event: VacationScheduleAdded) -> None:
        self.ui._show_themed_info("勿擾排程已新增！")
        self.ui._update_vacation_menu()

    def on_vacation_schedule_deleted(self, event: VacationScheduleDeleted) -> None:
        self.ui._show_themed_info("勿擾排程已刪除。")
        self.ui._update_vacation_menu()

    def on_vacation_schedule_updated(self, event: VacationScheduleUpdated) -> None:
        self.ui._update_vacation_menu()

    def on_notifications_changed(self, event: NotificationsChanged) -> None:
        """通知清單變動時同步開啟中的視窗。"""
        window = self.ui._live_notification_window()
        if window is not None:
            window.refresh()

    def on_notifications_released(self, event: NotificationsReleased) -> None:
        """離開專注或會議後，以單一視窗顯示延後通知摘要。"""
        from ui.popup_utils import show_reminder_popup_window

        summaries = event.summaries
        groups = [
            f"- {item.get('source_label', item.get('source', '通知'))} "
            f"{item.get('count', 0)} 則"
            for item in summaries
            if isinstance(item, dict) and int(item.get('count', 0)) > 0
        ]
        if not groups:
            return
        total = sum(int(item.get('count', 0)) for item in summaries)
        message = (
            f"已離開勿擾／專注狀態，共有 {total} 則延後通知：\n"
            + "\n".join(groups)
        )
        self.ui.root.after_idle(
            lambda: show_reminder_popup_window(
                self.ui.root,
                message,
                self.ui._get_current_theme(),
                title="延後通知摘要",
                ok_text="知道了",
            )
        )

    def _notification_should_defer(self, event: TypedEvent) -> bool:
        """查詢通知中心是否已把此事件列入安靜狀態佇列。"""
        center = getattr(self.ui.logic, 'notification_center', None)
        should_defer = getattr(center, 'should_defer', None)
        return (
            should_defer(event) is True
            if callable(should_defer)
            else False
        )

    def on_todo_updated(self, event: TodoUpdated) -> None:
        """待辦變更後更新資訊列。"""
        self.ui._todo_pending = event.pending_count
        self.ui._refresh_info_lines()

    def on_todo_remind_toggled(self, event: TodoRemindToggled) -> None:
        """同步待辦提醒開關。"""
        self.ui.config.setdefault("todo", {})["remind_enabled"] = bool(event.enabled)

    def on_todo_due(self, event: TodoDue) -> None:
        """顯示今日到期與逾期待辦提醒。"""
        from ui.popup_utils import show_reminder_popup_window

        if self._notification_should_defer(event):
            return
        show_reminder_popup_window(
            self.ui.root,
            format_todo_due_message(event.items),
            self.ui._get_current_theme(),
            title="待辦提醒",
            ok_text="確定",
        )

    def _show_calendar_popup(self, message: str, title: str) -> None:
        from ui.popup_utils import show_reminder_popup_window

        theme = self.ui._get_current_theme()

        def show() -> None:
            self._calendar_popup_after_id = None
            self._calendar_popup = show_reminder_popup_window(
                self.ui.root, message, theme, title=title, ok_text="確定"
            )

        self._calendar_popup_after_id = self.ui.root.after_idle(show)

    def on_calendar_event_upcoming(self, event: CalendarEventUpcoming) -> None:
        if self._notification_should_defer(event):
            return
        name = f"「{event.summary}」" if event.summary else "行事曆事件"
        self._show_calendar_popup(
            f"{name}約 {event.minutes} 分鐘後開始，將自動進入勿擾模式",
            "行事曆預告",
        )

    def on_calendar_event_started(self, event: CalendarEventStarted) -> None:
        self._close_calendar_popup()
        if not self.ui.config.get("calendar_sync", {}).get(
            "show_in_meeting", True
        ):
            return
        if self._notification_should_defer(event):
            return
        self._show_calendar_popup("會議中...", "行事曆")

    def on_calendar_event_ended(self, event: CalendarEventEnded) -> None:
        self._close_calendar_popup()

    def _close_calendar_popup(self) -> None:
        """關閉仍存在的行事曆預告或會議視窗。"""
        after_id = self._calendar_popup_after_id
        self._calendar_popup_after_id = None
        if after_id is not None:
            try:
                self.ui.root.after_cancel(after_id)
            except tk.TclError:
                logger.debug("Calendar popup scheduling already completed")

        popup = self._calendar_popup
        self._calendar_popup = None
        try:
            if popup is not None and popup.winfo_exists():
                popup.destroy()
        except tk.TclError:
            logger.debug("Calendar popup already destroyed")
