# Proposal

## Why

篩選參數目前全部固定（`stock-screener`「參數固定」），使用者無法依自己的偏好縮小範圍：例如不看高價股或低價股、產業中位數本身偏高時想加一個本益比的絕對上限、只看有配息的公司、避開不熟悉的產業，或想讓 AI 多寫幾家。這些條件只用初篩已有的資料就能判斷，不需要新的請求，也不會改變分數公式的意義。

## What Changes

**設定檔**

- 新增篩選設定檔 `screen.toml`（TOML 格式，以 Python 內建的 `tomllib` 讀取，不增加套件）。預設讀取目前目錄的 `screen.toml`；`stock-report screen --config <路徑>` 可指定其他檔案。
- 提交 `screen.example.toml` 作為範例，全部設定預設註解掉；`screen.toml` 列入 `.gitignore`。
- 沒有設定檔或設定項目未設定時，使用預設值，篩選結果與目前相同。
- 設定檔不合法時以結束碼 2 結束，指出有問題的設定項目，不發出任何請求。不合法的情況包括：TOML 格式錯誤、未知的設定名稱、型別或範圍不符、`min > max`、`industry.only` 與 `industry.exclude` 同時設定、產業名稱不存在。

**可設定的項目**

| 設定 | 預設 | 說明 |
| --- | --- | --- |
| `report.top` | 10 | 前幾名寫 AI 理由，1～20 的整數 |
| `price.min`、`price.max` | 不限 | 篩選基準日的收盤價（元），未經除權息還原，包含上下限 |
| `per.max` | 不限 | 本益比上限（倍），包含上限 |
| `dividend_yield.min` | 不限 | 最低殖利率（%），包含下限；來源為 BWIBBU_ALL 的殖利率欄位 |
| `industry.only`、`industry.exclude` | 不限 | 只看或排除的產業別名稱，兩者擇一 |

**初篩**

- 新增排除原因：「產業別不在設定範圍」「查無股價」「股價不在設定範圍」「本益比高於上限」「殖利率未達門檻」，放在既有排除條件之後、「估值未低於中位數」之前。只有設定了對應項目時才檢查，未設定的原因不列入漏斗。
- 被這些原因排除的公司仍納入產業中位數與全市場中位數的母體，所以中位數不會隨設定改變。
- 篩選基準日當天沒有收盤價時，改用近 20 個交易日中最近一個收盤價。

**報告、facts.json 與 skill**

- 「前 10 名」改為「前 N 名」，N 為 `report.top`。前 N 名卡片、facts.json 的 `top`、AI 理由的段落數都依 N 決定。
- 篩選說明與執行摘要列出設定檔的路徑或「未使用設定檔」，以及每個可設定項目實際使用的值和來源（設定檔或預設）。
- 卡片與 facts.json 新增收盤價與殖利率：`s.<代號>.close`、`s.<代號>.dividend_yield`。facts.json 另加 `config`，記錄實際使用的設定。
- `/stock-screen` skill 改為替前 N 名寫理由，N 從 facts.json 的 `top` 讀取。

### 不在範圍內

- 排除特定代號、調整成交金額門檻。
- 第二段的門檻、權重、價值陷阱上限、風險標記門檻：這些會改變分數的意義，不同設定產生的報告就無法互相比較。
- 市值條件：初篩沒有市值資料，需要新的請求。
- 上櫃股票。
- 命令列直接指定個別參數（例如 `--top`）：參數一律寫在設定檔。
- 依設定自動改變報告檔名：同一個篩選基準日以不同設定執行時，預設輸出到同一個路徑；需要保留時用 `--output`。

## Capabilities

### New Capabilities

無。

### Modified Capabilities

- `stock-screener`：「參數固定」改為「篩選參數」，開放上述項目；新增「篩選設定檔」「設定檔的檢查」「使用者篩選條件」「篩選基準日的收盤價」「殖利率」；修改「初篩的排除條件」（列出新的排除原因）、「產業中位數」（母體不受使用者篩選條件影響）、「排序」（前 N 名）。
- `screen-report`：新增「篩選設定的揭露」「screen 命令的設定檔選項」「篩選 facts.json 的價格代號」；修改「執行摘要」「篩選報告的區塊」「篩選報告的用語」「篩選的 facts.json」「篩選 facts.json 的財務與漏斗代號」「screen render 合併使用同一份事實」「風險等級的顯示」；「前 10 名卡片的內容」改名為「前 N 名卡片的內容」，並加入收盤價與殖利率。「AI 理由的格式」本來就依 `top` 的家數檢查，不需修改。

## Impact

- **程式碼**：
  - 新增 `src/stock_report/metrics/screen_config.py`：讀取與檢查設定檔。
  - `src/stock_report/metrics/screener.py`：新的排除原因、`top` 改由設定決定、參數說明的產生。
  - `src/stock_report/data/twse.py`：每日收盤行情另外解析收盤價；BWIBBU_ALL 另外解析殖利率。
  - `src/stock_report/cli.py`：`--config`，在發出請求前載入設定；執行摘要列出設定。
  - `src/stock_report/report/screen_builder.py`、`templates/screen.html.j2`、`src/stock_report/ai/facts.py`、`src/stock_report/ai/analysis.py`：前 N 名、設定的揭露、新代號。
- **測試**：設定檔的讀取與每一種不合法情況、各排除原因、中位數不受影響、收盤價的回補、前 N 名與 AI 段落數，一律不連網。既有 fixture 已含收盤價與殖利率欄位，不需重新錄製。
- **外部系統**：請求數不變。
- **相容性**：沒有設定檔時，篩選結果與目前相同。facts.json 只新增 `config` 與兩個代號，既有代號的意義不變，`schema_version` 維持 3，舊的篩選報告仍可 render。
- **文件**：README 的篩選說明、`stock-screen` 的 SKILL.md、`.gitignore`。
