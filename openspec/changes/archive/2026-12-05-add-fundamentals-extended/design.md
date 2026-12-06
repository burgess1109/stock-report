# Design

## Context

- MVP 已實作完成並歸檔（`openspec/changes/archive/2026-12-05-add-stock-report-mvp/`）。
- 本 change 延續 MVP 的三層結構，只在每一層加入新資料集與新計算，不改變既有行為：
  - 資料取得：`data/finmind.py`、`data/twse.py`
  - 計算：`metrics/`
  - 呈現：`report/`
- 動機見 proposal.md 的 Why，需求見 `specs/`。
- 2026-12-05 已用 FinMind 匿名帳號查詢 2408 與 2881，確認新資料集的實際格式：
  - 損益表、資產負債表、現金流量表皆為長表格式：每列有 `date`、`type`、`value`、`origin_name`。
  - 損益表為**單季值**。證據：2408 在 2025-12-31 的營收 300.94 億，小於前三季合計 364.93 億，所以第 4 季也是單季，不是全年累計。
  - 現金流量表為**年初至今累計值**。
  - 2881（金融保險業）的損益表沒有 `GrossProfit`、`OperatingIncome`；資產負債表沒有流動資產、流動負債、存貨、應收帳款。稅後淨利的 `type` 為 `IncomeAfterTax`，2408 則是 `IncomeAfterTaxes`。
  - `TaiwanStockShareholding`、`TaiwanDailyShortSaleBalances` 每日一列，欄位見下方第 1 節的表。

## Goals / Non-Goals

**Goals:**

- 新增的計算全部寫成純函式，輸入正規化後的 DataFrame，能以錄製的 fixture 完整測試。
- 新資料集沿用 MVP 的 FinMind 客戶端：快取、過期快取、權限不足與額度用完的處理，不另外寫一套。
- 既有測試不需修改就能通過，只有估值區塊與報告區塊順序相關的測試需要更新。

**Non-Goals:**

- 不做財報的圖表。財報以表格呈現，避免報告變長；之後若需要可另開 change。
- 不做財報科目的完整對照。只取 spec 列出的科目。
- 不處理會計準則變動造成的科目改名，例如 2013 年前的舊制科目。查詢期間從 2015 年起，都是 IFRS。

## Decisions

### 1. 資料來源

| 資料集 | 來源 | 費用 | 頻率限制 | 資料更新時間 | 本專案快取失效點 |
| --- | --- | --- | --- | --- | --- |
| 損益表 | FinMind `TaiwanStockFinancialStatements` | 免費（帶 `data_id`） | 匿名每小時 300 次；帶 token 600 次 | FinMind 未在已讀文件中公告。公司依法於季後公告：第 1～3 季分別為 5/15、8/14、11/14 前，年報為 3/31 前 | 每日 00:00 |
| 資產負債表 | FinMind `TaiwanStockBalanceSheet` | 同上 | 同上 | 同上 | 每日 00:00 |
| 現金流量表 | FinMind `TaiwanStockCashFlowsStatement` | 同上 | 同上 | 同上 | 每日 00:00 |
| 外資持股 | FinMind `TaiwanStockShareholding` | 同上 | 同上 | 星期一至五 21:00（FinMind 文件 Chip 頁，2026-12-05 查證；實際以 API 為準） | 星期一至五 21:00 |
| 融券與借券賣出餘額 | FinMind `TaiwanDailyShortSaleBalances` | 同上 | 同上 | 星期一至五 21:00（FinMind 文件 Chip 頁，2026-12-05 查證；實際以 API 為準） | 星期一至五 21:00 |
| 本益比／淨值比／殖利率 | FinMind `TaiwanStockPER`，期間改為 10 年 | 同上 | 同上 | 星期一至五 18:00（MVP 已記錄） | 不變 |
| 已發行普通股數 | 證交所 OpenAPI `t187ap03_L`（MVP 已抓取） | 免費 | 證交所請求間隔 ≥ 3 秒 | 每日更新，確切時間未公告 | 不變（每日 00:00） |

**取用的欄位**：

| 資料集 | 欄位 |
| --- | --- |
| 外資持股 | `ForeignInvestmentShares`、`ForeignInvestmentSharesRatio`、`NumberOfSharesIssued`、`RecentlyDeclareDate` |
| 融券與借券賣出餘額 | `SBLShortSalesCurrentDayBalance`、`MarginShortSalesCurrentDayBalance`，單位皆為股 |

**每日 00:00 失效的影響**：財報一季才更新一次，每天重抓一次會浪費請求，但成本可接受：每份報告最多多 3 次請求，FinMind 額度遠足夠。好處是不必維護各季的法定公告日曆。

**`PER` 的快取**：MVP 留下的快取起始日是 3 年前，不涵蓋 10 年。依現有的「快取起始日必須涵蓋所需期間」規則，第一次執行會重抓一次，不需要額外處理。

### 2. 取得期間的計算方式

- 延續 MVP 的做法：`periods(today)` 以「今天」往回推，不以報告基準日推，讓同日重跑能命中快取。
- 新增的期間：

  | 資料集 | 起始日 | 範例（today = 2026-12-04） |
  | --- | --- | --- |
  | 財報三表 | `date(today.year − 11, 1, 1)` | 2015-01-01 |
  | 外資持股、借券 | `today − 120 天` | 2026-08-06 |
  | `PER` | `_years_ago(today, 10)` | 2016-12-04 |

- 新增的 FinMind 請求排在既有 5 個之後。額度若在中途用完，既有區塊先拿到資料。

### 3. 財報的正規化：長表轉寬表

- `finmind.py` 的三個財報 normalizer 先過濾出 spec 列出的 `type`，再轉成「一季一列、一科目一欄」的寬表：
  - 欄位：`date`（季末日期）加上英文欄名，例如 `Revenue`、`GrossProfit`。
  - 這樣 metrics 層可以直接用欄名取值。
- `IncomeAfterTaxes` 與 `IncomeAfterTax` 在正規化時統一成 `NetIncome` 欄位，由 normalizer 處理，metrics 層只看到 `NetIncome`。
- 資產負債表 `_per` 結尾的欄位在過濾時就排除。
- 重複的 `(date, type)` 取最後一筆。FinMind 若有更正資料，最後一筆較新。

### 4. 財報計算放在新模組 `metrics/financial_statements.py`

主要函式：

| 函式 | 作用 |
| --- | --- |
| `quarterly(fs, bs, cf)` | 合併三表成一個以季末日期為索引的 DataFrame，並完成現金流單季化 |
| `cash_check(q, is_financial)` | 只看季表涵蓋的最近 8 季，回傳期末現金差額超過 1,000 元的季度；金融保險業回傳 `NOT_APPLICABLE`。實測 2881 每季相差 2,000～3,000 億，屬現金定義不同，不是資料錯誤 |
| `ttm(q)` | 近 4 季摘要 |
| `annual(q, years=10)` | 年度表 |
| `quarter_table(q, n=8)` | 最近 8 季的季表 |

其他做法：

- **季別判斷**：以季末日期的月份判斷第幾季：3 月為第 1 季、6 月為第 2 季、9 月為第 3 季、12 月為第 4 季。
- **單季化**：只對同一年度相鄰兩季相減。
- **金融保險業的「不適用」**：
  - 由呼叫端傳入 `is_financial`，依上市公司清單產業別代碼 `17` 判斷。
  - 函式回傳的 dataclass 中，不適用的欄位以 `NOT_APPLICABLE` 哨兵值表示，和缺值 `None` 區分。
  - builder 依哨兵值輸出「不適用（金融保險業財報結構不同）」。

另外考慮過、但沒有採用的做法：

- **以「回傳中有沒有該科目」來判斷不適用**：非金融業偶爾也會缺少某個科目，這時應顯示「—（財報無此科目）」，不是「不適用」。只有依產業別判斷，才能把兩者分清楚。

### 5. 上市公司清單補上產業別代碼與已發行股數

- `ListedCompany` 新增 `industry_code`、`shares_issued`（int 或 None）兩個欄位，出表日期沿用既有的 `as_of`。
- 「已發行普通股數或TDR原股發行股數」欄位的解析：
  - 移除逗號與空白後轉成整數。
  - 空白或無法解析時為 None，不拋錯，依 spec 只讓推估值缺值。

### 6. 籌碼延伸放在 `metrics/chips.py`

- 新增 `foreign_holding(frame, shares_issued)`、`sbl_table(frame)`、`sbl_change(table, n)`、`sbl_relative(...)`。
- 函式寫法比照既有的 `margin_table` 與 `margin_change`：
  - 增減以今日餘額相減。
  - 股數換張數用既有的 `to_lots`。
  - N 日變化在資料不足時，以最早一筆為基準並標註實際天數。

### 7. 估值改為兩個區間

- `fundamentals.valuation(frame, base_date)` 改為回傳 `{指標: {"3y": ValuationStat, "10y": ValuationStat}}`。
- 每個區間先依日期篩選，再呼叫既有的 `valuation_stat`。
- `ValuationStat` 新增 `start_date`，記錄實際起始日，供報告標註。
- 實際起始日晚於區間起點超過 14 個日曆日才標註資料不足。實測 10 年區間起點 2016-12-04 為星期日，嚴格比較會讓每一檔都被標成資料不足；14 日足以涵蓋週末與春節連假。

### 8. 報告

- 新增三個區塊的 builder 函式與樣板段落：外資持股、借券賣出、財務報表。
- 財務報表區塊的來源列由三個資料集組成，依 spec 分別標示。
- 三表中有任一表無法取得時，整個區塊仍然顯示：依賴缺漏資料集的欄位顯示「無法取得：原因」，其他欄位照常。
- 附錄的 `FORMULAS` 加入新公式。
- 禁用詞與外部資源的合規測試沿用既有的，新內容自動涵蓋。

### 9. 測試資料

- 擴充 `scripts/record_fixtures.py`，錄製以下資料：
  - 2408：財報三表（2015 年起）、外資持股、借券賣出
  - 2881：損益表、資產負債表、現金流量表
- 為控制 fixture 大小，錄製時只保留 spec 列出的 `type`，並在 `tests/fixtures/README.md` 註明這一點。
- 單季化、ROE 平均值、金融業不適用等規則另外用手寫的小型 DataFrame 測試；期望值依 spec 的情境手算。

## Risks / Trade-offs

- **FinMind 財報的 `type` 名稱在不同年度或公司間不一致**，例如 `IncomeAfterTax` 與 `IncomeAfterTaxes`。
  → 只依 spec 的對照表取值，找不到就顯示「—（財報無此科目）」，不猜測。錄製 2015 年起的完整 fixture，測試早期年度是否都取得到。
- **財報更正後的數字**：FinMind 可能保留舊值或改寫，無法得知。
  → 報告標示資料來源與最新季度。快取每日失效，更正會在下次取得時反映。
- **已發行普通股數與外資持股的日期不同**：清單出表日與外資持股資料日可能差一天。
  → 推估值同時標註兩個日期，依 spec 不另外對齊。
- **金融保險業以外，還有結構特殊的公司**，例如控股公司或營建業的存貨性質不同。
  → 不在本 change 處理，proposal 已列入不在範圍內。統一公式，數字照實呈現。
- **報告變長**：從 10 個區塊增為 13 個。
  → 財報只用表格，不畫圖；8 季、10 年的表格放在 `<details>` 中，預設收合，只展開近 4 季摘要。

## Migration Plan

- 不需要遷移。新資料集使用新的快取目錄；`PER` 的舊快取在第一次執行時會因期間不足而重抓。
- 回滾：還原程式碼即可，新增的快取檔可留著或刪除。

## Open Questions

無。外資持股與借券資料的更新時間已在 2026-12-05 查證，見第 1 節。
