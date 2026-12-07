---
name: stock-report
description: 輸入上市股票代號，產生個股分析報告（HTML），並由 AI 加上短期分析與長期建議。使用者要看某檔上市股票的價格、技術指標、三大法人、外資持股、融資融券、借券賣出、月營收、財務報表、估值、股利、大盤與同業比較，或要 AI 的短期分析、長期建議、近期新聞，或要檢視過去建議的追蹤結果時使用。
---

# 產生個股報告與 AI 分析

報告內容、計算方式、AI 段落的格式與用語都以規格為準，本檔只寫執行步驟：

- 資料取得：`openspec/specs/market-data/spec.md`
- 技術指標：`openspec/specs/technical-indicators/spec.md`
- 籌碼面：`openspec/specs/chip-metrics/spec.md`
- 基本面：`openspec/specs/fundamental-metrics/spec.md`
- 財務報表：`openspec/specs/financial-statements/spec.md`
- 大盤與類股比較：`openspec/specs/market-context/spec.md`
- 同業比較：`openspec/specs/peer-comparison/spec.md`
- 報告與命令列：`openspec/specs/stock-report/spec.md`
- AI 段落（facts.json、analysis.md 格式、用語規則、新聞來源）：`openspec/specs/ai-analysis/spec.md`
- 建議紀錄與追蹤：`openspec/specs/advice-tracking/spec.md`

## 步驟

1. 確認環境：
   - 執行 `uv --version`，確認已安裝 uv。
   - 執行 `uv run python --version`，確認輸出為 `Python 3.12.x`。不要使用系統內建的 Python。
2. 在專案根目錄執行 `uv run stock-report <代號>`。
   - 結束碼不是 0 時，把 stderr 的錯誤訊息原樣轉告使用者，停止後續步驟。
   - 「資料取得狀態」中標示「無法取得」的資料集，連同原因如實告訴使用者，不要改用其他網站或管道補資料。
   - 記下輸出的報告路徑與「事實清單」（facts.json）路徑。
3. 讀 facts.json。以網路搜尋該公司近期的新聞、法說會、產業資訊：
   - 只採用能附上標題、來源網站、網址、發布日期的內容。
   - facts.json 已有的資料類別（股價、指標、法人、融資券、借券、營收、財報比率、估值），一律用代號，不採用新聞中的同類數字。
   - 新聞只用來補充 facts.json 沒有的內容，例如財測指引、產品與產能、產業報價、政策。
4. 依 `ai-analysis` 規格寫 analysis.md，存成 `reports/<代號>_<基準日>.analysis.md`：
   - front matter 寫入目前使用的模型名稱、產生時間，以及 `facts_generated_at`（照抄 facts.json 的 `generated_at`）。
   - 數字一律寫成 `{{代號}}`。代號會自動帶出單位，正負號也已表示方向，不要在代號後重複寫單位，也不要搭配「減少」「落後」等字讓語意重複。
   - 依據、方向、失效條件、適用期間都要寫；長期資料不足時，照規格寫「資料不足，無法評估：<原因>」。
5. 執行 `uv run stock-report render <代號> --analysis <analysis.md 路徑>`：
   - 結束碼 4：依 stderr 列出的每一項問題修正 analysis.md 後重試，最多 3 次。仍未通過時，把問題清單轉告使用者，不要放寬或繞過規則。
   - 結束碼 1：把錯誤訊息轉告使用者。例如 facts.json 不一致時，依提示重新執行步驟 2。
   - 結束碼 0：執行 `uv run python -m webbrowser -t "file://$(pwd)/<_ai.html 路徑>"`，以使用者的預設瀏覽器開啟報告。開啟失敗時告知使用者，繼續步驟 6。
6. 回報 `_ai.html` 的路徑，並摘要短期與長期的方向、失效條件、適用期間，以及主要依據。
   - 轉述時沿用報告中的數字，不另外估算。
   - 提醒使用者：分析由 AI 產生，詳見報告中的免責聲明。

## 檢視過去建議

使用者要看過去建議的結果時，執行 `uv run stock-report review`，或用 `--code <代號>` 只看單一股票，並轉述觸發率與方向一致率，不加入額外解讀。
