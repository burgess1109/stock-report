# advice-tracking Specification

## Purpose

把 AI 每次提出的短期與長期建議存成結構化紀錄，並在適用期間結束後，依實際收盤價檢查是否觸發失效條件、方向是否一致，作為判斷 AI 建議值不值得參考的事後依據。

## Requirements

### Requirement: render 成功時寫入建議紀錄

每次 render 成功，系統 SHALL 為短期分析與長期建議各附加一行 JSON 到 `records/advice.jsonl`，欄位依「建議紀錄的欄位」。長期建議為「資料不足，無法評估」時不寫入。render 失敗時 MUST NOT 寫入任何紀錄。

#### Scenario: 寫入兩筆

- **WHEN** 2408 的 analysis.md 有短期與長期建議，render 成功
- **THEN** `records/advice.jsonl` 多出兩行，`horizon` 分別為 `short` 與 `long`

#### Scenario: render 失敗

- **WHEN** analysis.md 未通過檢查
- **THEN** `records/advice.jsonl` 沒有新增任何一行

### Requirement: 建議紀錄的欄位

每一行建議紀錄 SHALL 包含：

| 欄位 | 內容 |
| --- | --- |
| `id` | 唯一識別碼 |
| `code`、`base_date`、`horizon` | 代號、報告基準日、`short` 或 `long` |
| `direction` | 方向 |
| `base_close` | 基準日收盤，取 `price.close` |
| `invalidations` | 每條為 `{"op": "close_below"\|"close_above", "key", "value"}` |
| `period` | `{"count", "unit": "trading_days"\|"months"}` |
| `key_levels` | 關鍵價位段落引用的代號與值 |
| `model`、`generated_at`、`rendered_at`、`report`、`schema_version` | 來源資訊 |

#### Scenario: 失效條件代入數值

- **WHEN** 短期失效條件為「收盤跌破 `{{ma.20}}`」，`ma.20` 為 2222.25
- **THEN** 紀錄的 `invalidations` 為 `[{"op": "close_below", "key": "ma.20", "value": 2222.25}]`

### Requirement: 建議紀錄不進版本控制

`records/` 目錄 SHALL 列入 `.gitignore`，因為紀錄可能透露個人關注的標的。目錄不存在時，系統 SHALL 自動建立。

#### Scenario: 首次寫入

- **WHEN** `records/` 不存在，render 成功
- **THEN** 系統建立 `records/advice.jsonl`，且 `git status` 不列出該檔

### Requirement: 重複 render 以最新一筆為準

同一份報告（相同 `code`、`base_date`、`horizon`）render 多次時，紀錄 SHALL 全部保留以便追溯。review 對同一份報告的同一個 `horizon`，只評估 `rendered_at` 最新的一筆。

#### Scenario: 修正後重新 render

- **WHEN** 同一份報告的 analysis.md 修正後又 render 一次
- **THEN** `advice.jsonl` 有兩組紀錄，review 只評估第二次的兩筆

### Requirement: review 評估到期的建議

`stock-report review` SHALL 評估適用期間已結束的紀錄。期間的定義：

- **短期**：基準日之後的第 `count` 個交易日。
- **長期**：基準日加 `count` 個月後的第一個交易日。

交易日以個股日成交為準。期間尚未結束的紀錄列為「尚未到期」，不評估。可用 `--code <代號>` 只評估單一股票。

#### Scenario: 短期到期

- **WHEN** 一筆短期紀錄的基準日為 2026-12-04，適用期間為 5 個交易日，今天為 2026-12-14
- **THEN** review 評估 2026-12-07 至 2026-12-11 的收盤

#### Scenario: 尚未到期

- **WHEN** 一筆長期紀錄的適用期間為 6 個月，基準日為 2026-12-04
- **THEN** review 在 2027-06-04 之前把該筆列為「尚未到期」

### Requirement: 失效條件的評估

對每一筆到期的紀錄，review SHALL 檢查期間內的每個交易日收盤：

- `close_below`：收盤 < `value`
- `close_above`：收盤 > `value`

任一條件在任一日成立，即為「已觸發」，並記錄第一次觸發的日期與條件；全部不成立則為「未觸發」。期間內有交易日缺收盤時，略過該日並註明。

#### Scenario: 觸發

- **WHEN** 失效條件為收盤跌破 2,222.25，期間內 2026-12-09 收盤 2,210.00
- **THEN** 該筆為「已觸發」，觸發日 2026-12-09，條件「收盤跌破 ma.20（2,222.25）」

### Requirement: 方向的評估

review SHALL 以期間最後一個交易日的收盤，對比 `base_close`：

| 方向 | 評估方式 |
| --- | --- |
| 偏多 | 期末收盤 > `base_close` 為「一致」，否則為「不一致」 |
| 偏空 | 期末收盤 < `base_close` 為「一致」，否則為「不一致」 |
| 盤整觀察、中性 | 不評估方向，列為「不適用」 |

收盤價一律未還原。期間內有除權息時，review SHALL 註明「期間內有除權息，未還原價格可能影響判斷」。

#### Scenario: 偏多一致

- **WHEN** 短期偏多，`base_close` 358.50，期末收盤 372.00
- **THEN** 方向為「一致」，期間漲跌幅 +3.77%

### Requirement: review 的輸出

review SHALL 輸出以下內容：

- 每筆到期紀錄一行：代號、基準日、短期或長期、方向、是否觸發失效（含日期）、方向是否一致、期間漲跌幅。
- 統計：到期筆數、觸發率、方向一致率（分母不含「不適用」）。短期與長期分開統計。

review 只讀取紀錄，MUST NOT 修改 `advice.jsonl`。需要的日成交經由既有的證交所快取取得，遵守請求間隔。

#### Scenario: 統計

- **WHEN** 有 10 筆到期的短期紀錄：3 筆已觸發；8 筆可評估方向，其中 5 筆一致
- **THEN** 短期的觸發率顯示 30.00%，方向一致率顯示 62.50%

#### Scenario: 沒有紀錄

- **WHEN** `records/advice.jsonl` 不存在
- **THEN** review 顯示「尚無建議紀錄」，結束碼為 0
