"""設定檔管理器，負責載入、儲存和合併設定。"""
import copy
import json
import logging
import os
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from core.file_security import is_overly_permissive, restrict_to_owner

logger = logging.getLogger(__name__)

CONFIG_SCHEMA_VERSION = 1


def _migrate_0_to_1(config: dict[str, Any]) -> dict[str, Any]:
    """v0（無 schema_version）→ v1：僅新增版本欄位，結構不變。"""
    return config


# key 為來源版本；新增 schema 變更時加入下一步並遞增 CONFIG_SCHEMA_VERSION
_MIGRATIONS = {0: _migrate_0_to_1}


class ConfigManager:
    """管理應用程式的設定檔，包括載入、儲存和合併。"""

    def __init__(self, config_filename: str = "config.json") -> None:
        """
        初始化設定管理器。

        Args:
            config_filename: 設定檔名稱
        """
        self.config_dir = Path.home() / '.digital_clock'
        self.config_file = self.config_dir / config_filename
        self.default_config: dict[str, Any] = {
            "version": "1.0",
            "schema_version": CONFIG_SCHEMA_VERSION,
            "window": {
                "x": None,  # None 代表自動置中
                "y": 0,
                "width": 200,
                "height": 70,
                "alpha_focused": 1.0,
                "alpha_unfocused": 0.5
            },
            "appearance": {
                "font_family": "Arial",
                "font_size": 56,
                "theme": "blue",
                "time_format": "24h",
                "corner_radius": 30,
                "recommended_fonts": [
                    "Arial", "Consolas", "Courier New", "Microsoft JhengHei",
                    "Microsoft YaHei", "Segoe UI", "Tahoma", "Verdana"
                ],
                "time_formats": {
                    "24h": "%H:%M",
                    "12h": "%I:%M %p"
                },
                "date_formats": {
                    "full": "%Y年%m月%d日 ",
                    "short": "%Y-%m-%d"
                }
            },
            "ui_behavior": {
                "width_calc_text": {
                    "24h": "23:59",
                    "12h": "11:59 下午"
                },
                "width_safety_factor": 1.1,
                "width_padding": 30,
                "min_width": 150,
                "animation": {
                    "duration_ms": 300,
                    "fps": 60,
                    "idle_refresh_ms": 250,
                    "relaxed_idle_refresh_ms": 500,
                    "relax_after_ms": 1500
                },
                "reminder_window_geometry": "400x530",
                "hourly_web_window_geometry": "560x520",
                "todo_window_geometry": "760x560"
            },
            "system": {
                "save_delay_ms": 1000,
                "hide_duration_ms": 2000,
                "screenshot_keys": ["win", "shift", "s"],
                "screenshot_single_keys": ["print_screen"],
                "performance_monitor": {
                    "enabled": False,
                    "log_interval_sec": 60
                },
                "log_auto_clear_enabled": True,
                "log_last_cleared_at": None,
                "browser_id": "system",
                "key_map": {
                    "cmd": "win",
                    "shift": "shift",
                    "print_screen": "print_screen"
                }
            },
            "themes": {
                "olive_green": {"bg": "#232120", "fg": "#E7EF05", "name": "橄欖綠"},
                "green": {"bg": "#C7EDCC", "fg": "#2F4F2F", "name": "護眼綠"},
                "blue": {"bg": "#1E3A5F", "fg": "#A8D8FF", "name": "紳士藍"},
                "dusk": {"bg": "#2C3E50", "fg": "#BDC3C7", "name": "暮色灰"},
                "earth": {"bg": "#FDF2E9", "fg": "#8B4513", "name": "大地棕"},
                "amber": {"bg": "#1C1C1C", "fg": "#FFBF00", "name": "琥珀色"},
                "caramel": {"bg": "#3A1A08", "fg": "#CC9933", "name": "經典焦糖"},
                "walnut": {"bg": "#2D1B10", "fg": "#C4956A", "name": "深邃胡桃"},
                "milk_tea": {"bg": "#6B4226", "fg": "#F5EAD8", "name": "柔和奶茶"}
            },
            "deleted_themes": [],
            "reminders": [],
            "vacation_schedules": [],
            "notifications": {
                "queue_during_quiet": True,
                "allow_high_priority_todo": True,
                "allow_reminder_override": True,
            },
            "calendar_sync": {
                "enabled": False,
                "ics_url": "",  # Outlook 發佈的 ICS 連結（含密鑰，僅存於本機設定檔）
                "refresh_minutes": 15,
                "lead_minutes": 10,  # 事件開始前幾分鐘預告（0 = 不預告）
                "show_in_meeting": True  # 事件進行中顯示「會議中...」提醒
            },
            "pause_sources": {
                "reminder": [],
                "hourly_web": []
            },
            "vacation_sources": [],
            "hourly_web_reminder": {
                "enabled": False,
                "url": "",
                "start_hour": 8,
                "end_hour": 17,
                "work_days_only": True,  # 是否僅在上班日（週一至週五）觸發
                "url_rules": []  # [{url | type=program+command/arguments/working_dir, start_hour, end_hour, weekdays?, enabled?, trigger?=startup}]
            },
            "todo": {
                "remind_enabled": True,  # 整點提醒今日到期／逾期的待辦
                "start_hour": 9,
                "end_hour": 17,
                "work_days_only": True,
                "show_in_info_bar": True  # 時鐘下方資訊列顯示未完成待辦數
            },
            "pomodoro": {
                "focus_minutes": 25,
                "short_break": 5,
                "long_break": 15,
                "cycles_before_long_break": 4
            },
            "timezones": {
                "selected": []  # 要顯示於時鐘下方的 IANA 時區代碼（最多 3 個）
            }
        }
        self._config_cache: dict[str, Any] | None = None
        self._cache_mtime_ns: int | None = None
        self._cache_lock = threading.RLock()
        self._writer = None
        self._save_failure_callback: Callable[[str], None] | None = None
        self._protection_message = ""
        self._initialized = True

    @property
    def protection_message(self) -> str:
        """回傳目前阻止設定覆寫的資料保護原因。"""
        return self._protection_message

    def set_save_failure_callback(
        self,
        callback: Callable[[str], None] | None,
    ) -> None:
        """設定同步或背景保存失敗時的回呼。"""
        self._save_failure_callback = callback

    def _report_save_failure(self, message: str) -> None:
        """記錄保存失敗並通知已註冊的 UI 回呼。"""
        logger.error("%s", message)
        callback = self._save_failure_callback
        if callback is not None:
            try:
                callback(message)
            except Exception:
                logger.exception("Config save failure callback failed")

    def _get_default_config_copy(self) -> dict[str, Any]:
        """回傳預設設定的深拷貝，避免共享可變巢狀物件。"""
        return copy.deepcopy(self.default_config)

    def _get_file_mtime_ns(self) -> int | None:
        """取得設定檔 mtime (ns)，若無法取得則回傳 None。"""
        try:
            return self.config_file.stat().st_mtime_ns
        except OSError:
            return None

    def save_config(self, config: dict[str, Any]) -> bool:
        """
        儲存設定到檔案。

        Args:
            config: 設定字典

        Returns:
            是否成功提交檔案
        """
        with self._cache_lock:
            return self._save_config_unlocked(config)

    def _save_config_unlocked(self, config: dict[str, Any]) -> bool:
        """保存完整設定；呼叫者持有 cache lock。"""
        if self._protection_message:
            self._report_save_failure(self._protection_message)
            return False

        temp_file = self.config_file.with_name(f'{self.config_file.name}.tmp')
        try:
            # 確保目錄存在
            self.config_dir.mkdir(parents=True, exist_ok=True)

            config_to_save = copy.deepcopy(config)
            with open(temp_file, 'w', encoding='utf-8') as f:
                json.dump(config_to_save, f, indent=4, ensure_ascii=False)
                f.flush()
                os.fsync(f.fileno())

            # ICS 連結等含密鑰，限縮為僅本人可讀寫
            if not restrict_to_owner(temp_file):
                raise OSError("無法將暫存設定檔限縮為目前使用者可存取")

            # 以替換方式提交完整檔案，避免程式在寫入途中中斷留下半份 JSON。
            os.replace(temp_file, self.config_file)

            # 寫入成功後同步更新快取，避免下一次 load 立即重讀檔案
            self._config_cache = config_to_save
            self._cache_mtime_ns = self._get_file_mtime_ns()
            return True
        except (OSError, TypeError, ValueError) as e:
            self._report_save_failure(f"無法儲存設定：{e}")
            return False
        finally:
            try:
                temp_file.unlink(missing_ok=True)
            except OSError:
                logger.debug("Unable to clean temporary config file: %s", temp_file)

    def load_config(self, read_only: bool = False) -> dict[str, Any]:
        """
        載入設定檔，若檔案不存在或損毀，則使用預設值。

        Args:
            read_only: True 時回傳「快取參考」（不做最終 deepcopy），呼叫端
                必須保證不會就地修改回傳的 dict；用於每秒主迴圈等熱路徑以
                降低重複 deepcopy 開銷。預設 False 仍回傳獨立深拷貝。

        Returns:
            設定字典
        """
        with self._cache_lock:
            return self._load_config_unlocked(read_only)

    def _load_config_unlocked(self, read_only: bool) -> dict[str, Any]:
        """載入設定；呼叫者持有 cache lock。"""
        if not self.config_file.exists():
            self._protection_message = ""
            # 檔案不存在時回傳預設值，並建立記憶體快取
            if self._config_cache is None or self._cache_mtime_ns is not None:
                self._config_cache = self._get_default_config_copy()
                self._cache_mtime_ns = None
            return self._config_cache if read_only else copy.deepcopy(self._config_cache)

        current_mtime = self._get_file_mtime_ns()
        if (
            self._config_cache is not None
            and current_mtime is not None
            and self._cache_mtime_ns == current_mtime
        ):
            # 檔案未改變，直接回傳快取（依 read_only 決定是否 deepcopy）
            return self._config_cache if read_only else copy.deepcopy(self._config_cache)

        try:
            with open(self.config_file, encoding='utf-8') as f:
                user_config = json.load(f)
            if is_overly_permissive(self.config_file):
                logger.warning("Config file is readable by other users: %s", self.config_file)
            user_config = self._migrate(user_config)
            if self._protection_message:
                logger.warning("%s", self._protection_message)
            merged = self._merge_config(user_config)
            self._config_cache = merged
            self._cache_mtime_ns = current_mtime
            return merged if read_only else copy.deepcopy(merged)
        except (json.JSONDecodeError, OSError, TypeError) as e:
            logger.error("Error loading config: %s. Using default config.", e)
            default_config = self._get_default_config_copy()
            self._config_cache = default_config
            self._cache_mtime_ns = None
            return default_config if read_only else copy.deepcopy(default_config)

    def schedule_config_save(self, config: dict[str, Any]) -> bool:
        """立即更新記憶體快照，並把磁碟寫入排到共用 worker。"""
        if self._protection_message:
            self._report_save_failure(self._protection_message)
            return False
        snapshot = copy.deepcopy(config)
        with self._cache_lock:
            self._config_cache = snapshot
            if self._cache_mtime_ns is None:
                self._cache_mtime_ns = self._get_file_mtime_ns()
        self._get_writer().submit(snapshot)
        return True

    def schedule_config_update(
        self,
        update: Callable[[dict[str, Any]], dict[str, Any]],
    ) -> bool:
        """在單一入列點更新記憶體快照後，把完整結果交給 worker。"""
        if self._protection_message:
            self._report_save_failure(self._protection_message)
            return False
        with self._cache_lock:
            latest = self._load_config_unlocked(read_only=False)
            if self._protection_message:
                self._report_save_failure(self._protection_message)
                return False
            updated = update(latest)
            snapshot = copy.deepcopy(updated)
            self._config_cache = snapshot
        self._get_writer().submit(snapshot)
        return True

    def flush_config_saves(self, timeout: float | None = None, *, retry_failed: bool = False) -> bool:
        """等待此 manager 已排入的背景設定寫入，並依需要重試失敗快照。"""
        writer = self._writer
        return True if writer is None else writer.flush(timeout, retry_failed=retry_failed)

    def close_config_writer(self) -> bool:
        """關閉共用 writer；供應用程式 shutdown 使用。"""
        writer = self._writer
        if writer is not None:
            succeeded = writer.close()
            self._writer = None
            return succeeded
        return True

    def _get_writer(self) -> Any:
        """延遲建立 writer，避免設定管理器沒有寫入需求時啟動執行緒。"""
        if self._writer is None:
            from services.config_writer import ConfigWriter

            self._writer = ConfigWriter(self)
        return self._writer

    def _migrate(self, user_config: Any) -> Any:
        """依序執行 schema migration；版本較新時不降級，只記錄警告。"""
        if not isinstance(user_config, dict):
            return user_config
        version = user_config.get('schema_version', 0)
        if not isinstance(version, int) or isinstance(version, bool) or version < 0:
            version = 0
        if version > CONFIG_SCHEMA_VERSION:
            self._protection_message = (
                f"設定檔版本 {version} 比本程式支援的 {CONFIG_SCHEMA_VERSION} 新，"
                "為避免覆寫較新的資料，本次已停止設定檔儲存"
            )
            return user_config
        self._protection_message = ""
        while version < CONFIG_SCHEMA_VERSION:
            user_config = _MIGRATIONS[version](user_config)
            version += 1
        user_config['schema_version'] = version
        return user_config

    def _merge_config(self, user_config: dict[str, Any]) -> dict[str, Any]:
        """
        遞迴合併使用者設定與預設值，確保所有鍵都存在。

        Args:
            user_config: 使用者設定

        Returns:
            合併後的設定
        """
        if not isinstance(user_config, dict):
            logger.warning("Config file root is not a JSON object. Falling back to defaults.")
            return self._get_default_config_copy()

        def merge(default: Any, user: Any) -> Any:
            if isinstance(default, dict) and isinstance(user, dict):
                merged: dict[str, Any] = {}
                for key, default_value in default.items():
                    if key in user:
                        merged[key] = merge(default_value, user[key])
                    else:
                        merged[key] = copy.deepcopy(default_value)
                for key, user_value in user.items():
                    if key not in default:
                        merged[key] = copy.deepcopy(user_value)
                return merged
            if user is None:
                return copy.deepcopy(default)
            return copy.deepcopy(user)

        merged = merge(self.default_config, user_config)
        deleted = merged.get('deleted_themes')
        if isinstance(deleted, list) and isinstance(merged.get('themes'), dict):
            for key in deleted:
                if isinstance(key, str) and key in self.default_config['themes']:
                    merged['themes'].pop(key, None)
        return merged
