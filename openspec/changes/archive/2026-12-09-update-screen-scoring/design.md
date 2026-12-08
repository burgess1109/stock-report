# Design

## Context

- `add-stock-screener` 已封存（2026-12-07）。篩選的計算集中在 `metrics/screener.py`，報告在 `report/screen_builder.py` 與 `templates/screen.html.j2`，AI 理由的檢查與合併在 `ai/analysis.py`、`ai/render.py`。
- 動機見 proposal.md 的 Why，需求見 `specs/`。
- 2026-12-07 以真實資料執行的前 10 名中：
  - 第 3～5 名為記憶體股，毛利率變化 +34～+56 個百分點，股價淨值比近 10 年百分位 57%～78%。
  - 第 1 名本益比 2.40、今年累計營收年增 531.57%。
  - 4 家的營業現金流 ÷ 稅後淨利介於 0.5～0.8。
- 既有程式中可重用的部分：

  | 需要的數值 | 來源 |
  | --- | --- |
  | 近 4 季毛利、營業利益、營收、稅後淨利 | `financial_statements.quarterly()` 的季表，以 `_sum` 同樣的方式加總 |
  | 近 4 季自由現金流 | `financial_statements.ttm().fcf` |
  | 年度 ROE | `financial_statements.annual(q).rows[*].profitability.roe` |
  | 最新一季負債比率 | `financial_statements.structure(q, 最新季末).debt_ratio` |
  | 前一年同期的近 4 季 | 既有做法：截到最新季度往前 4 季，再呼叫 `ttm()` |
  | 每月營收 | `fundamentals.revenue_table()` |
  | 估值資料起始日 | `fundamentals.valuation()` 的 `10y` 統計的 `start_date` |

## Goals / Non-Goals

**Goals:**

- 不新增任何請求，只用既有的 5 個 FinMind 資料集。
- 新指標沿用個股報告的公式函式；個股報告的輸出不變。
- 新舊公式的差異可以用同一份資料比較。

**Non-Goals:**

- 不提供參數設定，延續第一版固定參數的做法。
- 不保留舊公式的切換選項。
- 不讓 AI 判斷或修改風險等級；風險等級不寫入建議紀錄。

## Decisions

### 1. 指標的計算位置

全部放在 `metrics/screener.py` 的 `stage2_metrics()`，`Metrics` 新增欄位：

| 欄位 | 計算 |
| --- | --- |
| `opex_ratio`、`opex_change` | 近 4 季與前一年同期的 (毛利 − 營業利益) ÷ 營收 × 100，用同一個 helper 計算兩次 |
| `revenue_3m_yoy` | 新增 `revenue_3m_yoy(table)`，以 `revenue_table()` 的 (年, 月) 對照取最新月份往前 3 個月與去年同期 |
| `operating_income_ttm`、`net_income_ttm` | 季表的 `OperatingIncome`、`NetIncome` 近 4 季加總；任一季缺值為缺值 |
| `roe_3y_avg`、`roe_quality`、`roe_years_note` | 依 spec 的年度規則從 `annual()` 取 3 年；`roe_quality = min(roe, roe_3y_avg)`，任一年度缺值時 `roe_quality = roe` 並寫入說明 |
| `roe_gap` | 近 4 季 ROE − 近 3 年平均 ROE；年度缺值時為缺值 |
| `roe_change` | 近 4 季 ROE − 前一年同期 `ttm()` 的 ROE |
| `fcf`、`debt_ratio`、`ni_to_oi` | 見上表 |
| `per_start` | 近 10 年估值統計的實際起始日 |

- `om_change` 改為 `opex_change`，`revenue_ytd_yoy` 改為 `revenue_3m_yoy`。
- 「近 3 個月營收年增率」不放進 `fundamentals`：個股報告沒有這個數值，避免讓個股報告的模組多一個沒用到的公式。
- 風險標記所需的數值（`fcf`、`debt_ratio`、`ni_to_oi`）缺值時，只讓標記為「無法判斷」，不列入 `METRIC_LABELS`，所以不會造成未評分。

### 2. 判斷順序

`score()` 依 spec「第二段的排除條件」：

1. 計分用的指標缺值 → 未評分
2. 估值歷史不足 3 年 → 未評分
3. 近 4 季營業利益 ≤ 0 → 排除
4. ROE < 8% → 排除
5. 營業現金流 ÷ 稅後淨利 < 0.5 → 排除
6. 評分，套用價值陷阱上限

估值歷史排在指標缺值之後：缺值的原因較具體，先回報缺值。

`Scored` 新增 `score_raw`（上限前總分）與 `capped`（是否設上限）。

### 3. 風險標記

- 新增 `risk_flags(metrics) -> list[Flag]`，`Flag` 含名稱、狀態（是、否、無法判斷）、判斷用的數值與原因。
- 只對評分的候選股計算並顯示。排除與未評分的候選股已列出原因，不再加標記。
- 門檻集中在 `PARAMS`：`max_debt_ratio` 60、`roe_drop` −5、`ni_to_oi` 1.2，報告的參數表一併列出。

### 4. facts.json

- `build_screen_facts()` 依 spec 新增代號，移除 `om_change`、`revenue_ytd_yoy`。
- `flags` 的值為字串，單位為「文字」。`format_value` 對字串直接輸出，不需修改。
- 資料日期：
  - 財報類（含 `fcf`、`debt_ratio`、`roe_change`、`ni_to_oi`、`roe_3y_avg`、`roe_quality`）為最新季末。
  - `revenue_3m_yoy` 為最新營收月份。
  - `score_raw` 為篩選基準日。
- render 的 `DATE_GROUPS` 新增 `opex_*`、`roe_*`、`fcf`、`debt_ratio`、`ni_to_oi` 對「近 4 季財報」，`revenue_3m_yoy` 對「月營收」。

### 5. 風險等級

- 新增 `risk_level(flags, volume_avg) -> (等級, 原因)`，依 spec 的規則由程式判斷，存在 `Candidate`。門檻集中在 `PARAMS`：`long_run_gap` 15、`low_liquidity_lots` 500。
- 報告在卡片標題下方顯示等級徽章：「風險等級：高（負債比偏高；依固定規則判斷，不影響排名）」，高、中、低以紫、橘、藍底色區分，不用紅綠，避免和漲跌混淆。資料報告就有，不需要 render。
- facts.json 新增 `s.<代號>.risk_level`，值為等級、`note` 為原因，AI 可以引用。
- `check_screen()` 的子段落維持 `理由`、`風險`；新增檢查「風險段落至少引用一個 `s.<該公司代號>.*`」。寫了 `### 風險等級` 時，由既有的「不允許的段落」檢查擋下。
- 最初的設計由 AI 判斷等級。以 2026-12-08 的資料實際執行後發現：規格沒有判斷標準，AI 依臨時想法給出前 3 名都是「高」，讀者看到「第 1 名、風險高」會覺得矛盾，而且無法重現。因此改由程式依公開的規則判斷，AI 只說明。

### 6. 新舊公式的比較

為了只比較公式差異、排除資料差異：

1. 在同一天、使用同一個 `--cache-dir`，先以 `git worktree` 執行 `main` 的 `stock-report screen`，再執行本分支的 `stock-report screen`。第二次執行時，證交所與 FinMind 資料都命中快取，兩次使用相同的資料。
2. 以一個不進 repo 的比較腳本讀兩份 facts.json，列出：
   - 新舊前 10 名與排名變化
   - 被設上限、被新濾網排除的公司
   - 前 10 名的風險標記

比較結果放在 PR 描述中，不寫進 repo。

## Risks / Trade-offs

- **舊的篩選報告無法重新 render**：facts.json 代號改變。
  → 篩選報告每次都重新產生，影響有限；README 註明需要重新執行 `stock-report screen`。
- **品質用 ROE 與 ROE 門檻不同步**：ROE 門檻仍用近 4 季，品質分數用兩者中較低的值。近 4 季 ROE 高、過去 3 年平均低的公司會通過門檻，但品質分數較低。這正是要讓景氣循環股在高點時不拿滿分的設計。
- **取較低值對穩定成長的公司較嚴格**：近幾年 ROE 持續上升的公司，品質分數會以較低的 3 年平均計算。
  → 0.6、0.4 加權在試算中對景氣循環股幾乎沒有效果（見 proposal），取較低值是目前較能處理主要問題的做法；觀察結果後再評估。
- **價值陷阱上限造成排名跳動**：趨勢分數在 30 上下的公司，總分可能差很多。
  → 報告同時列出上限前的總分，讀者可以看出原因。
- **業外收益占比的門檻為估算**：以稅率 20% 推得，實際稅率因公司而異。
  → 只作為標記，不影響分數；報告寫出算法與門檻。
- **風險等級的規則較粗**：任一標記成立就是「高」，不區分標記的嚴重程度。
  → 先觀察實際分布，必要時再細分。

## Migration Plan

- 合併後重新執行 `stock-report screen`，舊的 `screen_*.facts.json` 不再使用。
- 個股報告、快取與 FinMind 請求都不受影響。
- 回滾：還原程式碼即可。

## Open Questions

- 業外收益占比改用稅前淨利判斷會更準確，但需要在損益表科目清單加入稅前淨利。先觀察 1.2 倍的結果，再決定是否擴充。
