---
name: stock-screen
description: 從全部上市股票中，依固定公式篩選估值偏低的候選股，產生排序報告（HTML），並由 AI 替前 N 名（預設 10，可在 screen.toml 設定）寫出理由與風險。使用者想找估值偏低、本益比或股價淨值比低於同業的股票，或要全市場篩選、選股清單、候選股排序，或要以股價、本益比上限、殖利率、產業別縮小篩選範圍時使用。
---

# 全市場篩選與 AI 理由

篩選條件、分數公式、報告區塊、AI 理由的格式與用語都以規格為準，本檔只寫執行步驟：

- 篩選與分數、設定檔的項目與檢查：`openspec/specs/stock-screener/spec.md`
- 篩選報告、facts.json、AI 理由的格式與用語：`openspec/specs/screen-report/spec.md`
- 資料取得：`openspec/specs/market-data/spec.md`

## 步驟

1. 以下指令一律透過 `uv run` 執行，不要使用系統內建的 Python。
2. 在專案根目錄執行 `uv run stock-report screen`。第一次約需 1～5 分鐘。
   - 使用者提出股價範圍、本益比上限、最低殖利率、產業別或分析數目的條件時，先依 `screen.example.toml` 的格式寫入專案根目錄的 `screen.toml`（不進 git），再執行；使用者指定其他設定檔時加 `--config <路徑>`。已有 `screen.toml` 時，先告知使用者目前的內容，確認後才修改。
   - 結束碼 2 且錯誤訊息指出設定項目時，把訊息轉告使用者並協助修正設定檔。
   - 結束碼不是 0 時，把 stderr 的錯誤訊息原樣轉告使用者，停止後續步驟。
   - 把「篩選設定」「資料取得狀態」與「各階段家數」轉告使用者；有未評分的候選股時，連同原因如實告知，不要改用其他網站或管道補資料。
   - 執行摘要出現「排名為暫定」時，告知使用者 FinMind 額度用完、因此未評分與未檢查的家數，以及這些公司可能評分更高；可設定 `FINMIND_TOKEN` 或稍後重新執行。之後回報前幾名時都要註明排名為暫定。
   - 記下輸出的報告路徑與「事實清單」（facts.json）路徑。
3. 讀 facts.json 的 `top`（前 N 名，家數依設定）與各代號，依 `screen-report` 規格寫 analysis.md，存成 `reports/screen_<基準日>.analysis.md`：
   - front matter 寫入目前使用的模型名稱、產生時間，以及 `facts_generated_at`（照抄 facts.json 的 `generated_at`）。
   - 段落的家數與順序依 `top`，標題為「## 代號 公司簡稱」，每家寫「### 理由」「### 風險」。
   - 風險等級由程式判斷（`s.<代號>.risk_level`，原因在 `note`），不要自行判斷或另寫等級；在風險段落引用該公司的代號，說明等級與成立的風險標記（`s.<代號>.flags`）。
   - 數字一律寫成 `{{代號}}`，不要在代號後重複寫單位。
   - 不上網搜尋，只依 facts.json 的數值說明。
4. 執行 `uv run stock-report screen render --analysis <analysis.md 路徑>`：
   - 結束碼 4：依 stderr 列出的每一項問題修正 analysis.md 後重試，最多 3 次。仍未通過時，把問題清單轉告使用者，不要放寬或繞過規則。
   - 結束碼 1：把錯誤訊息轉告使用者。例如 facts.json 不一致時，依提示重新執行步驟 2。
   - 結束碼 0：執行 `uv run python -m webbrowser -t "file://$(pwd)/<_ai.html 路徑>"`，以使用者的預設瀏覽器開啟報告。開啟失敗時告知使用者，繼續步驟 5。
5. 回報 `_ai.html` 的路徑，並列出 `top` 每家的代號、名稱、總分、風險等級、成立的風險標記與主要理由；排名為暫定時一併註明。
   - 轉述時沿用報告中的數字，不另外估算。
   - 提醒使用者：排序只反映固定公式，不代表公司價值或未來報酬；要深入了解某一檔，可用 `/stock-report <代號>`。
