"""瀏覽器偵測、偏好儲存與 URL 啟動服務。"""
import logging
import os
import re
import shutil
import subprocess
import sys
import webbrowser
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from core.typed_events import BrowserOpenFailed, BrowserPreferenceUpdated, TypedEvent
from core.url_validator import is_safe_url
from services.config_manager_protocol import ConfigManagerProtocol
from services.config_store import persist_config

logger = logging.getLogger(__name__)

SYSTEM_BROWSER_ID = "system"

_BROWSER_NAMES = (
    ("msedge", "Microsoft Edge"),
    ("chrome", "Google Chrome"),
    ("chromium", "Chromium"),
    ("firefox", "Mozilla Firefox"),
    ("brave", "Brave"),
    ("vivaldi", "Vivaldi"),
    ("opera", "Opera"),
    ("safari", "Safari"),
)

_WINDOWS_PATHS = (
    ("msedge.exe", "Microsoft Edge"),
    ("chrome.exe", "Google Chrome"),
    ("firefox.exe", "Mozilla Firefox"),
    ("brave.exe", "Brave"),
    ("vivaldi.exe", "Vivaldi"),
    ("opera.exe", "Opera"),
    ("chromium.exe", "Chromium"),
)

_LINUX_EXECUTABLES = (
    ("microsoft-edge", "Microsoft Edge"),
    ("microsoft-edge-stable", "Microsoft Edge"),
    ("google-chrome", "Google Chrome"),
    ("google-chrome-stable", "Google Chrome"),
    ("chromium", "Chromium"),
    ("chromium-browser", "Chromium"),
    ("firefox", "Mozilla Firefox"),
    ("brave-browser", "Brave"),
    ("vivaldi", "Vivaldi"),
    ("opera", "Opera"),
)

_MAC_APPLICATIONS = (
    ("Microsoft Edge.app", "Microsoft Edge"),
    ("Google Chrome.app", "Google Chrome"),
    ("Chromium.app", "Chromium"),
    ("Firefox.app", "Mozilla Firefox"),
    ("Brave Browser.app", "Brave"),
    ("Vivaldi.app", "Vivaldi"),
    ("Opera.app", "Opera"),
    ("Safari.app", "Safari"),
)


@dataclass(frozen=True)
class BrowserOption:
    """目前系統可使用的瀏覽器選項。"""

    browser_id: str
    name: str
    executable: str


def _browser_identity(name: str, executable: str) -> tuple[str, str]:
    """依瀏覽器名稱或執行檔名稱建立穩定 ID 與顯示名稱。"""
    candidate = f"{name} {Path(executable).stem}".casefold()
    for key, display_name in _BROWSER_NAMES:
        if key in candidate:
            return key, display_name
    stem = Path(executable).stem.casefold()
    browser_id = re.sub(r"[^a-z0-9]+", "-", stem).strip("-") or "browser"
    return browser_id, name.strip() or stem


def _extract_windows_executable(command: str) -> str | None:
    """從 Windows StartMenuInternet 命令取得執行檔路徑。"""
    command = command.strip()
    if not command:
        return None
    quoted = re.match(r'^"([^"]+?\.exe)"', command, re.IGNORECASE)
    if quoted:
        return quoted.group(1)
    unquoted = re.match(r"^(.+?\.exe)(?:\s|$)", command, re.IGNORECASE)
    return unquoted.group(1).strip() if unquoted else None


def _windows_registry_browsers() -> list[tuple[str, str]]:
    """讀取 Windows 已註冊瀏覽器清單。"""
    try:
        import winreg
    except ImportError:
        return []

    found: list[tuple[str, str]] = []
    key_path = r"Software\Clients\StartMenuInternet"
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(hive, key_path) as clients:
                for index in range(winreg.QueryInfoKey(clients)[0]):
                    browser_key = winreg.EnumKey(clients, index)
                    with winreg.OpenKey(clients, browser_key) as client:
                        try:
                            display_name = str(winreg.QueryValueEx(client, "")[0])
                        except OSError:
                            display_name = browser_key
                        try:
                            with winreg.OpenKey(client, r"shell\open\command") as command_key:
                                command = str(winreg.QueryValueEx(command_key, "")[0])
                        except OSError:
                            continue
                    executable = _extract_windows_executable(command)
                    if executable and Path(executable).is_file():
                        found.append((executable, display_name))
        except OSError:
            continue
    return found


def _windows_browser_paths() -> list[tuple[str, str]]:
    """從 PATH、常用安裝目錄及登錄檔列出 Windows 瀏覽器。"""
    found: list[tuple[str, str]] = []
    roots = (
        Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")),
        Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")),
        Path(os.environ.get("LOCALAPPDATA", "")),
    )
    relative_paths = (
        ("Microsoft", "Edge", "Application", "msedge.exe"),
        ("Google", "Chrome", "Application", "chrome.exe"),
        ("Mozilla Firefox", "firefox.exe"),
        ("BraveSoftware", "Brave-Browser", "Application", "brave.exe"),
        ("Vivaldi", "Application", "vivaldi.exe"),
        ("Opera", "opera.exe"),
        ("Chromium", "Application", "chromium.exe"),
    )
    for executable_name, name in _WINDOWS_PATHS:
        executable = shutil.which(executable_name)
        if executable:
            found.append((executable, name))
    for root in roots:
        if not str(root):
            continue
        for parts in relative_paths:
            executable = root.joinpath(*parts)
            if executable.is_file():
                found.append((str(executable), _WINDOWS_PATHS[0][1]))
    found.extend(_windows_registry_browsers())
    return found


def _posix_browser_paths() -> list[tuple[str, str]]:
    """從目前平台常見安裝位置列出 macOS 或 Linux 瀏覽器。"""
    found: list[tuple[str, str]] = []
    if sys.platform == "darwin":
        roots = (Path("/Applications"), Path.home() / "Applications")
        for root in roots:
            for app_name, name in _MAC_APPLICATIONS:
                application = root / app_name
                if application.exists():
                    found.append((str(application), name))
        return found
    for executable_name, name in _LINUX_EXECUTABLES:
        executable = shutil.which(executable_name)
        if executable:
            found.append((executable, name))
    return found


def discover_browsers() -> list[BrowserOption]:
    """偵測目前系統可使用的瀏覽器，依名稱排序且移除重複項目。"""
    candidates = _windows_browser_paths() if sys.platform == "win32" else _posix_browser_paths()
    by_id: dict[str, BrowserOption] = {}
    for executable, name in candidates:
        browser_id, display_name = _browser_identity(name, executable)
        if browser_id not in by_id:
            by_id[browser_id] = BrowserOption(browser_id, display_name, executable)
    return sorted(by_id.values(), key=lambda option: option.name.casefold())


class BrowserService:
    """集中管理瀏覽器偏好與應用程式內所有網頁開啟行為。"""

    def __init__(
        self,
        config_manager: ConfigManagerProtocol,
        notify_callback: Callable[[TypedEvent], None] | None = None,
    ) -> None:
        self.config_manager = config_manager
        self.notify = notify_callback
        config = config_manager.load_config(read_only=True)
        selected = config.get("system", {}).get("browser_id", SYSTEM_BROWSER_ID)
        self._selected_id = selected if isinstance(selected, str) else SYSTEM_BROWSER_ID

    def available_browsers(self) -> list[BrowserOption]:
        """重新偵測並回傳目前系統可用瀏覽器。"""
        return discover_browsers()

    def selected_browser_id(self) -> str:
        """回傳目前偏好；瀏覽器已移除時退回系統預設。"""
        if self._selected_id == SYSTEM_BROWSER_ID:
            return SYSTEM_BROWSER_ID
        available_ids = {browser.browser_id for browser in self.available_browsers()}
        if self._selected_id in available_ids:
            return self._selected_id
        self._selected_id = SYSTEM_BROWSER_ID
        return SYSTEM_BROWSER_ID

    def select_browser(self, browser_id: str) -> BrowserOption | None:
        """驗證、套用並持久化瀏覽器選擇。

        Raises:
            ValueError: 指定 ID 不是系統預設或目前可用瀏覽器。
        """
        options = {browser.browser_id: browser for browser in self.available_browsers()}
        if browser_id != SYSTEM_BROWSER_ID and browser_id not in options:
            raise ValueError("選取的瀏覽器目前無法使用。")

        self._selected_id = browser_id
        config = self.config_manager.load_config()
        config.setdefault("system", {})["browser_id"] = browser_id
        persist_config(self.config_manager, config)
        if self.notify is not None:
            self.notify(BrowserPreferenceUpdated(browser_id))
        return options.get(browser_id)

    def open_url(self, url: str, new: int = 2) -> bool:
        """以選定瀏覽器開啟安全 HTTP(S) URL。"""
        if not isinstance(url, str):
            return False
        normalized = url.strip()
        if not is_safe_url(normalized) or any(
            ord(character) < 32 or ord(character) == 127 for character in normalized
        ):
            logger.warning("拒絕開啟不安全的 URL: %r", normalized)
            return False

        browser_id = self.selected_browser_id()
        if browser_id == SYSTEM_BROWSER_ID:
            try:
                opened = webbrowser.open(normalized, new=new) is not False
            except Exception:
                logger.exception("無法使用系統預設瀏覽器開啟 URL")
                self._notify_open_failed(normalized, "系統預設瀏覽器")
                return False
            if not opened:
                logger.warning("系統未找到可用的預設瀏覽器")
                self._notify_open_failed(normalized, "系統預設瀏覽器")
            return opened

        browser = next(
            (item for item in self.available_browsers() if item.browser_id == browser_id),
            None,
        )
        if browser is None:
            logger.warning("選定瀏覽器 %s 已移除，改用系統預設", browser_id)
            self._selected_id = SYSTEM_BROWSER_ID
            return self.open_url(normalized, new=new)

        try:
            if sys.platform == "darwin" and browser.executable.endswith(".app"):
                subprocess.Popen(["open", "-a", browser.executable, normalized], close_fds=True)
            else:
                subprocess.Popen([browser.executable, normalized], close_fds=True)
            return True
        except OSError:
            logger.exception("無法使用 %s 開啟 URL", browser.name)
            self._notify_open_failed(normalized, browser.name)
            return False

    def _notify_open_failed(self, url: str, browser_name: str) -> None:
        """通知 UI 顯示瀏覽器開啟失敗。"""
        if self.notify is not None:
            self.notify(BrowserOpenFailed(url, browser_name))
