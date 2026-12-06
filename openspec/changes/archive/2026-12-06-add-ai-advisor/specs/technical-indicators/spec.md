# Spec Delta

## MODIFIED Requirements

### Requirement: 參考價位不得帶有建議性質

Python 產生的前高前低、均線位置、成交量分布 SHALL 只以數值、日期、區間與計算方式呈現。這些輸出（報告的資料區塊與 facts.json）MUST NOT 被標記或描述為支撐、壓力、買點、賣點、目標價、停損或任何價格預測。

AI 段落可以依 `ai-analysis` 規格的「用語規則」，引用這些價位的代號，並稱之為支撐或壓力，但必須寫出方法。

#### Scenario: 標籤用語

- **WHEN** 系統輸出成交量最大的前 3 個區間
- **THEN** 其標籤為「近 120 日成交量集中區間」之類的客觀描述，不含「支撐」「壓力」等字樣

#### Scenario: facts.json 的描述

- **WHEN** 檢視 facts.json 中 `vp.1.low` 的 `note`
- **THEN** 描述為「近 120 日成交量集中區間第 1 名下緣」之類的客觀文字，不含「支撐」
