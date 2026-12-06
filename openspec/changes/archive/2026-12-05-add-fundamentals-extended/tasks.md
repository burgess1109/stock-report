# Tasks

## 1. 測試資料與更新時間查證

- [x] 1.1 擴充 `scripts/record_fixtures.py`，新增 `fundamentals` 模式。錄製以下 FinMind 回應，存到 `tests/fixtures/finmind/`：
  - 2408：財報三表（2015-01-01 起）、`TaiwanStockShareholding`、`TaiwanDailyShortSaleBalances`（近 120 日）
  - 2881：財報三表（近 2 年）

  錄製時只保留 spec 列出的 `type`，並在 `tests/fixtures/README.md` 說明這項裁減。驗證：fixture 存在且為合法 JSON；`uv run pytest` 仍全數通過。
- [x] 1.2 到 FinMind 文件的 Chip 頁面，查 `TaiwanStockShareholding` 與 `TaiwanDailyShortSaleBalances` 的更新時間，記入 design.md 第 1 節與 Open Questions。
  - 查到明確時間：快取改為星期一至五在該時間失效。
  - 查不到：維持每日 00:00，並註明查不到。

  驗證：design.md 已更新。

## 2. 資料取得（market-data）

- [x] 2.1 `ListedCompany` 新增 `industry_code`、`shares_issued`，從「已發行普通股數或TDR原股發行股數」解析；空白或無法解析時為 None。驗證：`uv run pytest tests/test_twse_listing.py`，涵蓋 spec 的「已發行普通股數」與「股數欄位缺值」情境。
- [x] 2.2 `finmind.py` 新增 5 個資料集的 `DatasetSpec`，並調整取得期間：
  - 財報三表：`today.year − 11` 年 1 月 1 日起
  - 外資持股、借券：120 日
  - `PER`：10 年

  新資料集排在既有 5 個之後請求。驗證：`uv run pytest tests/test_finmind_datasets.py -k periods`，確認 2026-12-04 時財報起始日為 2015-01-01、PER 為 2016-12-04，且新資料集的請求排在後面。
- [x] 2.3 實作財報三表的 normalizer：
  - 過濾出 spec 列出的 `type`，排除 `_per` 欄位，轉成一季一列的寬表。
  - `IncomeAfterTaxes` 或 `IncomeAfterTax` 統一成 `NetIncome`。
  - 重複的 `(date, type)` 取最後一筆。

  驗證：`uv run pytest tests/test_finmind_datasets.py -k statements`，以 2408 與 2881 的 fixture 確認欄位齊全、2881 取得 `NetIncome`、不含 `_per` 欄位。
- [x] 2.4 實作外資持股與融券／借券餘額的 normalizer，只保留 design 第 1 節列出的欄位。驗證：`uv run pytest tests/test_finmind_datasets.py -k "shareholding or short_sale"`，確認型別與 2408 在 2026-12-04 的數值。

## 3. 財報計算（financial-statements）

- [x] 3.1 新增 `metrics/financial_statements.py` 的 `quarterly()`：合併三表，並完成現金流單季化。驗證：`uv run pytest tests/test_financial_statements.py -k single_quarter`，涵蓋：
  - spec 的「第三季單季化」（974.25 億）
  - spec 的「缺少上一季」
  - 2408 fixture 的 2026 年第三季
- [x] 3.2 實作 `cash_check()`，差額超過 1,000 元時回傳該季與兩個數值。驗證：`uv run pytest tests/test_financial_statements.py -k cash_check`，涵蓋 spec 的「一致」與「不一致」情境。
- [x] 3.3 實作近 4 季與年度合計，以及獲利能力比率：毛利率、營業利益率、稅後淨利率。驗證：`uv run pytest tests/test_financial_statements.py -k "ttm or annual or margin"`，涵蓋：
  - spec 的「近 4 季」「季度不連續」「單季毛利率」（85.67%）
  - 「年度表不含當年」
- [x] 3.4 實作 ROE 與 ROA，使用平均權益與平均資產。驗證：`uv run pytest tests/test_financial_statements.py -k "roe or roa"`，涵蓋 spec 的「近 4 季 ROE」（20.00%）與「年度 ROE 缺少前一年底」。
- [x] 3.5 實作財務結構比率、現金流指標、存貨與應收帳款的變化。驗證：`uv run pytest tests/test_financial_statements.py -k "structure or cash_flow or working_capital"`，涵蓋 spec 的以下情境：
  - 「負債比率」（19.41%）
  - 「自由現金流」
  - 「淨利為負」
  - 「存貨年增率」（−16.59%）
- [x] 3.6 實作金融保險業不適用的規則，以 `NOT_APPLICABLE` 哨兵值和缺值 `None` 區分。驗證：`uv run pytest tests/test_financial_statements.py -k financial`，以 2881 fixture 涵蓋 spec 的「金融業毛利率」與「非金融業不套用」情境。
- [x] 3.7 實作季表（8 季）、近 4 季摘要、年度表（10 年，資料不足時標註實際起始年度）。驗證：`uv run pytest tests/test_financial_statements.py -k presentation`，涵蓋 spec 的「資料不足 10 年」情境。

## 4. 籌碼延伸（chip-metrics）

- [x] 4.1 在 `metrics/chips.py` 實作外資持股比例的來源值與推估值。驗證：`uv run pytest tests/test_chips.py -k foreign_holding`，涵蓋：
  - spec 的「兩種比例並列」（15.97% 與 14.35%）
  - 已發行股數缺值時推估值為 None
- [x] 4.2 實作借券賣出餘額表：張數換算、日增減、5／20 日變化。驗證：`uv run pytest tests/test_chips.py -k sbl`，涵蓋：
  - spec 的「換算張數」（92,889 張）
  - spec 的「日增減加總一致」
  - 不使用前日餘額欄位
- [x] 4.3 實作借券賣出的相對規模：占已發行股數、相對融券的倍數。驗證：`uv run pytest tests/test_chips.py -k sbl_relative`，涵蓋 spec 的「相對融券的倍數」（48.76 倍）、「占已發行股數」（2.69%），以及融券為 0 時的情況。

## 5. 估值兩個區間（fundamental-metrics）

- [x] 5.1 `fundamentals.valuation()` 改為回傳近 3 年與近 10 年兩組 `ValuationStat`，並新增實際起始日與各自排除的天數。驗證：`uv run pytest tests/test_fundamentals.py -k valuation`，涵蓋 spec 的「百分位」「虧損期間」「兩個區間並列」「資料不足 10 年」情境；既有的估值測試改寫為新回傳格式。

## 6. 報告（stock-report）

- [x] 6.1 builder 與樣板新增「外資持股」「借券賣出」區塊，推估值使用既有的推估 macro。驗證：`uv run pytest tests/test_report.py -k "foreign_holding or sbl"`，涵蓋 spec 的「借券賣出區塊」與「外資持股區塊」情境。
- [x] 6.2 新增「財務報表」區塊：
  - 近 4 季摘要直接展開；8 季季表、10 年年度表放在 `<details>`。
  - 三個資料集分別標示來源。
  - 揭露期末現金不一致的季度。
  - 「不適用」與「—」分開呈現。

  驗證：`uv run pytest tests/test_report.py -k financial`，涵蓋 spec 的「財務報表區塊的來源」「新區塊無法取得」「不適用與缺值區分」情境（後者用 2881 fixture）。
- [x] 6.3 估值區塊改為兩組區間並列，各自標註實際起始日與排除天數；附錄 `FORMULAS` 加入新公式。驗證：`uv run pytest tests/test_report.py -k "valuation or appendix"`，涵蓋 spec 的「附錄公式」情境。
- [x] 6.4 更新區塊順序的測試，改為 13 個區塊，並確認合規測試涵蓋新內容：無外部資源、無禁用詞、紅綠 class。驗證：`uv run pytest tests/test_report.py tests/test_report_compliance.py`。
- [x] 6.5 CLI 的執行摘要列出新資料集的狀態。驗證：`uv run pytest tests/test_cli.py`，新增一個情境：財報三表之一額度用完時，報告仍產生，摘要正確標示。

## 7. 文件

- [x] 7.1 更新 README 的資料來源表，以及每份報告約 10 次 FinMind 請求的說明。驗證：人工檢視 README 與 spec「延伸資料集的來源」一致。
- [x] 7.2 `.claude/skills/stock-report/SKILL.md` 的規格清單加入 `openspec/specs/financial-statements/spec.md`。驗證：archive 後以 `ls` 確認清單中每個路徑都存在。

## 8. 整合驗證

- [x] 8.1 全部測試在不連網的情況下通過。驗證：`uv run pytest`。
- [x] 8.2 實機產生 2408 與 2881 的報告。驗證：
  - 執行 `uv run stock-report 2408` 與 `uv run stock-report 2881`，結束碼都是 0。
  - 2408 的財報區塊有 8 季與年度表，借券相對融券約 49 倍。
  - 2881 的毛利率等欄位顯示「不適用」。
  - debug log 中 FinMind 請求約 10 次，證交所請求數與 MVP 相同。
- [x] 8.3 同日重跑不發出網路請求。驗證：8.2 之後立即重跑 `uv run stock-report 2408 --debug`，log 中沒有對外請求。
- [x] 8.4 執行 `openspec validate add-fundamentals-extended --strict`。驗證：輸出 valid。

## Workflow follow-up

- 實作完成且檢查通過後，執行 archive，把 `financial-statements` 新規格與四份修改後的規格併入 `openspec/specs/`。
