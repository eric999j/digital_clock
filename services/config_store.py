"""設定持久化共用函式。"""
from typing import Any

from services.config_manager_protocol import ConfigManagerProtocol


def persist_config(manager: ConfigManagerProtocol, config: dict[str, Any]) -> bool:
    """
    使用共用背景 worker 儲存；測試替身仍走既有同步介面。

    Args:
        manager: 設定管理器或測試替身
        config: 要保存的完整設定

    Returns:
        是否已接受或同步完成寫入；測試替身未回傳狀態時視為成功
    """
    schedule = getattr(type(manager), "schedule_config_save", None)
    if schedule is not None:
        return schedule(manager, config) is not False
    return manager.save_config(config) is not False
