# Dilsy Short - 每日做空交易流水線

本專案旨在自動化抓取台灣股市（上市、上櫃）數據，計算多因子評分，並生成每日精選做空信號。

## 1. 程式碼架構

專案採用模組化設計，核心邏輯位於 `src/` 中，運行腳本與資料分別存放。

```text
.
├── Agent.md              # Agent 運作規範與技術準則
├── README.md             # 專案說明文件 (本文件)
├── daily_pipeline.py     # 主程式：每日自動化運行入口
├── requirements.txt      # 專案依賴套件
├── archive/              # 輔助腳本與歷史工具 (非日常運行所需)
├── data/                 # 資料存放區
│   ├── raw/              # 原始資料 (Parquet 格式)
│   ├── reports/          # 計算產出的中間分數與報告
│   └── daily_short_signals/ # 每日生成的交易信號 (JSON)
├── logs/                 # 執行日誌
└── src/                  # 核心原始碼
    ├── crawlers/         # 市場資料爬蟲 (TWSE, TPEX, 法人籌碼, 處置股)
    ├── data/             # 資料驗證與處理工具
    ├── factors/          # 技術與籌碼因子計算
    ├── strategy/         # 回測、選股邏輯與研究腳本
    └── analysis/         # 效能基準分析
```

## 2. 爬蟲抓取資料說明

主程式 `daily_pipeline.py` 每日會抓取以下資料源：

- **上市行情 (TWSE)**：包含成交量、成交值、開高低收等。
- **上櫃行情 (TPEX)**：包含成交量、成交值、開高低收等。
- **三大法人買賣超**：包含外資、投信、自營商的買進、賣出及淨額。
- **處置股票資訊**：標記當前是否處於處置狀態（用於風險控管）。

## 3. Parquet 資料欄位定義

### 日行情資料 (`data/raw/daily_quotes_parquet/`)

| 欄位名稱 | 說明 |
| :--- | :--- |
| `stock_id` | 股票代碼 |
| `stock_name` | 股票名稱 |
| `trade_volume` | 成交股數 |
| `trade_value` | 成交金額 |
| `open_price` | 開盤價 |
| `high_price` | 最高價 |
| `low_price` | 最低價 |
| `close_price` | 收盤價 |
| `change` | 漲跌價差 |
| `transaction` | 成交筆數 |
| `avg_price` | 成交均價 |
| `date` | 交易日期 |
| `market` | 市場分類 (TWSE/TPEX) |
| `is_disposition` | 是否為處置股 (Boolean) |

### 三大法人資料 (`data/raw/institutional_parquet/`)

| 欄位名稱 | 說明 |
| :--- | :--- |
| `stock_id` | 股票代碼 |
| `stock_name` | 股票名稱 |
| `foreign_buy` | 外資買進股數 |
| `foreign_sell` | 外資賣出股數 |
| `foreign_net` | 外資買賣超股數 |
| `trust_buy` | 投信買進股數 |
| `trust_sell` | 投信賣出股數 |
| `trust_net` | 投信買賣超股數 |
| `dealer_net` | 自營商買賣超股數 |
| `total_net` | 三大法人合計買賣超股數 |
| `date` | 交易日期 |
| `market` | 市場分類 |

---

## 4. 運行規範 (根據 Agent.md)

- **語系**：輸出與文件皆為 **繁體中文**。
- **技術**：**Polars** 優先於 Pandas，**Parquet** 優先於 CSV。
- **品質**：任何數據研究前必須執行數據健康度檢查。
