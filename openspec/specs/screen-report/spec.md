# screen-report Specification

## Purpose

把全市場篩選的結果整理成單一 HTML 排序報告，並規範 screen 命令與結束碼、報告區塊與用語、資料日期、facts.json 代號、AI 理由的格式與用語規則，以及 screen render 的合併方式與免責聲明。

## Requirements

### Requirement: screen 命令

系統 SHALL 提供以下命令：

- `stock-report screen`：執行篩選，產生報告與 facts.json。接受 `--output <路徑>`（報告輸出路徑）與 `--cache-dir <路徑>`（快取目錄）。
- `stock-report screen render --analysis <檔案>`：合併 AI 理由。可用 `--report <路徑>` 指定篩選報告，`--output <路徑>` 指定輸出。

未指定時：

- 報告輸出到 `reports/screen_<篩選基準日>.html`，facts.json 為 `reports/screen_<篩選基準日>.facts.json`。
- render 使用 `reports/` 中篩選基準日最新的 `screen_<日期>.html`，輸出到 `reports/screen_<篩選基準日>_ai.html`。

結束碼沿用 `stock-report` 規格「命令列介面」的定義：0 成功、1 必要資料無法取得或其他錯誤、2 命令列參數錯誤、4 analysis.md 未通過檢查。

#### Scenario: 產生篩選報告

- **WHEN** 使用者執行 `stock-report screen`，篩選基準日為 2026-12-04
- **THEN** 系統產生 `reports/screen_2026-12-04.html` 與 `reports/screen_2026-12-04.facts.json`，印出檔案路徑，結束碼為 0

#### Scenario: render 找不到篩選報告

- **WHEN** 使用者執行 `stock-report screen render --analysis a.md`，但 `reports/` 中沒有篩選報告
- **THEN** 系統提示先執行 `stock-report screen`，結束碼為 1

#### Scenario: 未知選項

- **WHEN** 使用者執行 `stock-report screen --top 20`
- **THEN** 系統顯示用法說明，結束碼為 2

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

### Requirement: 第一段與第二段的資料日期

篩選報告 SHALL 分別標示：

- 本益比全市場資料的資料日期；與篩選基準日不同時，兩個日期並列。
- 一般業綜合損益表的年度與季別，以「最新一期累計數」描述（依 `stock-screener`「一般業綜合損益表的期別」）。各公司的季別不同時，列出各季別的家數。
- 第二段每家候選股的財報最新季度、月營收最新月份、本益比資料日期。
- 第一段的本益比、股價淨值比來自證交所，第二段的歷史百分位來自 FinMind `TaiwanStockPER`；報告 SHALL 註明兩者來源不同，最新值可能略有差異。

#### Scenario: 本益比資料日期落後

- **WHEN** 篩選基準日為 2026-12-04，本益比全市場資料的資料日期為 2026-12-03
- **THEN** 報告並列「篩選基準日 2026-12-04；本益比資料日期 2026-12-03」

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

### Requirement: 篩選 facts.json 的排名與估值代號

facts.json SHALL 對每家評分候選股，以 `s.<代號>.<m>` 列出排名、分數與估值：

| m | 內容 | 單位 |
| --- | --- | --- |
| `rank` | 排名 | 名 |
| `score`、`score_val`、`score_quality`、`score_trend` | 總分、估值、品質、趨勢分數 | 分 |
| `rel_val` | 相對估值：本益比比值與股價淨值比比值中較大者 | 倍 |
| `rel_val_avg` | 本益比比值與股價淨值比比值的平均 | 倍 |
| `per`、`pbr` | 第一段的本益比、股價淨值比 | 倍 |
| `per_median`、`pbr_median` | 比較用的中位數 | 倍 |
| `per_pct_10y`、`pbr_pct_10y` | 近 10 年百分位 | % |

排名為暫定時，`rank` 的 `note` 為「暫定」。缺值的表示方式同 `ai-analysis` 規格「缺值事實的表示」。

#### Scenario: 排名代號

- **WHEN** 1301 排名第 3，本益比近 10 年百分位為 12.50%
- **THEN** `facts["s.1301.rank"].value` 為 3，`facts["s.1301.per_pct_10y"]` 的值為 12.5、單位「%」

#### Scenario: 暫定排名代號

- **WHEN** FinMind 額度用完，1301 排名第 3
- **THEN** `facts["s.1301.rank"].value` 為 3，`note` 為「暫定」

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

### Requirement: AI 理由的數字與用語

篩選的 analysis.md SHALL 遵守以下規則，違反時 render MUST 失敗，並依 `ai-analysis` 規格「render 一次列出所有問題」一次列出全部問題：

- 數字依 `ai-analysis` 規格「數字一律以代號引用」，以 `{{代號}}` 引用篩選的 facts.json，但不適用新聞引用的例外：篩選的 AI 理由不查新聞，出現 `[n]` 引用標記時 render 失敗。
- 無效代號依 `ai-analysis` 規格「無效代號」處理。
- MUST NOT 出現 `ai-analysis` 規格「用語規則」列出的保證性用語。
- MUST NOT 出現買賣建議用語：「買進」「賣出」「加碼」「減碼」「目標價」「進場」「出場」「停損」「停利」。
- MUST NOT 出現「被低估」「低估」；改以比較對象描述，例如「本益比低於產業中位數」。
- 某家公司的段落中，`s.<代號>.*` 的代號 MUST 是該段落的公司；`funnel.*` 不受此限。

#### Scenario: 引用其他公司的數字

- **WHEN** 2330 的段落寫「ROE {{s.2303.roe}}」
- **THEN** render 失敗，錯誤列出「2330 的段落只能引用 2330 的代號：s.2303.roe」

#### Scenario: 買賣建議用語

- **WHEN** 1301 的理由寫「可逢低加碼」
- **THEN** render 失敗，錯誤列出該行與「篩選理由不得出現買賣建議用語：加碼」

#### Scenario: 新聞引用

- **WHEN** 理由寫「法說會表示需求回溫 [1]」
- **THEN** render 失敗，錯誤列出「篩選理由不查新聞，不得使用引用標記」

### Requirement: screen render 只接受篩選報告

`stock-report screen render` SHALL 確認報告的 facts.json `code` 為 `screen`。不是篩選報告時（例如以 `--report` 指定個股報告），render MUST 以結束碼 1 失敗，提示個股報告請改用 `stock-report render <代號>`。

#### Scenario: 指定個股報告

- **WHEN** 使用者執行 `stock-report screen render --analysis a.md --report reports/2330_2026-12-04.html`
- **THEN** render 失敗，結束碼為 1，錯誤指出該報告不是篩選報告，不產生檔案

### Requirement: screen render 合併使用同一份事實

`stock-report screen render` SHALL 依 `ai-analysis` 規格「render 合併使用同一份事實」的規則讀取篩選報告與 facts.json：核對雜湊與 `facts_generated_at`，不重新抓取或重新計算資料，原報告保持不變，免責聲明剛好替換開頭與結尾兩處。

- AI 理由插在前 N 名每家公司的列下方，標示「AI 生成」、模型名稱與產生時間。
- AI 理由引用的數值與篩選基準日不同時，依 `ai-analysis` 規格「AI 段落的資料日期標示」標示。
- screen render MUST NOT 寫入建議紀錄。

#### Scenario: 合併

- **WHEN** 使用者執行 `stock-report screen render --analysis reports/screen_2026-12-04.analysis.md`
- **THEN** 系統產生 `reports/screen_2026-12-04_ai.html`，不發出網路請求，`records/advice.jsonl` 不變

### Requirement: 篩選報告的免責聲明

篩選報告 SHALL 在開頭與結尾顯示免責聲明：

- `stock-report screen` 產生的報告：「本報告依固定公式整理公開資料並排序，排序不代表公司價值或未來報酬，不構成投資建議。」
- `stock-report screen render` 產生的報告：「本報告的排序由程式依固定公式計算，理由由 AI 依公開資料產生，僅供研究參考，不保證正確，不構成投資建議，投資前請自行判斷。若將本報告公開發佈或提供他人，可能涉及《證券投資信託及顧問法》對投資顧問業務的規範，請自行確認。」

#### Scenario: AI 篩選報告

- **WHEN** 開啟 `stock-report screen render` 產生的報告
- **THEN** 開頭與結尾都是含《證券投資信託及顧問法》提醒的免責聲明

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

### Requirement: 資料版本的揭露

篩選報告 SHALL 說明所用的資料是取得當時的版本，不是篩選基準日當時可得的版本：

- 財報與月營收包含取得時已公布的全部期別，可能晚於篩選基準日公布，或已經更正。
- 以過去的快取重新執行時，結果反映快取取得時的資料。
- 附錄的資料來源表 MUST 有「FinMind 第二段資料」一列：取得時間為成功取得的資料集中最早與最晚的取得時間，狀態列出成功的資料集數、其中來自快取的數量，以及無法取得的數量。只有沒有候選股時寫「未請求」。執行摘要不列這一列。

#### Scenario: FinMind 取得時間範圍

- **WHEN** 第二段檢查 80 家，400 個資料集都成功取得，最早在 2026-12-08 21:05、最晚在 2026-12-10 11:30 取得，其中 260 個來自快取
- **THEN** 「FinMind 第二段資料」一列的取得時間為「2026-12-08 21:05 ～ 2026-12-10 11:30」，狀態為「共 400 個資料集，來自快取 260 個」；附錄說明資料為取得當時的版本

#### Scenario: 沒有第二段資料

- **WHEN** 通過初篩 0 家
- **THEN** 「FinMind 第二段資料」一列的狀態為「未請求」

#### Scenario: 有候選股但取得失敗

- **WHEN** 第二段檢查 1 家，5 個資料集都因 FinMind 額度用完而無法取得
- **THEN** 「FinMind 第二段資料」一列沒有取得時間，狀態為「共 0 個資料集，來自快取 0 個；無法取得 5 個」，不寫「未請求」

### Requirement: 漏斗家數勾稽

篩選漏斗的家數 SHALL 符合下列關係，每家公司只歸入一個排除原因或結果：

```
上市公司清單 = 排除金融保險業 + 排除存託憑證 + 篩選範圍
篩選範圍     = 各初篩排除原因的家數合計 + 通過初篩
通過初篩     = 已檢查 + 超過第二段檢查上限 + 未檢查
已檢查       = 各第二段排除原因的家數合計 + 未評分 + 評分
```

任一關係不成立時，`stock-report screen` MUST 以結束碼 1 結束，不產生報告，錯誤訊息列出不成立的關係與兩邊的家數。

#### Scenario: 家數一致

- **WHEN** 上市公司清單 1,098 家，排除金融保險業 31 家、存託憑證 10 家，通過初篩 119 家，已檢查 80 家、超過上限 39 家、未檢查 0 家
- **THEN** 篩選範圍為 1,057 家，四個關係都成立，報告照常產生

#### Scenario: 家數不一致

- **WHEN** 已檢查 80 家，但第二段排除、未評分、評分合計為 79 家
- **THEN** 結束碼為 1，錯誤訊息列出「已檢查 80 家 ≠ 第二段排除、未評分、評分合計 79 家」，不產生報告

### Requirement: 時間的時區

篩選報告、執行摘要與 facts.json 中的時間 SHALL 依 Asia/Taipei 時區：

- 報告的產生時間、資料來源表的取得時間以 Asia/Taipei 顯示到分鐘。
- facts.json 的 `generated_at` 為含 `+08:00` 時差的 ISO 8601 時間。
- 執行時間以其他時區表示時，先換算成 Asia/Taipei，再決定執行當日與顯示的時間。
- 快取的取得時間以其他時區寫入時，讀出後換算成 Asia/Taipei；同一列的取得時間與狀態文字使用同一個時間。

#### Scenario: 以 UTC 表示的執行時間

- **WHEN** 執行時間為 2026-12-06 17:30 UTC
- **THEN** 報告的產生時間為「2026-12-07 01:30」，facts.json 的 `generated_at` 為 `2026-12-07T01:30:00+08:00`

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
