## ADDED Requirements

### Requirement: 全市場篩選命令

除了「命令列介面」列出的命令，系統 SHALL 提供 `stock-report screen` 與 `stock-report screen render --analysis <檔案>`，選項、輸出與結束碼依 `screen-report` 規格。第一個參數為 `screen` 時，系統 MUST NOT 把它當成股票代號查詢上市公司清單。

#### Scenario: screen 不視為代號

- **WHEN** 使用者執行 `stock-report screen`
- **THEN** 系統執行全市場篩選，不回報「不支援的代號」，結束碼不是 3
