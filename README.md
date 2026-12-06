# stock-report

輸入上市股票代號，產生一份單一 HTML 檔的個股分析報告，並可由 AI 加上短期分析與長期建議。報告內容包括：

- 價格與技術指標
- 參考價位
- 大盤與類股比較：個股、加權指數、所屬類股的 5／20／60／120 日漲跌幅
- 三大法人、外資持股、融資融券、借券賣出
- 月營收、財務報表（獲利能力、財務結構、現金流）、估值（近 3 年與近 10 年）、股利
- 同業比較：同產業別推估市值前 5 家的獲利與評價
- AI 段落（選用）：短期分析、長期建議、新聞與事件

資料區塊只整理公開資料與依公式計算之數值。AI 段落的方向判斷、關鍵價位與建議由 AI 產生，**僅供研究參考，不保證正確，投資前請自行判斷**。

> 若將含買賣建議的報告公開發佈或提供他人（網站、服務、群組），可能涉及《證券投資信託及顧問法》對投資顧問業務的規範，請自行確認。

## 安裝

需要 [uv](https://docs.astral.sh/uv/)。Python 3.12 由 uv 管理，請不要使用系統內建的 Python。

```sh
uv sync
```

## 使用

```sh
uv run stock-report 2330
uv run stock-report 2330 --output /tmp/2330.html
uv run stock-report --help
```

- 預設輸出位置為 `reports/<代號>_<報告基準日>.html`。
- 執行完會列出每個資料集的取得狀態。
- 加上 `--debug` 會輸出每次對外請求的時間戳記。
- 報告旁會另外輸出 `<報告檔名>.facts.json`：所有計算結果的清單，供 AI 段落引用。

## AI 段落（render）與建議追蹤（review）

AI 段落由 Claude Code 依 `.claude/skills/stock-report/SKILL.md` 的流程產生：讀 facts.json、搜尋新聞、寫 analysis.md，再交給 `render` 檢查與合併。

```sh
uv run stock-report render 2330 --analysis reports/2330_2026-12-04.analysis.md
uv run stock-report review
uv run stock-report review --code 2330
```

- **render**：
  - 檢查 analysis.md 的格式、代號引用、用語與新聞來源，全部通過才產生 `reports/<代號>_<基準日>_ai.html`。原報告不變，也不重新抓資料。
  - 未通過時列出所有問題，結束碼 4。
  - 規則見 `openspec/specs/ai-analysis/spec.md`。
- **建議紀錄**：
  - render 成功時，短期與長期建議各寫一筆到 `records/advice.jsonl`。
  - `records/` 不進 git，因為可能透露個人關注的標的。
- **review**：
  - 對適用期間已結束的建議，列出期間內是否觸發失效條件、方向是否與實際漲跌一致，並統計觸發率與方向一致率。
  - 只讀取紀錄，不修改紀錄。

結束碼：

| 結束碼 | 意義 |
| --- | --- |
| 0 | 成功 |
| 1 | 必要資料無法取得或其他錯誤 |
| 2 | 命令列參數錯誤 |
| 3 | 代號不是上市股票 |
| 4 | analysis.md 未通過檢查（render） |

只支援上市股票。上櫃、興櫃股票與 ETF 不在範圍內。

## FinMind token（選用）

不設定 token 也能使用，此時以匿名身分請求，每小時上限 300 次。產生一份報告大約需要 30 次 FinMind 請求：本股約 10 次，5 家同業各 4 次。

設定 token 後，上限提高為每小時 600 次。設定方式：

```sh
cp .env.example .env
# 編輯 .env，填入 FINMIND_TOKEN=你的token
```

- `.env` 已列入 `.gitignore`，不會被提交。
- 也可以改用環境變數 `export FINMIND_TOKEN=你的token`。兩者都有設定時，以環境變數為準。
- 程式從執行指令的目錄讀取 `.env`，請在專案根目錄執行。
- token 只放在請求的 header 中，不會寫進快取、報告或輸出。

## 資料來源

| 資料 | 來源 |
| --- | --- |
| 上市公司清單（含已發行普通股數） | 臺灣證券交易所 OpenAPI |
| 個股日成交 | 臺灣證券交易所 `STOCK_DAY` |
| 三大法人、融資融券、月營收、本益比／淨值比／殖利率、股利政策 | FinMind 免費方案，一律帶 `data_id` 查詢 |
| 損益表、資產負債表、現金流量表、外資持股、融券與借券賣出餘額 | FinMind 免費方案，一律帶 `data_id` 查詢 |
| 加權指數 | 臺灣證券交易所 `MI_5MINS_HIST` |
| 類股指數 | 臺灣證券交易所 `MI_INDEX`（`type=IND`） |
| 全市場當日收盤行情（推估同業市值用） | 臺灣證券交易所 OpenAPI `STOCK_DAY_ALL` |

- 報告中每個區塊都會標示資料來源與資料日期，部分資料標示由 FinMind 提供。
- FinMind 回應「方案權限不足」或「額度用完」時，報告會如實標示該區塊無法取得，不會改用其他管道。
- 證交所的兩次請求之間至少間隔 3 秒。第一次產生某檔股票的報告約需 29 次證交所請求，約 1 分 30 秒；之後同一天重跑不發出請求，隔天約 7～20 次。

## 快取

- 抓過的原始回應存在 `.cache/`，可用 `--cache-dir` 指定其他位置。
- 過去月份的日成交永久有效。其他資料在該資料集的下一個預定更新時間之後才會重新抓取，所以同一天重跑不會再發出請求。

## 開發

```sh
uv run pytest
```

- 測試不連網，使用 `tests/fixtures/` 下的固定資料，說明見 `tests/fixtures/README.md`。
- 規格放在 `openspec/`。
