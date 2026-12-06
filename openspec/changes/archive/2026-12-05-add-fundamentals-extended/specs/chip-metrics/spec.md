# Spec Delta

## ADDED Requirements

### Requirement: 外資持股比例來源值與推估值並列

系統 SHALL 以 FinMind `TaiwanStockShareholding` 最新一筆資料，輸出兩種外資持股比例：

```
來源值(%) = ForeignInvestmentSharesRatio
推估值(%) = ForeignInvestmentShares ÷ 已發行普通股數 × 100
```

- **來源值**：主值，附上該筆資料日期，以及發行股數的申報日（`RecentlyDeclareDate`）。
- **推估值**：已發行普通股數取自證交所上市公司清單。結果四捨五入到小數第 2 位，MUST 標示「推估」，並寫出算法與兩個資料的日期。
- 已發行普通股數缺值或為 0 時，推估值為缺值。

#### Scenario: 兩種比例並列

- **WHEN** 2408 在 2026-12-04 的外資持股 495,006,716 股、來源比例 15.97%（發行股數申報日 2026-05-12），上市公司清單的已發行普通股數為 3,450,205,894 股
- **THEN** 報告顯示來源值 15.97%（註明申報日 2026-05-12），以及推估值 14.35%，並標示推估與算法

### Requirement: 借券賣出餘額以張為單位

系統 SHALL 以 FinMind `TaiwanDailyShortSaleBalances` 的 `SBLShortSalesCurrentDayBalance` 作為借券賣出餘額。該欄位單位為股，系統 MUST 換算成張：

```
借券賣出餘額（張）= 借券賣出餘額股數 ÷ 1000（四捨五入到整數）
```

這個資料集的 `SBLShortSalesShortSales` 等其他欄位不使用。系統 MUST NOT 以 `TaiwanStockSecuritiesLending`（借券成交明細）代替。

#### Scenario: 換算張數

- **WHEN** 2408 在 2026-12-04 的 `SBLShortSalesCurrentDayBalance` 為 92,888,749
- **THEN** 借券賣出餘額為 92,889 張

### Requirement: 借券賣出餘額的增減

系統 SHALL 依下式計算，所有餘額都使用股數：

```
日增減(t)  = 借券賣出餘額(t) − 借券賣出餘額(前一交易日)
N 日變化   = 借券賣出餘額(t) − 借券賣出餘額(t−N)，N = 5、20
```

- 前一交易日為序列中的前一筆，不使用來源的前日餘額欄位（`SBLShortSalesPreviousDayBalance`）。
- 換算張數時，先算出股數差，再除以 1000 四捨五入。
- 序列第一筆的日增減為缺值。
- 資料不足 N+1 筆時，以最早一筆為基準並標註實際天數。

#### Scenario: 日增減加總一致

- **WHEN** 計算最近 5 個交易日的借券賣出日增減
- **THEN** 這 5 日的股數增減加總等於 5 日變化

### Requirement: 借券賣出相對規模

系統 SHALL 依下式計算借券賣出的相對規模，結果四捨五入到小數第 2 位：

```
借券賣出占已發行股數(%) = 借券賣出餘額股數 ÷ 已發行普通股數 × 100
借券賣出 ÷ 融券（倍）   = SBLShortSalesCurrentDayBalance ÷ MarginShortSalesCurrentDayBalance
```

- 借券賣出占已發行股數：已發行普通股數取自證交所上市公司清單。MUST 標示「推估」並寫出算法。
- 借券賣出 ÷ 融券：兩者取自同一資料集的同一日。融券餘額為 0 時為缺值，並註明「無融券餘額」。

#### Scenario: 相對融券的倍數

- **WHEN** 2408 在 2026-12-04 的借券賣出餘額 92,888,749 股、融券餘額 1,905,000 股
- **THEN** 借券賣出 ÷ 融券為 48.76 倍

#### Scenario: 占已發行股數

- **WHEN** 借券賣出餘額 92,888,749 股，已發行普通股數 3,450,205,894 股
- **THEN** 借券賣出占已發行股數為 2.69%，標示推估並寫出算法
