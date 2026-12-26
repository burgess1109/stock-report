# Tasks

## 1. 設定檔（stock-screener、screen-report）

- [x] 1.1 新增 `metrics/screen_config.py`：`ScreenConfig`、`load()`、`ConfigError`，涵蓋預設路徑不存在時用預設值、未出現的項目用預設值（design 第 1、2 節）。驗證：`uv run pytest tests/test_screen_config.py -k "default or partial"`，涵蓋 spec 的「沒有設定檔」「只設定一項」。
- [x] 1.2 實作「設定檔的檢查」的每一種不合法情況，錯誤訊息含設定名稱與合法範圍；整數與浮點數都接受，布林值不算數字；產業名稱比對 `twse.INDUSTRIES`，列出可用名稱。驗證：`uv run pytest tests/test_screen_config.py -k invalid`，涵蓋 spec 的「分析數目超出範圍」（25）、「設定名稱打錯」（`[dividend]`）、「股價上下限顛倒」「上下限相同」「產業名稱不存在」（營建業）、「指定金融保險業」「同時設定 only 與 exclude」，以及 TOML 格式錯誤、空清單、`top = 0`、`top = 10.5`、`price.min = true`、負數、`nan`、`inf`。
- [x] 1.3 `stock-report screen --config <路徑>`；在請求上市公司清單之前載入設定，`ConfigError` 與找不到指定檔案時印到 stderr、結束碼 2。驗證：`uv run pytest tests/test_cli_screen.py -k config`，涵蓋 screen-report spec 的「指定設定檔」「指定的設定檔不存在」與 stock-screener spec 的「分析數目超出範圍」，以假的 HTTP 客戶端確認沒有發出任何請求；「未知選項」（`--top 20`）仍為結束碼 2。

## 2. 收盤價與殖利率的解析（stock-screener）

- [x] 2.1 `_parse_daily_all()` 另外解析收盤價，`--`、空白或無法解析為 `None`；欄位缺少「收盤價」時記錄日期，設定了股價條件才以結束碼 1 結束（殖利率全部缺值比照）；`DailyTurnover` 提供每個代號的 `(收盤價, 日期)`，篩選基準日沒有收盤價時往前找（design 第 4 節）。驗證：`uv run pytest tests/test_twse_screen.py -k close`，以既有的 `mi_index_all_20261203.json`、`mi_index_all_20261204.json` 確認收盤價與成交金額同時正確、快取格式不變，並涵蓋 spec 的「篩選基準日無成交」（45.20、2026-12-03）、「20 日都沒有成交」。
- [x] 2.2 `_parse_bwibbu_all()` 另外解析殖利率欄位（`DividendYield`），空白為缺值（design 第 5 節）。驗證：`uv run pytest tests/test_twse_screen.py -k yield`，以既有的 `bwibbu_all_24_17.json` 確認殖利率與本益比、股價淨值比同列。

## 3. 使用者篩選條件（stock-screener）

- [x] 3.1 `stage1()` 接受設定、收盤價與殖利率，在既有 6 個排除原因之後依序檢查第 7～11 項，只檢查有設定的項目（design 第 3 節）。驗證：`uv run pytest tests/test_screener.py -k user_filter`，涵蓋 spec 的「本益比剛好等於上限」「殖利率空白」「未設定殖利率」「既有原因優先」「只看特定產業」「殖利率門檻」（2.99%），以及 `industry.exclude`、股價低於下限、高於上限。
- [x] 3.2 確認使用者篩選條件不影響中位數。驗證：`uv run pytest tests/test_screener.py -k median`，涵蓋 spec 的「使用者篩選條件不影響中位數」：同一份資料以沒有設定與設定 `price.max = 100`、`industry.only = ["半導體業"]` 各算一次，每個產業別與全市場中位數都相同；既有的中位數測試照常通過。
- [x] 3.3 刪除 `PARAMS["top"]`，前 N 名改由 `ScreenConfig.top` 決定；`param_labels()` 不再列「前幾名」，改由篩選設定表揭露（design 第 2、6 節）。驗證：`uv run pytest tests/test_screener.py -k "rank or param"`，涵蓋 spec 的「前 20 名」（31 家評分，其餘 11 家）、「同分」「暫定排名」，並確認報告的參數清單仍列出「篩選參數」的每個固定參數。

## 4. 報告與 facts.json（screen-report）

- [x] 4.1 報告的「前 10 名」改為「前 N 名」，「其餘評分候選」從第 N+1 名開始；`screen.html.j2` 的說明文字與區塊標題不再寫死 10。驗證：`uv run pytest tests/test_screen_report.py -k top`，涵蓋 spec 的「前 15 名」「評分不足 10 家」，並以 `grep -n "10 名" src/stock_report/report/templates/screen.html.j2` 確認沒有寫死的家數。
- [x] 4.2 篩選說明新增「篩選設定」表，漏斗只列有設定的使用者篩選條件（design 第 7 節）。驗證：`uv run pytest tests/test_screen_report.py -k config`，涵蓋 spec 的「使用設定檔」「未使用設定檔」，並確認表頭的路徑照使用者的寫法顯示、不轉成絕對路徑；以 `uv run pytest tests/test_screen_report.py -k funnel` 確認新的排除原因參與家數勾稽。
- [x] 4.3 卡片加入收盤價與殖利率，收盤價日期與篩選基準日不同時標示日期。驗證：`uv run pytest tests/test_screen_report.py -k card`，涵蓋 spec 的「卡片顯示收盤價的日期」。
- [x] 4.4 facts.json 新增 `config`、`s.<代號>.close`、`s.<代號>.dividend_yield`，以及有設定的使用者篩選條件的 `funnel.<step>`；`top` 長度為 `min(N, 評分家數)`；`schema_version` 維持 3（design 第 6、8 節）。驗證：`uv run pytest tests/test_facts.py tests/test_screen_report.py -k "screen_facts or config"`，涵蓋 spec 的「記錄設定」「收盤價代號」「殖利率代號」「使用者篩選條件的漏斗代號」「產生篩選的 facts.json」。
- [x] 4.5 執行摘要印出設定檔路徑或「未使用設定檔」與有設定的項目。驗證：`uv run pytest tests/test_cli_screen.py -k summary`，涵蓋 spec 的「列出設定」。
- [x] 4.6 render 依 facts.json 的 `top` 檢查段落數，N 不是 10 時也正確；沒有 `config` 的舊 facts.json 照常 render。驗證：`uv run pytest tests/test_analysis.py tests/test_render.py -k screen`，涵蓋 spec 的「加入設定功能前的篩選報告」，以及 `top` 為 15 家時 analysis.md 只寫 10 段會失敗、錯誤訊息列出應為 15 家。

## 5. 範例檔與文件

- [x] 5.1 新增 `screen.example.toml`：每一項都附說明、單位與合法範圍，全部註解掉；`.gitignore` 加入 `screen.toml`。驗證：`uv run pytest tests/test_screen_config.py -k example`，確認範例檔原樣載入等同預設值，取消每一項的註解後也能通過檢查；`git check-ignore screen.toml` 有輸出。
- [x] 5.2 更新 `.claude/skills/stock-screen/SKILL.md`：前 N 名由 facts.json 的 `top` 決定，說明 `screen.toml` 與 `--config`；只寫步驟並引用規格。更新 README 的篩選說明。驗證：`grep -n "前 10" README.md .claude/skills/stock-screen/SKILL.md` 沒有寫死的家數，並人工確認 SKILL.md 沒有重複規格內容。

## 6. 整體驗證

- [x] 6.1 沒有設定檔時，以同一份快取在 `main` 與本分支各執行一次 `uv run stock-report screen`，比較兩份 facts.json：除了新增的 `config`、`close`、`dividend_yield` 與 `generated_at` 之外完全相同。驗證：以 `jq` 刪除這些欄位後 `diff` 沒有差異。
- [x] 6.2 以 `screen.toml` 設定 `report.top = 15`、`price.max = 300`、`dividend_yield.min = 3` 實際執行一次，確認漏斗、篩選設定表與前 15 名卡片正確，並對前 15 名寫 analysis.md 執行 `screen render`。驗證：`uv run stock-report screen` 與 `uv run stock-report screen render` 結束碼為 0。
- [x] 6.3 `uv run pytest -W error`、`openspec validate add-screen-config --strict`、`openspec validate --specs` 全部通過。

## Workflow follow-up

- 2026-12-26 已同步主規格（stock-screener、screen-report）並封存；commit 依使用者指示。
