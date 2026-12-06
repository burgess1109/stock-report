## Why

AI 段落中，資料日期與報告基準日不同的數值，目前在每個數值旁標示日期。長期建議大量引用財報數值，例如 3338 的報告中「（2026-09-30）」出現 13 次，日期反覆出現，影響閱讀。

## What Changes

- 數值旁不再標示資料日期。
- 每個 AI 區塊開頭的說明，除了報告基準日，另外列出該區塊引用到的其他資料日期，並依資料類別分組，例如「近 4 季財報、季末財務結構：2026-09-30；月營收：2026-10」。每個日期在區塊內只出現一次。
- 資料日期與報告基準日不同的數值，以虛線底線標示；滑鼠移到數值上，提示中仍顯示代號、來源與資料日期。

## Capabilities

### New Capabilities

無。

### Modified Capabilities

- `ai-analysis`：新增「AI 段落的資料日期標示」，並把「數字一律以代號引用」中原本的日期標示規則移過去。

## Impact

- `src/stock_report/ai/render.py`：數值的 HTML、區塊開頭的日期說明。
- `src/stock_report/report/templates/report.html.j2`：虛線底線的樣式。
- `tests/test_render.py`：日期標示的測試。
- 已產生的 `_ai.html` 不受影響；重新執行 render 才會套用新格式。建議紀錄與 facts.json 不變。
