# Spec Delta

## ADDED Requirements

### Requirement: 資料區塊的用語

Python 產生的資料區塊（標題到附錄中，除了 AI 短期分析、AI 長期建議、新聞與事件以外的所有區塊）SHALL 只呈現數值、日期、區間與計算方式。這些區塊 MUST NOT 包含以下內容：

- 買賣建議、目標價、價格預測、多空判斷或評分
- 「支撐」「壓力」「買點」「賣點」「目標價」「停損」「建議買進」「建議賣出」等用語

AI 段落的用語另依 `ai-analysis` 規格的「用語規則」。

#### Scenario: 資料區塊用語檢查

- **WHEN** 掃描報告中所有 Python 產生的區塊文字，不含免責聲明
- **THEN** 不含上述任何用語

#### Scenario: AI 段落不受此限

- **WHEN** render 產生的報告中，AI 短期分析寫「月線 2,222.25 元為支撐（均線）」
- **THEN** 資料區塊用語檢查不掃描該段落，該段落改依 `ai-analysis` 的用語規則檢查

### Requirement: 免責聲明

報告 SHALL 在開頭與結尾顯示免責聲明：

- `stock-report <代號>` 產生的報告，沒有 AI 段落，維持：「本報告僅整理公開資料與依公式計算之數值，不構成投資建議。」
- render 產生的報告，含 AI 段落，改用 `ai-analysis` 規格「AI 段落的標示與免責聲明」規定的文字。

#### Scenario: 資料報告

- **WHEN** 開啟 `stock-report 2408` 產生的報告
- **THEN** 開頭與結尾都是「本報告僅整理公開資料與依公式計算之數值，不構成投資建議。」

#### Scenario: AI 報告

- **WHEN** 開啟 `stock-report render 2408` 產生的報告
- **THEN** 開頭與結尾都是含《證券投資信託及顧問法》提醒的 AI 免責聲明

## MODIFIED Requirements

### Requirement: 命令列介面

系統 SHALL 提供以下命令：

- `stock-report <代號>`：產生報告與 facts.json。接受 `--output <路徑>`（報告輸出路徑）與 `--cache-dir <路徑>`（快取目錄）。
- `stock-report render <代號> --analysis <檔案>`：合併 AI 段落，可用 `--report <路徑>` 指定報告，`--output <路徑>` 指定輸出。
- `stock-report review`：評估到期的建議紀錄，可用 `--code <代號>` 篩選。

未指定時，報告輸出到 `reports/<代號>_<報告基準日>.html`，快取放在 `.cache/`。結束碼：

| 結束碼 | 情況 |
| --- | --- |
| 0 | 成功 |
| 1 | 必要資料無法取得或其他錯誤 |
| 2 | 命令列參數錯誤（例如缺少代號、未知選項） |
| 3 | 輸入代號不支援 |
| 4 | analysis.md 未通過檢查 |

#### Scenario: 成功產生

- **WHEN** 使用者執行 `stock-report 2330`，且報告基準日為 2026-12-04
- **THEN** 系統產生 `reports/2330_2026-12-04.html` 與 `reports/2330_2026-12-04.facts.json`，印出檔案路徑，結束碼為 0

#### Scenario: 指定輸出路徑

- **WHEN** 使用者執行 `stock-report 2330 --output /tmp/a.html`
- **THEN** 報告寫到 `/tmp/a.html`，facts.json 寫到 `/tmp/a.facts.json`

#### Scenario: 不支援的代號

- **WHEN** 使用者執行 `stock-report 6488`，而 6488 不是上市股票
- **THEN** 系統不產生報告，結束碼為 3

#### Scenario: 參數錯誤

- **WHEN** 使用者執行 `stock-report` 而沒有提供代號
- **THEN** 系統顯示用法說明，結束碼為 2

#### Scenario: render 找不到報告

- **WHEN** 使用者執行 `stock-report render 2408 --analysis a.md`，但 `reports/` 中沒有 2408 的報告
- **THEN** 系統提示先執行 `stock-report 2408`，結束碼為 1

#### Scenario: analysis.md 未通過檢查

- **WHEN** render 時 analysis.md 有無效代號
- **THEN** 系統列出問題，不產生報告，結束碼為 4

### Requirement: 報告區塊與順序

報告 SHALL 依序包含以下區塊。各區塊的內容另由「核心區塊的內容」「價格與技術指標區塊的內容」「延伸區塊的內容」「市場對照區塊的內容」規定；AI 區塊依 `ai-analysis` 規格。標示「僅 render」的區塊只出現在 render 產生的報告。

1. 標題與免責聲明
2. 基本資訊
3. AI 短期分析（僅 render）
4. AI 長期建議（僅 render）
5. 新聞與事件（僅 render）
6. 價格與技術指標
7. 參考價位
8. 大盤與類股比較
9. 三大法人
10. 外資持股
11. 融資融券
12. 借券賣出
13. 月營收
14. 財務報表
15. 估值
16. 同業比較
17. 股利
18. 資料來源與計算方式附錄

#### Scenario: 區塊完整

- **WHEN** 所有資料集都成功取得，執行 `stock-report <代號>`
- **THEN** 報告依上述順序包含除了「僅 render」以外的 15 個區塊

#### Scenario: render 的報告

- **WHEN** render 成功
- **THEN** 報告依上述順序包含全部 18 個區塊，三個 AI 區塊位於基本資訊之後

#### Scenario: 新區塊無法取得

- **WHEN** 現金流量表因連線失敗而無法取得，損益表與資產負債表成功
- **THEN** 財務報表區塊照常顯示，依賴現金流量表的欄位顯示「無法取得：連線失敗」，其他區塊不受影響

#### Scenario: 市場對照區塊無法取得

- **WHEN** 加權指數與全市場收盤行情都無法取得
- **THEN** 大盤與類股比較、同業比較兩個區塊保留標題並顯示無法取得及原因，其他區塊照常產生

## REMOVED Requirements

### Requirement: 不提供投資建議

**Reason**：專案決定讓 AI 在報告中提出短期分析與長期建議（2026-12-06 使用者同意）。原規定同時涵蓋 Python 資料區塊與整份報告。

**Migration**：
- Python 資料區塊的限制移到新的「資料區塊的用語」。
- 免責聲明移到新的「免責聲明」，資料報告的文字不變。
- AI 段落改依 `ai-analysis` 規格的「用語規則」與「AI 段落的標示與免責聲明」。
- 原本的禁用詞測試改為只掃描資料區塊。
