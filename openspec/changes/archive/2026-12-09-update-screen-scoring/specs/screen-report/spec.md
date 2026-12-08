## MODIFIED Requirements

### Requirement: 篩選報告的區塊

篩選報告 SHALL 是單一自含的 HTML 檔，規則同 `stock-report` 規格「報告是單一自含檔案」，並依序包含：

1. 標題「估值偏低候選排序」、篩選基準日、產生時間、免責聲明
2. 篩選說明：三個階段的條件、全部參數、排除金融保險業與存託憑證的原因、改用全市場中位數的產業別
3. 篩選漏斗：每個階段與每個排除原因的家數
4. 前 10 名：每家一張卡片，內容見「前 10 名卡片的內容」
5. 其餘評分候選：第 11 名以後，列出排名、公司、總分、三項分數、本益比、股價淨值比、品質用 ROE、風險等級與成立的風險標記
6. 第二段排除與未評分：代號、名稱、結果與原因
7. 附錄：資料來源表（來源、資料日期、取得時間、是否來自快取）、全部公式
8. 結尾免責聲明

render 產生的報告，在前 10 名的每家公司下方加入 AI 理由與風險。

#### Scenario: 排除金融保險業的說明

- **WHEN** 開啟篩選報告
- **THEN** 篩選說明寫明金融保險業與存託憑證的排除家數與原因

#### Scenario: 評分不足 10 家

- **WHEN** 只有 7 家評分
- **THEN** 前 10 名區塊列出 7 家，「其餘評分候選」區塊顯示「無」

### Requirement: 篩選 facts.json 的財務與漏斗代號

facts.json SHALL 對每家評分候選股，以 `s.<代號>.<m>` 列出財務數值：

| m | 內容 | 單位 |
| --- | --- | --- |
| `roe`、`gross_margin`、`operating_margin`、`opex_ratio` | 近 4 季比率 | % |
| `roe_3y_avg`、`roe_quality` | 近 3 個完整年度 ROE 平均、品質用 ROE | % |
| `ocf_to_ni` | 近 4 季營業現金流 ÷ 稅後淨利 | 倍 |
| `gm_change`、`opex_change` | 毛利率、營業費用率變化 | 百分點 |
| `revenue_3m_yoy` | 近 3 個月營收年增率 | % |
| `volume_avg20` | 近 20 日平均成交量 | 張 |

漏斗每個階段與排除原因的家數 SHALL 以 `funnel.<step>` 列出，單位為「家」。

#### Scenario: 財務代號的資料日期

- **WHEN** 1301 近 4 季 ROE 為 12.34%，最新季度為 2026 Q3
- **THEN** `facts["s.1301.roe"]` 的值為 12.34、單位「%」、資料日期 2026-09-30

#### Scenario: 不再提供的代號

- **WHEN** analysis.md 引用 `{{s.1301.om_change}}` 或 `{{s.1301.revenue_ytd_yoy}}`
- **THEN** render 失敗，錯誤列出無效代號

### Requirement: AI 理由的格式

篩選的 analysis.md SHALL 以 YAML front matter 開頭，欄位同 `ai-analysis` 規格「analysis.md 的段落格式」。之後依 facts.json 的 `top` 順序，每家一個段落：

```
## <代號> <公司簡稱>
### 理由
### 風險
```

- 段落的家數、代號與順序 MUST 與 `top` 完全一致；公司簡稱 MUST 與 facts.json 相同。
- 「理由」說明哪些數值使該公司在本篩選中得分較高；「風險」說明程式判斷的風險等級與標記，以及數值顯示的其他限制。兩者都 MUST NOT 為空。
- 「風險」段落 MUST 至少引用一個該公司的代號。

不符合時，render MUST 失敗。

#### Scenario: 順序不符

- **WHEN** `top` 第 1、2 名為 1301、2002，analysis.md 的段落順序為 2002、1301
- **THEN** render 失敗，錯誤列出「段落順序與排名不符：第 1 段應為 1301」

#### Scenario: 缺少風險

- **WHEN** 1301 的段落沒有 `### 風險`
- **THEN** render 失敗，錯誤列出「1301 缺少段落：風險」

### Requirement: 篩選的 facts.json

`stock-report screen` SHALL 輸出 facts.json，結構同 `ai-analysis` 規格「輸出 facts.json」，但 `schema_version` 為篩選自己的版本，目前為 `2`，與個股報告的版本分開。`code` 為 `screen`、`base_date` 為篩選基準日，另加 `top`：前 10 名的代號與名稱，依排名排列。報告 HTML SHALL 記錄 facts.json 的 SHA-256 雜湊。

`stock-report screen render` SHALL 先確認報告為篩選報告，再檢查 `schema_version`；版本不符時 MUST 以結束碼 1 失敗，提示「篩選公式已更新，請重新執行 stock-report screen」，不檢查 analysis.md。

#### Scenario: 產生篩選的 facts.json

- **WHEN** 篩選基準日為 2026-12-04，前 10 名第 1 名為 1301
- **THEN** `reports/screen_2026-12-04.facts.json` 的 `code` 為 `screen`，`schema_version` 為 2，`base_date` 為 2026-12-04，`top` 的第一個元素為 1301 與其公司簡稱

#### Scenario: 舊版的篩選 facts.json

- **WHEN** 使用者以 `add-stock-screener` 時產生、`schema_version` 為 1 的篩選報告執行 `stock-report screen render`
- **THEN** render 失敗，結束碼為 1，錯誤提示篩選公式已更新、請重新執行 `stock-report screen`

#### Scenario: 個股報告不受影響

- **WHEN** 使用者對 `schema_version` 為 1 的個股報告執行 `stock-report render`
- **THEN** 版本檢查照常通過

## ADDED Requirements

### Requirement: 前 10 名卡片的內容

前 10 名的每張卡片 SHALL 列出：

- 排名、代號、名稱、產業別、總分；有價值陷阱上限時，標示上限並列出上限前的總分
- 估值、品質、趨勢分數
- 本益比與比較用的中位數、股價淨值比與中位數、相對估值、兩者的近 10 年百分位
- 近 4 季 ROE、近 3 個完整年度 ROE 平均、品質用 ROE；年度不足時的標註
- 近 4 季營業現金流 ÷ 稅後淨利
- 近 4 季毛利率、營業費用率與其變化，近 4 季營業利益率
- 近 3 個月營收年增率、近 20 日平均成交量
- 風險等級與判定原因；風險標記：每個標記顯示「是」「否」或「無法判斷」，並附判斷用的數值

每個數值附資料日期。

#### Scenario: 卡片顯示風險標記

- **WHEN** 2442 的近 4 季稅後淨利 ÷ 營業利益為 1.50
- **THEN** 2442 的卡片中「業外收益占比高」為「是」，並列出 1.50 倍

### Requirement: 篩選 facts.json 的風險代號

facts.json SHALL 對每家評分候選股列出風險標記所用的數值與結果：

| m | 內容 | 單位 |
| --- | --- | --- |
| `fcf` | 近 4 季自由現金流 | 億元 |
| `debt_ratio` | 最新一季負債比率 | % |
| `roe_change` | 近 4 季 ROE − 前一年同期近 4 季 ROE | 百分點 |
| `ni_to_oi` | 近 4 季稅後淨利 ÷ 營業利益 | 倍 |
| `flags` | 成立的風險標記名稱，以「、」分隔；沒有時為「無」 | 文字 |
| `risk_level` | 風險等級：高、中、低；`note` 為判定原因 | 文字 |
| `roe_gap` | 近 4 季 ROE − 近 3 個完整年度 ROE 平均 | 百分點 |
| `score_raw` | 價值陷阱上限前的總分 | 分 |

#### Scenario: 風險標記代號

- **WHEN** 2442 只有「業外收益占比高」成立
- **THEN** `facts["s.2442.flags"].value` 為「業外收益占比高」

### Requirement: 風險等級的顯示

報告 SHALL 在前 10 名的每張卡片標示「風險等級：<等級>」與判定原因，並註明「依固定規則判斷，不影響排名」；其餘評分候選的表格列出風險等級。風險等級的底色 MUST NOT 使用紅色或綠色，避免和漲跌配色混淆。

資料報告與 render 產生的報告都顯示風險等級；AI 不判斷、也不修改風險等級，analysis.md 中出現 `### 風險等級` 時 render MUST 失敗。

#### Scenario: 卡片標示

- **WHEN** 第 1 名的風險等級為「高」，原因為「負債比偏高」
- **THEN** 卡片標示「風險等級：高（負債比偏高；依固定規則判斷，不影響排名）」，排名不變

#### Scenario: 風險沒有引用代號

- **WHEN** 1301 的風險段落只寫「景氣循環股」，沒有引用任何代號
- **THEN** render 失敗，錯誤列出「1301 的風險段落至少要引用一個代號」

#### Scenario: AI 自行寫風險等級

- **WHEN** analysis.md 的 1301 段落有 `### 風險等級`
- **THEN** render 失敗，錯誤列出「1301 有不允許的段落：風險等級」
