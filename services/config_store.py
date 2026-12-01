"""設定持久化共用函式。"""
from typing import Any

from services.config_manager_protocol import ConfigManagerProtocol


def persist_config(manager: ConfigManagerProtocol, config: dict[str, Any]) -> None:
    """
    使用共用背景 worker 儲存；測試替身仍走既有同步介面。

    Args:
        manager: 設定管理器或測試替身
        config: 要保存的完整設定
    """
    schedule = getattr(type(manager), "schedule_config_save", None)
    if schedule is not None:
        schedule(manager, config)
        return
    manager.save_config(config)
