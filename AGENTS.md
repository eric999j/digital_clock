# Agent Instructions — Digital Clock

## 快速指令

```bash
# 啟動應用程式
python main.py

# 執行全部測試
python -m unittest discover -s tests

# 安裝唯一外部依賴
pip install pynput
```

## 專案概覽

桌面數位時鐘（tkinter），支援番茄鐘、提醒、整點啟動（網頁／程式）、截圖自動隱藏等功能。
Python 3.13 + `pynput`（Windows 另需 `tzdata`，供多時區使用）；`tkinterdnd2` 為選用（整點啟動視窗拖入 XML）。

## 架構

分層設計，所有 UI ↔ 業務邏輯透過 **Observer pattern** 解耦：

| 層 | 目錄 | 說明 |
|---|---|---|
| Entry | `main.py` | 建立 ConfigManager → `DigitalClock.run()` |
| UI | `ui/` | tkinter 視窗，實作 `Observer`。**所有 UI 操作必須在主線程** |
| Core | `core/` | `ClockLogic`（Mediator）、`Observer`（ABC）、`Events`（常數） |
| Services | `services/` | 各功能引擎，透過 `notify_callback` 與 `ClockLogic` 通訊 |
| Strategies | `strategies/` | `BaseStrategy`（ABC）→ 可替換演算法（提醒、整點網頁、番茄鐘） |

詳細架構圖見 [README.md](README.md)。

## 關鍵慣例

- **絕對 import**：`from services.config_service import ConfigManager`
- **命名**：snake_case 方法/變數、PascalCase 類別、UPPER_CASE 常數
- **Type hints**：所有方法簽名與回傳值必須標註
- **Docstring**：Google-style（繁體中文）
- **事件名稱**：必須使用 `core/events.py` 的 `Events` 常數，禁止 magic string
- **私有方法**：單底線 `_method_name`
- **日誌**：`logging.getLogger(__name__)`，不用 print

## 設計模式注意事項

| 模式 | 檔案 | 注意 |
|---|---|---|
| Observer | `core/observer.py` | UI 實作 `update(event: TypedEvent)`，事件 payload 由具體事件類別定義 |
| Strategy | `strategies/base.py` | 新策略必須繼承 `BaseStrategy` 並實作 `check()` |
| Command | `core/todo_commands.py` | `TodoCommand.execute()` 回傳 False 表示無變更（不入歷史）；redo 會重新 `execute()`，需可重入 |

### Strategy 回傳型別規範

| Strategy | `check()` 回傳 | 說明 |
|---|---|---|
| `ReminderStrategy` | `tuple[list[dict], str]` | `(triggered, updated_minute_key)`；去重狀態由 `ReminderService._last_weekly_minute_key` 持有 |
| `HourlyWebReminderStrategy` | `list[dict]` | 此刻命中的規則（網頁或程式），空 list 表示不觸發；規則可帶 `weekdays` 覆蓋全域 `work_days_only` |
| `PomodoroStrategy` | `str` | 下一個階段名稱 |
| `VacationScheduleStrategy` | `dict` | 含 `active/expired/future/invalid` 分類 |
| `TodoDueStrategy` | `list[dict]` | 整點起 1 分鐘內、在 `todo.start_hour`–`end_hour` 的逾期／今日到期未完成待辦摘要（含 `status: overdue\|today`），空 list 不觸發；簽名 `check(config, tasks, now)`，每小時去重 |

## 測試

- 框架：**unittest**（標準庫）
- 執行：`python -m unittest discover -s tests`
- Strategy 有狀態（如 `last_triggered_hour`），測試間需確保隔離
- 設定檔路徑 `~/.digital_clock/config.json`，測試時 mock `Path.home()`
- Strategy mock 回傳值須符合型別：`ReminderStrategy` → `([], "")` tuple；`HourlyWebReminderStrategy` → `[]`（規則 dict 清單）
- `TodoService`/`TodoStore` 測試用 `tempfile` 目錄與假 `config_manager`（只需 `config_dir`、`load_config`、`save_config`），勿碰真實 `~/.digital_clock/todos.json`；UI 測試（`test_todo_window.py`）無顯示器時 `SkipTest`

## 關鍵模組補充

| 模組 | 說明 |
|---|---|
| `services/pause_manager.py` | 以來源集合管理 reminder/hourly_web/vacation 暫停狀態，勿在 service 直接讀寫 paused 欄位。勿擾來源使用 `set_vacation_source()` 管理；手動結束僅由自動來源持有的勿擾時會釋放自動來源。番茄鐘停止回呼須以 `set_pomodoro_stop(callback)` 注入 |
| `services/reminder_service.py` | 持有 `_last_weekly_minute_key`（週期提醒去重狀態）；呼叫 Strategy 時傳入並接收 tuple |
| `services/pomodoro_service.py` | `__init__` 接收 `Callable[[], dict]` getter 與 `notify_callback`，每次 `start_focus/break` 讀取最新設定並直接發送 `TypedEvent` |
| `ui/popup_utils.py` | 提供非阻塞提醒彈窗，**支援 Markdown 行內語法渲染**（粗體、斜體、code、連結、URL）。**禁止直接使用 `tkinter.messagebox`**——所有確認、錯誤、通知彈窗均須呼叫此模組函數，確保主題配色一致 |
| `ui/menus/` | `context_menu.py`、`reminder_menu.py`、`vacation_menu.py`，右鍵選單子元件 |
| `services/todo_service.py` | 待辦任務樹與復原/重做。**所有變更必須經 `core/todo_commands.py` 的 `TodoCommand`**（即 `add_task/update_task/delete_tasks/toggle_done/move_task/remove_link/import_file`），禁止直接改 `tasks` 樹；每次變更同步寫檔並發 `Events.TODO_UPDATED`（參數為未完成數）。`move_task` 僅接受語意位置（`POSITION_*`），座標轉換屬於 UI |
| `services/todo_store.py` | `~/.digital_clock/todos.json` 原子寫入、損毀改名 `.bak`、匯入 todo_list `tasks.json`；待辦資料只存本機，不得寫入專案目錄或紀錄任務文字到日誌 |
| `ui/todo_window.py` | 待辦視窗（單例，由 UI 的 `WindowController.open_todo()` 開啟）。配色只跟隨時鐘主題（`apply_theme(theme)`），**不提供深色切換**；樹狀 tag 每個選項（font/foreground/background）各自独立、同一項目同一選項最多一個 tag |

### 整點啟動（原「整點網頁」）Config 結構

內部仍沿用 `hourly_web_reminder` / `HourlyWebService` 等名稱以相容舊設定，只有使用者可見文字改為「整點啟動」。

```json
"hourly_web_reminder": {
  "url_rules": [
    {"url": "https://...", "start_hour": 9, "end_hour": 12},
    {"type": "program", "command": "C:\\Python313\\python.exe", "arguments": "job.py",
     "working_dir": "C:\\Daily", "start_hour": 9, "end_hour": 9, "weekdays": [0,1,2,3,4], "name": "最新公告"}
  ],
  "paused": false,
  "work_days_only": true,
  "url": "",        // 舊版相容欄位，Strategy 在 url_rules 為空時使用
  "start_hour": 8,
  "end_hour": 17
}
```

- 無 `type` 的規則視為網頁；`type=program` 是程式。共用邏輯在 `core/launch_rules.py`。
- 規則可選欄位：`enabled`（預設 true，false 時不觸發）、`trigger: "startup"`（主程式啟動時由 `ClockLogic.start()` → `HourlyWebService.run_startup_rules()` 執行一次，不帶時段／星期；Strategy 的整點比對會略過）。
- XML 匯入的程式規則預設停用；啟用已停用規則或手動執行時，UI 顯示完整命令並要求確認。`check_program_rule(rule)` 僅驗證可執行性及設定，不掃描腳本或判斷命令安全性；設定錯誤會阻止啟用及執行。
- 拖入 XML 由 `ui/file_drop.py`（選用依賴 `tkinterdnd2`，缺少時自動停用）處理。
- `update_config(url_rules)` 只用第一筆網頁規則同步舊欄位；無網頁規則時清空 `url`。
- Strategy 逐條比對 `start_hour ≤ now.hour ≤ end_hour`，回傳所有命中規則（依目標去重）。
- 程式一律經 `core/program_launcher.launch_program()` 啟動：不經 shell、不等待結束。
- 工作排程器 XML 匯入在 `core/task_xml_importer.py`（僅支援每日／每週 + Exec，拒絕 DOCTYPE）。

## 常見陷阱

- **循環引用**：`ClockLogic` ↔ `DigitalClock` 互相引用，新模組引用 UI 時須使用 `TYPE_CHECKING` guard
- **tkinter 線程安全**：背景線程不可直接操作 UI，用 `root.after()` 排程
- **Windows 專用程式碼**：`ctypes.windll` 在非 Windows 會失敗，需 platform check
- **UI 設定所有權與 `schedule_save()` 時序**：`DigitalClock.config` 只持有 UI 區段（`window`、`appearance`、`ui_behavior`、`system`、`themes`、`deleted_themes`）；`schedule_save()` 延遲落盤時只覆寫這些區段，因此開子視窗時主題等外觀必須直接讀 `ui.config`（勿從 `get_config()` 重讀以免拿到尚未落盤的舊主題）。業務設定（提醒、暫停、待辦、時區、行事曆等）一律由對應 Service／`ConfigManager` 權威管理，切勿拷貝回 `ui.config`
- **ttk 樣式命名**：`ttk.LabelFrame` 對應樣式 key 為 `TLabelframe`（小寫 `f`），誤用 `TLabelFrame` 會導致 layout 找不到
- **暫停狀態**：所有暫停/休假判斷必須透過 `PauseManager`，不可直接讀取 config 欄位
- **tkinter pack 順序**：視窗底部元件（按鈕列）必須**先** `pack(side=BOTTOM)`，再 pack 可展開的中間區塊（`expand=True`），否則按鈕會被推出可視範圍
