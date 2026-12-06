# Tasks

## 1. 專案設定

- [x] 1.1 依 design 第 6 節改寫 `openspec/config.yaml` 的 context：「不提供投資建議」一整段換成用語規則，其他規則不變。驗證：`openspec validate --specs` 通過，且人工檢視新文字與 design 一致。
- [x] 1.2 `.gitignore` 加入 `records/`。驗證：建立 `records/advice.jsonl` 後，`git status` 不會列出它。

## 2. facts.json（ai-analysis）

- [x] 2.1 新增 `src/stock_report/ai/facts.py`：
  - `FACT_KEYS` 依 spec 的四個代號群組列出全部代號。
  - `build_facts(context, inp)` 為每個代號產生值、單位、日期、來源。
  - 缺值、無法取得、不適用時，`value` 為 null，`note` 寫原因。

  驗證：`uv run pytest tests/test_facts.py`，涵蓋：
  - `FACT_KEYS` 與 spec 列出的代號完全一致：測試解析 `openspec` 中的 spec 表格來比對
  - 2408 樣本的 `ma.20`、`vp.1.low`、`inst.trust.streak`、`val.per.pct_10y`、`peer.2330.per`
  - 2881 的 `fin.ttm.gross_margin` 為 null，並寫明不適用的原因
- [x] 2.2 CLI 在報告旁輸出 facts.json，以固定格式序列化。HTML 加上 `facts-sha256` meta 與 `<!--AI-SECTIONS-->` 標記。驗證：`uv run pytest tests/test_cli.py -k facts`，涵蓋：
  - spec 的「產生 facts.json」
  - `--output /tmp/a.html` 時，facts.json 輸出為 `/tmp/a.facts.json`
  - 雜湊與 meta 一致

## 3. analysis.md 檢查（ai-analysis）

- [x] 3.1 新增 `src/stock_report/ai/analysis.py`，解析 front matter 與段落樹，檢查標題的名稱與順序，並支援「長期資料不足」的單行寫法。驗證：`uv run pytest tests/test_analysis.py -k "structure or insufficient"`，涵蓋 spec 的「缺少失效條件」「新上市公司」。
- [x] 3.2 實作代號與裸數字檢查。驗證：`uv run pytest tests/test_analysis.py -k "keys or numbers"`，涵蓋：
  - spec 的「引用代號」「直接寫數字」「新聞中的數字」「不存在的代號」「缺值代號」
  - 日期、期間長度、`MA20` 等允許的寫法不誤判
- [x] 3.3 實作方向、失效條件、適用期間的格式檢查。驗證：`uv run pytest tests/test_analysis.py -k "direction or invalidation or period"`，涵蓋 spec 的「失效條件格式」「沒有失效條件的建議」，以及不允許的方向值。
- [x] 3.4 實作用語規則、新聞格式，以及「新聞數字不得取代事實」的檢查。驗證：`uv run pytest tests/test_analysis.py -k "wording or news"`，涵蓋 spec 的以下情境：
  - 「支撐沒有依據」「保證性用語」
  - 「缺網址」「引用不存在的新聞」
  - 「用新聞的營收數字」「法說會的財測指引」「新聞中與事實無關的數字」
  - 目標價未引用 `val.*`
- [x] 3.5 檢查結果一次彙總，附行號。驗證：`uv run pytest tests/test_analysis.py -k multiple`，涵蓋 spec 的「多個問題」。

## 4. render 合併（ai-analysis、stock-report）

- [x] 4.1 實作 render：找最新報告、核對 facts.json 雜湊、把 analysis.md 轉成 HTML 並代入代號、插入三個 AI 區塊、替換免責聲明、輸出 `_ai.html`。驗證：`uv run pytest tests/test_render.py`，涵蓋 spec 的以下情境：
  - 「合併」：不發出網路請求
  - 「facts.json 被改過」
  - 「標示」
  - 「render 的報告」：18 個區塊的順序
  - 「AI 報告」的免責聲明
  - 合併後仍無外部資源：新聞的 `<a href>` 除外
- [x] 4.2 CLI 子指令分派：`render`、`review` 與既有的 `stock-report <代號>` 並存，新增結束碼 4。驗證：`uv run pytest tests/test_cli.py -k "render or subcommand"`，涵蓋：
  - spec 的「render 找不到報告」「analysis.md 未通過檢查」（結束碼 4）
  - 既有 CLI 測試全部通過，代表相容

## 5. 資料區塊用語與免責聲明（stock-report、technical-indicators）

- [x] 5.1 合規測試改為只掃描資料區塊，排除三個 AI 區塊與免責聲明。資料報告的免責聲明文字不變。facts.json 的 `note` 不含「支撐」「壓力」。驗證：`uv run pytest tests/test_report_compliance.py`，涵蓋：
  - spec 的「資料區塊用語檢查」「AI 段落不受此限」「資料報告」
  - technical-indicators 的「facts.json 的描述」

## 6. 建議紀錄與 review（advice-tracking）

- [x] 6.1 新增 `ai/records.py`：render 成功時寫入短期與長期紀錄（長期資料不足時不寫），失敗時不寫，自動建立 `records/`。驗證：`uv run pytest tests/test_records.py`，涵蓋 spec 的「寫入兩筆」「render 失敗」「失效條件代入數值」「首次寫入」。
- [x] 6.2 新增 `ai/review.py` 與 `stock-report review`：
  - 取同一份報告最新的一筆。
  - 計算期末日。
  - 評估失效條件與方向，註明除權息影響。
  - 分開輸出短期與長期的統計，不寫任何檔案。

  驗證：`uv run pytest tests/test_review.py`，以手寫的紀錄與日成交資料涵蓋 spec 的以下情境：
  - 「修正後重新 render」「短期到期」「尚未到期」
  - 「觸發」「偏多一致」
  - 「統計」（30.00%、62.50%）「沒有紀錄」

## 7. Skill 與文件

- [x] 7.1 依 design 第 7 節改寫 `.claude/skills/stock-report/SKILL.md`：完整流程、新聞只補充 facts.json 沒有的內容、重試 3 次、規格清單加入 `ai-analysis`、`advice-tracking`，移除「不加入任何買賣看法」。驗證：
  - 人工檢視 SKILL.md 只有步驟、沒有規則內容
  - archive 後以 `ls` 確認每個引用的規格路徑都存在
- [x] 7.2 更新 README：AI 流程、`render`／`review` 用法、結束碼 4、`records/` 的說明，以及免責聲明與《證券投資信託及顧問法》的提醒。驗證：人工檢視與 spec 一致。

## 8. 整合驗證

- [x] 8.1 執行 `uv run pytest -W error`，確認全部測試在不連網的情況下通過。
- [x] 8.2 實機走一次完整流程：
  1. 執行 `uv run stock-report 2408`。
  2. 依 SKILL.md 寫 analysis.md，並搜尋真實新聞。
  3. 執行 `uv run stock-report render 2408 --analysis …`。

  驗證：
  - render 成功，`_ai.html` 有三個 AI 區塊與新的免責聲明。
  - `records/advice.jsonl` 多了兩筆。
  - render 過程沒有發出網路請求（以 debug log 確認）。
- [x] 8.3 執行 `uv run stock-report review`。驗證：剛寫入的兩筆列為「尚未到期」，結束碼為 0。
- [x] 8.4 執行 `openspec validate add-ai-advisor --strict`。驗證：輸出 valid。

## Workflow follow-up

- 實作完成且檢查通過後執行 archive，把 `ai-analysis`、`advice-tracking` 兩份新規格，以及修改後的 `stock-report`、`technical-indicators`，併入 `openspec/specs/`。
