import copy
import unittest
from unittest.mock import MagicMock, patch

from core.events import Events
from core.typed_events import BrowserOpenFailed, BrowserPreferenceUpdated
from services.browser_service import (
    SYSTEM_BROWSER_ID,
    BrowserOption,
    BrowserService,
)


class TestBrowserService(unittest.TestCase):
    def setUp(self) -> None:
        self.config = {"system": {"browser_id": SYSTEM_BROWSER_ID}}
        self.manager = MagicMock()
        self.manager.load_config.side_effect = lambda read_only=False: copy.deepcopy(self.config)
        self.manager.save_config.side_effect = lambda value: self.config.update(copy.deepcopy(value)) or True
        self.notify = MagicMock()
        self.service = BrowserService(self.manager, self.notify)
        self.chrome = BrowserOption("chrome", "Google Chrome", r"C:\Browsers\chrome.exe")

    def test_select_browser_persists_preference_and_notifies(self) -> None:
        with patch.object(self.service, "available_browsers", return_value=[self.chrome]):
            selected = self.service.select_browser("chrome")

        self.assertEqual(selected, self.chrome)
        self.assertEqual(self.config["system"]["browser_id"], "chrome")
        self.manager.save_config.assert_called_once()
        event = self.notify.call_args.args[0]
        self.assertIsInstance(event, BrowserPreferenceUpdated)
        self.assertEqual(event.name, Events.BROWSER_PREFERENCE_UPDATED)
        self.assertEqual(event.browser_id, "chrome")

    def test_select_rejects_unavailable_browser(self) -> None:
        with patch.object(self.service, "available_browsers", return_value=[]):
            with self.assertRaisesRegex(ValueError, "目前無法使用"):
                self.service.select_browser("chrome")

        self.manager.save_config.assert_not_called()
        self.notify.assert_not_called()

    def test_open_url_uses_selected_browser_executable(self) -> None:
        self.service._selected_id = "chrome"
        with (
            patch.object(self.service, "available_browsers", return_value=[self.chrome]),
            patch("services.browser_service.subprocess.Popen") as popen,
            patch("services.browser_service.webbrowser.open") as default_open,
        ):
            self.assertTrue(self.service.open_url("https://example.com"))

        popen.assert_called_once_with(
            [r"C:\Browsers\chrome.exe", "https://example.com"],
            close_fds=True,
        )
        default_open.assert_not_called()

    def test_open_url_uses_system_default_for_system_choice(self) -> None:
        with patch("services.browser_service.webbrowser.open", return_value=True) as opener:
            self.assertTrue(self.service.open_url("https://example.com", new=2))

        opener.assert_called_once_with("https://example.com", new=2)

    def test_missing_system_browser_reports_failure_event(self) -> None:
        with patch("services.browser_service.webbrowser.open", return_value=False):
            self.assertFalse(self.service.open_url("https://example.com"))

        event = self.notify.call_args.args[0]
        self.assertIsInstance(event, BrowserOpenFailed)
        self.assertEqual(event.url, "https://example.com")
        self.assertEqual(event.browser_name, "系統預設瀏覽器")

    def test_system_browser_exception_reports_failure_event(self) -> None:
        with patch(
            "services.browser_service.webbrowser.open",
            side_effect=OSError("no browser"),
        ):
            self.assertFalse(self.service.open_url("https://example.com"))

        self.assertIsInstance(self.notify.call_args.args[0], BrowserOpenFailed)

    def test_removed_selected_browser_falls_back_to_system_default(self) -> None:
        self.service._selected_id = "chrome"
        with (
            patch.object(self.service, "available_browsers", return_value=[]),
            patch("services.browser_service.webbrowser.open", return_value=True) as opener,
        ):
            self.assertTrue(self.service.open_url("https://example.com"))

        opener.assert_called_once_with("https://example.com", new=2)
        self.assertEqual(self.service.selected_browser_id(), SYSTEM_BROWSER_ID)

    def test_unsafe_url_is_not_opened(self) -> None:
        with (
            patch("services.browser_service.webbrowser.open") as opener,
            patch("services.browser_service.subprocess.Popen") as popen,
            self.assertLogs("services.browser_service", level="WARNING"),
        ):
            self.assertFalse(self.service.open_url("file:///C:/Windows/System32/calc.exe"))

        opener.assert_not_called()
        popen.assert_not_called()


if __name__ == "__main__":
    unittest.main()
