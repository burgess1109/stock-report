# Tasks

## 1. 測試資料

- [x] 1.1 擴充 `scripts/record_fixtures.py`，新增 `screen` 模式，依 design 第 8 節錄製 `BWIBBU_ALL`、`t187ap06_L_ci` 與 2 個交易日的 `MI_INDEX?type=ALLBUT0999` 到 `tests/fixtures/twse/`，並在 `tests/fixtures/README.md` 註明裁減方式。驗證：fixture 為合法 JSON，`uv run pytest -W error` 仍全數通過。

## 2. 證交所資料（market-data）

- [x] 2.1 實作 `TwseClient.valuation_all()`：解析 `Date`、`Code`、`PEratio`、`PBratio`，空白為缺值；快取在星期一至五 14:30 後失效。驗證：`uv run pytest tests/test_twse_screen.py -k valuation_all`，涵蓋 spec 的「本益比空白」與民國日期。
- [x] 2.2 實作 `TwseClient.income_all()`：解析年度、季別、公司代號、營業利益；快取每日 0:00 失效。驗證：`uv run pytest tests/test_twse_screen.py -k income_all`，涵蓋 spec 的「損益表期別」（115 年第 3 季 → 2026 Q3）。
- [x] 2.3 實作 `TwseClient.daily_volumes()`：
  - 以標題辨識「每日收盤行情」表格，取用證券代號與成交股數。
  - 成功時永久快取，快取鍵與類股指數分開。
  - 「沒有符合條件的資料」與找不到表格時不寫入快取；任一日失敗即停止並回報日期與原因。

  驗證：`uv run pytest tests/test_twse_screen.py -k daily_volumes`，涵蓋 spec 的「找不到每日收盤行情表」「隔天重跑」，以及與 `MI_INDEX`（`type=IND`）快取互不覆蓋。

## 3. 第一段篩選（stock-screener）

- [x] 3.1 新增 `metrics/screener.py` 的 `PARAMS`、`universe()`。驗證：`uv run pytest tests/test_screener.py -k universe`，涵蓋 spec 的「排除金融保險業」。
- [x] 3.2 實作 `stage1()` 的排除條件與近 20 日平均成交量。驗證：`uv run pytest tests/test_screener.py -k exclusions`，涵蓋 spec 的「成交量不足」（150 張）、「停牌日」「只記錄第一個原因」「異業格式」。
- [x] 3.3 實作產業中位數、估值條件與相對估值。驗證：`uv run pytest tests/test_screener.py -k "median or rel_val"`，涵蓋 spec 的「偶數家數」（13）、「母體不足 5 家」「相對估值」（0.5500）、「只有一項低於中位數」。
- [x] 3.4 實作 `shortlist()`。驗證：`uv run pytest tests/test_screener.py -k shortlist`，涵蓋 spec 的「超過上限」（57 家 → 40 家，17 家超過上限），以及相對估值相同時依代號排序。

## 4. 第二段與分數（stock-screener）

- [x] 4.1 實作 `stage2_metrics()`，重用 `financial_statements.quarterly/ttm` 與 `fundamentals.valuation/revenue_table/cumulative_revenue`。驗證：`uv run pytest tests/test_screener.py -k metrics`，確認：
  - spec 的「毛利率變化」（−2.50 個百分點）
  - 近 4 季 ROE、毛利率與個股報告財報區塊的數值一致（以 2408 fixture 比對）
  - 10 年百分位與個股報告估值區塊的數值一致（以 2330 fixture 比對）
- [x] 4.2 實作 `score()` 與 `rank()`。驗證：`uv run pytest tests/test_screener.py -k "score or rank"`，涵蓋 spec 的以下情境：
  - 「ROE 不足」「缺少前一年同期財報」
  - 「計算總分」（63.75）、「超過範圍」（100.00）
  - 「同分」（1301 排在 2002 之前）、評分不足 10 家

## 5. CLI 與請求順序

- [x] 5.1 在 `cli.py` 加入 `screen` 子命令分派與篩選流程，依 design 第 4 節的請求順序，必要資料失敗時以結束碼 1 結束。驗證：`uv run pytest tests/test_cli_screen.py`，確認：
  - spec 的「screen 不視為代號」「未知選項」（結束碼 2）
  - spec 的「某日收盤行情無法取得」：結束碼 1，不發出 FinMind 請求
  - spec 的「依第一段排序請求」「與個股報告共用快取」「額度中途用完」
  - 同日重跑不發出請求
- [x] 5.2 執行摘要：資料集狀態、各階段家數、FinMind 狀態與輸出路徑。驗證：`uv run pytest tests/test_cli_screen.py -k "summary or quota"`，涵蓋 spec 的「額度用完」（未評分 10 家）。

## 6. 報告（screen-report）

- [x] 6.1 新增 `report/screen_builder.py` 與 `report/templates/screen.html.j2`，依 spec 的區塊順序產生報告，並列出全部參數、排除原因與資料日期。驗證：`uv run pytest tests/test_screen_report.py`，涵蓋 spec 的以下情境：
  - 「排除金融保險業的說明」「評分不足 10 家」「報告列出參數」
  - 「本益比資料日期落後」
  - 單一自含檔案：沒有外部資源
- [x] 6.2 用語檢查：程式產生的文字不含 spec 列出的禁用語。驗證：`uv run pytest tests/test_screen_report.py -k forbidden`。

## 7. facts.json 與 render（screen-report）

- [x] 7.1 實作 `facts.build_screen_facts()`。驗證：`uv run pytest tests/test_screen_report.py -k facts`，涵蓋 spec 的「產生篩選的 facts.json」「排名代號」「財務代號的資料日期」，以及報告記錄的雜湊與檔案一致。
- [x] 7.2 實作 `analysis.check_screen()`。驗證：`uv run pytest tests/test_screen_report.py -k "analysis or order or risk or trade or invalid or name"`，涵蓋 spec 的「順序不符」「缺少風險」「買賣建議用語」「新聞引用」，以及直接寫數字、無效代號、保證性用語、「低估」用語，且一次列出全部問題。
- [x] 7.3 實作 `render.render_screen()` 與 `screen render` 子命令。驗證：`uv run pytest tests/test_screen_report.py -k render`，涵蓋 spec 的「合併」（不發出請求、`records/advice.jsonl` 不變）、「render 找不到篩選報告」「AI 篩選報告」的免責聲明，以及雜湊不一致時失敗。

## 8. 文件與 skill

- [x] 8.1 更新 `openspec/config.yaml` 的用途說明、README（使用方式、資料來源、請求數、結束碼），新增 `.claude/skills/stock-screen/SKILL.md`。驗證：人工檢查 SKILL.md 只寫步驟並引用規格；`openspec validate --specs` 通過。
- [x] 8.2 以真實資料執行一次完整流程：`uv run stock-report screen`、寫 analysis.md、`uv run stock-report screen render`。驗證：結束碼 0，`_ai.html` 前 10 名都有 AI 理由與風險，執行摘要的家數加總與篩選範圍一致。
- [x] 8.3 全部測試與規格檢查。驗證：`uv run pytest -W error` 與 `openspec validate add-stock-screener --strict` 都通過。
