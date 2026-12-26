# stock-report 開發指引

輸入上市股票代號，產生單一 HTML 檔的個股分析報告；AI 段落（短期分析、長期建議、新聞）另經 render 合併。另有全市場估值篩選（`stock-report screen`），產生估值偏低候選排序報告。使用方式見 `README.md`。

## 規則的來源

- 專案限制（資料來源、頻率限制、用語規則、文件語言）：`openspec/config.yaml` 的 `context`。不論是否在 OpenSpec 流程中都要遵守。
- 系統行為（計算公式、報告區塊、命令列與結束碼、AI 段落格式）：`openspec/specs/<capability>/spec.md`。
- 產生報告與 AI 分析的執行步驟：`.claude/skills/stock-report/SKILL.md`；全市場篩選：`.claude/skills/stock-screen/SKILL.md`。

本檔不重複上述內容；內容不一致時以規格為準。

## 開發流程

- 改變系統行為的修改走 OpenSpec：propose → apply → archive。規格與程式一起改，不能只改程式。
- 只修實作錯誤、行為不變時可直接修，但規格寫的行為要維持一致。
- 哪些修改要走 OpenSpec、PR 的寫法與 CI 檢查，見 `CONTRIBUTING.md`。
- 不要修改全域的 `~/.claude/skills/openspec-*`。

## 常用指令

```sh
uv sync
uv run stock-report <代號>
uv run stock-report render <代號> --analysis <analysis.md>
uv run stock-report review
uv run pytest -W error
openspec validate --specs
openspec validate <change> --strict
```

- Python 3.12 由 uv 管理，不要使用系統內建的 Python。
- 測試不連網（`tests/conftest.py` 會封鎖網路），使用 `tests/fixtures/` 的固定資料。
- 新的 fixture 用 `scripts/record_fixtures.py` 錄製，不要手寫假資料取代真實格式。

## 機密與版本控制

- `FINMIND_TOKEN` 只能放在環境變數或 `.env`，不得寫進程式、快取、報告、log 或命令列輸出。
- 不進 git：
  - `.env`、`screen.toml`、`.cache/`、`reports/`、`records/`、`.idea/`（已在 `.gitignore`）。
  - `docs/`（未列入 `.gitignore`，commit 時不要加入）。
- 只在使用者要求時 commit；在 main 上時先開新分支。
- commit 前確認 `uv run pytest -W error` 與 `openspec validate --specs` 都通過。
