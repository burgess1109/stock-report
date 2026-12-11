# Tasks

## 1. 成交金額（stock-screener）

- [x] 1.1 `_parse_daily_all()` 改為回傳成交金額，`DailyTurnover` 只提供成交金額（design 第 1 節；9.4 刪除成交股數，10.5 改名）。驗證：`uv run pytest tests/test_twse_screen.py`，以既有的每日收盤行情 fixture 確認成交金額解析正確、千分位與空白處理同成交股數，快取格式不變。
- [x] 1.2 初篩的「成交量不足」改為「成交金額不足」：近 20 日成交金額中位數 < 1,000 萬元，查無或停牌日以 0 計。驗證：`uv run pytest tests/test_screener.py -k turnover`，涵蓋 spec 的「成交量不足」「爆量拉高平均」（中位數 50 萬元）、「高價股成交張數少」「停牌日」（1,500 萬元）、「只記錄第一個原因」。

## 2. 中位數與相對估值（stock-screener）

- [x] 2.1 本益比與股價淨值比的中位數各用自己的母體，不足 5 家時各自改用全市場（design 第 2 節）。驗證：`uv run pytest tests/test_screener.py -k median`，涵蓋 spec 的「偶數家數」（13）、「兩個指標的母體不同」「母體不足 5 家」（只有本益比改用全市場）、「股價淨值比為 0」。
- [x] 2.2 相對估值改為兩個比值的較大者，新增比值平均，排序鍵為 (相對估值, 比值平均, 代號)。驗證：`uv run pytest tests/test_screener.py -k rel_val`，涵蓋 spec 的「相對估值」（0.6000、0.5500）、「一個比值極低」「排序相同時比較比值平均」。

## 3. 第二段遞補與暫定排名（stock-screener、screen-report）

- [x] 3.1 `shortlist()` 改為回傳排序後的全部通過者；`_run_screen()` 依序檢查，評分達 40 家、已檢查 80 家或額度用完時停止，記錄已檢查、超過上限、未檢查的家數與暫定旗標（design 第 3 節）。驗證：`uv run pytest tests/test_cli_screen.py -k "backfill or quota"`，以假的 FinMind 回應涵蓋 spec 的「評分達 40 家即停止」（82 家超過上限）、「超過上限」（65 家）、「額度中途用完」（1 家未評分、49 家未檢查、暫定）、「額度未用完」，並確認請求不超過 400 次。
- [x] 3.2 執行摘要、報告標題下方、漏斗、第 6 區塊與 facts.json 顯示暫定狀態與新的家數。驗證：`uv run pytest tests/test_screen_report.py -k "tentative or funnel"`，涵蓋 screen-report spec 的「額度用完」「評分達 40 家」「暫定排名」「暫定排名代號」。

## 4. 品質與估值歷史（stock-screener）

- [x] 4.1 品質用 ROE 依已有的完整年度數 n 計算，n < 3 時品質分數上限 50，並標註採用年數；「獲利高於長期水準」以同一平均判斷（design 第 4 節）。驗證：`uv run pytest tests/test_screener.py -k roe_years`，涵蓋 spec 的「最新季度為第三季」「年度資料不足」（8.00%）、「年度不足時設上限」（91.67 → 50.00）、「沒有完整年度」「中間年度不齊全」，以及「計算總分」（60.00）、「超過範圍」不變。
- [x] 4.2 估值歷史下限同時檢查本益比與股價淨值比的起始日與有效交易日數 600 日（design 第 5 節）。驗證：`uv run pytest tests/test_screener.py -k history`，涵蓋 spec 的「上市未滿 3 年」「區間起點落在週末」「多年虧損使本益比有效天數不足」（412 日），以及只有股價淨值比不足的情況。

## 5. 現金流與排除順序（stock-screener）

- [x] 5.1 新增營業現金流 ÷ 獲利，取代營業現金流 ÷ 稅後淨利；`score()` 插入「近 4 季稅後虧損」（design 第 7 節）。驗證：`uv run pytest tests/test_screener.py -k "cash or net_loss"`，涵蓋 spec 的「稅後淨利偏低」（0.04）、「獲利主要來自業外」（0.02）、「稅後虧損不使指標缺值」（0.60）、「本業獲利但稅後虧損」「去年第四季虧損」「ROE 不足」「缺少前一年同期財報」；並確認個股報告的 `fin.ttm.ocf_to_ni` 不變（`uv run pytest tests/test_financial_statements.py`）。

## 6. 價值陷阱上限與風險等級（stock-screener）

- [x] 6.1 價值陷阱上限改用 `50 + 32.5 × (趨勢 ÷ 30)³`（design 第 6 節）。驗證：`uv run pytest tests/test_screener.py -k cap`，涵蓋 spec 的「設上限」（73.75 → 68.81）、「趨勢分數接近 30」（82.47、75.00）、「趨勢分數為 0」（50.00）、「不設上限」，並以趨勢分數 0～30 每 0.01 逐點檢查：上限遞增，且在 30 時等於 82.5。
- [x] 6.2 風險等級依成立的標記數與成交金額判斷（design 第 8 節）。驗證：`uv run pytest tests/test_screener.py -k risk_level`，涵蓋 spec 的「兩個標記成立」「標記成立」「成交量偏低」「成交金額偏低」（1,450 萬元）、「四捨五入後達到門檻」（19,996,000 元）、「無風險」，並確認風險等級不改變總分與排名。

## 7. 報告、facts.json 與文件（screen-report）

- [x] 7.1 更新前 10 名卡片、其餘評分候選表格、篩選說明的參數清單、改用全市場中位數的「產業別＋指標」清單、附錄公式。驗證：`uv run pytest tests/test_screen_report.py -k report`，涵蓋 screen-report spec 的「卡片顯示風險標記」「卡片顯示價值陷阱上限」「卡片標示」，stock-screener spec 的「報告列出參數」，以及程式產生的文字不含禁用語。
- [x] 7.2 facts.json 代號更名與新增：`turnover_median20`、`ocf_to_profit`、`rel_val_avg`、`roe_3y_avg` 的採用年數；篩選的 `schema_version` 改為 3（design 第 9 節）。驗證：`uv run pytest tests/test_screen_report.py -k "facts or invalid or schema"`，涵蓋 spec 的「財務代號的資料日期」「近 3 年 ROE 的採用年數」「成交金額代號」（123457 萬元）、「產生篩選的 facts.json」（版本 3）、「舊版的篩選 facts.json」（版本 2 以結束碼 1 失敗）；「不再提供的代號」由 `test_removed_codes_are_invalid` 涵蓋，測試資料加入 `ocf_to_ni`、`volume_avg20`。
- [x] 7.3 `ai/render.py` 依代號分組資料日期的正規表示式，把 `ocf_to_ni` 改為 `ocf_to_profit`（design 第 9 節）。驗證：在 `test_other_dates_grouping` 加入 `s.1301.ocf_to_profit`，確認歸入「近 4 季財報」，執行 `uv run pytest tests/test_render.py -k other_dates`。
- [x] 7.4 更新 README 的篩選說明與 `.claude/skills/stock-screen/SKILL.md`（暫定排名時要告知使用者）。驗證：人工檢查 SKILL.md 只寫步驟並引用規格，README 的門檻與規格一致。

## 8. 整合驗證

- [x] 8.1 全部測試與規格檢查通過。驗證：`uv run pytest -W error`、`openspec validate screener-scoring-policy --strict`、`openspec validate --specs`。
- [x] 8.2 以同一份快取（2026-12-09）分別在 `main` 與本分支執行 `uv run stock-report screen`，比對各階段家數與前 10 名，結果存成 PR 說明草稿；審查修正後只重跑本分支，`main` 的程式不變，沿用先前的結果。驗證：本分支不發出新的證交所請求，FinMind 請求只用於新進入第二段的公司。

## 9. 審查修正

- [x] 9.1 估值歷史的起始日改為近 10 年區間內該指標第一個大於 0 的交易日，與有效交易日數由同一個函式 `valuation_history()` 計算（design 第 5 節）。驗證：`uv run pytest tests/test_screener.py -k "history"`，涵蓋 spec 的「只有股價淨值比起始日太晚」。
- [x] 9.2 營業現金流缺值時，未評分原因寫「營業現金流不足 4 季」；營業利益、稅後淨利缺值時先列出該項。驗證：`uv run pytest tests/test_screener.py -k cash_flow_missing`，涵蓋 spec 的「營業現金流缺值」。
- [x] 9.3 任一資料集額度用完即記為額度用完；暫定排名的文字列出未評分與未檢查的家數，0 家的項目不列出；遞補迴圈以計數變數記錄評分家數（design 第 3 節）。驗證：`uv run pytest tests/test_cli_screen.py tests/test_screen_report.py -k "quota or tentative"`，涵蓋 stock-screener spec 的「額度在最後一家用完」「其他資料集失敗後額度用完」，screen-report spec 的「額度在最後一家用完」「暫定排名」「沒有未檢查的公司」。
- [x] 9.4 `DailyVolumes`（10.5 改名為 `DailyTurnover`）只保留必填的成交金額，刪除 `DailyVolumes.volumes` 與 `Stage1Row.volume_avg`（design 第 1 節）。驗證：`uv run pytest tests/test_twse_screen.py tests/test_screener.py -k "daily or turnover"`。
- [x] 9.5 篩選說明、附錄公式與參數清單的門檻由 `PARAMS` 產生（design 第 10 節）。驗證：`uv run pytest tests/test_screen_report.py -k "params"`，以 monkeypatch 改變參數後確認報告文字跟著改變。
- [x] 9.6 全部測試與規格檢查通過，並以同一份快取重新比較。驗證：`uv run pytest -W error`、`openspec validate screener-scoring-policy --strict`、`openspec validate --specs`。

## 10. 第二次審查修正

- [x] 10.1 篩選的股價淨值比近 10 年百分位也排除 ≤ 0 的交易日；`valuation_10y()` 以 `valuation_stat` 統計，新增 `valid_start`，刪除 `valuation_history()`；個股報告不變（design 第 5 節）。驗證：`uv run pytest tests/test_screener.py tests/test_fundamentals.py`，涵蓋 spec 的「只有股價淨值比起始日太晚」「股價淨值比為 0 的交易日不計入百分位」。
- [x] 10.2 缺值判斷改列營業現金流，不列營業現金流 ÷ 獲利，刪除 `score()` 中的特別處理（design 第 7 節）。驗證：`uv run pytest tests/test_screener.py -k "cash or net_loss"`，涵蓋 spec 的「營業現金流缺值」「去年第四季虧損」。
- [x] 10.3 卡片與 facts.json 在近 3 個完整年度不齊全時都標註品質分數上限。驗證：`uv run pytest tests/test_screen_report.py -k full_years`。
- [x] 10.4 模板的產業中位數家數門檻與權重、價值陷阱上限常數由 `PARAMS` 產生（design 第 10 節）。驗證：`uv run pytest tests/test_screener.py tests/test_screen_report.py -k "cap or params"`。
- [x] 10.5 成交金額相關名稱由 volume 改為 turnover（design 第 1 節）。驗證：`grep -rn "DailyVolume\|daily_volumes\|volume_days" src tests` 沒有結果。
- [x] 10.6 全部測試與規格檢查通過，並以同一份快取重新比較。驗證：`uv run pytest -W error`、`openspec validate screener-scoring-policy --strict`、`openspec validate --specs`。

## Workflow follow-up

- 開 PR 時，把 8.2 的比較結果（各階段家數、前 10 名的差異與原因）貼入 PR 說明。
- 審查通過後封存本變更，並確認 `openspec/specs/stock-screener` 與 `screen-report` 已合併新內容。
- 另開第 2 個變更處理規格補寫（proposal 的「不在範圍內」第一項）。
