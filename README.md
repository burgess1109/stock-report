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

另有**全市場估值篩選**：從全部上市股票中，依固定公式篩出本益比與股價淨值比低於產業中位數、基本面沒有明顯問題的候選股，排序後由 AI 替前 10 名寫出理由與風險。見下方「全市場篩選」。

## 安裝

需要 [uv](https://docs.astral.sh/uv/)。Python 3.12 由 uv 管理，請不要使用系統內建的 Python。

```sh
uv sync
```

## 使用

在專案根目錄開啟 Claude Code，目前有以下 Skill

### 分析個股

```
/stock-report <股票代號>
```

也可以直接說「幫我分析 <股票代號>」。例如說「幫我分析 2330」，AI 會依 `.claude/skills/stock-report/SKILL.md` 自動完成以下步驟，不需要自己執行任何指令：

1. 執行 `uv run stock-report 2330`，產生資料報告 `reports/2330_<基準日>.html` 與事實清單 `reports/2330_<基準日>.facts.json`。
2. 讀 facts.json，上網搜尋近期新聞、法說會與產業資訊。
3. 寫分析 `reports/2330_<基準日>.analysis.md`。數字一律引用 facts.json 的代號，新聞只用來補充 facts.json 沒有的內容。
4. 執行 `uv run stock-report render`，檢查分析的格式、代號引用、用語與新聞來源。沒通過就依錯誤修正，最多重試 3 次。
5. 回報結果：
   - `reports/2330_<基準日>_ai.html`：加上「AI 短期分析」「AI 長期建議」「新聞與事件」的報告。
   - 對話中摘要短期與長期的方向、失效條件、適用期間與依據。
   - `records/advice.jsonl` 新增短期、長期建議各一筆，供日後追蹤。

### 追蹤過去的建議

在 Claude Code 說「檢視過去的建議」，AI 會執行 `uv run stock-report review`：對適用期間已結束的建議，列出期間內是否觸發失效條件、方向是否與實際漲跌一致，並統計觸發率與方向一致率。

`records/` 不進 git，因為可能透露個人關注的標的。

### 篩選估值偏低的股票
```
/stock-screen
```

也可以直接說「幫我篩選估值偏低的股票」。AI 會依 `.claude/skills/stock-screen/SKILL.md` 完成以下步驟：

1. 執行 `uv run stock-report screen`，產生 `reports/screen_<篩選基準日>.html` 與 facts.json：
   - **初篩**（證交所全市場資料）：排除金融保險業、存託憑證、無本益比、近 20 日平均成交量不足 200 張、本業虧損的公司；本益比與股價淨值比都低於產業中位數者，依相對估值取前 40 家。
   - **深篩**（FinMind 逐檔）：估值歷史不足 3 年者不評分；近 4 季本業虧損、ROE 未達 8%、營業現金流 ÷ 稅後淨利未達 0.5 者排除；其餘依估值 50%、品質 25%、趨勢 25% 計算分數並排序。品質看近 4 季與近 3 年平均 ROE 的較低值，趨勢看毛利率、營業費用率與近 3 個月營收；趨勢分數低於 30 時總分上限 50。
   - **風險標記與風險等級**：自由現金流為負、負債比偏高、ROE 下降、業外收益占比高、獲利高於長期水準；任一成立為「高」，有無法判斷或成交量偏低為「中」，其餘為「低」。只標示，不影響分數與排名。
2. 替前 10 名寫 analysis.md：理由與風險，風險段落說明程式給的風險等級。數字一律引用代號，不查新聞，不寫買賣建議用語。
3. 執行 `uv run stock-report screen render`，檢查通過後產生 `screen_<篩選基準日>_ai.html`。

排序只反映固定公式，不代表公司價值或未來報酬。要深入了解某一檔時，再用 `/stock-report <代號>` 產生個股報告。篩選結果不寫入建議紀錄。

篩選公式改版後，舊的 `screen_*.facts.json` 無法再 render，請重新執行 `uv run stock-report screen`。

## 命令列參考

以下指令由 AI 在上述流程中自動執行，一般使用不需要手動操作；開發或除錯時可直接使用：

```sh
uv run stock-report 2330                      # 只產生資料報告與 facts.json，不含 AI 段落
uv run stock-report render 2330 --analysis reports/2330_2026-12-04.analysis.md
uv run stock-report review [--code 2330]
uv run stock-report screen                    # 全市場篩選，只產生排序報告與 facts.json
uv run stock-report screen render --analysis reports/screen_2026-12-04.analysis.md
uv run stock-report --help
```

- `stock-report <代號>`：
  - 可加 `--output <路徑>` 指定輸出位置，`--debug` 輸出每次對外請求的時間戳記。
  - 執行完會列出每個資料集的取得狀態。
- `render`：
  - 全部檢查通過才產生 `_ai.html`；原報告不變，也不重新抓資料。
  - 規則見 `openspec/specs/ai-analysis/spec.md`。
- `review`：只讀取紀錄，不修改紀錄。
- `screen`：
  - 可加 `--output <路徑>`、`--cache-dir <路徑>`。篩選參數固定，列在報告的篩選說明中。
  - 上市公司清單、加權指數、全市場本益比、一般業損益表、近 20 個交易日的每日收盤行情任一無法取得時，以結束碼 1 結束。
  - 規則見 `openspec/specs/stock-screener/spec.md`、`openspec/specs/screen-report/spec.md`。
- `screen render`：檢查規則與 `render` 類似，另禁止買賣建議用語與新聞引用；不寫入建議紀錄。

結束碼：

| 結束碼 | 意義 |
| --- | --- |
| 0 | 成功 |
| 1 | 必要資料無法取得或其他錯誤 |
| 2 | 命令列參數錯誤 |
| 3 | 代號不是上市股票 |
| 4 | analysis.md 未通過檢查（render、screen render） |

只支援上市股票。上櫃、興櫃股票與 ETF 不在範圍內。

## FinMind token（選用）

不設定 token 也能使用，此時以匿名身分請求，每小時上限 300 次。產生一份報告大約需要 30 次 FinMind 請求：本股約 10 次，5 家同業各 4 次。全市場篩選最多 200 次（40 家，每家 5 次）；與個股報告共用快取，當天已產生過報告的股票不再請求。額度用完時，其餘候選股標示未評分，報告照常產生。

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
| 全市場本益比、股價淨值比（篩選用） | 臺灣證券交易所 OpenAPI `BWIBBU_ALL` |
| 一般業綜合損益表（篩選用） | 臺灣證券交易所 OpenAPI `t187ap06_L_ci` |
| 每日收盤行情（篩選的成交量） | 臺灣證券交易所 `MI_INDEX`（`type=ALLBUT0999`） |

- 報告中每個區塊都會標示資料來源與資料日期，部分資料標示由 FinMind 提供。
- FinMind 回應「方案權限不足」或「額度用完」時，報告會如實標示該區塊無法取得，不會改用其他管道。
- 證交所的兩次請求之間至少間隔 3 秒。第一次產生某檔股票的報告約需 29 次證交所請求，約 1 分 30 秒；之後同一天重跑不發出請求，隔天約 7～20 次。
- 全市場篩選第一次約需 25 次證交所請求，約 1 分 15 秒；過去日期的每日收盤行情永久快取，之後每天約 5 次。

## 快取

- 抓過的原始回應存在 `.cache/`，可用 `--cache-dir` 指定其他位置。
- 過去月份的日成交永久有效。其他資料在該資料集的下一個預定更新時間之後才會重新抓取，所以同一天重跑不會再發出請求。

## 開發

```sh
uv run pytest
```

- 測試不連網，使用 `tests/fixtures/` 下的固定資料，說明見 `tests/fixtures/README.md`。
- 規格放在 `openspec/`。
- 送 PR 的流程、哪些修改要走 OpenSpec，見 `CONTRIBUTING.md`。
