# 實時日信號生成管道 - 使用指南

## 📋 概述

實時日信號生成管道是完全自動化的系統，每個交易日自動生成下一日的交易信號。

```
流程:
T日 下午 5:00     ← 股市收盤，數據就緒
      ↓
T日 晚上 8:00     ← 管道執行 (自動)
      ├─ 加載前一日數據
      ├─ 計算因子
      ├─ 生成信號
      ├─ 驗證流動性
      └─ 輸出報告
      ↓
T+1日 早上 9:00   ← 交易員獲得信號清單
      ├─ 審核確認
      └─ 下單執行
```

---

## 🚀 快速開始

### 1. 手動測試 (驗證系統)

```bash
# 生成今日信號
python src/pipeline/daily_signal_generator.py

# 生成特定日期信號 (測試模式)
python src/pipeline/daily_signal_generator.py --date 2026-01-02

# 詳細日誌輸出
python src/pipeline/daily_signal_generator.py --verbose
```

### 2. 查看輸出文件

```bash
# 信號列表 (CSV)
cat logs/daily_signals/20260102_signals.csv

# 統計數據 (JSON)
cat logs/daily_signals/20260102_stats.json

# 執行清單 (JSON - 用於交易)
cat logs/daily_signals/20260102_execution.json

# 報告 (易讀)
cat logs/daily_signals/20260102_report.txt
```

### 3. 設置自動調度

```bash
# 查看現有 cron jobs
crontab -l

# 使用帮助脚本自動配置
bash scripts/setup_daily_pipeline.sh --auto-setup

# 或手動編輯 crontab
crontab -e

# 添加這一行:
# 0 20 * * 1-5 cd /path/to/overnight && python3 src/pipeline/daily_signal_generator.py >> logs/cron_execution.log 2>&1
```

---

## 📊 輸出文件詳解

### 1. Signals (CSV)
完整的信號數據，包括所有特徵和分數。

```csv
sid,name,date,open,high,low,close,volume,turnover,is_limit_up,base_signal,combined_score,high_score_signal,position_limit_signal,final_signal,...
2330,台積電,2026-01-02,630,635,625,632,5000000,316.0,False,True,85.5,True,True,True,...
```

**欄位說明:**
- `base_signal`: 是否通過成交額篩選 (>20M)
- `combined_score`: 5因子的百分位加權分數 (0-100)
- `high_score_signal`: 分數 >= 80 百分位?
- `position_limit_signal`: 是否在每日 20 檔限制內?
- `final_signal`: 是否最終入選?

### 2. Stats (JSON)
統計數據與流動性報告。

```json
{
  "timestamp": "2026-01-02T20:00:00",
  "stats": {
    "date": "2026-01-01",
    "total_signals": 500,
    "final_signals": 15,
    "base_signals": 200,
    "high_score_signals": 45,
    "avg_combined_score": 50.2,
    "avg_turnover": 36.53
  },
  "liquidity": {
    "total_signals": 15,
    "passed": 15,
    "failed": 0,
    "compliance_rate": 100.0,
    "avg_turnover": 36.53,
    "min_turnover": 20.0,
    "max_turnover": 122.19,
    "below_alert": 4
  }
}
```

### 3. Execution (JSON) - ⭐ 最重要
交易員使用的清單，包含要買入的股票。

```json
{
  "date": "2026-01-01",
  "execution_date": "2026-01-02",
  "timestamp": "2026-01-02T20:00:00",
  "num_signals": 15,
  "signals": [
    {
      "sid": "2330",
      "name": "台積電",
      "price": 632.0,
      "turnover": 316.0,
      "combined_score": 85.5
    },
    ...
  ]
}
```

**使用方式:**
1. 交易員早上 9:00 查看此文件
2. 驗證股票代碼與名稱
3. 檢查成交額要求
4. 下單: 每支股票 T+1 開盤時做空

### 4. Report (TXT)
人類可讀的每日報告。

```
═══════════════════════════════════════════════════════
日信號生成報告 - 2026-01-01
生成時間: 2026-01-02 20:00:00
═══════════════════════════════════════════════════════

【交易信號統計】
基礎信號: 200
高分信號: 45
最終信號: 15
平均綜合分數: 50.20
平均成交額: 36.53M

【流動性驗證】
通過驗證: 15
未通過驗證: 0
合規率: 100.0%
警告信號: 4

【信號明細】
代碼  名稱       價格   成交額   綜合分數
2330  台積電     632.00  316.00M  85.50
...

═══════════════════════════════════════════════════════
```

---

## 🛠️ 配置說明

### 訊號參數 (pipeline_config.yaml)

```yaml
signal:
  factors: [5個最優因子]
  weights: {均等加權, 各 20%}
  combined_threshold: 80      # 百分位篩選
  max_positions_per_day: 20   # 每日持倉限制
  turnover_threshold: 20      # 成交額下限 (M)
```

**為什麼這些參數?**
- 5個因子: Exp_001 驗證最優
- 80%閾值: 品質與數量的最佳平衡
- 20檔限制: 風險管理 (單日最多 20 支)
- 20M成交額: 流動性保證

### 調度設置

```yaml
schedule:
  signal_generation_time: "20:00"      # 每晚 8 點
  timezone: "Asia/Taipei"
  days_of_week: [0, 1, 2, 3, 4]        # 週一到週五
```

**為什麼晚上 8 點?**
- 5:00 PM: 股市收盤
- 5:00-8:00 PM: 數據處理時間
- 8:00 PM: 信號生成完成
- 隔日 9:00 AM: 交易員執行

### 流動性檢查

```yaml
liquidity:
  min_turnover: 20        # 硬性要求
  alert_threshold: 25     # 警告閾值
  target_avg_turnover: 30 # 目標
```

**執行邏輯:**
- 信號必須 >= 20M (硬性)
- 否則不能入選 (fail)
- 如果 < 25M 但 >= 20M (warning)
- 監控平均是否 > 30M

---

## 📈 監控與告警

### 自動監控指標

1. **信號數量**
   - 目標: 10-20 個信號/天
   - 警告: < 5 個信號 (可能信號質量問題)
   - 異常: 信號數 < (平均 - 3×標準差)

2. **流動性合規**
   - 目標: 100% 符合 >20M
   - 警告: < 80% 合規率
   - 自動停止: 如果有 0% 合規

3. **綜合分數**
   - 監控平均分數
   - 異常: 平均分數驟降 (< 40)

### 異常檢測

```python
if signal_count < mean - 3 * std:
    alert("信號數異常低, 檢查因子計算")

if liquidity_compliance < 80:
    alert("流動性不合規, 需要人工檢查")

if avg_score < 40:
    alert("信號質量下降, 市場可能變化")
```

---

## 🔧 故障排除

### 常見問題

**Q: 管道沒有執行 (Cron)**
```bash
# 檢查 cron 是否運行
ps aux | grep cron

# 查看 cron 日誌
log show --predicate 'process == "cron"' --last 1h

# 手動執行測試
python3 src/pipeline/daily_signal_generator.py
```

**Q: 數據缺失或錯誤**
```bash
# 檢查數據文件是否存在
ls data/raw/daily_quotes_parquet/

# 查看最新日期
ls -la data/raw/daily_quotes_parquet/ | tail -10

# 重新運行管道
python3 src/pipeline/daily_signal_generator.py --verbose
```

**Q: 信號數異常少/多**
```bash
# 檢查流動性要求是否太嚴格
# 修改 pipeline_config.yaml 的 turnover_threshold

# 檢查百分位閾值
# 80% 是最優, 修改需謹慎

# 監控因子計算是否正確
python3 -c "from src.analysis.factor_engine import FactorEngine; ..."
```

**Q: Cron 郵件報告很多錯誤**
```bash
# 檢查 Python 環境路徑
which python3

# 使用完整路徑在 crontab 中
/usr/bin/python3 instead of python3

# 檢查環境變數是否設置
export PYTHONPATH=/path/to/project
```

---

## 📝 日誌檢查

### 查看執行日誌

```bash
# 實時日誌
tail -f logs/daily_signals.log

# 最近 100 行
tail -100 logs/daily_signals.log

# 搜索錯誤
grep "ERROR" logs/daily_signals.log

# Cron 執行日誌
tail -f logs/cron_execution.log
```

### 日誌示例

```
2026-01-02 20:00:00 - __main__ - INFO - Starting daily signal generation for 2026-01-01
2026-01-02 20:00:01 - __main__ - INFO - Step 1: Loading data...
2026-01-02 20:00:05 - utils.data_loader - INFO - Loaded 1500 records for 2026-01-01
2026-01-02 20:00:10 - __main__ - INFO - Step 2: Computing factors...
2026-01-02 20:00:15 - analysis.factor_engine - INFO - Computed 50 factors
2026-01-02 20:00:20 - __main__ - INFO - Step 3: Generating signals...
2026-01-02 20:00:25 - strategy.signal_generator - INFO - Generated 200 signals
2026-01-02 20:00:30 - __main__ - INFO - Generated 15 final signals
2026-01-02 20:00:35 - __main__ - INFO - ✅ Daily signal generation completed successfully!
```

---

## 🚀 部署檢查清單

### 初始設置
- [ ] 克隆項目到生產伺服器
- [ ] 安裝依賴: `pip install -r requirements.txt`
- [ ] 測試管道: `python3 src/pipeline/daily_signal_generator.py`
- [ ] 驗證輸出文件格式

### 自動化設置
- [ ] 配置 cron job: `bash scripts/setup_daily_pipeline.sh --auto-setup`
- [ ] 測試 cron 執行: 等待下一個計劃時間或手動觸發
- [ ] 驗證日誌文件: `logs/cron_execution.log`

### 監控設置
- [ ] 設置日誌監控 (tail, grep)
- [ ] 配置告警系統 (optional)
- [ ] 建立備份機制 (保存 90+ 天歷史)

### 後續運維
- [ ] 每日檢查執行狀況
- [ ] 每周審計信號質量
- [ ] 每月對比績效與預期
- [ ] 定期更新文檔

---

## 💡 最佳實踐

### 1. 日常操作
```bash
# 每天早上 9:00 檢查信號
cat logs/daily_signals/$(date -d yesterday +%Y%m%d)_execution.json | jq .

# 監控管道執行
tail -20 logs/daily_signals.log
```

### 2. 信號驗證
```
執行前檢查清單:
□ 信號數量在 10-20 之間?
□ 所有信號流動性 > 20M?
□ 沒有明顯異常股票?
□ 報告時間戳正常?
```

### 3. 故障恢復
```
如果管道失敗:
1. 檢查日誌: tail logs/daily_signals.log
2. 手動執行: python3 src/pipeline/daily_signal_generator.py
3. 檢查數據: ls data/raw/daily_quotes_parquet/
4. 如果仍失敗: 聯繫開發人員

預期：5 分鐘內恢復
```

---

## 📞 支持

如遇問題，請檢查:
1. 日誌文件 (`logs/daily_signals.log`)
2. 配置文件 (`research/configs/pipeline_config.yaml`)
3. 本指南的故障排除部分

---

**版本**: 1.0
**最後更新**: 2026-01-02
**狀態**: ✅ Production Ready
