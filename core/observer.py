"""Observer 設計模式基類。"""
from abc import ABC, abstractmethod

from core.typed_events import TypedEvent


class Observer(ABC):
    """觀察者抽象基類。所有觀察者必須實作 `update`。"""

    @abstractmethod
    def update(self, event: TypedEvent) -> None:
        """
        當被觀察對象發生變化時被呼叫。

        Args:
            event: 型別化事件物件
        """
        raise NotImplementedError

