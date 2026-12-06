# Design

## Context

- Repo 目前只有 `README.md`，沒有任何程式碼、套件設定或測試。這是從零開始的專案，動機見 proposal.md 的 Why。
- 需求見 `specs/` 下五個 capability：`market-data`、`technical-indicators`、`chip-metrics`、`fundamental-metrics`、`stock-report`。
- 開發機有 uv（`/opt/homebrew/bin/uv`），但還沒有 Python 3.12 的 uv 安裝。系統內建的 Python 3.9 不得使用。
- 專案限制：
  - 資料來源只能用證交所、櫃買中心公開資料，以及 FinMind 免費方案（帶 `data_id` 的查詢）。
  - 證交所有請求頻率限制。
  - 不給投資建議。
  - 每個數字都要能追溯來源。
  - 測試不連網。

## Goals / Non-Goals

**Goals:**

- 一個指令產生報告；第一次執行在一分鐘內完成，同日重跑不發出網路請求。
- 指標與衍生數值都寫成純函式（輸入 DataFrame，輸出 DataFrame 或數值），能用固定的測試資料完整測試。
- 資料取得、計算、呈現三層分開，以後加上櫃或新指標時不必改動其他層。

**Non-Goals:**

- 不做通用的資料抓取框架或外掛機制。只寫這次用到的資料集。
- 不做非同步或並行抓取。頻率限制下，循序抓取已經夠用，也比較好控制間隔。
- 不追求報告的瀏覽器相容性以外的視覺精緻度。圖表只求清楚。

## Decisions

### 1. 資料來源與各資料集的對應

| 資料集 | 來源 | 費用 | 頻率限制 | 資料更新時間 |
| --- | --- | --- | --- | --- |
| 上市公司基本資料 | 證交所 OpenAPI `https://openapi.twse.com.tw/v1/opendata/t187ap03_L` | 免費 | 證交所未公告具體數值；本專案自訂每次請求間隔 ≥ 3 秒 | 每日更新（確切時間未公告）；本專案快取 1 天 |
| 個股日成交 | 證交所 `https://www.twse.com.tw/rwd/zh/afterTrading/STOCK_DAY?date=YYYYMM01&stockNo=<代號>&response=json`（每次回傳一個月） | 免費 | 同上，間隔 ≥ 3 秒 | 交易日盤後約 14:00 起可查；本專案以 14:30 為本日資料的預定發布時間 |
| 三大法人買賣超 | FinMind `TaiwanStockInstitutionalInvestorsBuySell` | 免費（帶 `data_id`） | 匿名 300 次／小時；帶 token 600 次／小時 | 星期一至五 20:00（FinMind 文件；實際以 API 為準，數值可能在 1–2 個交易日內修正） |
| 融資融券 | FinMind `TaiwanStockMarginPurchaseShortSale` | 免費（帶 `data_id`） | 同上 | 星期一至五 21:00（FinMind 文件） |
| 本益比／淨值比／殖利率 | FinMind `TaiwanStockPER` | 免費（帶 `data_id`） | 同上 | 星期一至五 18:00（FinMind 文件） |
| 月營收 | FinMind `TaiwanStockMonthRevenue` | 免費（帶 `data_id`） | 同上 | FinMind 未公告；公司依法於每月 10 日前公告上月營收。本專案每日 00:00 視為更新點 |
| 股利政策 | FinMind `TaiwanStockDividend` | 免費（帶 `data_id`） | 同上 | FinMind 未公告；依公司公告不定期。本專案每日 00:00 視為更新點 |

FinMind API 端點為 `GET https://api.finmindtrade.com/api/v4/data`，參數有 `dataset`、`data_id`、`start_date`、`end_date`。token 以 `Authorization: Bearer <token>` header 送出，不放進 URL，避免 token 寫進快取鍵或日誌。

**日成交為什麼用證交所，不用 FinMind `TaiwanStockPrice`？**

- 日成交是官方第一手資料，也是報告的核心。
- `STOCK_DAY` 只涵蓋上市股票，剛好符合 MVP 範圍。
- 過去月份的資料不會變動，可永久快取。第一次執行要請求 14 個月份（例如基準日 2026-12-04 時為 2025-11 至 2026-12，加上清單共 15 次，約 45 秒），之後每次通常只需請求當月 1 次。
- 為什麼抓 13 個月：
  - MA240 的最新值與 240 日前高前低需要約 240 個交易日，13 個月約有 260 個交易日。
  - 週 KD 需要至少 9 週起算，13 個月約有 56 週，足以畫出最近 40 週的週 KD。
  - MA240 只列最新值，不畫曲線。若要畫 120 日的 MA240 曲線，需要約 360 個交易日（約 18 個月），因此不採用。
- 其他資料集若改走證交所，需要逐日抓全市場檔（例如 T86、MI_MARGN）：60 個交易日就是 60 次請求，頻率限制下不實際。所以這些資料集用 FinMind 帶 `data_id` 一次取一段期間。

**不做自動備援。** 每個資料集只綁一個來源（見 spec `market-data`「各資料集有固定的來源」）。這樣一來，FinMind 權限不足時，不會意外改去其他管道取得同一份資料，也讓每個數字的來源保持唯一。

### 2. 專案結構

```
pyproject.toml            # requires-python = ">=3.12,<3.13"；[project.scripts] stock-report
.python-version           # 3.12
src/stock_report/
  cli.py                  # argparse，組裝流程、結束碼、執行摘要
  config.py               # 預設路徑、請求間隔下限、FINMIND_TOKEN 讀取
  data/
    models.py             # DatasetResult(status, frame, meta)、DatasetStatus 列舉、SourceMeta
    cache.py              # 檔案快取與有效期判斷
    throttle.py           # 每個主機各自的最小請求間隔
    twse.py               # 上市清單、STOCK_DAY、民國年與數值正規化
    finmind.py            # 五個資料集、錯誤分類
  metrics/
    technical.py          # MA、日／週 KD（含週 K 合成）、MACD、RSI6／12、前高前低、乖離、成交量分布
    chips.py              # 法人分類、買賣超、推估金額、連續天數、融資融券
    fundamentals.py       # 營收成長率、累計年增率、估值區間、股利彙總
  report/
    builder.py            # 把 DatasetResult 與計算結果整理成樣板用的 view model
    charts.py             # 產生內嵌 SVG（K 線、量、KD、MACD、RSI、營收長條）
    templates/report.html.j2
tests/
  fixtures/               # 錄下的證交所與 FinMind 回應 JSON（去除 token），以及手算的指標期望值
  test_*.py
.claude/skills/stock-report/SKILL.md
```

所有路徑都採用 `src/` layout，由 `uv run` 安裝為可編輯套件。

### 3. 相依套件

| 用途 | 套件 | 選擇理由 |
| --- | --- | --- |
| HTTP | `httpx` | 同步 API 簡單；測試時可用 `httpx.MockTransport` 注入假回應，不必連網 |
| 資料表 | `pandas` | 滾動視窗與日期對齊寫起來直接 |
| 樣板 | `jinja2` | 自動跳脫 HTML，樣板與程式分開 |
| 測試 | `pytest` | — |

另外考慮過的做法：

- **用 `requests`。** 需要另外裝 mock 套件，捨棄。
- **用 matplotlib 或 plotly 畫圖。**
  - matplotlib 會產生 PNG，要 base64 內嵌，在 HiDPI 螢幕上模糊。
  - plotly 要載入大型 JS；內嵌約 3 MB，外連則違反 spec「單一自含檔案」。
  - 所以改為手寫 SVG。需要的圖表種類只有 K 線、折線、長條，自己產生 SVG 的程式量可控，也便於測試輸出結構。
- **用 `ta-lib` 或 `pandas-ta` 算指標。** 這些函式庫的起算方式（例如 EMA 的初始值、KD 的初始值）與 spec 規定不一定相同，而且 ta-lib 需要 C 函式庫。指標程式不長，自行實作並以 spec 的公式為準。

### 4. 快取

- 位置：`<cache-dir>/<source>/<dataset>/<key>.json`。
  - 證交所的 key 為代號加月份，例如 `twse/STOCK_DAY/2330_202511.json`。
  - FinMind 的 key 只用代號，例如 `finmind/TaiwanStockPER/2330.json`，不含查詢日期，否則隔天就一定查不到快取。讀取時確認快取的 `start_date` 不晚於這次需要的起始日，涵蓋所需期間才算命中；資料表再依這次的起始日篩選。
- 內容：`{"fetched_at": ISO8601, "params": {...}, "payload": <原始回應>}`。保存原始回應，而不是處理過的資料，這樣正規化邏輯修正後不必重抓。
- 有效期以「取得時間之後是否已經過了該資料集的下一個預定更新時間」判斷：
  - 證交所 `STOCK_DAY`：過去月份，且在該月結束之後才取得的，永久有效。當月的資料，取得時間之後只要經過了某個星期一至五的 14:30，就失效。
  - FinMind 五個資料集：取得時間之後經過了表 1 的更新時間（星期一至五 18:00／20:00／21:00，或每日 00:00）就失效。
  - 上市公司清單：取得時間之後經過了每日 00:00 就失效。
  - 國定假日不另行處理：假日也視為有更新點，最多只是多抓一次。這樣不必維護休市日曆。
- FinMind 查詢的 `end_date` 一律用今天的日期，`start_date` 由報告基準日往回推。為了讓同日重跑能命中快取，`start_date` 以「今天」往回推，不以實際交易日推。
- 只有成功且有資料的回應才寫入快取（見 spec）。寫入時先寫暫存檔再改名，避免中斷時留下半個檔案。
- 快取檔無法解析、形狀不符或取得時間沒有時區時，視為未命中。
- 更新失敗時退回同一個 key 的過期快取，並在 `SourceMeta.stale_reason` 記下本次失敗原因；執行摘要、報告各區塊來源列與附錄標示「使用過期快取」。
  - 證交所：連線失敗、逾時、5xx、403、429、非 JSON、異常 `stat`（例如系統忙碌）、格式異常都會退回。
  - FinMind：只有連線失敗、逾時、5xx 會退回；權限不足與額度用完照實標示，不用舊資料掩蓋。

### 5. 請求節流與重試

- `throttle.py` 為每個主機記錄上次請求時間，送出前 `sleep` 到滿足間隔。
  - 證交所（`www.twse.com.tw`、`openapi.twse.com.tw` 共用一個計時器）：≥ 3 秒，可設定調大。
  - FinMind：0.5 秒，只是為了禮貌，額度限制在每小時層級。
- 重試只針對連線錯誤、逾時與 5xx。最多重試 2 次，等待時間分別為 5 秒與 15 秒，且每次重試都經過節流。
- 4xx、查無資料、權限不足、額度用完都不重試。
- 證交所 `STOCK_DAY` 的 `stat` 不是 `OK` 時：
  - `stat` 含「沒有符合條件的資料」：該月視為沒有成交，例如整月停止交易，或月初第一個交易日盤後之前的當月。依月份快取規則寫入快取（過去月份永久有效，當月到下一個 14:30 失效）。過去月份會在 `SourceMeta.notes` 記下「YYYY-MM 查無成交資料」供報告標註。
  - 其他 `stat`（例如系統忙碌）：退回該月過期快取；沒有快取才視為錯誤。
- HTTP 403、429 與非 JSON 回應都視為可能已被封鎖，本次執行停止後續所有證交所請求。
- 所有交易日的收盤價都是缺值時，視為日成交無法取得。
- 回應內容無法解析（`ValueError`、欄位不符、形狀不對）時：日成交轉成「日成交無法取得」；FinMind 資料集標示「無法取得：資料格式異常」。CLI 最外層再攔一次未預期的例外，以結束碼 1 輸出一行訊息。
- 單次執行的請求數上限：證交所 15 次（1 次清單 + 14 次月份），FinMind 5 次，遠低於 FinMind 免費額度。

### 6. FinMind 錯誤分類

FinMind 文件沒有說明權限不足或額度用完時的狀態碼與訊息格式。分類方式如下：

- 依 HTTP 狀態碼與回應 JSON 的 `msg` 欄位分成四類：成功、權限不足、額度用完、其他錯誤。
- **權限不足（已實測，帶 token 時）**：HTTP 400，`msg` 為 `Your level is register. Please update your user level...`。
  - 匿名請求時，等級文字可能不同，所以判斷規則只比對 `Your level is` 這個前綴。
  - 2026-12-04 以匿名身分實測：HTTP 400，回應 JSON 的 `status` 也是 400，`msg` 為 `Your level is free. Please update your user level. Detail information:https://finmindtrade.com/analysis/#/Sponsor/sponsor`。fixture 為 `tests/fixtures/finmind/error_permission.json`。
- **自營商（2026-12-04 實測）**：`2330` 在 2026-11-02 至 2026-12-03 的三大法人回應中，只有 `Foreign_Investor`、`Foreign_Dealer_Self`、`Investment_Trust`、`Dealer_self`、`Dealer_Hedging` 五種法人別，沒有 `Dealer`。
  - 觸發方式：查詢 `TaiwanStockInstitutionalInvestorsBuySell` 時不帶 `data_id`。
  - 判斷規則：HTTP 400，且 `msg` 含 `Your level is`。
  - 錄 fixture 用的就是這個刻意不帶 `data_id` 的查詢。它只會得到錯誤回應，不會取得資料，所以不違反「只用帶 `data_id` 的查詢」。
- **額度用完（未實測）**：依記憶為 HTTP 402，`msg` 含 `upper limit`。實作時若無法實際觸發，fixture 標為 `synthetic`，在本節註明尚未實測。
- 無法歸類的錯誤一律歸為「其他錯誤」，並保留原始 `msg`，不猜測。
- 額度用完後，`FinMindClient` 設一個旗標，後續請求直接回傳「額度已用完」，不再發出請求。

### 7. 資料模型

每個資料集的取得結果統一為 `DatasetResult`，欄位如下：

- `status`：`OK`、`UNAVAILABLE_PERMISSION`、`UNAVAILABLE_QUOTA`、`UNAVAILABLE_ERROR` 之一。
- `frame`：正規化後的 pandas DataFrame。日期欄為 `datetime.date`，數值欄為 float 或 Int64，缺值為 NA。
- `meta`：來源名稱、涵蓋期間、最新資料日期、取得時間、是否來自快取、原始錯誤訊息。

指標層只吃 `frame`。報告層同時用 `frame` 的計算結果與 `meta` 產生來源標註，這樣「每個數字都有來源」由同一個結構保證，不靠樣板裡手寫。

### 8. 報告呈現

- 樣板在每個區塊的頁尾，固定呈現來源列：
  - 資料集成功時，顯示 `來源：<meta.source>，資料日期：<meta.latest_date>`。
  - 資料集無法取得時，改顯示「無法取得」與原因。
- 推估值統一用一個 Jinja macro 輸出：「數值 + `推估` 標籤」，並在區塊內附上公式。
- 配色用 CSS 變數 `--up: #d32f2f`、`--down: #2e7d32`、`--flat: #555`，數值依正負套 class。
- 禁用詞檢查寫成測試：以 fixture 產生完整報告，去掉免責聲明後掃描禁用詞清單。
- 圖表數量控制：
  - K 線圖只疊 MA5／MA20／MA60／MA120 四條均線，MA240 只列在指標表。
  - RSI 用 6 與 12 兩條，取代 14，與台股看盤軟體常見設定一致。
  - 週 KD 獨立成一張小圖，不與日 KD 疊在一起。
  - 指標表的日指標與週指標分欄呈現。
- 不比價日（`X`）與有註記的交易日（例如 `**` 變更面額），都在 K 線圖上加上標記並列出原因，讓讀者知道該日前後價格不連續。

### 9. Claude skill

`.claude/skills/stock-report/SKILL.md` 只寫執行步驟：

1. 確認 uv 與 Python 3.12。
2. 執行 `uv run stock-report <代號>`。
3. 讀取執行摘要。
4. 如有資料集無法取得，如實轉告使用者。
5. 回報報告路徑。

行為規則以連結引用 `openspec/specs/` 下的規格，不複製內容。

## Risks / Trade-offs

- **證交所改版或回應格式變動。** `STOCK_DAY` 的路徑曾從 `/exchangeReport/` 改為 `/rwd/zh/afterTrading/`。
  → 正規化時驗證欄位名稱；欄位對不上就明確報錯並印出實際欄位，不默默產生錯誤數字。
- **證交所頻率限制的實際門檻未公告，可能被暫時封鎖 IP。**
  → 間隔下限 3 秒、只循序請求、快取過去月份。若收到非 JSON 回應（例如封鎖頁面），視為錯誤並停止後續證交所請求。
- **FinMind 權限不足的回應格式未公告，分類可能失準。**
  → 實測錄成 fixture。無法分類時歸為「其他錯誤」並附原始訊息，至少不會誤報。
- **FinMind 法人資料可能在公布後 1–2 個交易日內修正。**
  → 報告標示資料日期與取得時間。快取在下一個更新時間後失效，會重新取得整段期間，修正會自然反映。
- **價格未還原，除權息日前後的均線與指標會失真。** MA120、MA240 一定會跨過除權息，受影響最大；高殖利率股的偏離可達數個百分點。
  → 依 spec 註記，並在 K 線圖上標出不比價日。還原股價屬於 FinMind 免費資料，但為了避免日成交出現兩個來源，MVP 不採用，留待後續變更評估。
- **不比價日沒有可靠的參考價。** 證交所 `STOCK_DAY` 在不比價日只給 `X`，沒有當日參考價。
  → 該日漲跌與漲跌幅設為缺值。不另外向其他資料集取得參考價，避免同一數字出現兩個來源。
- **指標數值與看盤軟體略有差異。** KD 以 50 起算、EMA 以簡單平均起算等規則，各軟體不一定相同。
  → 以規格為準。整合驗證時人工比對外部數值，確認量級與方向一致即可（見 tasks 第 10 組）。
- **把國定假日也當作更新點。** 假日會多一次不必要的請求。
  → 每次最多多 1 次證交所請求加 5 次 FinMind 請求，可接受。
- **報告基準日與 FinMind 資料日期不一致。** 例如 18:00 前執行時，法人資料只到前一交易日。
  → 每個區塊各自標示資料日期，不假設一致。推估金額以法人資料的日期對應同日收盤價。

## Migration Plan

新專案，沒有遷移問題。`.gitignore` 加入 `.cache/`、`reports/`、`.venv/`。回滾只需移除新增的檔案。

## Open Questions

- 證交所 OpenAPI `t187ap03_L` 的確切更新時間未公告。目前以每日失效處理，查證後只需調整快取規則，不影響規格。
- FinMind `TaiwanStockPER` 的 18:00 更新時間來自文件摘要，實作時再以文件原文確認。只影響快取失效時間。
