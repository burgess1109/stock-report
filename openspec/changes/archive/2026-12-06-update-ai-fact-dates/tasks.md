## 1. 實作

- [x] 1.1 修改 `ai/render.py`：數值旁不再標示日期；資料日期不同的數值加上 `fact-other-date` class；`_date_note()` 依 design 第 1 節列出該區塊的其他資料日期。驗證：`uv run pytest tests/test_render.py`，涵蓋 spec 的「引用代號」「資料日期不同的數值」「區塊沒有其他資料日期」。
- [x] 1.2 樣板移除 `.fact-date` 樣式，新增 `.fact-other-date` 的虛線底線。驗證：`uv run pytest tests/test_report_compliance.py`。

## 2. 整合驗證

- [x] 2.1 執行 `uv run pytest -W error`，全部通過。
- [x] 2.2 重新 render 3338 的報告。驗證：長期建議區塊中「（2026-09-30）」不再出現在數值旁，區塊開頭列出 2026-09-30 與 2026-10 各一次。
- [x] 2.3 執行 `openspec validate update-ai-fact-dates --strict`。驗證：輸出 valid。
