# Spec Delta

## RENAMED Requirements

- FROM: `### Requirement: 前 10 名卡片的內容`
- TO: `### Requirement: 前 N 名卡片的內容`

## ADDED Requirements

### Requirement: 篩選設定的揭露

篩選報告的篩選說明 SHALL 有「篩選設定」表：

- 表頭寫出使用的設定檔路徑，照命令列或預設的寫法顯示，不轉成絕對路徑；沒有使用設定檔時寫「未使用設定檔」。
- `stock-screener`「篩選設定檔」的每個項目一列，分欄列出實際使用的值（含單位，數字以完整精度顯示，不四捨五入）與來源（「設定檔」或「預設」）；未設定的上下限寫「不限」。執行摘要列出的設定值使用相同的數字格式。
- 篩選漏斗只列出有設定的使用者篩選條件的排除原因。

#### Scenario: 使用設定檔

- **WHEN** `screen.toml` 設定 `report.top = 15`、`per.max = 12`
- **THEN** 篩選設定表的表頭為「設定檔：screen.toml」；`report.top` 一列的值為「15 名」、來源為「設定檔」，`per.max` 一列的值為「12 倍」、來源為「設定檔」，`price.min` 一列的值為「不限」、來源為「預設」

#### Scenario: 未使用設定檔

- **WHEN** 沒有設定檔
- **THEN** 表頭為「未使用設定檔」，每一列的來源都是「預設」，`report.top` 一列的值為「10 名」

### Requirement: screen 命令的設定檔選項

`stock-report screen` SHALL 接受 `--config <路徑>`，指定 `stock-screener`「篩選設定檔」使用的設定檔，取代預設的 `screen.toml`。設定檔不存在或不合法時，結束碼為 2（命令列參數錯誤），依 `stock-screener`「設定檔的檢查」。

#### Scenario: 指定設定檔

- **WHEN** 使用者執行 `stock-report screen --config my.toml`，`my.toml` 設定 `report.top = 5`，目前目錄另有 `screen.toml` 設定 `report.top = 15`
- **THEN** 前 N 名為 5 名，`screen.toml` 不被讀取

#### Scenario: 指定的設定檔不存在

- **WHEN** 使用者執行 `stock-report screen --config my.toml`，`my.toml` 不存在
- **THEN** 錯誤訊息指出找不到設定檔 `my.toml`，結束碼為 2，沒有發出任何請求

### Requirement: 篩選 facts.json 的價格代號

facts.json SHALL 對每家評分候選股，以 `s.<代號>.<m>` 列出價格相關的數值，不論是否設定股價或殖利率條件：

| m | 內容 | 單位 |
| --- | --- | --- |
| `close` | 收盤價（依 `stock-screener`「篩選基準日的收盤價」），資料日期為該收盤價的日期 | 元 |
| `dividend_yield` | 殖利率（依 `stock-screener`「殖利率」），資料日期為本益比全市場資料的日期 | % |

缺值的表示方式同 `ai-analysis` 規格「缺值事實的表示」。

#### Scenario: 收盤價代號

- **WHEN** 篩選基準日為 2026-12-04，1301 當日無成交，2026-12-03 收盤價 45.20
- **THEN** `facts["s.1301.close"]` 的值為 45.2、單位「元」、資料日期 2026-12-03

#### Scenario: 殖利率代號

- **WHEN** 沒有設定檔，1301 殖利率 4.35%
- **THEN** `facts["s.1301.dividend_yield"]` 的值為 4.35、單位「%」

## MODIFIED Requirements

### Requirement: 執行摘要

`stock-report screen` 完成後，命令列 SHALL 輸出：

- 使用的設定檔路徑或「未使用設定檔」，以及設定檔中有設定的項目與值。
- 每個證交所資料集的取得狀態，文字與 `stock-report` 規格「執行摘要輸出」相同；每日收盤行情合併為一列，列出成功的日數與使用過期快取的日期。
- 各階段的家數：篩選範圍、每個排除原因、通過初篩、已檢查、超過第二段檢查上限、未檢查、評分、第二段排除、未評分。
- 篩選基準日退回前一個交易日時，註明原因。
- FinMind 的狀態：未設定 token 時提示匿名額度；額度用完時列出因額度用完而未評分、未檢查的家數，0 家的項目不列出，並註明「排名為暫定」。
- 報告與 facts.json 的路徑。

#### Scenario: 額度用完

- **WHEN** 請求第 31 家時 FinMind 額度用完，通過初篩 145 家
- **THEN** 執行摘要列出「未評分 1 家：FinMind 請求額度已用完」「未檢查 49 家：FinMind 請求額度已用完」與「排名為暫定」

#### Scenario: 額度在最後一家用完

- **WHEN** 通過初篩 60 家，第 60 家請求時 FinMind 額度用完
- **THEN** 執行摘要列出「未評分 1 家：FinMind 請求額度已用完」與「排名為暫定」，不列出「未檢查 0 家」

#### Scenario: 評分達 40 家

- **WHEN** 檢查到第 63 家時評分達 40 家，通過初篩 145 家
- **THEN** 執行摘要列出「已檢查 63 家」「超過第二段檢查上限 82 家」

#### Scenario: 列出設定

- **WHEN** `screen.toml` 設定 `price.max = 100` 與 `dividend_yield.min = 3`
- **THEN** 執行摘要列出「篩選設定：screen.toml」「price.max = 100」「dividend_yield.min = 3」，以及「股價不在設定範圍」「殖利率未達門檻」的家數

### Requirement: 篩選報告的區塊

篩選報告 SHALL 是單一自含的 HTML 檔，規則同 `stock-report` 規格「報告是單一自含檔案」，並依序包含：

1. 標題「估值偏低候選排序」、篩選基準日、產生時間、免責聲明；排名為暫定時，標題下方 MUST 標示「排名為暫定：FinMind 請求額度用完，<受影響家數>，這些公司可能評分更高」
2. 篩選說明：三個階段的條件、全部參數、篩選設定、排除金融保險業與存託憑證的原因、改用全市場中位數的產業別與指標
3. 篩選漏斗：每個階段與每個排除原因的家數，含已檢查、超過第二段檢查上限、未檢查
4. 前 N 名：每家一張卡片，內容見「前 N 名卡片的內容」
5. 其餘評分候選：第 N+1 名以後，列出排名、公司、總分、三項分數、本益比、股價淨值比、品質用 ROE、風險等級與成立的風險標記
6. 第二段排除、未評分與未檢查：代號、名稱、結果與原因
7. 附錄：資料來源表（來源、資料日期、取得時間、是否來自快取）、全部公式
8. 結尾免責聲明

render 產生的報告，在前 N 名的每家公司下方加入 AI 理由與風險。

#### Scenario: 排除金融保險業的說明

- **WHEN** 開啟篩選報告
- **THEN** 篩選說明寫明金融保險業與存託憑證的排除家數與原因

#### Scenario: 評分不足 10 家

- **WHEN** N 為 10，只有 7 家評分
- **THEN** 前 10 名區塊列出 7 家，「其餘評分候選」區塊顯示「無」

#### Scenario: 前 15 名

- **WHEN** `report.top = 15`，評分 31 家
- **THEN** 區塊標題為「前 15 名」，列出 15 張卡片，「其餘評分候選」從第 16 名開始

#### Scenario: 暫定排名

- **WHEN** FinMind 額度用完，1 家未評分、49 家未檢查
- **THEN** 報告標題下方標示「排名為暫定：FinMind 請求額度用完，1 家未評分、49 家未檢查，這些公司可能評分更高」，第 6 區塊列出這 50 家

#### Scenario: 沒有未檢查的公司

- **WHEN** FinMind 額度在最後一家用完，1 家未評分、0 家未檢查
- **THEN** 報告標題下方標示「排名為暫定：FinMind 請求額度用完，1 家未評分，這些公司可能評分更高」，0 家的項目不列出

### Requirement: 篩選報告的用語

篩選報告由程式產生的部分 SHALL 只呈現數值、排名、分數與計算方式：

- 分數與排名是固定公式的結果。報告 MUST 在前 N 名區塊註明「分數只反映本篩選的公式，不代表公司價值或未來報酬」。
- MUST NOT 出現「被低估」「建議買進」「建議賣出」「買點」「賣點」「目標價」「停損」等用語。標題與說明以「估值偏低」描述，並指明比較對象，例如「本益比低於產業中位數」。
- 「估值偏低」指本益比與股價淨值比都低於比較用的中位數（產業別或全市場），不表示價格低於公司價值。篩選說明 MUST 寫出這個定義，並說明估值分數另反映兩者在自身近 10 年區間的位置。
- 數值依 `stock-report` 規格「每個數字標註來源與資料日期」標註來源與資料日期；資料日期與篩選基準日不同的資料集（例如損益表為季資料）SHALL 標示其資料日期。

#### Scenario: 估值偏低的定義

- **WHEN** 開啟篩選報告
- **THEN** 篩選說明寫明「估值偏低」指本益比與股價淨值比都低於比較用的中位數，不表示價格低於公司價值

#### Scenario: 用語檢查

- **WHEN** 掃描篩選報告中程式產生的文字，不含免責聲明
- **THEN** 不含上述任何用語

### Requirement: 篩選的 facts.json

`stock-report screen` SHALL 輸出 facts.json，結構同 `ai-analysis` 規格「輸出 facts.json」，但 `schema_version` 為篩選自己的版本，目前為 `3`，與個股報告的版本分開。`code` 為 `screen`、`base_date` 為篩選基準日，另加 `top`：前 N 名的代號與名稱，依排名排列；以及 `config`：設定檔路徑（未使用時為 `null`）與「篩選設定檔」每個項目實際使用的值（未設定為 `null`）。報告 HTML SHALL 記錄 facts.json 的 SHA-256 雜湊。

`stock-report screen render` SHALL 先確認報告為篩選報告，再檢查 `schema_version`；版本不符時 MUST 以結束碼 1 失敗，提示「篩選公式已更新，請重新執行 stock-report screen」，不檢查 analysis.md。

#### Scenario: 產生篩選的 facts.json

- **WHEN** 篩選基準日為 2026-12-04，前 10 名第 1 名為 1301
- **THEN** `reports/screen_2026-12-04.facts.json` 的 `code` 為 `screen`，`schema_version` 為 3，`base_date` 為 2026-12-04，`top` 的第一個元素為 1301 與其公司簡稱

#### Scenario: 舊版的篩選 facts.json

- **WHEN** 使用者對 `schema_version` 為 2 的篩選報告執行 `stock-report screen render`
- **THEN** render 失敗，結束碼為 1，錯誤提示篩選公式已更新、請重新執行 `stock-report screen`

#### Scenario: 個股報告不受影響

- **WHEN** 使用者對 `schema_version` 為 1 的個股報告執行 `stock-report render`
- **THEN** 版本檢查照常通過

#### Scenario: 記錄設定

- **WHEN** `screen.toml` 設定 `report.top = 20`，評分 31 家
- **THEN** facts.json 的 `top` 有 20 個元素，`config.path` 為 `screen.toml`，`config.top` 為 20，`config.price_min` 為 `null`

#### Scenario: 加入設定功能前的篩選報告

- **WHEN** 使用者對加入設定功能前產生、沒有 `config` 的篩選報告執行 `stock-report screen render`
- **THEN** 版本檢查照常通過，段落數依該報告 facts.json 的 `top` 檢查

### Requirement: 篩選 facts.json 的財務與漏斗代號

facts.json SHALL 對每家評分候選股，以 `s.<代號>.<m>` 列出財務數值：

| m | 內容 | 單位 |
| --- | --- | --- |
| `roe`、`gross_margin`、`operating_margin`、`opex_ratio` | 近 4 季比率 | % |
| `roe_3y_avg`、`roe_quality` | 近 3 個完整年度中已有年度的 ROE 平均、品質用 ROE | % |
| `ocf_to_profit` | 近 4 季營業現金流 ÷ max(營業利益, 稅後淨利) | 倍 |
| `gm_change`、`opex_change` | 毛利率、營業費用率變化 | 百分點 |
| `revenue_3m_yoy` | 近 3 個月營收年增率 | % |
| `turnover_median20` | 近 20 日成交金額中位數 | 萬元 |

漏斗每個階段與排除原因的家數 SHALL 以 `funnel.<step>` 列出，單位為「家」，含已檢查、超過第二段檢查上限、未檢查。未設定的使用者篩選條件不列出。

#### Scenario: 財務代號的資料日期

- **WHEN** 1301 近 4 季 ROE 為 12.34%，最新季度為 2026 Q3
- **THEN** `facts["s.1301.roe"]` 的值為 12.34、單位「%」、資料日期 2026-09-30

#### Scenario: 不再提供的代號

- **WHEN** analysis.md 引用 `{{s.1301.<m>}}`，m 不在本需求、「篩選 facts.json 的排名與估值代號」與「篩選 facts.json 的價格代號」的表格中
- **THEN** render 失敗，錯誤列出「無效代號：s.1301.<m>」

#### Scenario: 近 3 年 ROE 的採用年數

- **WHEN** 1301 近 3 個完整年度只有 2 年
- **THEN** `facts["s.1301.roe_3y_avg"]` 的 `note` 列出採用 2 年；沒有任何完整年度時 `value` 為 `null`

#### Scenario: 成交金額代號

- **WHEN** 1301 近 20 日成交金額中位數為 1,234,567,890 元
- **THEN** `facts["s.1301.turnover_median20"]` 的值為 123457、單位「萬元」

#### Scenario: 使用者篩選條件的漏斗代號

- **WHEN** 只設定 `per.max`，12 家因本益比高於上限排除
- **THEN** facts.json 有本益比高於上限的漏斗代號，值為 12；沒有股價、殖利率、產業別條件的漏斗代號

### Requirement: screen render 合併使用同一份事實

`stock-report screen render` SHALL 依 `ai-analysis` 規格「render 合併使用同一份事實」的規則讀取篩選報告與 facts.json：核對雜湊與 `facts_generated_at`，不重新抓取或重新計算資料，原報告保持不變，免責聲明剛好替換開頭與結尾兩處。

- AI 理由插在前 N 名每家公司的列下方，標示「AI 生成」、模型名稱與產生時間。
- AI 理由引用的數值與篩選基準日不同時，依 `ai-analysis` 規格「AI 段落的資料日期標示」標示。
- screen render MUST NOT 寫入建議紀錄。

#### Scenario: 合併

- **WHEN** 使用者執行 `stock-report screen render --analysis reports/screen_2026-12-04.analysis.md`
- **THEN** 系統產生 `reports/screen_2026-12-04_ai.html`，不發出網路請求，`records/advice.jsonl` 不變

### Requirement: 前 N 名卡片的內容

前 N 名的每張卡片 SHALL 列出：

- 排名、代號、名稱、產業別、總分；有價值陷阱上限時，標示趨勢分數、總分上限，並列出上限前的總分；排名為暫定時標示「暫定」
- 估值、品質、趨勢分數；近 3 個完整年度不齊全時，標示「近 3 個完整年度只有 n 年，品質分數上限 50」，不論品質分數是否被壓低；facts.json 的 `score_quality` 的 `note` 相同
- 本益比與比較用的中位數、股價淨值比與中位數、相對估值、比值平均、兩者的近 10 年百分位
- 收盤價與殖利率；收盤價的日期與篩選基準日不同時標示其日期
- 近 4 季 ROE、近 3 個完整年度 ROE 平均與採用年數、品質用 ROE
- 近 4 季營業現金流 ÷ 獲利，並列出營業利益、稅後淨利、營業現金流
- 近 4 季毛利率、營業費用率與其變化，近 4 季營業利益率
- 近 3 個月營收年增率、近 20 日成交金額中位數
- 風險等級、成立的標記數量與判定原因；風險標記：每個標記顯示「是」「否」或「無法判斷」，並附判斷用的數值

每個數值附資料日期。

#### Scenario: 卡片顯示風險標記

- **WHEN** 2442 的近 4 季稅後淨利 ÷ 營業利益為 1.50
- **THEN** 2442 的卡片中「業外收益占比高」為「是」，並列出 1.50 倍

#### Scenario: 卡片顯示價值陷阱上限

- **WHEN** 某候選股趨勢分數 25.00，上限前總分 73.75，總分上限 68.81
- **THEN** 卡片標示「趨勢分數 25.00 低於 30，總分上限 68.81」，並列出上限前總分 73.75

#### Scenario: 卡片顯示收盤價的日期

- **WHEN** 篩選基準日為 2026-12-04，某候選股的收盤價來自 2026-12-03
- **THEN** 卡片的收盤價標示資料日期 2026-12-03

### Requirement: 風險等級的顯示

報告 SHALL 在前 N 名的每張卡片標示「風險等級：<等級>」、成立的標記數量與判定原因，並註明「依固定規則判斷，不影響排名」；其餘評分候選的表格列出風險等級與成立的標記數量。風險等級的底色 MUST NOT 使用紅色或綠色，避免和漲跌配色混淆。

資料報告與 render 產生的報告都顯示風險等級；AI 不判斷、也不修改風險等級，analysis.md 中出現 `### 風險等級` 時 render MUST 失敗。

#### Scenario: 卡片標示

- **WHEN** 第 1 名的風險等級為「中」，原因為「1 個標記成立：負債比偏高」
- **THEN** 卡片標示「風險等級：中（1 個標記成立：負債比偏高；依固定規則判斷，不影響排名）」，排名不變

#### Scenario: 風險沒有引用代號

- **WHEN** 1301 的風險段落只寫「景氣循環股」，沒有引用任何代號
- **THEN** render 失敗，錯誤列出「1301 的風險段落至少要引用一個代號」

#### Scenario: AI 自行寫風險等級

- **WHEN** analysis.md 的 1301 段落有 `### 風險等級`
- **THEN** render 失敗，錯誤列出「1301 有不允許的段落：風險等級」
