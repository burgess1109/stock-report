# 測試資料說明

## 錄製的真實回應

由 `scripts/record_fixtures.py` 於 2026-12-04 錄製，不含 token。

- `twse/listing.json`：證交所 OpenAPI `t187ap03_L` 上市公司基本資料。只保留 4 家公司，以及測試需要的欄位。
- `twse/stock_day_*.json`：證交所 `STOCK_DAY` 的原始回應。
  - `stock_day_2408_202607.json` 含真實的不比價日：2026-07-07 為 `X0.00`。
  - `stock_day_2330_209901.json` 是 `stat` 不為 `OK` 的回應。
- `finmind/*_2330.json`：FinMind 五個資料集的原始回應，以匿名身分取得。
- `finmind/error_permission.json`：權限不足的實際回應（HTTP 400，`Your level is free...`）。取得方式是查詢三大法人時不帶 `data_id`。

### 財報、外資持股、借券（add-fundamentals-extended）

由 `scripts/record_fixtures.py fundamentals` 於 2026-12-05 錄製，以匿名身分取得。

| 檔案 | 代號 | 期間 |
| --- | --- | --- |
| `finmind/TaiwanStockFinancialStatements_2408.json`、`TaiwanStockBalanceSheet_2408.json`、`TaiwanStockCashFlowsStatement_2408.json` | 2408 | 2015 Q1 ～ 2026 Q3，共 47 季，每季科目齊全 |
| `finmind/TaiwanStockShareholding_2408.json`、`TaiwanDailyShortSaleBalances_2408.json` | 2408 | 2026-08-06 ～ 2026-12-04 |
| `finmind/TaiwanStockFinancialStatements_2881.json`、`TaiwanStockBalanceSheet_2881.json`、`TaiwanStockCashFlowsStatement_2881.json` | 2881（金融保險業） | 2025 Q1 ～ 2026 Q3 |

- **裁減**：財報三表只保留 `stock_report.data.finmind.STATEMENT_TYPES` 列出的 `type`，其他科目在錄製時就刪除，以控制檔案大小。所以這些 fixture 不是原始回應的完整內容。
- **2881 缺少的科目**：損益表只有 `Revenue`、`IncomeAfterTax`、`EquityAttributableToOwnersOfParent`、`EPS`；資產負債表沒有流動資產、流動負債、存貨、應收帳款；現金流量表沒有 `PropertyAndPlantAndEquipment`。這些科目在原始回應中就不存在，不是裁減造成的。

### 加權指數、類股指數、全市場收盤行情（add-market-context）

由 `scripts/record_fixtures.py market` 於 2026-12-06 錄製。

| 檔案 | 內容 |
| --- | --- |
| `twse/taiex_202605.json` ～ `taiex_202612.json` | 加權指數 `MI_5MINS_HIST` 原始回應，共 8 個月份；2026-05 於取得範圍改為往前 7 個月後補錄 |
| `twse/mi_index_20261204.json` 等 5 個檔案 | 類股指數 `MI_INDEX`（`type=IND`）；日期為 2026-12-04 往前第 0、5、20、60、120 個交易日：2026-12-04、11-27、11-06、09-04、06-10 |
| `twse/stock_day_all_24_17.json` | 全市場當日收盤行情 `STOCK_DAY_ALL`，資料日期 1151204（2026-12-04） |
| `twse/listing_24_17.json` | 上市公司清單 |

- **裁減**：
  - `mi_index_*.json` 只保留標題含「價格指數(臺灣證券交易所)」的那張表，其餘表格（臺灣指數公司、跨市場、報酬指數等）在錄製時刪除。
  - `stock_day_all_24_17.json` 與 `listing_24_17.json` 只保留產業別 24（半導體業）與 17（金融保險業）的 127 家公司。清單只保留測試需要的欄位。

### 全市場篩選（add-stock-screener）

由 `scripts/record_fixtures.py screen` 於 2026-12-07 錄製。

| 檔案 | 內容 |
| --- | --- |
| `twse/bwibbu_all_24_17.json` | 本益比、殖利率、股價淨值比 `BWIBBU_ALL`，資料日期 1151204（2026-12-04），127 筆 |
| `twse/income_all_24_17.json` | 一般業綜合損益表 `t187ap06_L_ci`，115 年第 3 季，96 筆（金融保險業不在一般業格式中） |
| `twse/mi_index_all_20261204.json`、`mi_index_all_20261203.json` | 每日收盤行情 `MI_INDEX`（`type=ALLBUT0999`） |

- **裁減**：
  - 三個資料集都只保留 `listing_24_17.json` 中的 127 家公司。
  - `income_all_24_17.json` 只保留「出表日期」「年度」「季別」「公司代號」「公司名稱」「營業利益（損失）」。
  - `mi_index_all_*.json` 的「每日收盤行情」表格只保留上述公司；其他表格保留標題，資料清空，用來測試以標題辨識表格。

### 10 年本益比（update-screen-scoring）

由 `scripts/record_fixtures.py screen_per` 於 2026-12-08 錄製。

- `finmind/TaiwanStockPER_2408.json`：2408 的 `TaiwanStockPER` 原始回應，2016-12-05 ～ 2026-12-04，共 2,437 筆，未裁減。
- 用途：篩選的估值歷史下限需要 3 年以上的本益比。`finmind/TaiwanStockPER_2330.json` 只有 2026-10 起的資料，篩選的測試改用這份。

## 手寫資料（synthetic）

- `twse/stock_day_synthetic_note.json`：找不到含註記 `**` 的真實月份，所以改寫 2330 的 2026-11 資料，在第一列加上 `**`。
- `finmind/error_quota_synthetic.json`：額度用完的回應尚未實測，依 design 第 6 節的格式手寫。

## 技術指標期望值

`prices_sample.csv`、`expected_indicators.csv`、`expected_weekly.csv` 由 `scripts/gen_technical_fixture.py` 產生。

- 價格是固定亂數種子產生的 262 個交易日，其中包含以下特殊情況：
  - 2025-11-12：無成交日
  - 2025-12-10：不比價日
  - 2026-01-07：有註記
  - 2026-02-20 起：9 日價格完全不動
  - 2026-02-16 那一週只有 3 個交易日
- 期望值的計算來源：腳本用純 Python 迴圈，逐條照 `openspec/specs/technical-indicators/spec.md` 的公式計算。
  - 不使用 pandas，也不 import `stock_report` 的程式碼。
  - 和產品程式碼（pandas 實作）各自獨立撰寫，用來互相對照。
- 這不是用試算表算的。若規格本身有誤，兩邊會一起錯，所以另外還要做與外部看盤軟體的人工比對（tasks 10.4）。

## 外部數值人工比對（tasks 10.4）

2026-12-05 由使用者以看盤軟體人工比對 `reports/2330_2026-12-04.html`，回報結果符合 tasks 10.4 的門檻，比對通過。使用者沒有提供各項的外部數值，以下只列出本報告這一側的數值。

| 指標（2026-12-04） | 本報告 |
| --- | --- |
| 日 K／D | 78.98／73.04 |
| 週 K／D | 35.43／35.68 |
| DIF／DEA | −17.75／−41.98 |
| RSI6／RSI12 | 53.99／50.82 |
| MA20／MA240 | 2,222.25／2,145.12 |
| 2026-09-16（不比價日）漲跌幅 | — |

門檻：

- 均線應完全一致。
- KD 與 RSI 的差異在 ±2 以內。
- DIF 與 DEA 的差異在收盤價的 0.5% 以內，且正負號相同。
