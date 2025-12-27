# 高勝率做空策略 - 實盤部署指南

## 執行概述

本文檔提供從回測模型到實際交易執行的完整部署路線圖。Phase 4動態權重版本已驗證可用於實盤交易。

**風險聲明：** 此策略涉及做空操作，風險較大。務必進行小額測試，並配備完整的風控機制。

---

## 第一部分：系統架構

### 1.1 數據流架構

```
┌─────────────────┐
│  市場數據源      │ (TWSE API / Yahoo Finance / 自建爬蟲)
└────────┬────────┘
         │
┌────────▼──────────────┐
│  DataFactory          │ (數據預處理 + 風險過濾)
│  - 價格數據           │
│  - 籌碼數據           │
│  - 技術面數據         │
└────────┬──────────────┘
         │
┌────────▼──────────────┐
│  FactorLibrary        │ (因子計算)
│  - 13個因子計算       │
│  - Z-Score標準化     │
└────────┬──────────────┘
         │
┌────────▼──────────────┐
│  DynamicWeighting     │ (權重計算) ⭐
│  - IC計算             │
│  - 權重歸一化         │
└────────┬──────────────┘
         │
┌────────▼──────────────┐
│  StrategyLab          │ (策略信號)
│  - Alpha Score計算    │
│  - Top-K選股          │
└────────┬──────────────┘
         │
┌────────▼──────────────┐
│  TraderAlpha          │ (執行層)
│  - 下單指令生成       │
│  - 實時監控           │
└────────┬──────────────┘
         │
┌────────▼──────────────┐
│   券商交易系統        │
│  (中信證券/富邦等)    │
└──────────────────────┘
```

### 1.2 部署環境

**推薦配置：**
- OS: Linux (Ubuntu 20.04+) 或 macOS
- Python: 3.10+
- 依賴：
  ```bash
  polars==0.20.0+
  numpy==1.24+
  pandas==2.0+  (可選，用於與券商接口)
  requests==2.31+
  schedule==1.2+  (定時任務)
  ```

**硬件要求：**
- CPU: 2核心以上
- 內存: 8GB
- 存儲: 50GB (用於歷史數據)
- 網絡: 穩定的互聯網連接

---

## 第二部分：部署步驟

### Step 1: 環境準備

```bash
# 1. 克隆代碼倉庫
git clone <repository-url>
cd dilsy_short

# 2. 創建虛擬環境
python -m venv venv
source venv/bin/activate  # macOS/Linux
# or
venv\Scripts\activate  # Windows

# 3. 安裝依賴
pip install -r requirements.txt

# 4. 驗證安裝
python -c "import polars; print(polars.__version__)"
```

### Step 2: 配置參數

**創建 `config.yaml`：**

```yaml
# config.yaml - 實盤配置

# 基礎設置
strategy_name: "dilsy_short_phase4"
version: "4.0"
mode: "production"  # 或 "backtest"

# 數據源配置
data:
  source: "local_or_api"  # 數據來源
  update_frequency: "daily"  # 數據更新頻率
  lookback_days: 252  # 歷史數據保留天數

# 風險過濾配置
risk_filters:
  gap_threshold: 0.07           # 7% 跳空
  volume_threshold: 1000        # 最低成交量
  price_threshold: 10           # 最低股價
  enable_disposition: true      # 處置股過濾
  enable_extreme_gap: true      # 極端跳空過濾
  max_weight_per_stock: 0.05    # 單支最大權重 5%

# 動態權重配置 ⭐
dynamic_weighting:
  enabled: true
  lookback_days: 60             # IC回顧期
  method: "abs_ic"              # 權重計算方法
  min_weight: 0.0               # 最小權重
  normalize: true               # 歸一化
  update_frequency: "monthly"   # 月度更新

# 交易執行配置
execution:
  selection_method: "top_k"     # 選股方法
  top_k: 5                      # 每日選股數
  entry_time: "09:30"           # 進場時間（開盤）
  exit_time: "14:00"            # 出場時間（尾盤）
  position_sizing: "equal"      # 倉位分配（均等）
  max_position: 500000          # 單筆最大頭寸（單位：股）

# 風險控制配置
risk_management:
  max_daily_loss: -0.02         # 日最大虧損 -2%
  max_position_loss: -0.05      # 單筆最大虧損 -5%
  max_concentration: 0.30       # 最大集中度 30%
  dynamic_sizing: true          # 動態倉位調整（基於波動率）

# 券商接口配置
broker:
  name: "chinatrader"           # 券商名稱
  api_key: "${BROKER_API_KEY}"  # 環境變量
  api_secret: "${BROKER_SECRET}"
  sandbox_mode: true            # 先從模擬盤開始！
  order_timeout: 30             # 訂單超時 30秒

# 監控和告警
monitoring:
  enable_logging: true
  log_level: "INFO"
  slack_webhook: "${SLACK_WEBHOOK}"  # 可選
  email_alerts: false
  alert_conditions:
    - daily_loss_exceeds: -0.01  # 虧損超過1%告警
    - consecutive_losses: 3       # 連續虧損3天告警
```

### Step 3: 數據初始化

```bash
# 1. 創建數據目錄結構
mkdir -p data/raw data/processed data/reports logs

# 2. 下載歷史數據
python src/data/download_historical_data.py \
  --start_date 2023-01-01 \
  --end_date 2025-12-20

# 3. 驗證數據完整性
python src/data/validate_data.py

# 4. 計算初始因子和權重
python src/engine/initialize_weights.py
```

### Step 4: 模擬盤測試（強烈推薦！）

```bash
# 1. 啟動模擬盤模式
export TRADING_MODE=sandbox

# 2. 運行一周的模擬交易
python main.py --mode=sandbox --days=5

# 3. 檢查模擬結果
python analyze_sandbox_results.py

# 4. 驗證信號質量
# - 檢查選股邏輯
# - 驗證下單指令
# - 確認風控觸發
```

### Step 5: 小額實盤測試

```bash
# 1. 配置實盤（小額）
# - 修改 config.yaml 中 sandbox_mode: false
# - 設置 max_position: 10000 (每支只買10手)
# - 設置 max_daily_loss: -0.005 (虧損超過0.5%停止交易)

# 2. 運行實盤前檢查
python pre_trading_checklist.py

# 3. 啟動實盤監控
python trading_monitor.py --mode=production --log_level=DEBUG

# 4. 人工監督交易
# - 監控交易日誌
# - 驗證持倉情況
# - 確認止損/止盈執行
```

### Step 6: 完整實盤部署

```bash
# 1. 經過1-2週的成功測試後，逐步擴大倉位
# - Week 1: 每支1-2萬股
# - Week 2-3: 每支3-5萬股
# - Month 2+: 根據表現調整

# 2. 啟動定時任務（每天市場開盤前）
# 編輯 crontab: crontab -e
0 9 * * 1-5 cd /path/to/dilsy_short && python daily_rebalance.py

# 3. 啟動實時監控守護進程
nohup python trading_monitor.py --mode=production > logs/monitor.log 2>&1 &

# 4. 建立告警系統
# - Slack通知（交易信號）
# - 郵件告警（風險事件）
# - 短信告警（止損觸發）
```

---

## 第三部分：關鍵操作手冊

### 3.1 日常流程

**每個交易日開盤前 (09:00-09:25)：**

```bash
# 1. 更新數據
python update_daily_data.py --date $(date +%Y-%m-%d)

# 2. 重新計算因子
python calculate_factors.py

# 3. 更新IC和權重（如配置為每日更新）
python update_dynamic_weights.py

# 4. 生成今日信號
python generate_trading_signals.py > logs/signals_$(date +%Y%m%d).txt

# 5. 人工審核信號
cat logs/signals_$(date +%Y%m%d).txt
# 檢查：
# - 選股標的是否合理
# - 權重是否符合預期
# - 是否有極端值

# 6. 下達交易指令
python execute_orders.py --dry_run false
```

**開盤後 (09:30-14:30)：**

```bash
# 監控持倉（每小時）
python monitor_positions.py

# 檢查項目：
# - 實時漲跌
# - 風控指標
# - 異常信號
```

**收盤後 (15:00-17:00)：**

```bash
# 1. 下載日終行情
python update_eod_data.py

# 2. 計算當日表現
python calculate_daily_pnl.py

# 3. 生成每日報告
python generate_daily_report.py

# 4. 備份交易日誌
cp logs/trades_$(date +%Y%m%d).log backup/

# 5. 檢查第二天的預警信號
python check_tomorrow_signals.py
```

### 3.2 月度回顧

```bash
# 每月月末執行一次

# 1. 計算月度指標
python monthly_performance_report.py

# 2. 檢查IC變化趨勢
python analyze_ic_trend.py

# 3. 優化權重（如果IC變化大）
python optimize_weights.py

# 4. 更新風控參數（如果有風險事件）
python review_risk_parameters.py

# 5. 清理日誌和備份
python cleanup_old_logs.py --keep_days=60
```

### 3.3 故障排查

**問題：信號為空（沒有選出標的）**
```bash
# 原因：所有標的都被風控過濾了

# 檢查步驟：
python debug/check_risk_filters.py
python debug/check_filter_ratios.py

# 可能的解決方案：
# 1. 放寬gap_threshold (從7% → 10%)
# 2. 放寬volume_threshold (從1000 → 500)
# 3. 檢查數據是否正常更新
```

**問題：信號信心度過低（所有標的IC都很小）**
```bash
# 原因：當前市場環境因子效力減弱

# 檢查步驟：
python debug/analyze_ic_distribution.py

# 可能的解決方案：
# 1. 檢查市場狀態（牛熊市轉換）
# 2. 臨時提高風控閾值（謹慎交易）
# 3. 減少倉位規模
# 4. 考慮暫停交易，等待市場恢復
```

**問題：出現意外大虧損**
```bash
# 立即行動：

# 1. 檢查是否觸發自動止損
python check_stop_loss_status.py

# 2. 查看詳細交易日誌
tail -100 logs/trades_$(date +%Y%m%d).log

# 3. 分析虧損原因
python analyze_loss_trades.py --date $(date +%Y-%m-%d)

# 4. 檢查風控是否有漏洞
python debug/audit_risk_controls.py

# 5. 如有必要，立即平倉
python emergency_close_positions.py --reason "MANUAL_OVERRIDE"
```

---

## 第四部分：實盤調整指南

### 4.1 動態權重更新方案

**選項A：月度更新（推薦）**
```yaml
update_frequency: monthly
trigger_date: 25  # 每月25日更新
```
- 優點：平衡適應性和穩定性
- 缺點：可能滯後市場變化
- 實施：`python update_dynamic_weights.py --frequency monthly`

**選項B：季度更新**
```yaml
update_frequency: quarterly
trigger_dates: [1, 90, 180, 270]  # 按天數
```
- 優點：最穩定，減少交易成本
- 缺點：長期適應性可能不足
- 實施：`python update_dynamic_weights.py --frequency quarterly`

**選項C：實時動態（高級）**
```yaml
update_frequency: daily
threshold: 0.05  # IC變化超過5%觸發更新
```
- 優點：最適應市場變化
- 缺點：可能過度交易
- 實施：`python update_dynamic_weights.py --frequency daily --threshold 0.05`

### 4.2 倉位管理

**基於波動率的動態倉位：**

```python
def calculate_position_size(daily_volatility):
    """根據波動率調整倉位"""
    base_position = 50000  # 基礎倉位：5萬股

    if daily_volatility < 0.02:      # 低波動
        return base_position * 1.5    # 75,000股
    elif daily_volatility < 0.03:    # 中波動
        return base_position * 1.0    # 50,000股
    elif daily_volatility < 0.05:    # 高波動
        return base_position * 0.67   # 33,000股
    else:                             # 極高波動
        return base_position * 0.33   # 16,500股
```

### 4.3 止損機制

**強制止損規則：**

```yaml
stop_loss:
  per_trade:
    absolute: -5000          # 單筆虧損5000元止損
    percentage: -0.05        # 或 -5% 止損

  daily:
    absolute: -50000         # 日虧損50000元停止
    percentage: -0.02        # 或 -2% 停止交易

  monthly:
    absolute: -200000        # 月虧損200000元複盤
    percentage: -0.05        # 或 -5% 需要審視策略
```

---

## 第五部分：監控和維護

### 5.1 關鍵監控指標

**每日監控清單：**

```
□ 信號生成狀態
  - 信號數量（正常範圍：3-8支）
  - 信號平均IC（正常範圍：0.02-0.08）
  - 信號波動性（正常範圍：标准差<0.05）

□ 交易執行狀況
  - 下單成功率（目標：>99%）
  - 平均成交價vs信號價（目標：<1%滑價）
  - 實際倉位vs計劃倉位（目標：>98%吻合）

□ 風控指標
  - 當日虧損幅度（紅線：-2%）
  - 風控觸發次數（監測異常）
  - 流動性限制觸發（監測執行困難）

□ 性能指標
  - 日收益率（目標：>0.1%）
  - 勝率（目標：>50%）
  - Sharpe比率（目標：>1.0）
```

### 5.2 週度回顧

**每週五收盤後：**

```bash
# 1. 生成週報
python generate_weekly_report.py

# 檢查項：
# - 周內勝負場數
# - 周內Sharpe計算
# - 風控事件回顧
# - 因子表現變化

# 2. 檢查是否需要調整
python analyze_weekly_performance.py

# 3. 如有重大偏差，啟動應急會議
python flag_performance_alerts.py
```

### 5.3 月度總結

**每月月末：**

```bash
# 1. 生成月度報告
python monthly_summary_report.py

# 2. 計算關鍵指標
indicators = {
    "total_trades": 總交易數,
    "win_rate": 勝率,
    "monthly_sharpe": 月夏普,
    "drawdown": 最大回撤,
    "roi": 月度收益率
}

# 3. 與目標對比
target_monthly_roi = 0.05  # 目標月收益率5%
if monthly_roi < target_monthly_roi * 0.8:
    trigger_performance_review()  # 啟動績效複盤

# 4. 更新權重（如配置為月度）
python update_dynamic_weights.py
```

---

## 第六部分：生產環境最佳實踐

### 6.1 系統可靠性

**冗餘設計：**
```
主服務器 (Ubuntu Server)
    ↓ (同步)
備份服務器 (實時同步)

如主服務器故障 → 自動切換到備份
```

**數據備份：**
```bash
# 每日自動備份
0 16 * * * tar -czf /backup/dilsy_$(date +\%Y\%m\%d).tar.gz /path/to/dilsy_short/data

# 每週上傳雲端
0 0 * * 0 aws s3 sync /backup/ s3://dilsy-backup/
```

### 6.2 安全性

**API密鑰管理：**
```bash
# 使用環境變量，不要硬編碼
export BROKER_API_KEY="your_secret_key"
export BROKER_API_SECRET="your_secret"

# 定期輪換密鑰（建議30天一次）
python rotate_api_credentials.py
```

**日誌加密：**
```bash
# 敏感交易日誌加密存儲
python secure_trade_logs.py --encrypt
```

### 6.3 版本管理

```bash
# 部署前提交程式碼
git add .
git commit -m "v4.0-production-deployment-$(date +%Y%m%d)"
git tag v4.0-prod

# 保持部署歷史
git log --oneline | head -20 > deployment_history.txt
```

---

## 第七部分：故障恢復計劃

### 7.1 系統崩潰恢復

```bash
# 1. 檢查持倉狀態
python check_broker_positions.py

# 2. 恢復本地狀態
python reconcile_positions.py

# 3. 重新啟動系統
systemctl restart dilsy_trading

# 4. 驗證狀態
python verify_system_status.py
```

### 7.2 數據不一致恢復

```bash
# 1. 從券商拉取權威數據
python sync_with_broker.py --source="broker" --overwrite=true

# 2. 重新計算所有持倉和盈虧
python recalculate_all_pnl.py

# 3. 生成對賬報告
python generate_reconciliation_report.py
```

---

## 第八部分：聯絡與支持

### 技術支持流程

**問題發生時：**
1. 自我診斷 → 查看troubleshooting章節
2. 檢查日誌 → `tail -f logs/*.log`
3. 運行診斷 → `python debug_system.py`
4. 如仍未解決，聯絡技術團隊

### 緊急聯絡（市場時間內）
- Slack: #dilsy-trading-support
- 電話: 0909-123-456
- Email: trading-support@company.com

---

## 部署檢查清單

在啟動實盤前，確保完成以下檢查項：

```
準備階段：
□ 環境已安裝並驗證
□ 配置文件已正確設置
□ 歷史數據已完整下載
□ API密鑰已配置（環境變量）

沙盤測試：
□ 沙盤模式運行5個交易日
□ 信號生成正常
□ 風控邏輯運作正常
□ 日誌記錄完整

小額實盤：
□ 小額實盤運行7個交易日
□ 交易成功率>99%
□ 未出現異常虧損
□ 市場風險事件已測試

完整實盤：
□ 經過14天成功運行
□ 月度Sharpe達到預期（>0.5）
□ 風控機制有效運作
□ 團隊培訓完成
```

---

**最後提醒：**

做空策略風險高，請務必：
1. ✅ 從小額開始，逐步擴大
2. ✅ 時刻監控風控指標
3. ✅ 定期複盤交易日誌
4. ✅ 在市場極端情況下主動止損
5. ✅ 保持與團隊的溝通

祝部署順利！🚀
