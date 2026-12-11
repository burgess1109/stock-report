# Design

## Context

- 動機見 proposal.md 的 Why，需求見 `specs/`。
- 篩選的計算集中在 `metrics/screener.py`；命令列流程在 `cli.py` 的 `_run_screen()`；報告在 `report/screen_builder.py` 與 `templates/screen.html.j2`；facts.json 在 `ai/facts.py`。
- 目前的流程：
  - `stage1()` 用 `volumes: {日期: {代號: 成交股數}}` 算平均張數，中位數母體是「不因無本益比或無股價淨值比排除」的公司，兩個指標共用。
  - `shortlist()` 一次切出前 40 家，`_run_screen()` 逐家請求 FinMind，額度用完後 `fetch` 不再發請求，剩下的公司落在「未評分」。
  - `stage2_metrics()` 的 `ocf_to_ni` 來自 `financial_statements.ttm().ocf_to_net_income`，稅後淨利 ≤ 0 時為缺值，使公司落在「未評分」。
- `twse.daily_volumes()` 的 `_parse_daily_all()` 只取「成交股數」，但快取保存整份原始回應，「成交金額」欄位已在快取中。
- 2026-12-09 實測（同一份快取）：
  - 初篩通過 145 家；第二段 40 家中 14 家評分、20 家排除、6 家未評分。
  - 成交金額中位數門檻 1,000 萬元通過 582 家（200 張為 700 家）。
  - 在成交金額已達 1,000 萬元的公司中，平均成交量 < 500 張的 120 家，成交金額中位數 < 2,000 萬元的 108 家，因此風險等級的流動性門檻取 2,000 萬元。
  - ROE ≥ 8% 的 24 家，門檻 0.5 下 `營業現金流 ÷ 稅後淨利` 與 `營業現金流 ÷ max(營業利益, 稅後淨利)` 排除的公司相同。

### 資料來源

| 來源 | 免費或付費 | 頻率限制 | 更新時間 |
| --- | --- | --- | --- |
| 證交所 MI_INDEX（每日收盤行情－全部），取成交金額 | 免費 | 任兩次請求間隔至少 3 秒（`market-data`） | 交易日 14:30 後；過去日期永久快取 |
| FinMind 免費方案：`TaiwanStockPER`、`TaiwanStockFinancialStatements`、`TaiwanStockBalanceSheet`、`TaiwanStockCashFlowsStatement`、`TaiwanStockMonthRevenue`（帶 `data_id`） | 免費 | 匿名每小時 300 次；帶 token 每小時 600 次 | 依各資料集，沿用個股報告的快取規則 |

不新增資料集。成交金額來自已經請求的 MI_INDEX 回應。

## Goals / Non-Goals

**Goals:**

- 不新增證交所請求；FinMind 請求數的上限由 200 次變為 400 次。
- 以同一份快取比較 `main` 與本分支的結果。
- 個股報告的計算與輸出不變。

**Non-Goals:**

- 不提供參數設定、不保留舊公式的切換選項。
- 不做跨次執行的續跑狀態檔。

## Decisions

### 1. 每日收盤行情改為解析成交金額

`_parse_daily_all()` 改為只回傳 `{代號: 成交金額}`，`daily_volumes()`、`DailyVolumes`、`DailyVolumeError` 改名為 `daily_turnover()`、`DailyTurnover`、`DailyTurnoverError`，`PARAMS["volume_days"]` 改為 `turnover_days`。`DailyTurnover` 只提供成交金額，而且是必填欄位，避免呼叫端漏給時所有公司都被排除為「成交金額不足」。報告不顯示平均張數，成交股數不再解析。快取保存整份原始回應，格式不變。

- 替代方案：另外呼叫 `STOCK_DAY_ALL`。它只有最新一天，算不出 20 日中位數，而且會多一次請求。

### 2. 中位數母體分開

`stage1()` 先依各指標是否大於 0 建立兩個母體，產業別不足 5 家時各自改用全市場。`Median` 記錄兩個指標各自是否改用全市場，報告的「改用全市場中位數」清單改為「產業別＋指標」。

### 3. 第二段改為遞補迴圈

`shortlist()` 改為只回傳排序後的全部通過者；`_run_screen()` 依序處理，評分數達 40 或已檢查 80 時停止，額度用完時也停止。

- 額度用完的判斷沿用 `FinMindClient` 既有的狀態：某家公司任一資料集的回應為「額度已用完」時，即使前面的資料集另有失敗原因，該家仍記為因額度用完而未評分，迴圈結束，並以 `min(通過家數, 80) − 已檢查家數` 計算未檢查家數。這個家數是檢查上限內尚未檢查的家數，而不是預估再檢查幾家就會評分滿 40 家。
- 暫定排名的文字列出因額度用完而未評分、未檢查的家數，0 家的項目不列出；額度在最後一家用完時，未檢查為 0 家，但仍有 1 家未評分。
- 排序鍵為 `(rel_val, rel_val_avg, code)`，代號以字串比較，與現行相同。
- 「暫定」是整份結果的旗標，寫入 `ScreenInput`，報告、執行摘要與 facts.json 都從這裡讀。
- 替代方案：凍結候選清單寫入狀態檔、隔天續跑。隔天的基準日與排序可能改變，續跑的結果反而難以解釋；快取已讓重跑不必重新請求已取得的公司。

### 4. 品質用 ROE 與上限

`stage2_metrics()` 取近 3 個完整年度中 ROE 不為缺值的年度，n ≥ 1 時與近 4 季取較小值；`Metrics` 新增 `roe_years_used`。`score()` 在 n < 3 時把品質分數截到 50，四捨五入後再截，避免 50.004 之類的邊界。「獲利高於長期水準」以同一個平均計算，n = 0 時為無法判斷。

### 5. 估值歷史同時檢查兩個指標

`valuation_10y()` 對本益比與股價淨值比都以 `valuation_stat(exclude_zero=True)` 統計近 10 年區間，百分位、有效交易日數（`days`）與起始日（新增的 `valid_start`：第一個有效交易日）用同一個規則；`history_too_short()` 依序檢查兩個指標，回傳第一個不符合的原因。600 日為 3 年交易日（約 735 日）的八成，容許停牌與少數虧損期間。

- 不沿用 `fundamentals.valuation()` 的 `start_date` 與 `excluded_days`：`start_date` 是區間第一筆資料的日期，不論數值是否大於 0，兩個指標必然相同；`excluded_days` 不排除股價淨值比為 0 的日子。快取中 3712 的股價淨值比在 2018-10-01～2019-03-29 為 0。
- 股價淨值比的百分位在篩選中也排除 0，否則為 0 的日子會讓百分位偏高、估值分數偏低。個股報告的 `fundamentals.valuation()` 不變，股價淨值比仍不排除 0。
- 近 10 年區間的篩選抽成 `fundamentals.window()`，個股報告與篩選共用。

### 6. 價值陷阱上限

```
cap = round(50 + 32.5 × (trend / 30) ** 3, 2)
```

只在 `trend < 30` 時計算；總分取 `min(raw, cap)`，`raw` 保留在 `score_raw`。`trend` 為四捨五入後的趨勢分數，與總分的計算一致。

- 替代方案一：維持 50 的硬上限，有斷崖。
- 替代方案二：`50 + 趨勢 ÷ 30 × 50`，趨勢分數高於約 17.65 時永遠不會生效，等於放寬政策。
- 替代方案三：線性 `50 + 32.5 × 趨勢 ÷ 30`，也連續，但低趨勢區的上限上升較快；三次方在低趨勢區維持接近 50，較接近原本的意圖。

### 7. 現金流比率與稅後虧損

`Metrics.ocf_to_ni` 改為 `ocf_to_profit = round(ocf / max(oi, ni), 2)`，分母 ≤ 0 時為缺值。缺值判斷的指標清單改列營業現金流本身，不列這個比率：分母 ≤ 0 時由本業虧損或稅後虧損排除，走到現金流判斷時比率必定可算，不需要在缺值判斷中特別處理。不使用 `ttm().ocf_to_net_income`，因為那是個股報告的定義，個股報告不變。排除順序在 `score()` 中插入「近 4 季稅後虧損」，位於本業虧損之後、ROE 之前。

### 8. 風險等級

`risk_level()` 改為計算成立的標記數：≥ 2 為高；1、無法判斷，或成交金額中位數四捨五入到萬元後 < 2,000 萬元為中。原因字串依 spec 的格式，例如「1 個標記成立：負債比偏高」。

### 9. 代號更名

`volume_avg20` → `turnover_median20`（萬元），`ocf_to_ni` → `ocf_to_profit`，新增 `rel_val_avg`。`ai/render.py` 中依代號分組資料日期的正規表示式要把 `ocf_to_ni` 改為 `ocf_to_profit`；個股報告的 `fin.ttm.ocf_to_ni` 不受影響。

代號與計算都改變，`SCREEN_SCHEMA_VERSION` 由 2 改為 3。舊的篩選報告執行 render 時，以結束碼 1 提示重新篩選，不會進入 analysis.md 的檢查、列出一串無效代號。個股報告的 `SCHEMA_VERSION` 不變。

### 10. 報告文字由參數產生

篩選說明、附錄公式、參數清單與卡片中的門檻與權重，一律在產生報告時由 `PARAMS` 組出文字（`formulas()`、`param_labels()`、模板變數），不寫死數字，參數改變時文字跟著改變。價值陷阱上限的常數也由 `cap_at_floor()`、`cap_span()` 每次從 `PARAMS` 計算，計算與文字一致。

## Risks / Trade-offs

- [未設定 token 時更容易出現暫定排名：80 家 × 5 個資料集最多 400 次，超過匿名每小時 300 次] → 執行摘要已提示設定 token；快取讓下一輪重跑只請求新的公司。
- [遞補讓結果依賴檢查順序與停止條件，評分家數在不同日期可能差很多] → 漏斗列出已檢查、超過上限、未檢查的家數。
- [成交金額門檻排除的公司比 200 張多 118 家，前 10 名可能改變] → 驗證時列出新舊結果差異；門檻是固定參數，之後可另案調整。
- [新的現金流分母比原本嚴格] → 實測樣本的排除結果相同；驗證時再比對一次。
- [品質上限 50 會壓低上市 3～4 年的公司] → 這些公司長期表現不明，壓低是刻意的；報告標註採用的年數。
- [舊的 `screen_*.facts.json` 與 analysis.md 失效] → 需要重新執行 `stock-report screen`；`stock-screen` 的 SKILL.md 本來就從重新篩選開始。

## Migration Plan

1. 實作並更新測試，`uv run pytest -W error` 通過。
2. 以 2026-12-09 的快取，分別在 `main` 與本分支執行 `stock-report screen`，比對各階段家數與前 10 名。
3. 更新 README 與 `stock-screen` 的 SKILL.md。
4. 回退：還原本分支的程式即可，快取格式不變。
