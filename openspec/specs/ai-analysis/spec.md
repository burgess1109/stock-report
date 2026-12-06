# ai-analysis Specification

## Purpose

讓 AI 依 Python 計算的事實寫出短期分析與長期建議。規範 facts.json 契約、analysis.md 格式、以代號引用數字、失效條件與用語規則、新聞來源、render 的檢查與合併，以及 AI 段落的標示與免責聲明，確保 AI 不會寫錯或捏造數字，且每個判斷都有依據。

## Requirements

### Requirement: 輸出 facts.json

`stock-report <代號>` 產生報告時，系統 SHALL 在報告旁輸出同名的 facts.json，例如 `reports/2408_2026-12-04.facts.json`。內容包含：

- `schema_version`：目前為 `1`
- `code`、`name`、`base_date`、`generated_at`
- `report`：報告檔名
- `facts`：以代號為鍵的物件

每個代號的值為 `{"value", "unit", "date", "source", "note"}`。報告 HTML SHALL 記錄同一份 facts.json 的 SHA-256 雜湊，供 render 核對。

#### Scenario: 產生 facts.json

- **WHEN** 使用者執行 `stock-report 2408`，報告基準日為 2026-12-04
- **THEN** 系統產生 `reports/2408_2026-12-04.html` 與 `reports/2408_2026-12-04.facts.json`，後者的 `facts["ma.20"]` 含數值、單位「元」、資料日期與來源「臺灣證券交易所 STOCK_DAY」

### Requirement: 缺值事實的表示

報告中為缺值、無法取得或不適用的數值，facts.json SHALL 仍列出該代號：

- `value` 為 `null`
- `note` 寫明原因，例如「資料不足 240 個交易日」「無法取得：FinMind 方案權限不足」「不適用（金融保險業財報結構不同）」

代號清單不因資料缺漏而改變。

#### Scenario: 不適用的事實

- **WHEN** 報告對象為 2881（金融保險業）
- **THEN** `facts["fin.ttm.gross_margin"]` 的 `value` 為 `null`，`note` 為「不適用（金融保險業財報結構不同）」

### Requirement: 價格與技術面代號

facts.json SHALL 包含以下代號：

| 代號 | 內容 |
| --- | --- |
| `price.close`、`price.change`、`price.change_pct`、`price.volume_lots` | 基準日收盤、漲跌、漲跌幅、成交量（張） |
| `ma.<n>`、`bias.ma<n>`，n = 5、20、60、120、240 | 均線與乖離 |
| `kd.daily.k`、`kd.daily.d`、`kd.weekly.k`、`kd.weekly.d` | 日、週 KD |
| `macd.dif`、`macd.dea`、`macd.osc`、`rsi.6`、`rsi.12` | MACD、RSI |
| `high.<n>`、`low.<n>`、`high.<n>.date`、`low.<n>.date`，n = 20、60、240 | 前高前低 |
| `vp.<i>.low`、`vp.<i>.high`、`vp.<i>.lots`，i = 1、2、3 | 近 120 日成交量集中區間（依成交量排名） |

#### Scenario: 成交量集中區間

- **WHEN** 近 120 日成交量最大的區間為 2,373.00～2,404.00
- **THEN** `facts["vp.1.low"].value` 為 2373.0，`facts["vp.1.high"].value` 為 2404.0

### Requirement: 籌碼面代號

facts.json SHALL 包含以下代號：

| 代號 | 內容 |
| --- | --- |
| `inst.<g>.<n>d`，g = foreign、trust、dealer、total，n = 5、20、60 | 法人累計買賣超（張） |
| `inst.<g>.streak`，g = foreign、trust、dealer | 連續買賣超天數：正為連買、負為連賣 |
| `margin.balance`、`margin.change_5d`、`margin.change_20d`、`margin.usage`、`short.ratio` | 融資融券 |
| `foreign.ratio`、`foreign.ratio_est` | 外資持股比例：來源值、推估值 |
| `sbl.lots`、`sbl.change_5d`、`sbl.change_20d`、`sbl.share_est`、`sbl.vs_short` | 借券賣出 |

#### Scenario: 法人連續天數

- **WHEN** 投信為連賣 4 日
- **THEN** `facts["inst.trust.streak"].value` 為 −4

### Requirement: 基本面與評價代號

facts.json SHALL 包含以下代號：

| 代號 | 內容 |
| --- | --- |
| `revenue.latest`、`revenue.mom`、`revenue.yoy`、`revenue.ytd_yoy`、`revenue.ttm_yoy` | 月營收 |
| `fin.ttm.<m>`，m = gross_margin、operating_margin、net_margin、roe、roa、ocf、capex、fcf、ocf_to_ni | 近 4 季財務數值 |
| `fin.debt_ratio`、`fin.current_ratio`、`fin.cash_to_assets` | 最新季末財務結構 |
| `val.<v>`，v = per、pbr、yield | 最新估值 |
| `val.<v>.<s>_<w>`，s = min、median、max、pct，w = 3y、10y | 估值區間與百分位 |
| `div.latest.year`、`div.latest.cash`、`div.latest.stock` | 最近一個年度的股利 |

#### Scenario: 估值百分位

- **WHEN** 本益比近 10 年歷史百分位為 36.85%
- **THEN** `facts["val.per.pct_10y"].value` 為 36.85，單位為「%」

### Requirement: 市場對照代號

facts.json SHALL 包含以下代號：

| 代號 | 內容 |
| --- | --- |
| `mkt.<s>.<n>d`，s = stock、market、sector、vs_market、vs_sector，n = 5、20、60、120 | 區間漲跌幅與相對差距 |
| `peer.<code>.<m>`，m = market_cap、gross_margin、operating_margin、roe、per、pbr、revenue_yoy | 本股與同業的比較項目 |

`peer.<code>` 包含本股與報告中列出的同業。

#### Scenario: 同業本益比

- **WHEN** 2408 報告的同業包含 2330，其本益比為 23.00
- **THEN** `facts["peer.2330.per"].value` 為 23.0

### Requirement: analysis.md 的段落格式

analysis.md SHALL 以 YAML front matter 開頭，含 `model`（AI 模型名稱）、`generated_at`（ISO 8601 時間），以及 `facts_generated_at`（照抄所依據 facts.json 的 `generated_at`）。之後依序包含以下標題，順序與名稱固定：

- `## 短期分析`：`### 方向`、`### 依據`、`### 關鍵價位`、`### 失效條件`、`### 適用期間`、`### 近期事件`
- `## 長期建議`：`### 方向`、`### 體質評估`、`### 評價位置`、`### 產業方向`、`### 長期風險`、`### 建議`、`### 失效條件`、`### 適用期間`
- `## 新聞與事件`

缺少或多出標題時，render MUST 失敗。

#### Scenario: 缺少失效條件

- **WHEN** analysis.md 的短期分析沒有 `### 失效條件`
- **THEN** render 失敗，錯誤列出「短期分析缺少段落：失效條件」

### Requirement: 數字一律以代號引用

analysis.md 中的數字 SHALL 以 `{{代號}}` 引用 facts.json，render 以實際值與單位替換。資料日期的標示方式見「AI 段落的資料日期標示」。

除了下列四種例外，正文出現阿拉伯數字時 render MUST 失敗：

- 日期：`YYYY-MM-DD`、`YYYY Q1`～`Q4`
- 期間長度：例如「20 日」「5 個交易日」「3 個月」「10 年」
- 英數名稱：例如 `MA20`、`RSI6`、`DDR5`。財務指標縮寫（EPS、ROE、ROA、PER、PBR）直接接數字，或名稱後接單位（元、%、張、倍、億、萬、百分點）時不算名稱
- 帶新聞引用標記 `[n]` 的同一行

#### Scenario: 數字黏在英文縮寫後

- **WHEN** analysis.md 寫「EPS30 元的水準」
- **THEN** render 失敗：EPS 接數字且後接單位，不算英數名稱；「DDR5 需求回溫」則不受影響

#### Scenario: 引用代號

- **WHEN** analysis.md 寫「收盤站上月線 `{{ma.20}}`」，`ma.20` 為 2222.25
- **THEN** 合併後的報告顯示「收盤站上月線 2,222.25 元」，數值旁不標日期；區塊開頭註明報告基準日 2026-12-04

#### Scenario: 資料日期不同的數值

- **WHEN** analysis.md 引用 `{{fin.ttm.roe}}`，其資料日期為 2026-09-30，報告基準日為 2026-12-04
- **THEN** 數值旁不標示「（2026-09-30）」；數值以虛線底線標示，日期列在區塊開頭，並顯示在滑鼠提示中

#### Scenario: 直接寫數字

- **WHEN** analysis.md 寫「月線約 2222 元」
- **THEN** render 失敗，錯誤列出該行與「數字必須以代號引用」

#### Scenario: 新聞中的數字

- **WHEN** analysis.md 寫「法說會公布第四季毛利率指引 70% [2]」，且新聞與事件段落有第 2 則新聞
- **THEN** render 接受這一行

### Requirement: AI 段落的資料日期標示

render 代入的數值旁不標示資料日期。每個 AI 區塊開頭 SHALL 以一段說明交代資料日期：

- 報告基準日：資料日期與報告基準日相同的數值，均為該日的資料。
- 其他資料日期：該區塊引用的數值中，資料日期與報告基準日不同者，依資料類別分組列出日期，每個日期只列一次。區塊沒有這類數值時不列。

資料日期與報告基準日不同的數值 SHALL 以虛線底線標示。滑鼠移到任何數值上，提示 SHALL 顯示代號、來源與資料日期。

#### Scenario: 同一日期只列一次

- **WHEN** 長期建議引用 `{{fin.ttm.roe}}` 與 `{{fin.ttm.gross_margin}}`，資料日期都是 2026-09-30，另引用 `{{revenue.yoy}}`，資料日期為 2026-10，報告基準日為 2026-12-04
- **THEN** 兩個財報數值與營收數值旁都不標日期，且以虛線底線標示；長期建議區塊開頭列出「近 4 季財報為 2026-09-30；月營收為 2026-10」，2026-09-30 只出現一次；滑鼠移到 ROE 上顯示資料日期 2026-09-30

#### Scenario: 區塊沒有其他資料日期

- **WHEN** 短期分析只引用資料日期為報告基準日的數值
- **THEN** 短期分析區塊開頭只說明報告基準日，不列其他資料日期

### Requirement: 新聞數字不得取代事實

facts.json 已涵蓋的資料類別，AI MUST 以代號引用，MUST NOT 改用新聞中的數字。這些類別包括股價、技術指標、法人、融資融券、借券、月營收、財報比率、估值、市值。新聞只用於 facts.json 沒有的內容，例如財測指引、產品與產能、產業報價、政策。

render SHALL 檢查短期分析、長期建議中帶新聞引用 `[n]` 的每一行：同一行同時出現上述類別的關鍵詞與阿拉伯數字時判定違規。

- **營運類關鍵詞**（營收、毛利率、營業利益率、淨利率、ROE、ROA、負債比率）：同一行含前瞻用語（「指引」「財測」「預估」「預期」「展望」）時豁免，因為公司的財測指引是 facts.json 沒有的內容。
- **市場類關鍵詞**（股價、收盤、均線、技術指標、本益比、股價淨值比、殖利率、市值、法人、融資融券、借券）：一律不豁免。預期的價格或評價就是價格預測，只能依「用語規則」以情境搭配估值代號呈現。

#### Scenario: 用新聞的營收數字

- **WHEN** analysis.md 寫「11 月營收年增 365% [3]」，而 facts.json 有 `revenue.yoy`
- **THEN** render 失敗，錯誤列出該行與「facts.json 已有此類資料，請改用代號，例如 revenue.yoy」

#### Scenario: 法說會的財測指引

- **WHEN** analysis.md 寫「法說會公布第四季毛利率指引 70% [2]」
- **THEN** render 接受，因為「指引」是前瞻內容，facts.json 沒有

#### Scenario: 用前瞻用語包裝價格預測

- **WHEN** analysis.md 寫「預期股價 1500 元 [1]」
- **THEN** render 失敗：股價屬於市場類關鍵詞，不因前瞻用語豁免

#### Scenario: 新聞中與事實無關的數字

- **WHEN** analysis.md 寫「新廠月產能 4 萬片 [1]」
- **THEN** render 接受

### Requirement: 無效代號

analysis.md 引用了 facts.json 中不存在的代號時，render MUST 失敗，並列出所有無效代號。引用的代號存在但 `value` 為 `null` 時，render SHALL 接受，並顯示「—（原因）」。

#### Scenario: 不存在的代號

- **WHEN** analysis.md 引用 `{{ma.30}}`
- **THEN** render 失敗，錯誤列出「無效代號：ma.30」

#### Scenario: 缺值代號

- **WHEN** analysis.md 引用 `{{ma.240}}`，其 `value` 為 `null`，`note` 為「資料不足 240 個交易日」
- **THEN** 報告顯示「—（資料不足 240 個交易日）」

### Requirement: 方向與失效條件的格式

- **方向**：段落內容 SHALL 只有一個允許值：短期為「偏多」「偏空」「盤整觀察」，長期為「偏多」「中性」「偏空」。
- **失效條件**：段落 SHALL 以條列寫出至少一條，每條為「收盤跌破 `{{代號}}`」或「收盤站上 `{{代號}}`」，其後可加說明。代號 MUST 是價位代號（`price.close`、`ma.<n>`、`high.<n>`、`low.<n>`、`vp.<i>.low`、`vp.<i>.high`），且 `value` 不得為 `null`。
- **適用期間**：段落 SHALL 為「N 個交易日」（短期）或「N 個月」（長期），N 為正整數。

不符合格式時，render MUST 失敗。

#### Scenario: 失效條件格式

- **WHEN** 短期失效條件寫「- 收盤跌破 `{{ma.20}}`，代表月線失守」
- **THEN** render 接受，並記錄條件為「收盤跌破 ma.20」

#### Scenario: 失效條件引用沒有數值的價位

- **WHEN** 失效條件為「- 收盤跌破 `{{ma.240}}`」，但 `ma.240` 因資料不足為 `null`
- **THEN** render 失敗，錯誤列出「失效條件引用的 ma.240 沒有數值（資料不足 240 個交易日）」

#### Scenario: 沒有失效條件的建議

- **WHEN** 長期失效條件段落是空的
- **THEN** render 失敗，錯誤列出「長期建議缺少失效條件」

### Requirement: 長期建議資料不足

長期建議依賴的財報、估值或同業資料不足時，`## 長期建議` 下 SHALL 可以只寫一行「資料不足，無法評估：<原因>」，不含其他子段落。這時 render 接受，且不產生長期建議紀錄。

#### Scenario: 新上市公司

- **WHEN** 長期建議段落為「資料不足，無法評估：財報不足 4 季」
- **THEN** render 成功，報告的長期建議區塊顯示該行，建議紀錄只有短期一筆

### Requirement: 用語規則

AI 段落 SHALL 遵守以下規則，違反時 render MUST 失敗：

| 類別 | 規則 |
| --- | --- |
| 支撐、壓力、賣壓、套牢區 | 同一句 SHALL 引用價位代號（`ma.*`、`high.*`、`low.*`、`vp.*`），並寫出方法，例如「月線」「近 120 日成交量集中區間」 |
| 目標價 | 只能以情境呈現，同一句 SHALL 引用估值代號（`val.*`）說明推算方式 |
| 保證性用語 | MUST NOT 出現：「必漲」「必跌」「穩賺」「穩賠」「保證」「一定會」「零風險」「包賺」 |

#### Scenario: 支撐沒有依據

- **WHEN** analysis.md 寫「下方有強力支撐」，同一句沒有引用價位代號
- **THEN** render 失敗，錯誤列出該句與「支撐、壓力必須引用價位代號並寫出方法」

#### Scenario: 保證性用語

- **WHEN** analysis.md 出現「這檔一定會漲」
- **THEN** render 失敗，錯誤列出「禁止的保證性用語：一定會」

### Requirement: 新聞來源格式

`## 新聞與事件` 段落的每則新聞 SHALL 為一行：

```
[n] 標題｜來源網站｜網址｜YYYY-MM-DD｜摘要
```

- 網址 MUST 以 `http://` 或 `https://` 開頭。
- 正文中的 `[n]` MUST 對應到存在的新聞編號。
- 新聞編號 MUST 不重複。
- 新聞日期與 facts.json 的資料日期不一致時，以 facts.json 為準，並在摘要中註明。

缺欄位、網址格式錯誤或引用不存在的編號時，render MUST 失敗。

#### Scenario: 缺網址

- **WHEN** 第 1 則新聞只有標題、來源網站與日期
- **THEN** render 失敗，錯誤列出「新聞 [1] 缺少網址」

#### Scenario: 引用不存在的新聞

- **WHEN** 正文寫「營收創新高 [5]」，但只有 3 則新聞
- **THEN** render 失敗，錯誤列出「引用不存在的新聞：[5]」

### Requirement: render 一次列出所有問題

render 檢查 analysis.md 時 SHALL 執行全部檢查，一次列出所有問題，每項附行號，並以結束碼 4 結束，不產生報告。全部通過時才合併。

#### Scenario: 多個問題

- **WHEN** analysis.md 同時有無效代號與保證性用語
- **THEN** 錯誤輸出同時列出兩項，各附行號，結束碼為 4

### Requirement: render 合併使用同一份事實

render SHALL 讀取 `stock-report <代號>` 產生的報告 HTML 與 facts.json，檢查報告記錄的 facts.json 雜湊與檔案一致，再把 AI 段落插入報告，輸出為新檔案，預設 `reports/<代號>_<報告基準日>_ai.html`。

- render MUST NOT 重新抓取或重新計算資料。
- 原本的報告保持不變。
- 雜湊不一致時，render MUST 失敗，提示重新執行 `stock-report <代號>`。
- analysis.md 的 `facts_generated_at` 與 facts.json 的 `generated_at` 不一致時，render MUST 失敗，提示分析是依另一份 facts.json 寫的，需依目前的 facts.json 重寫。
- 免責聲明 MUST 剛好替換開頭與結尾兩處，否則 render 失敗。

#### Scenario: 合併

- **WHEN** 使用者執行 `stock-report render 2408 --analysis analysis.md`
- **THEN** 系統讀取最新的 `reports/2408_<基準日>.html` 與 facts.json，產生 `reports/2408_<基準日>_ai.html`，且不發出任何網路請求

#### Scenario: 分析依據的是另一份 facts.json

- **WHEN** analysis.md 依 12-04 的 facts.json 寫成，之後重新執行 `stock-report 2330` 產生了 12-05 的報告
- **THEN** render 失敗，錯誤指出 `facts_generated_at` 與目前的 facts.json 不一致

#### Scenario: facts.json 被改過

- **WHEN** facts.json 在產生報告後被修改
- **THEN** render 失敗，錯誤提示「facts.json 與報告不一致，請重新執行 stock-report 2408」

### Requirement: AI 段落的標示與免責聲明

render 產生的報告 SHALL 符合以下規定：

- AI 短期分析、AI 長期建議、新聞與事件三個區塊，都標示「AI 生成」，並列出 front matter 中的模型名稱與產生時間。
- 開頭與結尾的免責聲明改為：「本報告的分析與建議由 AI 依公開資料產生，僅供研究參考，不保證正確，投資前請自行判斷。若將含買賣建議的內容公開發佈或提供他人，可能涉及《證券投資信託及顧問法》對投資顧問業務的規範，請自行確認。」

#### Scenario: 標示

- **WHEN** 開啟 render 產生的報告
- **THEN** 三個 AI 區塊都有「AI 生成」標示、模型名稱與產生時間，開頭與結尾都是新的免責聲明
