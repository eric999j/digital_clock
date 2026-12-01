"""番茄鐘服務，獨立的番茄鐘引擎。"""
import math
import time
from collections.abc import Callable
from typing import Any

from core.typed_events import (
    PomodoroPauseToggled,
    PomodoroPhaseChanged,
    PomodoroPhaseCompleted,
    PomodoroTick,
    TypedEvent,
)
from strategies.pomodoro_strategy import PomodoroStrategy


class PomodoroService:
    """獨立番茄鐘引擎，不依賴 tkinter。

    以 deadline（單調時鐘）計算剩餘時間而非逐秒遞減，主迴圈延遲或漏 tick
    都不會造成累積誤差。
    """

    def __init__(
        self,
        config_getter: Callable[[], dict[str, Any]],
        notify_callback: Callable[[TypedEvent], None] | None = None,
        clock: Callable[[], float] = time.monotonic,
        strategy: PomodoroStrategy | None = None,
    ) -> None:
        """
        初始化番茄鐘服務。

        Args:
            config_getter: 回傳最新番茄鐘設定的 callable，每次 start 時呼叫以取得最新值
            notify_callback: 型別化事件通知回調
            clock: 單調時鐘函數，測試時可注入假時鐘
            strategy: 番茄鐘階段切換策略
        """
        self._get_config = config_getter
        self.notify: Callable[[TypedEvent], None] = notify_callback or (lambda _event: None)
        self._clock = clock
        self.strategy = strategy or PomodoroStrategy()
        self._deadline: float = 0.0
        self._paused_remaining: float | None = None
        self.phase: str = "IDLE"
        self.current_cycle: int = 0

    @property
    def is_paused(self) -> bool:
        """目前階段是否暂停中。"""
        return self._paused_remaining is not None

    @property
    def remaining_seconds(self) -> int:
        """目前階段剩餘整數秒（閒置時為 0）。"""
        if self.phase == "IDLE":
            return 0
        # 扣除極小值，避免浮點誤差讓剛開始的階段多算 1 秒
        left = self._paused_remaining if self._paused_remaining is not None else self._deadline - self._clock()
        return max(0, math.ceil(left - 1e-6))

    @remaining_seconds.setter
    def remaining_seconds(self, seconds: int) -> None:
        # 重設剩餘時間（開始新階段或停止）時一併解除暂停
        self._paused_remaining = None
        self._deadline = self._clock() + seconds

    def pause(self) -> None:
        """暫停番茄鐘；閒置或已暫停時不做事。"""
        if self.phase == "IDLE" or self.is_paused:
            return
        self._paused_remaining = max(0.0, self._deadline - self._clock())
        self.notify(PomodoroPauseToggled(True))

    def resume(self) -> None:
        """繼續番茄鐘；未暫停時不做事。"""
        if self._paused_remaining is None:
            return
        self._deadline = self._clock() + self._paused_remaining
        self._paused_remaining = None
        self.notify(PomodoroPauseToggled(False))

    def toggle_pause(self) -> None:
        """在暫停與繼續之間切換。"""
        if self.is_paused:
            self.resume()
        else:
            self.pause()

    def start_focus(self) -> None:
        """開始專注階段。"""
        cfg = self._get_config()
        self.phase = "FOCUS"
        self.remaining_seconds = cfg["focus_minutes"] * 60
        self.notify(PomodoroPhaseChanged(self.phase))

    def start_break(self) -> None:
        """開始休息階段（短休息或長休息）。"""
        cfg = self._get_config()
        if self.current_cycle % cfg["cycles_before_long_break"] == 0:
            self.phase = "LONG_BREAK"
            self.remaining_seconds = cfg["long_break"] * 60
        else:
            self.phase = "SHORT_BREAK"
            self.remaining_seconds = cfg["short_break"] * 60
        self.notify(PomodoroPhaseChanged(self.phase))

    def tick(self) -> None:
        """
        由主迴圈每秒呼叫：通知 UI 目前剩餘秒數，時間到即進入下一階段。

        剩餘時間依穿越時間計算，因此漏 tick 或長時間停滽後仍能追上；
        一次 tick 最多推進一個階段，不會連續跳過多個階段。
        """
        if self.phase == "IDLE" or self.is_paused:
            return

        remaining = self.remaining_seconds
        self.notify(PomodoroTick(self.phase, remaining))

        if remaining <= 0:
            self._complete_phase()

    def _complete_phase(self) -> None:
        """完成當前階段，進入下一階段。"""
        completed_phase = self.phase
        next_phase = self.strategy.next_phase(
            completed_phase,
            self.current_cycle,
            self._get_config(),
        )
        if completed_phase == "FOCUS":
            self.current_cycle += 1
        if next_phase == "FOCUS":
            self.start_focus()
        else:
            self._start_phase(next_phase)
        self.notify(PomodoroPhaseCompleted(self.phase))

    def _start_phase(self, phase: str) -> None:
        """依策略回傳的階段啟動休息計時。"""
        cfg = self._get_config()
        if phase == "LONG_BREAK":
            self.phase = "LONG_BREAK"
            self.remaining_seconds = cfg["long_break"] * 60
        else:
            self.phase = "SHORT_BREAK"
            self.remaining_seconds = cfg["short_break"] * 60
        self.notify(PomodoroPhaseChanged(self.phase))

    def stop(self) -> None:
        """停止番茄鐘。"""
        self.phase = "IDLE"
        self.remaining_seconds = 0
        self.notify(PomodoroPhaseChanged(self.phase))
