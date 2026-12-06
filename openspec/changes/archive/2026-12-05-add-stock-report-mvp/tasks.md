# Tasks

## 1. 專案骨架

- [x] 1.1 安裝 Python 3.12：執行 `uv python install 3.12`，並新增 `.python-version`（內容 `3.12`）。驗證：`uv run python --version` 輸出 `Python 3.12.x`。
- [x] 1.2 建立 `pyproject.toml`：
  - `requires-python = ">=3.12,<3.13"`
  - 相依套件 `httpx`、`pandas`、`jinja2`
  - dev 相依 `pytest`
  - `[project.scripts] stock-report = "stock_report.cli:main"`
  - `src/` layout

  然後執行 `uv sync`。驗證：`uv run stock-report --help` 可執行，且 `uv.lock` 已產生。
- [x] 1.3 依 design 第 2 節建立 `src/stock_report/` 與 `tests/` 目錄骨架。`tests/conftest.py` 加入一個 autouse fixture，攔截任何真實網路連線。驗證：`uv run pytest` 全部通過，其中 `tests/test_no_network.py` 用 `pytest.raises` 確認真實網路請求會被攔下。
- [x] 1.4 新增 `.gitignore`，加入 `.cache/`、`reports/`、`.venv/`、`__pycache__/`。驗證：`git status` 不會列出這些目錄。

## 2. 資料取得基礎（market-data）

- [x] 2.1 實作 `data/models.py`：`DatasetResult`、`DatasetStatus`（`OK`、`UNAVAILABLE_PERMISSION`、`UNAVAILABLE_QUOTA`、`UNAVAILABLE_ERROR`）、`SourceMeta`（來源、涵蓋期間、最新資料日期、取得時間、是否來自快取、原始錯誤訊息）。驗證：`uv run pytest tests/test_models.py`。
- [x] 2.2 實作 `data/throttle.py`：
  - 每個主機各自計算請求間隔。
  - 證交所兩個主機共用一個計時器，下限 3 秒；設定值低於下限時套用下限並輸出警告。
  - 時鐘與 sleep 可注入。

  驗證：`uv run pytest tests/test_throttle.py`，用假時鐘確認連續請求間隔 ≥ 3 秒、設定 1 秒會套用 3 秒並產生警告。
- [x] 2.3 實作 `data/cache.py`：
  - 依 design 第 4 節的路徑與內容格式讀寫快取，先寫暫存檔再改名。
  - 有效期判斷：過去月份永久有效；其餘依每個資料集的更新時間（星期一至五 14:30／18:00／20:00／21:00、每日 00:00）。
  - 只有成功的回應才寫入。

  驗證：`uv run pytest tests/test_cache.py`，涵蓋：
  - 過去月份永久有效
  - 當月在 14:30 前取得、14:30 後失效
  - 同一時段內重跑命中快取
  - 失敗的回應不寫入
  - 快取檔中沒有 token

## 3. 證交所資料（market-data）

- [x] 3.1 撰寫 `scripts/record_fixtures.py`，一次性向證交所取得錄製用的資料，並遵守 3 秒間隔：
  - 上市公司清單
  - `2330` 的 2 個月份 `STOCK_DAY`
  - 一個含不比價日（`X`）的月份，例如 `2408` 的 2026 年 7 月
  - 若能找到，一個註記欄不為空的月份（例如 `**` 變更面額）；找不到時改用手寫 fixture，並在檔名註明 `synthetic`
  - 一個 `stat` 不為 `OK` 的回應

  執行後把結果存到 `tests/fixtures/twse/`。驗證：fixture 檔案存在，且內容為合法 JSON。
- [x] 3.2 實作 `data/twse.py` 的民國年轉換與數值正規化：
  - 千分位逗號
  - `--`／`---`／空字串視為缺值
  - 漲跌欄位以 `X` 開頭時，漲跌設為缺值，並把該日標記為不比價日
  - 註記欄位保留原文，不為空時把該日標記為有註記
  - 格式錯誤的日期要報錯，錯誤訊息包含原始字串

  驗證：`uv run pytest tests/test_twse_normalize.py`，涵蓋 spec 中「民國年日期轉成西元」與「數值正規化」的所有情境。
- [x] 3.3 實作上市公司清單查詢與代號驗證，取得公司簡稱與產業別；代號不在清單中時拋出「不支援的代號」錯誤。驗證：`uv run pytest tests/test_twse_listing.py`，用 fixture 確認 `2330` 通過，而上櫃代號、ETF 代號與不存在的代號都被拒絕，且不會發出個股資料請求。
- [x] 3.4 實作 `STOCK_DAY` 月份抓取，涵蓋基準日前 13 個日曆月：
  - 欄位名稱驗證：欄位對不上時報錯，並列出實際欄位。
  - 當月 `stat` 不為 `OK` 時視為尚無資料；其他月份則為錯誤。
  - 重試：只對連線錯誤、逾時、5xx 重試 2 次，每次重試都經過節流。
  - 回應不是 JSON 時，停止後續所有證交所請求。

  驗證：`uv run pytest tests/test_twse_stock_day.py`，用 `httpx.MockTransport` 確認：
  - 請求的月份範圍正確
  - 第二次執行過去月份走快取
  - 重試次數正確
  - 最後仍失敗時拋出「日成交無法取得」錯誤

## 4. FinMind 資料（market-data）

- [x] 4.1 擴充 `scripts/record_fixtures.py`，錄製以下 FinMind 回應，存到 `tests/fixtures/finmind/`：
  - 五個資料集各一份 `2330` 的成功回應
  - 一份權限不足的實際回應：查詢 `TaiwanStockInstitutionalInvestorsBuySell` 時不帶 `data_id`。預期為 HTTP 400，`msg` 以 `Your level is` 開頭。實際的等級文字依是否帶 token 而不同，錄製時一併記下
  - 一份額度用完的回應：若無法取得實際回應，依 design 第 6 節的格式手寫，並在檔名註明 `synthetic`

  同時要：
  - 檢查三大法人的回應中，`Dealer` 是否與 `Dealer_self`、`Dealer_Hedging` 同日出現。
  - 把觀察到的狀態碼、`msg` 與 `Dealer` 的情況更新到 design 第 6 節。

  驗證：fixture 存在，且 design.md 已更新。
- [x] 4.2 實作 `data/finmind.py` 的查詢與錯誤分類：
  - 必帶 `data_id`、`start_date`、`end_date`。
  - token 只放在 `Authorization` header。
  - 回應分類為成功、權限不足、額度用完、其他錯誤，並保留原始 `msg`。
  - 額度用完後不再發出請求。
  - 未設定 `FINMIND_TOKEN` 時提示目前使用匿名額度。

  驗證：`uv run pytest tests/test_finmind_client.py`，涵蓋 spec 中：
  - 「FinMind 權限不足時如實回報」：不向其他來源請求
  - 「FinMind 額度用完時停止請求」
  - 「FinMind token 為選用」

  以上各情境都要測到。
- [x] 4.3 實作五個資料集的抓取與正規化，取得期間依 spec「各資料集的取得期間」：
  - 三大法人、融資融券：120 日
  - 本益比／淨值比／殖利率：3 年
  - 月營收：36 個月
  - 股利政策：10 年

  每個資料集都要附上 `SourceMeta`。驗證：`uv run pytest tests/test_finmind_datasets.py`，用 fixture 確認欄位型別、日期範圍與中繼資料內容。

## 5. 技術指標（technical-indicators）

- [x] 5.1 準備 `tests/fixtures/prices_sample.csv`：約 260 個交易日，足以算出 MA240。資料中包含：
  - 一個無成交日
  - 一個不比價日（`X`）
  - 一個有註記的交易日
  - 一段 9 日價格完全不動的區間
  - 一個只有 3 個交易日的週

  另附 `tests/fixtures/expected_indicators.csv`，內容為用試算表依 spec 公式獨立算出的期望值。驗證：檔案存在，且 fixture 目錄的 `README.md` 說明期望值的計算來源。
- [x] 5.2 在 `metrics/technical.py` 實作以下項目：
  - 排除無成交日
  - 漲跌幅：不比價日的漲跌與漲跌幅為缺值，並註明「不比價」
  - MA5／MA20／MA60／MA120／MA240

  驗證：`uv run pytest tests/test_technical.py -k "ma or change"`，確認以下各點：
  - 與期望值的差距小於 1e-6
  - 資料不足時為缺值
  - 涵蓋 spec 的「不比價日」情境：不顯示 0.00%
- [x] 5.3 實作日 KD(9,3,3)：K 與 D 以 50 起算，H9 = L9 時 RSV 為 50。驗證：`uv run pytest tests/test_technical.py -k daily_kd`，涵蓋 spec 的「KD 起算」（60.00／53.33）與「區間無波動」情境。
- [x] 5.4 實作週 K 合成（星期一至星期日為一週，執行時間未到該週星期五 14:30 時標示本週未完成，執行時間可注入）與週 KD(9,3,3)，KD 計算沿用 5.3 的函式。驗證：`uv run pytest tests/test_technical.py -k weekly`，涵蓋 spec 的「合成週 K」「本週未完成」「星期五休市後執行」「週 KD 起算」情境。
- [x] 5.5 實作 MACD(12,26,9)，EMA 以前 n 個值的簡單平均起算。驗證：`uv run pytest tests/test_technical.py -k macd`，確認在 40 日序列中，EMA_12 從第 12 日起有值，DIF 從第 26 日起有值，DEA 從第 34 日起有值，且數值與期望值一致。
- [x] 5.6 實作 RSI6 與 RSI12，採 Wilder 平滑，天數為參數。驗證：`uv run pytest tests/test_technical.py -k rsi`，確認：
  - RSI6 從第 7 日起有值，RSI12 從第 13 日起有值
  - 7 個收盤價中後 6 個都比前一個高時，RSI6 為 100.00
  - AU 與 AD 都為 0 時為 50
- [x] 5.7 實作 20／60／240 日前高前低（同值取最近日期，天數不足時標註實際天數），以及 MA5 至 MA240 的乖離。驗證：`uv run pytest tests/test_technical.py -k "high_low or bias"`。
- [x] 5.8 實作 120 日成交量分布：分成 20 個等寬區間，依重疊長度按比例分配，一字線全數歸入所在區間，並輸出前 3 大區間。驗證：`uv run pytest tests/test_technical.py -k volume_profile`，涵蓋 spec 的「單日分配」與「一字線」情境，並確認各區間合計等於總成交量。

## 6. 籌碼面數值（chip-metrics）

- [x] 6.1 在 `metrics/chips.py` 實作以下項目：
  - 三大法人分類：同日有拆分項時忽略 `Dealer`
  - 買賣超張數
  - 未分類法人別的揭露

  驗證：`uv run pytest tests/test_chips.py -k "classify or lots"`，涵蓋 spec 的「自營商不重複計算」「只有總數」「外資合併」「未知法人別」「換算張數」情境。
- [x] 6.2 實作以下項目：
  - 推估金額（依日期對齊同日收盤價，收盤價缺值時推估金額為缺值）
  - 5／20／60 日累計：先加總股數，再換算成張並四捨五入
  - 連續買賣超天數

  驗證：`uv run pytest tests/test_chips.py -k "amount or cumulative or streak"`，涵蓋 spec 的「推估金額」「5 日累計」「先加總再四捨五入」「連買」「遇到零中斷」情境。
- [x] 6.3 實作以下項目：
  - 融資融券增減：一律用今日餘額相減，不使用前日餘額欄位
  - 5／20 日餘額變化
  - 融資使用率
  - 券資比

  驗證：`uv run pytest tests/test_chips.py -k margin`，涵蓋 spec 的「融資增減」「增減加總一致」「券資比」「無融資餘額」情境。

## 7. 基本面數值（fundamental-metrics）

- [x] 7.1 在 `metrics/fundamentals.py` 實作以下項目：
  - 以 `revenue_year` 與 `revenue_month` 歸類營收
  - 月增率、年增率
  - 今年累計年增率、近 12 個月年增率：月份有缺漏時為缺值
  - 近 24 個月表格

  驗證：`uv run pytest tests/test_fundamentals.py -k revenue`，涵蓋 spec 中所有月營收相關情境。
- [x] 7.2 實作本益比、股價淨值比、殖利率的最新值，以及近 3 年的最小值、最大值、中位數與百分位；排除本益比為 0 的交易日，並記錄排除天數。驗證：`uv run pytest tests/test_fundamentals.py -k valuation`，涵蓋 spec 的「百分位」（75.00%）與「虧損期間」情境。
- [x] 7.3 實作歷年股利彙總：同年度多次配發合併、民國年轉西元，並列出各次的除權息交易日；只保留最近 10 個年度，年度內全為 0 時也不省略。驗證：`uv run pytest tests/test_fundamentals.py -k dividend`，涵蓋 spec 的「季配息合併」與「未配發」情境。

## 8. 報告產生（stock-report）

- [x] 8.1 實作 `report/charts.py`，產生以下 SVG：
  - K 線：紅漲綠跌，不比價日與有註記的日子加上標記，並疊上 MA5／MA20／MA60／MA120（MA240 不畫曲線）
  - 成交量
  - 日 KD、MACD、RSI6／RSI12
  - 最近 40 週的週 KD
  - 營收長條

  驗證：`uv run pytest tests/test_charts.py`，解析 SVG 確認以下各點：
  - K 線數量正確，上漲 K 棒用 `--up` 顏色
  - 均線只有 4 條
  - 不比價日與有註記的日子都有標記
- [x] 8.2 實作 `report/builder.py` 與 `templates/report.html.j2`：
  - 依 spec 的 10 個區塊與順序排列。
  - 每個區塊有來源與資料日期列。
  - 推估值用 macro 加上「推估」標示並附公式。
  - 缺值顯示「—」並附原因。
  - 資料集無法取得時，區塊顯示原因與原始訊息。
  - 開頭與結尾有免責聲明。
  - 附錄列出所有公式與參數。

  驗證：`uv run pytest tests/test_report.py`，用 fixture 產生報告後檢查：
  - 10 個區塊的順序
  - 每個區塊都有來源列
  - 推估標示
  - 權限不足的區塊呈現
- [x] 8.3 新增報告的合規測試：
  - 無外部資源：沒有外部的 `<script src>`、`<link href>`、`<img src>`、CSS `url()`。
  - 去掉免責聲明後，不含禁用詞（支撐、壓力、買點、賣點、目標價、停損、建議買進、建議賣出）。
  - 漲跌依正負套用紅綠 class。
  - 報告檔中沒有 token。

  驗證：`uv run pytest tests/test_report_compliance.py`。
- [x] 8.4 實作 `cli.py`：
  - 參數 `<代號>`、`--output`、`--cache-dir`。
  - 預設輸出 `reports/<代號>_<基準日>.html`。
  - 結束碼 0／1／2／3：2 保留給 argparse 的參數錯誤，3 為不支援的代號。
  - 印出各資料集狀態的執行摘要。

  驗證：`uv run pytest tests/test_cli.py`，以注入的假 transport 執行，涵蓋以下情境：
  - 成功：結束碼 0
  - 缺少代號：結束碼 2
  - 不支援的代號：結束碼 3
  - 日成交失敗：結束碼 1
  - 月營收額度用完：仍產生報告，摘要中標示該資料集

## 9. Claude skill 與說明文件

- [x] 9.1 撰寫 `.claude/skills/stock-report/SKILL.md`，只寫執行步驟：
  1. 確認 uv 與 Python 3.12
  2. 執行 `uv run stock-report <代號>`
  3. 讀取執行摘要
  4. 如有資料集無法取得，如實轉告使用者
  5. 回報報告路徑

  行為規則改以連結引用 `openspec/specs/` 下各規格。驗證：人工檢視檔案中沒有公式、參數或配色等規格內容，並確認每個引用的路徑都存在（`ls` 驗證）。
- [x] 9.2 更新 `README.md`：說明安裝（`uv sync`）、使用方式（`uv run stock-report 2330`）、`FINMIND_TOKEN` 設定、快取位置、不提供投資建議的聲明、資料來源與 FinMind 的來源標示要求。驗證：照 README 的指令在乾淨的 clone 上執行 `uv sync && uv run stock-report --help` 成功。
- [x] 9.3 支援從 `.env` 讀取 `FINMIND_TOKEN`（環境變數優先），新增 `.env.example` 範本，`.env` 加入 `.gitignore`，並更新 README 的 token 說明。驗證：`uv run pytest tests/test_config.py`，涵蓋 spec「FinMind token 為選用」的所有情境；`git status` 不列出 `.env`。

## 10. 整合驗證

- [x] 10.1 全部測試在離線狀態下通過。驗證：關閉網路後執行 `uv run pytest`，全部通過。
- [x] 10.2 實機產生一份報告。驗證：
  - 執行 `uv run stock-report 2330`，結束碼為 0，報告可在瀏覽器離線開啟，10 個區塊都有內容與來源標註。
  - 證交所請求間隔 ≥ 3 秒：開啟 debug log 檢查時間戳記。
- [x] 10.3 同日重跑不發出網路請求。驗證：在 10.2 之後立即再次執行 `uv run stock-report 2330`，debug log 中沒有任何對外請求，且執行摘要中所有資料集都標示為來自快取。
- [x] 10.4 人工比對外部數值。從 10.2 的報告取最新一日的以下數值，與一套看盤軟體或券商技術分析頁面的同日數值比對：
  - 日 KD、週 KD
  - MACD（DIF、DEA）
  - RSI6、RSI12
  - MA20、MA240
  - 最近一個不比價日的漲跌幅顯示

  只人工查看，不寫爬蟲。驗證：比對結果記錄在 `tests/fixtures/README.md`，均線應完全一致（對方若使用還原價，則註明並略過均線比對），KD 與 RSI 的差異應在 ±2 以內；MACD 的 DIF 與 DEA 差異應在收盤價的 0.5% 以內，且正負號相同；超出時要找出原因（例如起算方式不同），並寫進記錄。
- [x] 10.5 執行 `openspec validate add-stock-report-mvp --strict`。驗證：輸出 valid。

## Workflow follow-up

- 實作完成且檢查通過後，執行 archive，把五個 capability 規格併入 `openspec/specs/`。
