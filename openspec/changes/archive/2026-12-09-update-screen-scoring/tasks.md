# Tasks

## 1. 指標（stock-screener）

- [x] 1.1 新增營業費用率與其變化，取代營業利益率變化。驗證：`uv run pytest tests/test_screener.py -k opex`，涵蓋 spec 的「營業費用率變化」（24.50%、22.50%、+2.00），以及營業收入 ≤ 0 時為缺值。
- [x] 1.2 新增近 3 個月營收年增率，取代今年累計營收年增率。驗證：`uv run pytest tests/test_screener.py -k revenue_3m`，涵蓋 spec 的「近 3 個月營收年增率」（10.00%）、「跨年」，以及月份缺漏時為缺值。
- [x] 1.3 新增近 3 個完整年度 ROE 與品質用 ROE。驗證：`uv run pytest tests/test_screener.py -k roe_years`，涵蓋 spec 的「最新季度為第三季」（2023～2025）、「年度資料不足」（只用近 4 季並標註），以及最新季度為第四季時包含當年度。
- [x] 1.4 新增近 4 季營業利益、稅後淨利、自由現金流、負債比率、ROE 變化、稅後淨利 ÷ 營業利益、估值資料起始日。驗證：`uv run pytest tests/test_screener.py -k metrics`，確認與個股報告財報區塊的近 4 季數值一致（以 2408 fixture 比對）。

## 2. 判斷順序與分數（stock-screener）

- [x] 2.1 依 design 第 2 節更新 `score()` 的判斷順序，新增估值歷史下限與近 4 季本業虧損。驗證：`uv run pytest tests/test_screener.py -k "history or operating_loss_ttm"`，涵蓋 spec 的以下情境：
  - 「上市未滿 3 年」「區間起點落在週末」
  - 「去年第四季虧損」
  - 「ROE 不足」「缺少前一年同期財報」
- [x] 2.2 依新公式計算分數並套用價值陷阱上限。驗證：`uv run pytest tests/test_screener.py -k "score or cap"`，涵蓋 spec 的「計算總分」（60.00；原為 0.6、0.4 加權時的 63.75，7.1 改為取較低值後更新）、「超過範圍」、「設上限」（73.75 → 50.00）、「不設上限」（趨勢 30.00）。

## 3. 風險標記（stock-screener）

- [x] 3.1 新增 `risk_flags()` 與 `PARAMS` 中的門檻。驗證：`uv run pytest tests/test_screener.py -k flag`，涵蓋 spec 的「業外收益占比高」（1.50）、「ROE 下降」（−6.50）、「無法判斷」，以及自由現金流為負、負債比偏高；並確認標記不改變總分。

## 4. 報告與 facts.json（screen-report）

- [x] 4.1 更新前 10 名卡片、其餘評分候選表格、篩選說明的參數、附錄公式。驗證：`uv run pytest tests/test_screen_report.py -k report`，涵蓋：
  - spec 的「卡片顯示風險標記」
  - 價值陷阱上限的標示與上限前總分
  - 年度不足的標註
  - 程式產生的文字仍不含禁用語
- [x] 4.2 更新 `build_screen_facts()` 的代號與資料日期，以及 render 的 `DATE_GROUPS`。驗證：`uv run pytest tests/test_screen_report.py -k facts`，涵蓋 spec 的「財務代號的資料日期」「風險標記代號」，以及不再有 `om_change`、`revenue_ytd_yoy`。

## 5. AI 風險等級（screen-report，已由 7.2、7.3 取代）

以下為最初由 AI 判斷風險等級的設計，實作後改由程式判斷（見 design 第 5 節）。

- [x] 5.1 （已由 7.3 取代：移除「風險等級」段落，保留風險段落引用代號的檢查）`check_screen()` 新增「風險等級」段落與檢查。驗證：`uv run pytest tests/test_screen_report.py -k "risk_level or check"`，涵蓋 spec 的「不允許的等級」「風險沒有引用代號」「不再提供的代號」，以及既有的段落順序、缺少風險等檢查。
- [x] 5.2 （已由 7.2 取代：改由程式在資料報告中顯示，對應 spec 的「卡片標示」）render 顯示風險等級徽章。驗證：`uv run pytest tests/test_screen_report.py -k render`，涵蓋 spec 的「不影響排名」：排名與 facts.json 不變，`records/` 不寫入。

## 6. 文件、比較與驗證

- [x] 6.1 更新 README 的篩選說明、`stock-screen` 的 SKILL.md（寫風險等級的步驟）。驗證：人工檢查 SKILL.md 只寫步驟並引用規格。
- [x] 6.2 依 design 第 6 節，以同一份快取比較 `main` 與本分支的篩選結果。驗證：列出新舊前 10 名、被設上限與被新濾網排除的公司，結果放進 PR 描述。
- [x] 6.3 （風險等級的部分已由 7.4 重新執行）以 `/stock-screen` 跑完整流程，含 AI 風險等級。驗證：結束碼 0，`_ai.html` 前 10 名都有理由、風險與風險等級。
- [x] 6.4 全部測試與規格檢查。驗證：`uv run pytest -W error`、`openspec validate --specs`、`openspec validate update-screen-scoring --strict` 都通過。

## 7. 品質用 ROE 取較低值、風險等級改由程式判斷

依 2026-12-08 實際執行的結果調整設計（見 design 第 5 節）。

- [x] 7.1 品質用 ROE 改為 `min(近 4 季, 近 3 年平均)`，新增「獲利高於長期水準」標記與 `roe_gap`。驗證：`uv run pytest tests/test_screener.py -k "score or flag or roe"`，涵蓋 spec 的「計算總分」（60.00）、「獲利高於長期水準」（102.65）。
- [x] 7.2 新增 `risk_level()`，在報告卡片、其餘評分候選表格與 facts.json 顯示風險等級。驗證：`uv run pytest tests/test_screener.py -k risk_level` 與 `uv run pytest tests/test_screen_report.py -k "risk_level or card"`，涵蓋 spec 的「標記成立」「成交量偏低」「無風險」「卡片標示」。
- [x] 7.3 AI 理由移除「風險等級」段落，保留「風險」段落須引用該公司代號的檢查。驗證：`uv run pytest tests/test_screen_report.py -k "risk or render"`，涵蓋 spec 的「風險沒有引用代號」「AI 自行寫風險等級」。
- [x] 7.4 更新 README、`stock-screen` 的 SKILL.md；重新執行新舊比較與 `/stock-screen` 完整流程。驗證：比較結果與 `_ai.html` 前 10 名的風險等級由程式判斷，AI 理由的風險段落說明等級。
- [x] 7.5 全部測試與規格檢查。驗證：`uv run pytest -W error`、`openspec validate --specs`、`openspec validate update-screen-scoring --strict` 都通過。
