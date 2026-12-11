# Tasks

## 1. 時區（stock-screener、screen-report、market-data）

- [x] 1.1 `_run_screen()` 取得 `now()` 後先換算成 Asia/Taipei，執行當日、產生時間與 facts.json 的 `generated_at` 都用換算後的時間（design Decision 4）。驗證：`uv run pytest tests/test_cli_screen.py -k timezone`，以 2026-12-06 17:30 UTC 執行，確認篩選基準日為 2026-12-04、報告產生時間「2026-12-07 01:30」、`generated_at` 為 `2026-12-07T01:30:00+08:00`（stock-screener 的「以其他時區表示的執行時間」，screen-report 的「以 UTC 表示的執行時間」）。
- [x] 1.2 確認快取失效時間依 Asia/Taipei 判斷。驗證：`uv run pytest tests/test_cache.py -k taipei`，以 UTC 表示的「現在」涵蓋 market-data 的「以其他時區判斷的失效時間」；既有測試已涵蓋時可只補這個情境。

## 2. 漏斗家數勾稽（screen-report）

- [x] 2.1 `screen_builder` 在產生報告前檢查漏斗的四個關係，不成立時拋出專用例外；`_run_screen()` 以結束碼 1 結束，錯誤訊息列出不成立的關係與兩邊家數，不寫出報告與 facts.json（design Decision 5）。驗證：`uv run pytest tests/test_screen_report.py tests/test_cli_screen.py -k funnel`，涵蓋「家數一致」（以 fixture 實跑）與「家數不一致」（monkeypatch 讓一個計數少 1）。

## 3. 資料版本的揭露（screen-report）

- [x] 3.1 資料來源表新增「FinMind 第二段資料」列：最早與最晚的取得時間、來自快取的資料集數；沒有候選股時為「未請求」。附錄說明資料為取得當時的版本（design Decision 6）。驗證：`uv run pytest tests/test_screen_report.py -k finmind_fetched`，涵蓋「FinMind 取得時間範圍」「沒有第二段資料」。

## 4. 報告說明文字（stock-screener、screen-report）

- [x] 4.1 篩選說明新增「只含證交所上市公司，不含上櫃、興櫃公司」與「估值偏低」的定義，前 10 名區塊的同一段說明移除（design Decision 7）。驗證：`uv run pytest tests/test_screen_report.py -k "scope or definition"`，涵蓋 stock-screener 的「上櫃公司不在範圍內」，screen-report 的「估值偏低的定義」，並確認程式產生的文字不含禁用語。
- [x] 4.2 「今年累計」改為「最新一期累計」，共 4 處：`screen.html.j2` 的損益表期別註記、`screen_builder.py` 的公式說明、`twse.py` 的 `income_all()` 與損益表解析函式的 docstring（design Decision 7）。個股報告的月營收「今年累計年增率」用詞正確，不改。驗證：`uv run pytest tests/test_screen_report.py -k income_period`，確認報告出現「最新一期累計數」，且 `grep -n "今年累計" src/stock_report/report/templates/screen.html.j2 src/stock_report/report/screen_builder.py src/stock_report/data/twse.py` 沒有結果（stock-screener 的「年初的最新一期」）。
- [x] 4.3 未檢查家數的意義：寫入附錄公式「第二段候選」；未檢查家數大於 0 時，漏斗下方加註。驗證：`uv run pytest tests/test_cli_screen.py tests/test_screen_report.py -k "quota or tentative"`，涵蓋 stock-screener 的「未檢查家數的意義」。
- [x] 4.4 參數表補上「估值百分位區間：近 10 年」，並確認 stock-screener「參數固定」列出的每一項都出現在報告的參數表。驗證：`uv run pytest tests/test_screen_report.py -k params`。

## 5. 規格行為的測試補強（stock-screener）

- [x] 5.1 依「數值的四捨五入」補測試：相對估值以未四捨五入的比值計算、中位數不四捨五入、ROE 7.996% 四捨五入後達門檻、品質分數 50.004 在四捨五入後套用上限、0.125 取偶數。驗證：`uv run pytest tests/test_screener.py -k rounding`，涵蓋「剛好落在 5」「中位數不四捨五入」「品質分數上限在四捨五入後套用」「四捨五入後達到 ROE 門檻」。
- [x] 5.2 補測試：近 20 日成交金額中位數（第 10、11 個值的平均），以及「年初的最新一期」的期別處理。驗證：`uv run pytest tests/test_screener.py tests/test_twse_screen.py -k "median or period"`。

## 6. 文件與整合驗證

- [x] 6.1 README 與 `.claude/skills/stock-screen/SKILL.md` 的篩選範圍說明，若有與規格不一致之處一併修改。驗證：人工檢查；`grep -rn "今年累計" README.md .claude/skills` 目前沒有結果，修改後仍維持。
- [x] 6.2 全部測試與規格檢查通過。驗證：`uv run pytest -W error`、`openspec validate screen-spec-clarifications --strict`、`openspec validate --specs`。
- [x] 6.3 以同一份快取（2026-12-09）分別在 `main` 與本分支執行 `uv run stock-report screen`，確認 facts.json 的 `facts` 完全相同，報告 HTML 只有說明文字、FinMind 取得時間範圍與雜湊不同；結果存成 PR 說明草稿。驗證：比對兩份 facts.json，並以 diff 檢查報告的差異。

## 7. 審查修正

- [x] 7.1 時鐘只在 `cli.main()` 換算一次（`taipei_now()`），所有子指令共用；`FileCache` 寫入與讀出的取得時間換算成 Asia/Taipei；刪除 builder 的換算（design Decision 4）。驗證：`uv run pytest tests/test_cache.py tests/test_cli_screen.py -k "taipei or timezone"`，涵蓋以 UTC 寫入的舊快取讀出後為 Asia/Taipei。
- [x] 7.2 「FinMind 第二段資料」在有候選股但取得失敗時列出無法取得的數量，只有沒有候選股時寫「未請求」（design Decision 6）。驗證：`uv run pytest tests/test_screen_report.py -k finmind_fetched`，涵蓋 screen-report 的「有候選股但取得失敗」。
- [x] 7.3 漏斗勾稽改以 key 分組（`STAGE1_EXCLUDED`、`STAGE2_EXCLUDED`、`FUNNEL_RELATIONS`），design 說明「通過初篩」的關係由構造保證（design Decision 5）。驗證：`uv run pytest tests/test_screen_report.py -k funnel`，含 `test_funnel_keys_grouped`。
- [x] 7.4 未檢查家數的說明共用 `not_checked_note()`；「估值偏低」定義中的年數由 `VALUATION_WINDOWS` 產生。驗證：`uv run pytest tests/test_screen_report.py tests/test_cli_screen.py -k "not_checked or quota or definition"`。
- [x] 7.5 全部測試、規格檢查與同一份快取的比對通過。驗證：`uv run pytest -W error`、`openspec validate screen-spec-clarifications --strict`、`openspec validate --specs`，並重新比對 `main` 與本分支的 facts.json。

## Workflow follow-up

- 開 PR 時，把 6.3 的比對結果貼入 PR 說明。
- 審查通過後封存本變更，並確認 `openspec/specs/stock-screener`、`screen-report`、`market-data` 已合併新內容。
