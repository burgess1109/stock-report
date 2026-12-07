# Design

## Context

- 目前已歸檔 5 個 change，系統只處理單一股票。這次新增全市場篩選，沿用既有的三層結構：
  - 資料取得：`data/twse.py`、`data/finmind.py`
  - 計算：`metrics/`
  - 呈現：`report/`、`ai/`
- 動機見 proposal.md 的 Why，需求見 `specs/`。
- 2026-12-07 實測端點：
  - **`BWIBBU_ALL`**（`https://openapi.twse.com.tw/v1/exchangeReport/BWIBBU_ALL`）
    - 回傳 1,087 筆，`Date` 為 `1151204`，欄位 `Date`、`Code`、`Name`、`PEratio`、`DividendYield`、`PBratio`。
    - 211 筆 `PEratio` 為空字串；`PBratio` 沒有空白。
  - **`t187ap06_L_ci`**（`https://openapi.twse.com.tw/v1/opendata/t187ap06_L_ci`）
    - 回傳 1,053 筆，全部為年度 `115`、季別 `3`，金額單位為千元，為今年累計數（台泥的營業收入 1,125 億為 1～9 月合計）。
    - `BWIBBU_ALL` 中有 35 家不在其中：金融保險業，以及 1409、1718、2207。
    - 這 3 家與 2905 在 `t187ap06_L_mim`（異業格式），該格式只有「收入」「支出」，沒有營業利益。proposal 最初規劃另抓異業格式來辨識，實作前改為直接以「查無一般業損益表」排除，少一個資料集，結果相同。
  - **`MI_INDEX?type=ALLBUT0999`**（`https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX`）
    - 2026-12-04 回應 234 KB，`tables` 中標題為「115年12月04日 每日收盤行情(全部(不含權證、牛熊證、可展延牛熊證))」的表格有 1,395 列，含 ETF；欄位第 1、3 個為「證券代號」「成交股數」。
    - 非交易日（2026-12-06）回應 `{"stat":"很抱歉，沒有符合條件的資料!"}`。
- 既有程式中可重用的部分：
  - `TwseClient._get_json`：快取、節流、重試、過期快取、403／429 停止後續請求。
  - `TwseClient.taiex_months()`、`TwseClient.company()` 使用的上市公司清單解析。
  - `FinMindClient.fetch`：以代號為快取鍵，與個股報告共用。
  - `financial_statements.quarterly/ttm`、`fundamentals.valuation/revenue_table/cumulative_revenue`。
  - `ai/analysis.py` 的代號、數字、保證性用語檢查；`ai/render.py` 的雜湊核對、免責聲明替換、日期標示。

## Goals / Non-Goals

**Goals:**

- 篩選與分數寫成純函式，輸入正規化後的 DataFrame。以手寫的小型資料測試公式，以錄製的 fixture 測試解析，一律不連網。
- 第二段的指標重用個股報告的公式函式，篩選報告與個股報告的同一個數字一致。
- 篩選不影響個股報告：不修改既有命令、區塊、facts.json 代號與 analysis.md 規則。

**Non-Goals:**

- 不提供參數設定：第一版固定參數，避免請求數與結果不受控。
- 不平行化 FinMind 請求：維持既有的逐一請求與禮貌性間隔。
- 不處理金融保險業、存託憑證、上櫃股票。

## Decisions

### 1. 資料來源

| 資料集 | 來源 | 費用 | 頻率限制 | 資料更新時間 | 快取規則 |
| --- | --- | --- | --- | --- | --- |
| 上市公司清單 | 證交所 OpenAPI `t187ap03_L`（既有） | 免費 | 證交所請求間隔 ≥ 3 秒 | 既有規格 | 既有規則 |
| 加權指數 | 證交所 `MI_5MINS_HIST`（既有） | 免費 | 同上 | 交易日盤後 | 既有 `month_policy`，與個股報告共用 |
| 本益比、殖利率、股價淨值比 | 證交所 OpenAPI `BWIBBU_ALL` | 免費 | 同上 | 每日，確切時間未公告；回應的 `Date` 為資料日期 | 星期一至五 14:30 後失效（`update_at(14, 30)`） |
| 綜合損益表（一般業） | 證交所 OpenAPI `t187ap06_L_ci` | 免費 | 同上 | 「出表日期」每日更新；財報內容在申報期間陸續更新 | 每日 0:00 失效（`update_at(0, weekdays_only=False)`） |
| 每日收盤行情 | 證交所 `MI_INDEX?type=ALLBUT0999` | 免費 | 同上 | 交易日盤後，確切時間未公告 | 成功取得含「每日收盤行情」表格的回應後永久有效（`permanent()`） |
| 本益比、損益表、資產負債表、現金流量表、月營收 | FinMind（既有資料集，帶 `data_id`） | 免費 | 匿名每小時 300 次；帶 token 600 次 | 同既有規格 | 同既有規則；以代號為快取鍵 |

- **`BWIBBU_ALL` 的資料日期**：可能早於篩選基準日（盤後初期 OpenAPI 尚未更新）。比照 `STOCK_DAY_ALL` 的做法，不強行對齊，報告並列兩個日期。
- **每日收盤行情的快取鍵**：`twse/MI_INDEX_ALL/<YYYYMMDD>`，與類股指數的 `twse/MI_INDEX/<YYYYMMDD>` 分開，避免兩種 `type` 的回應互相覆蓋。
- **為什麼不用 `STOCK_DAY_ALL` 算成交量**：它只有最新一天，無法算 20 日平均。

### 2. 證交所客戶端新增三個方法

三個方法都經由既有的 `_get_json`，自動套用節流、重試、過期快取與停止後續請求的規則。

| 方法 | 快取鍵 | 回傳 |
| --- | --- | --- |
| `valuation_all()` | `twse/BWIBBU_ALL/latest` | `DatasetResult`，frame 欄位 `code`、`per`、`pbr`；`meta.latest_date` 為 `Date` 轉成的西元日期 |
| `income_all()` | `twse/t187ap06_L_ci/latest` | `DatasetResult`，frame 欄位 `code`、`year`（西元）、`quarter`、`operating_income` |
| `daily_volumes(dates)` | `twse/MI_INDEX_ALL/<YYYYMMDD>` | `{日期: {代號: 成交股數}}`；任一日失敗即拋出例外，帶日期與原因 |

- `daily_volumes` 由新到舊請求。某日失敗時立即停止，不再請求更早的日期：必要資料已無法湊齊，繼續請求只會浪費額度。
- 解析時以表格 `title` 是否含「每日收盤行情」辨識表格，不依賴表格順序；`fields` 中找不到「證券代號」「成交股數」時視為格式異常。

### 3. 計算模組 `metrics/screener.py`

拆成可獨立測試的純函式：

| 函式 | 輸入 | 輸出 |
| --- | --- | --- |
| `universe(listing)` | 上市公司清單 | 篩選範圍，以及各排除產業別的家數 |
| `stage1(universe, valuation, income, volumes)` | 第一段資料 | 每家公司的結果（排除原因或相對估值）、各產業別使用的中位數與是否改用全市場 |
| `shortlist(stage1, limit=40)` | 第一段結果 | 依相對估值排序的前 40 家，與超過上限的家數 |
| `stage2_metrics(per, income, balance, cash_flow, revenue, base_date)` | 單一公司的 FinMind frame | 第二段的指標，缺值時附原因 |
| `score(metrics)` | 第二段指標 | 結果（未評分、排除、評分）與各項分數 |
| `rank(scored, top=10)` | 評分結果 | 排序後的清單 |

- 參數集中在模組頂端的常數 `PARAMS`，報告的篩選說明直接列出這個字典，確保報告與程式一致。
- **前一年同期的近 4 季**：把 `quarterly()` 的結果截到「最新季度往前 4 季」為止，再呼叫同一個 `ttm()`，不另寫比率公式。
- **10 年百分位**：呼叫 `fundamentals.valuation(frame, base_date)`，取 `PER` 與 `PBR` 的 `10y` 統計。
- **四捨五入**：各項分數先四捨五入到小數第 2 位，再以四捨五入後的值算總分，讓報告上的數字可以手算驗證。

### 4. CLI

- `main()` 的子命令分派加入 `screen`：`argv[0] == "screen"` 時，`argv[1] == "render"` 走 `screen render`，否則走篩選。沿用既有「以第一個參數分派」的做法，不改用 argparse subparsers。
- `screen` 的流程與請求順序：
  1. 上市公司清單
  2. 加權指數（當月與前 1 個月，交易日不足 20 個時再往前 1 個月）
  3. `BWIBBU_ALL`
  4. `t187ap06_L_ci`
  5. 20 個交易日的每日收盤行情
  6. 第一段計算；1～5 任一失敗即以結束碼 1 結束，不發出 FinMind 請求
- **篩選基準日退回**：盤中執行時，加權指數可能已有當日資料，而每日收盤行情尚未發布。`daily_volumes` 由新到舊請求，第一個請求就是基準日；回應「沒有符合條件的資料」時，`DailyVolumeError.no_data` 為 True，CLI 改以前一個交易日為基準日重新請求 20 日，只退回一次。連線失敗、格式異常不退回，避免把暫時性錯誤當成尚未發布。為此加權指數至少要有 21 個交易日，不足時再往前多取 1 個月份。
  7. 第二段 FinMind，每家 5 個資料集，依相對估值由小到大
  8. 計算分數、排序，寫出報告與 facts.json
- FinMind 的取得沿用 `FinMindClient.fetch`，查詢起始日沿用個股報告的 `finmind.periods(執行日)`，確保同一天執行時涵蓋期間一致、快取共用。若改以篩選基準日代入，起始日會早幾天，快取的起始日就不足以涵蓋，造成重抓。

### 5. 報告

- 新增模板 `report/templates/screen.html.j2`，沿用 `report.html.j2` 的樣式與 `fmt_*` 函式。
- 新增 `report/screen_builder.py`，把篩選結果轉成模板 context，與 `builder.py` 分開，避免既有個股報告的 context 受影響。
- 前 10 名每家一列；每列下方保留 AI 插入點 `<!-- AI-SCREEN:<代號> -->`，render 依代號替換。
- 附錄的公式從 `PARAMS` 與固定的公式文字產生。

### 6. facts.json 與 render

- `ai/facts.py` 新增 `build_screen_facts()`，沿用 `_Facts.put/missing` 與 `dumps/sha256`，`code` 固定為 `screen`。
- `ai/analysis.py` 新增 `check_screen(text, facts, top, facts_generated_at)`：
  - 沿用 `_front_matter`、`_keys`、`_bare_numbers`，以及保證性用語清單。
  - 新增段落結構檢查（依 `top` 的家數、代號與順序）、`[n]` 引用標記檢查、買賣建議用語與「低估」用語檢查。
  - 不呼叫 `_news`、`_news_numbers`、`_advice`。
- `ai/render.py` 新增 `render_screen()`：重用 `load()` 的雜湊核對與 `_inline()` 的數值替換、日期標示；不寫入建議紀錄。
- `find_report` 的檔名規則新增 `screen_<日期>.html`，排除 `_ai.html`。
- 日期分組 `DATE_GROUPS` 新增 `s.<代號>.roe` 等財報類代號對「近 4 季財報」、`revenue_ytd_yoy` 對「月營收」、`per_pct_10y` 等對「估值」。

### 7. Skill

新增 `.claude/skills/stock-screen/SKILL.md`，只寫步驟並引用 `stock-screener`、`screen-report` 規格：

1. 以下指令一律透過 `uv run` 執行，不要使用系統內建的 Python（同 stock-report skill）。不另外檢查 uv 與 Python 版本：`pyproject.toml` 已限定 Python 3.12，沒裝 uv 時步驟 2 會失敗並轉告錯誤。
2. 執行 `uv run stock-report screen`，轉告資料取得狀態與未評分家數。
3. 讀 facts.json 的 `top` 與各代號，寫 `reports/screen_<基準日>.analysis.md`，不上網搜尋。
4. 執行 `uv run stock-report screen render --analysis ...`，結束碼 4 時依錯誤修正，最多重試 3 次。
5. 以瀏覽器開啟 `_ai.html`，回報前 10 名與主要理由，提醒可再用 `/stock-report <代號>` 深入分析。

### 8. 測試資料

擴充 `scripts/record_fixtures.py`，新增 `screen` 模式，錄製到 `tests/fixtures/twse/`：

| 資料 | 內容 |
| --- | --- |
| `BWIBBU_ALL` | 只保留 `listing_24_17.json` 中的公司 |
| `t187ap06_L_ci` | 同上，只保留規格需要的 4 個欄位與公司名稱 |
| `MI_INDEX?type=ALLBUT0999` | 2 個交易日，「每日收盤行情」表格只保留上述公司，其他表格只保留標題 |

- 解析以錄製的 fixture 測試。
- 篩選與分數的公式以手寫的小型 DataFrame 測試，涵蓋規格中的每個情境。
- CLI 的端到端測試以 helper 依錄製格式產生 20 個交易日的回應，FinMind 沿用既有 fixture 的退回機制。

## Risks / Trade-offs

- **第一次執行約 1 分 15 秒**：主要是 20 個交易日的每日收盤行情。
  → 過去日期永久快取，之後每天約 5 次證交所請求。
- **FinMind 匿名額度**：第二段最多 200 次，同一小時內再產生個股報告就可能用完額度。
  → 執行摘要提示設定 token；額度用完只影響未評分的家數，報告照常產生並列出。
- **第一段用今年累計營業利益**：年初（第一季財報公布前）累計數為去年全年，第一季公布後只有一季，可能受季節性影響。
  → 報告標示損益表的年度與季別。
- **景氣循環股**：景氣高點時本益比低、ROE 高，分數會偏高。
  → 本益比與股價淨值比的近 10 年百分位已部分反映；AI 的「風險」段落 SHALL 說明。公式不特別處理，列在不在範圍內。
- **兩個來源的本益比不同**：第一段用證交所，第二段用 FinMind。
  → 報告註明兩者來源不同；分數只使用 FinMind 的歷史百分位。
- **端點改版**：`MI_INDEX` 表格標題或欄位名稱變動。
  → 以標題與欄位名稱辨識；找不到時視為格式異常，篩選以結束碼 1 結束並指出原因。

## Migration Plan

- 不需要遷移。新資料使用新的快取鍵；FinMind 與加權指數的快取與個股報告共用。
- `openspec/config.yaml` 的用途說明改為「個股分析報告，以及全市場估值篩選」。
- 回滾：還原程式碼即可。

## Open Questions

- `BWIBBU_ALL` 與 `MI_INDEX?type=ALLBUT0999` 在交易日盤後的確切更新時間仍未確認，只影響快取失效時間。之後在交易日盤後實測再調整。
- `t187ap06_L_ci` 在財報申報期間（例如 11 月中）是否會混合不同季別：2026-12-07 實測全部為 115 年第三季。規格已規定混合時列出各季別的家數；實際行為待下一個申報期確認。
