"""整點啟動服務，負責整點開啟網頁或啟動程式。"""
import logging
import webbrowser
from collections.abc import Callable
from datetime import datetime
from typing import TYPE_CHECKING, Any

from services.config_service import ConfigManager
from services.config_store import persist_config

logger = logging.getLogger(__name__)
from core.launch_rules import (
    RULE_PROGRAM,
    RULE_URL,
    is_rule_enabled,
    is_startup_rule,
    rule_key,
    rule_target,
    rule_type,
)
from core.program_launcher import LaunchError, launch_program
from core.program_safety import check_program_rule
from core.typed_events import HourlyWebDue, HourlyWebUpdated, TypedEvent
from core.url_validator import is_safe_url
from strategies.hourly_web_strategy import HourlyWebReminderStrategy

if TYPE_CHECKING:
    from services.browser_service import BrowserService


class HourlyWebService:
    """處理整點啟動（網頁與程式）的邏輯。"""

    def __init__(
        self,
        config_manager: ConfigManager,
        notify_callback: Callable[[TypedEvent], None],
        browser_service: 'BrowserService | None' = None,
    ) -> None:
        """
        初始化整點啟動服務。

        Args:
            config_manager: 設定管理器
            notify_callback: 型別化事件通知回調
            browser_service: 共用瀏覽器偏好與啟動服務
        """
        self.config_manager = config_manager
        self.notify = notify_callback
        self.strategy = HourlyWebReminderStrategy()
        self.browser_service = browser_service

    @property
    def config(self) -> dict[str, Any]:
        return self.config_manager.load_config()

    def update_config(self, url_rules: list[dict], work_days_only: bool | None = None) -> None:
        """更新整點啟動規則，並將第一筆網頁規則同步到 url/start_hour/end_hour 供舊版相容。

        Args:
            url_rules: 規則清單
            work_days_only: 可選的上班日設定；未提供時維持現有設定
        """
        config = self.config
        hw = config.setdefault('hourly_web_reminder', {})
        hw['url_rules'] = url_rules
        if work_days_only is not None:
            hw['work_days_only'] = work_days_only
        # 舊版啟發式安全檢查已移除；避免殘留設定被誤解為安全邊界。
        hw.pop('skip_safety_check', None)
        first_url_rule = next(
            (r for r in url_rules if rule_type(r) == RULE_URL and not is_startup_rule(r)), None,
        )
        if first_url_rule:
            hw['url'] = first_url_rule['url']
            hw['start_hour'] = first_url_rule['start_hour']
            hw['end_hour'] = first_url_rule['end_hour']
        else:
            # 清空舊欄位，避免規則刪光後策略退回舊版單一 URL 而復活
            hw['url'] = ''
        persist_config(self.config_manager, config)
        self.notify(HourlyWebUpdated())

    def run_startup_rules(self, config: dict[str, Any] | None = None) -> None:
        """主程式啟動時執行所有啟用的「程式啟動時」規則（不受時段與星期限制）。"""
        hourly_config = (config if config is not None else self.config).get('hourly_web_reminder', {})
        if hourly_config.get('paused', False) or (config if config is not None else self.config).get('on_vacation', False):
            return
        seen: set[tuple[str, ...]] = set()
        for rule in hourly_config.get('url_rules', []):
            if not is_startup_rule(rule) or not is_rule_enabled(rule) or not rule_target(rule):
                continue
            key = rule_key(rule)
            if key in seen:
                continue
            seen.add(key)
            self._run_rule(rule)

    def check(self, now: datetime | None = None, config: dict[str, Any] | None = None) -> None:
        """
        檢查是否需要觸發整點啟動。

        Args:
            now: 可選的當前時間快照
            config: 可選的設定快照；未提供時才從 ConfigManager 讀取
        """
        # 暫停邏輯需由呼叫者或 PauseManager 處理，這裡僅檢查時間與設定
        # 但 Strategy 中包含了檢查 'paused' 屬性的邏輯
        current_time = now if now is not None else datetime.now()
        config_data = config if config is not None else self.config
        hourly_config = config_data.get('hourly_web_reminder', {})
        if config_data.get('on_vacation', False):
            return

        rules = self.strategy.check(hourly_config, current_time)
        if not rules:
            return

        opened_any = False
        for rule in rules:
            if self._run_rule(rule):
                opened_any = True

        if opened_any:
            self._bring_browser_to_front()

    def _run_rule(self, rule: dict[str, Any]) -> bool:
        """啟動單一規則；回傳網頁規則是否成功開啟。"""
        if rule_type(rule) == RULE_PROGRAM:
            self._launch_rule_program(rule)
            return False
        return self._open_url(rule_target(rule))

    def _open_url(self, url: str) -> bool:
        if not is_safe_url(url):
            logger.warning("Refusing to open URL with unsupported scheme: %r", url)
            return False
        try:
            opened = (
                self.browser_service.open_url(url, new=2)
                if self.browser_service is not None
                else webbrowser.open(url, new=2)
            )
            if opened is False:
                return False
            self.notify(HourlyWebDue(url))
            return True
        except Exception as e:
            logger.error("Error opening URL: %s", e)
            return False

    def _launch_rule_program(self, rule: dict[str, Any]) -> None:
        command = rule_target(rule)
        errors = check_program_rule(rule).errors
        if errors:
            logger.warning("Refusing to launch %r: %s", command, "; ".join(errors))
            return
        try:
            launch_program(command, rule.get('arguments', ''), rule.get('working_dir', ''))
            self.notify(HourlyWebDue(command))
        except LaunchError as e:
            logger.error("Hourly launch failed: %s", e)

    def _bring_browser_to_front(self) -> None:
        """嘗試將瀏覽器視窗帶到最前面（僅 Windows）。"""
        import sys
        if sys.platform != "win32":
            return
        try:
            import ctypes
            user32 = ctypes.windll.user32
            user32.AllowSetForegroundWindow(user32.GetCurrentProcessId())
        except Exception as e:
            logger.debug("AllowSetForegroundWindow failed: %s", e)
