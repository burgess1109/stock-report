# Tasks

## 1. 測試資料

- [x] 1.1 擴充 `scripts/record_fixtures.py`，新增 `market` 模式，錄製到 `tests/fixtures/twse/`：
  - 加權指數 2026-05～2026-12（原為 2026-06 起，取得範圍改為往前 7 個月後補錄 2026-05）
  - 以 2026-12-04 為基準往前的 5 個日期的 `MI_INDEX`
  - `STOCK_DAY_ALL` 與上市公司清單，只保留產業別 24、17

  在 `tests/fixtures/README.md` 註明裁減方式。驗證：fixture 為合法 JSON，`uv run pytest` 仍全數通過。

## 2. 證交所資料（market-data）

- [x] 2.1 實作 `TwseClient.taiex_months()`：取得報告基準日所在月份與往前 7 個月份，沿用 `month_policy` 快取。驗證：`uv run pytest tests/test_twse_market.py -k taiex`，確認：
  - spec 的「加權指數月份」情境：2026-05 至 2026-12，共 8 次請求
  - 民國日期與千分位正確解析
  - 過去月份第二次執行不請求
- [x] 2.2 實作 `TwseClient.sector_closes()`：
  - 只對指定日期請求，以表格標題辨識「價格指數(臺灣證券交易所)」，依名稱找出類股收盤。
  - 成功時永久快取；`stat` 不是 OK 或找不到類股時，不寫入快取，並回傳原因。

  驗證：`uv run pytest tests/test_twse_market.py -k sector`，涵蓋 spec 的「只請求 5 個日期」「解析類股收盤」，以及某日連線失敗的情況。
- [x] 2.3 實作 `TwseClient.stock_day_all()`：
  - 解析 `Date`、`Code`、`ClosingPrice`，空白收盤為缺值。
  - 快取在星期一至五 14:30 後失效。

  驗證：`uv run pytest tests/test_twse_market.py -k stock_day_all`，涵蓋 spec 的「民國日期」「收盤價空白」。
- [x] 2.4 新增 `finmind.PEER_DATASETS` 與 `peer_periods()`。驗證：`uv run pytest tests/test_finmind_datasets.py -k peer`，涵蓋 spec 的「同業的起始日」（2024-01-01、2026-11-04、2025-09-01）。

## 3. 大盤與類股計算（market-context）

- [x] 3.1 新增 `metrics/market_context.py` 的 `SECTOR_INDEX` 對照表與 `sector_index_for(code)`。驗證：`uv run pytest tests/test_market_context.py -k sector_map`，確認：
  - spec 的三張對照表共 32 個代碼全部正確
  - 代碼 19、32、33、91 回傳 None
  - 不會回傳任何合併類別
- [x] 3.2 實作 `trading_dates()`，以加權指數為交易日曆。驗證：`uv run pytest tests/test_market_context.py -k trading_dates`，涵蓋 spec 的「第 5 個交易日」「基準日沒有指數資料」，以及日期不足 N+1 個的情況。
- [x] 3.3 實作 `period_returns()`：個股、大盤、類股的區間漲跌幅與相對差距；個股停牌時改用最近一個有成交的收盤。驗證：`uv run pytest tests/test_market_context.py -k returns`，涵蓋 spec 的「大盤 5 日漲跌幅」（−1.29%）、「個股當日停牌」「相對大盤」（+6.20）、「類股某日連線失敗」。

## 4. 同業計算（peer-comparison）

- [x] 4.1 新增 `metrics/peers.py` 的 `candidates()` 與 `select()`。驗證：`uv run pytest tests/test_peers.py -k "candidates or select"`，涵蓋 spec 的以下情境：
  - 「同產業別」「推估市值」（12,368.99 億）
  - 「當日無成交」「前 5 家」「沒有其他同業」
  - 市值相同時依代號排序
- [x] 4.2 實作 `peer_row()`，重用 `financial_statements.ttm`、`fundamentals.revenue_table`。驗證：`uv run pytest tests/test_peers.py -k row`，確認：
  - 本股與同業的數值，和本股財報區塊的近 4 季數值一致
  - 金融保險業標示不適用
  - 每個項目都附上資料日期

## 5. CLI 與請求順序

- [x] 5.1 依 design 第 6 節的順序，在 CLI 加入市場對照與同業的取得。新資料的失敗不改變結束碼。執行摘要新增三列證交所資料，並另起一段列出同業狀態。驗證：`uv run pytest tests/test_cli.py -k "market or peer"`，確認：
  - 請求順序：同業的 FinMind 請求全部在本股之後
  - spec 的「抓同業時額度用完」
  - spec 的「全市場收盤行情無法取得」：不發出同業的 FinMind 請求
  - spec 的「加權指數連線失敗」：結束碼 0
  - 同日重跑不發出請求

## 6. 報告（stock-report）

- [x] 6.1 builder 與樣板新增「大盤與類股比較」區塊：漲跌幅表格、120 日加權指數走勢圖、類股名稱或無對應類股的揭露、兩個來源列。驗證：`uv run pytest tests/test_report.py -k market`，涵蓋 spec 的「大盤與類股區塊」「存託憑證」「基準日沒有指數資料」。
- [x] 6.2 新增「同業比較」區塊：
  - 比較表第一列為本股。
  - 推估市值帶推估標示與自己的公式。
  - 每格附資料日期。
  - 註明同業依官方產業別歸類，以及未列入排名的家數。

  驗證：`uv run pytest tests/test_report.py -k peer`，涵蓋 spec 的「同業區塊」「本股與同業並列」。
- [x] 6.3 區塊順序測試改為 15 個區塊，附錄加入新公式與新資料集，合規測試涵蓋新區塊。驗證：`uv run pytest tests/test_report.py tests/test_report_compliance.py`，涵蓋 spec 的「區塊完整」「市場對照區塊無法取得」「附錄公式」「市場對照區塊的來源」。

## 7. 文件

- [x] 7.1 更新 README：資料來源表、每份報告的請求數（證交所約 29 次、FinMind 約 30 次），以及第一次執行約 1 分 30 秒。驗證：人工檢視與 spec「市場對照資料集的來源」一致。
- [x] 7.2 `.claude/skills/stock-report/SKILL.md` 的描述加入大盤比較與同業比較，規格清單加入 `market-context`、`peer-comparison`。驗證：archive 後以 `ls` 確認清單中每個路徑都存在。

## 8. 整合驗證

- [x] 8.1 執行 `uv run pytest -W error`，確認全部測試在不連網的情況下通過。
- [x] 8.2 實機產生 2408 與 2881 的報告。驗證：
  - 結束碼都是 0。
  - 2408 的類股為半導體類指數，2881 為金融保險類指數。
  - 同業各 5 家，且依推估市值排序。
  - 2881 的同業毛利率顯示不適用。
  - debug log 中，同業的請求都排在本股之後。
  - 觀察並記錄 `STOCK_DAY_ALL`、`MI_INDEX` 回應的日期，填入 design 的 Open Questions。
- [x] 8.3 同日重跑不發出網路請求。驗證：8.2 之後立即執行 `uv run stock-report 2408 --debug`，log 中沒有對外請求。
- [x] 8.4 執行 `openspec validate add-market-context`。驗證：輸出 valid。

## Workflow follow-up

- 實作完成且檢查通過後執行 archive，把 `market-context`、`peer-comparison` 兩份新規格，以及兩份修改後的規格，併入 `openspec/specs/`。
