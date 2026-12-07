# 貢獻指南

本專案以 GitHub flow 協作：從 `main` 開分支、送 PR、審查通過後合併。改變系統行為的修改另外要走 OpenSpec，讓 PR 同時帶有 change 與規格的紀錄。

開發環境、常用指令與機密規則見 `AGENTS.md`；使用方式見 `README.md`。

## 流程

1. 從最新的 `main` 開分支，例如 `add-xxx`、`fix-xxx`。
2. 判斷這次修改要不要走 OpenSpec（見下一節）。
3. 送 PR，依 PR 範本填寫「OpenSpec」區塊。
4. CI 通過、審查通過後合併。

## 要不要走 OpenSpec

以**是否改變系統行為**判斷，不以檔案類型判斷。系統行為指 `openspec/specs/` 規範的內容。

### 要走 OpenSpec

- 新增或修改命令、選項、結束碼、執行摘要。
- 新增或修改報告區塊、計算公式與參數、篩選條件、分數公式。
- 新增或修改資料來源、取得期間、快取規則、請求順序。
- 新增或修改 facts.json 代號，或 analysis.md 的格式、檢查與用語規則。
- skill 的步驟改變了 AI 的行為，例如新增步驟、改變重試次數、改變回報內容。
- 移除既有行為，或修 bug 時發現規格本身寫錯、需要改規格。

### 可以直接修改

- 恢復規格既定行為的 bug fix：程式與規格不一致時，改程式讓它符合規格。
- 行為不變的重構、效能改善。
- 補測試、錄製新的 fixture。
- 文件：`README.md`、`AGENTS.md`、`CONTRIBUTING.md`、`tests/fixtures/README.md`、註解。
- skill 的措辭、引用規格的方式，或刪除重複規格的內容，而步驟不變。
- 不改變行為的相依套件升級、CI 設定。

判斷不了時走 OpenSpec。

### 走 OpenSpec 的 PR

- 一個 PR 同時包含 change 的 artifacts（proposal、design、specs、tasks）與實作。
- 合併前完成封存：delta spec 同步到 `openspec/specs/`，change 移到 `openspec/changes/archive/`。合併到 `main` 的 PR 不留未封存的 change。
- 變更較大、想先確認方向時，可以先送只含 `openspec/changes/<name>/` 的 proposal PR，合併後再送實作 PR。實作 PR 負責封存。

### 不走 OpenSpec 的 PR

- 不修改 `openspec/specs/` 與 `openspec/changes/`。
- PR 描述勾選「不改變系統行為」並寫出理由，例如「修正 2408 財報季別解析錯誤，恢復 financial-statements 規格的行為」。

## CI 檢查

每個 PR 會執行：

| 檢查 | 內容 |
| --- | --- |
| 測試 | `uv run pytest -W error` |
| 規格 | `openspec validate --specs`；有未封存的 change 時另執行 `openspec validate --changes --strict` |
| OpenSpec 判斷 | PR 修改了 `src/` 或 `.claude/skills/`，卻沒有修改 `openspec/specs/` 或 `openspec/changes/` 時，PR 描述必須勾選「不改變系統行為」並填寫理由，或加上 `no-spec` label |

「OpenSpec 判斷」只依路徑提醒，無法判斷行為是否真的改變；審查者仍要確認理由是否成立。

## 送 PR 前

- `uv run pytest -W error` 與 `openspec validate --specs` 都通過。
- 不加入 `FINMIND_TOKEN`、`.env`、`.cache/`、`reports/`、`records/`、`docs/`。
- 新的 fixture 用 `scripts/record_fixtures.py` 錄製，並在 `tests/fixtures/README.md` 註明。
