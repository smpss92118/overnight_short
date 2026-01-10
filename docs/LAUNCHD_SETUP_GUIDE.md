# 隔日做空訊號管道 - LaunchD 部署指南

## 📋 快速概覽

完全自動化的隔日做空訊號生成系統，使用 macOS LaunchD 調度器替代 cron。

```
T日 16:00  → 股市收盤，數據更新
     ↓
T日 19:30  → LaunchD 自動執行管道
     ├─ 掃描 1500+ 支股票
     ├─ 計算 50 個因子
     ├─ 生成交易信號 (最多 20 檔)
     ├─ 計算資產配置 (50 萬上限, 1000 股/張)
     └─ 輸出清單
     ↓
T+1 09:00 → 交易員執行做空
```

---

## 🚀 快速開始

### 方法 1: 自動安裝（推薦）

```bash
cd /Users/sony/ml_stock/dilsy_short/overnight
bash scripts/setup_launchd.sh
```

該腳本會：
1. ✅ 驗證 plist 文件存在
2. ✅ 複製到 `~/Library/LaunchAgents/`
3. ✅ 加載 LaunchD 服務
4. ✅ 驗證配置成功
5. ✅ 顯示管理命令

### 方法 2: 手動安裝

```bash
# 1. 複製 plist 文件
cp /Users/sony/ml_stock/dilsy_short/overnight/com.sony.mlstock.overnight-signals.plist \
   ~/Library/LaunchAgents/

# 2. 設置正確權限
chmod 644 ~/Library/LaunchAgents/com.sony.mlstock.overnight-signals.plist

# 3. 加載服務
launchctl load ~/Library/LaunchAgents/com.sony.mlstock.overnight-signals.plist

# 4. 驗證
launchctl list | grep 'com.sony.mlstock.overnight-signals'
```

---

## 📊 執行結果

### 生成的文件

每個交易日下午執行後，在 `logs/daily_signals/` 目錄下生成：

#### 1. `{date}_execution.json` - 交易員執行清單

```json
{
  "date": "2025-12-30",
  "execution_date": "2025-12-31",
  "timestamp": "2026-01-01T19:30:00",
  "portfolio": {
    "max_value": 500000,
    "total_cost": 361900,
    "available_cash": 138100,
    "num_positions": 2
  },
  "positions": [
    {
      "rank": 1,
      "sid": "2344",
      "price": 83.7,
      "combined_score": 88.2,
      "num_positions": 2,      // 買 2 張
      "total_shares": 2000,    // 2000 股
      "position_cost": 167400  // 花費 $167,400
    },
    {
      "rank": 2,
      "sid": "2408",
      "price": 194.5,
      "combined_score": 87.2,
      "num_positions": 1,
      "total_shares": 1000,
      "position_cost": 194500
    }
  ]
}
```

#### 2. `{date}_report.txt` - 人類可讀清單

```
================================================================================
隔日做空訊號清單 - 2025-12-30 (執行日: 2025-12-31)
生成時間: 2026-01-01 19:30:00
================================================================================

【交易信號統計】
基礎信號: 3
高分信號: 352
最終信號: 2
平均綜合分數: 50.03
平均成交額: 31.76M

【流動性驗證】
通過驗證: 2
未通過驗證: 0
合規率: 100.0%

【資產配置】
最大投資額: $500,000
已分配: $361,900.00
可用現金: $138,100.00
配置持倉數: 2

【做空清單】(按綜合分數排序)
排名 代碼  名稱           價格      張數  股數   投資額      成交額  評分
-------------------------------------------------------------------------------------
 1   2344                  83.70    2   2000  $   167,400   33.93M   88.2
 2   2408                 194.50    1   1000  $   194,500   29.59M   87.2

================================================================================
清單結束 - 隔日開盤做空執行
================================================================================
```

#### 3. `{date}_stats.json` - 統計數據

```json
{
  "timestamp": "2026-01-01T19:30:00",
  "stats": {
    "date": "2025-12-30",
    "total_signals": 1913,
    "final_signals": 2,
    "base_signals": 3,
    "high_score_signals": 352,
    "avg_combined_score": 50.03,
    "avg_turnover": 31.76
  },
  "liquidity": {
    "total_signals": 2,
    "passed": 2,
    "failed": 0,
    "compliance_rate": 100.0,
    "avg_turnover": 31.76,
    "min_turnover": 29.59,
    "max_turnover": 33.93
  }
}
```

#### 4. `{date}_signals.csv` - 完整信號數據

包含所有計算的因子、評分和特性。

---

## 🛠️ 資產配置邏輯

系統自動計算每個信號的買入張數和成本：

### 算法

```
輸入:
  - 信號數量: N (按綜合分數從高到低排序)
  - 每個信號的股價: price_i
  - 最大投資額: max_value = $500,000
  - 每張股數: 1000 (台股標準)

計算每個信號的預算:
  budget_per_signal = max_value / N

計算能買的張數:
  num_positions_i = floor(budget_per_signal / (price_i × 1000))

計算成本:
  position_cost_i = num_positions_i × 1000 × price_i

調整 (防止超支):
  IF total_cost > max_value:
    重新計算剩餘預算中能買的張數
    IF num_positions < 1:
      跳過此信號
```

### 範例

**場景**: 2 個信號，$500,000 預算

```
信號 1 (綜合分數 88.2):
  價格: $83.70
  預算: $500,000 / 2 = $250,000
  能買張數: floor($250,000 / $83,700) = 2 張
  成本: 2 × 1000 × $83.70 = $167,400

信號 2 (綜合分數 87.2):
  價格: $194.50
  預算: $500,000 / 2 = $250,000
  能買張數: floor($250,000 / $194,500) = 1 張
  成本: 1 × 1000 × $194.50 = $194,500

總成本: $361,900 / $500,000 (72.4%)
可用現金: $138,100
```

---

## 📡 調度配置

### 執行時間

**每個交易日晚上 7:30** (19:30)

包括：
- 星期一 (Monday, weekday=1)
- 星期二 (Tuesday, weekday=2)
- 星期三 (Wednesday, weekday=3)
- 星期四 (Thursday, weekday=4)
- 星期五 (Friday, weekday=5)

排除：星期六、日

### 日誌位置

```
標準輸出: /Users/sony/ml_stock/logs/overnight_signals.log
標準錯誤: /Users/sony/ml_stock/logs/overnight_signals_error.log
```

### 失敗處理

- ✅ 失敗自動重啟（重啟間隔 5 分鐘）
- ✅ 錯誤日誌完整保存
- ✅ 成功執行則停止重試

---

## 🔧 日常管理

### 查看運行狀態

```bash
# 查看 launchd 服務列表
launchctl list | grep 'com.sony.mlstock.overnight-signals'

# 輸出示例:
# - 0 com.sony.mlstock.overnight-signals
# (PID 前面的 0 表示服務已成功運行)
```

### 監控日誌

```bash
# 實時監控標準輸出
tail -f /Users/sony/ml_stock/logs/overnight_signals.log

# 查看最近 50 行
tail -50 /Users/sony/ml_stock/logs/overnight_signals.log

# 查看錯誤
tail -50 /Users/sony/ml_stock/logs/overnight_signals_error.log

# 搜索特定日期的信號
grep "2025-12-30" /Users/sony/ml_stock/logs/overnight_signals.log
```

### 手動執行

```bash
# 完整路徑執行 (調試)
cd /Users/sony/ml_stock/dilsy_short/overnight
python3 src/pipeline/daily_signal_generator.py

# 指定日期
python3 src/pipeline/daily_signal_generator.py --date 2025-12-30

# 詳細日誌
python3 src/pipeline/daily_signal_generator.py --verbose
```

---

## 🔄 維護操作

### 卸載服務

```bash
launchctl unload ~/Library/LaunchAgents/com.sony.mlstock.overnight-signals.plist
```

### 重新加載服務

```bash
launchctl unload ~/Library/LaunchAgents/com.sony.mlstock.overnight-signals.plist
sleep 2
launchctl load ~/Library/LaunchAgents/com.sony.mlstock.overnight-signals.plist
```

### 編輯配置

Plist 文件位置：
- 安裝後: `~/Library/LaunchAgents/com.sony.mlstock.overnight-signals.plist`
- 源文件: `/Users/sony/ml_stock/dilsy_short/overnight/com.sony.mlstock.overnight-signals.plist`

編輯後需要重新加載：

```bash
# 卸載舊版本
launchctl unload ~/Library/LaunchAgents/com.sony.mlstock.overnight-signals.plist

# 複製新版本
cp /Users/sony/ml_stock/dilsy_short/overnight/com.sony.mlstock.overnight-signals.plist \
   ~/Library/LaunchAgents/

# 重新加載
launchctl load ~/Library/LaunchAgents/com.sony.mlstock.overnight-signals.plist
```

---

## 🚨 故障排除

### 問題 1: LaunchD 服務未運行

```bash
# 檢查狀態
launchctl list | grep 'com.sony.mlstock.overnight-signals'

# 如果輸出為空或 PID 為負數，嘗試重新加載
launchctl unload ~/Library/LaunchAgents/com.sony.mlstock.overnight-signals.plist
sleep 2
launchctl load ~/Library/LaunchAgents/com.sony.mlstock.overnight-signals.plist
```

### 問題 2: 查看詳細的 LaunchD 日誌

```bash
# 系統 LaunchD 日誌
log stream --predicate 'process == "com.sony.mlstock"' --level debug

# 或查看標準輸出/錯誤日誌
cat /Users/sony/ml_stock/logs/overnight_signals_error.log
```

### 問題 3: Python 環境問題

確保使用正確的 Python：

```bash
# 檢查 Python 路徑
which python3

# 應該是 /usr/bin/python3 或系統環境中的 Python

# 測試能否導入必要模組
python3 -c "import pandas, polars, numpy, sklearn; print('OK')"
```

### 問題 4: 權限問題

```bash
# 檢查 plist 文件權限
ls -l ~/Library/LaunchAgents/com.sony.mlstock.overnight-signals.plist

# 應該顯示 -rw-r--r-- (644)
# 如果不對，修正權限:
chmod 644 ~/Library/LaunchAgents/com.sony.mlstock.overnight-signals.plist
```

---

## 📈 配置調整

### 修改執行時間

編輯 `com.sony.mlstock.overnight-signals.plist`，修改 `StartCalendarInterval` 部分的 Hour 和 Minute：

```xml
<key>StartCalendarInterval</key>
<array>
  <dict>
    <key>Weekday</key>
    <integer>1</integer>      <!-- 星期一 -->
    <key>Hour</key>
    <integer>19</integer>     <!-- 小時 (19 = 晚上 7 點) -->
    <key>Minute</key>
    <integer>30</integer>     <!-- 分鐘 (30 = 30 分) -->
  </dict>
  <!-- 重複 5 次用於其他工作日 -->
</array>
```

### 修改資產配置上限

編輯 `src/pipeline/daily_signal_generator.py` 的 `__init__` 方法：

```python
# 修改這行
self.max_portfolio_value = 500000  # 改為想要的金額，例如 1000000
```

### 修改信號參數

編輯 `research/configs/pipeline_config.yaml` 中的 signal 部分：

```yaml
signal:
  combined_threshold: 80    # 百分位閾值 (0-100)
  max_positions_per_day: 20 # 每日最多持倉
  turnover_threshold: 20    # 流動性下限 (M)
```

---

## 📊 監控指標

每日執行後關注以下指標：

1. **信號數量**: 應該在 5-20 個之間
   - 過少 (<5): 市場信號不足，檢查因子
   - 過多 (>20): 限制到 20 檔

2. **流動性合規**: 應該是 100%
   - 如果 <100%: 某些信號低於 20M 成交額，需要調查

3. **資產利用率**: `total_cost / max_value`
   - 目標: 60-90%
   - 太低: 可增加信號數量限制
   - 太高: 可降低最大投資額

4. **綜合分數**: 應該在 40-100 之間
   - 平均 <40: 市場狀況差，可能無機會

---

## 💡 最佳實踐

1. **日常檢查 (每天 9:00)**
   ```bash
   cat logs/daily_signals/$(date -d yesterday +%Y%m%d)_execution.json | jq .
   ```

2. **每周審計**
   ```bash
   ls -la logs/daily_signals/ | tail -10
   ```

3. **月度績效評估**
   - 統計信號準確率
   - 對比實際交易成本
   - 評估整體策略

4. **定期更新文檔**
   - 記錄配置更改
   - 保存 LaunchD 日誌
   - 保存執行結果備份

---

## 📞 支持和聯絡

如遇問題，按以下順序排查：

1. **檢查日誌**: `tail -f /Users/sony/ml_stock/logs/overnight_signals*.log`
2. **驗證服務**: `launchctl list | grep overnight`
3. **手動測試**: `python3 src/pipeline/daily_signal_generator.py`
4. **查看 plist**: `cat ~/Library/LaunchAgents/com.sony.mlstock.overnight-signals.plist`

---

**版本**: 1.0
**最後更新**: 2026-01-01
**狀態**: ✅ 生產就緒
