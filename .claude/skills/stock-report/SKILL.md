---
name: stock-report
description: 輸入上市股票代號，產生個股分析報告（HTML）。使用者要看某檔上市股票的價格、技術指標、三大法人、外資持股、融資融券、借券賣出、月營收、財務報表（獲利能力、ROE、財務結構、現金流）、估值（近 3 年與近 10 年）、股利，或和大盤、所屬類股、同業比較時使用。
---

# 產生個股報告

報告內容、計算方式與限制都以規格為準，本檔只寫執行步驟：

- 資料取得：`openspec/specs/market-data/spec.md`
- 技術指標：`openspec/specs/technical-indicators/spec.md`
- 籌碼面：`openspec/specs/chip-metrics/spec.md`
- 基本面：`openspec/specs/fundamental-metrics/spec.md`
- 財務報表：`openspec/specs/financial-statements/spec.md`
- 大盤與類股比較：`openspec/specs/market-context/spec.md`
- 同業比較：`openspec/specs/peer-comparison/spec.md`
- 報告與命令列：`openspec/specs/stock-report/spec.md`

## 步驟

1. 確認環境：
   - 執行 `uv --version`，確認已安裝 uv。
   - 執行 `uv run python --version`，確認輸出為 `Python 3.12.x`。不要使用系統內建的 Python。
2. 在專案根目錄執行 `uv run stock-report <代號>`。需要指定輸出位置時，加上 `--output <路徑>`。
3. 讀取命令列輸出：
   - 結束碼的意義見 `openspec/specs/stock-report/spec.md`「命令列介面」。
   - 結束碼不是 0 時，把 stderr 的錯誤訊息原樣轉告使用者，不要改用其他方式取得資料。
4. 檢查「資料取得狀態」中標示「無法取得」的資料集，把資料集名稱、原因與原始訊息如實告訴使用者。
   - 不要改用其他網站或管道補資料，理由見 `openspec/specs/market-data/spec.md`。
5. 回報命令列最後一行的報告路徑。
   - 轉述報告內容時，只轉述數字、日期與來源，不加入任何買賣看法。
