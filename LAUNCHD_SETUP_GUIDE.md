# macOS Launchd 每日推薦自動化設置指南

## 概述

使用 macOS 的 `launchd` 排程系統自動執行每日推薦清單生成。

### 排程配置
- **推薦生成**: 每個交易日 **15:00** (下午 3:00)
- **完整管道**: 每個交易日 **20:00** (晚上 8:00) - 現有配置

---

## 📋 安裝步驟

### 步驟 1: 準備日誌目錄

```bash
# 確保日誌目錄存在
mkdir -p /Users/sony/ml_stock/dilsy_short/logs

# 確保目錄權限正確
chmod 755 /Users/sony/ml_stock/dilsy_short/logs
```

### 步驟 2: 複製 Plist 檔案到 LaunchAgents

```bash
# 複製推薦清單生成的 plist
cp /Users/sony/ml_stock/dilsy_short/com.sony.mlstock.dilsy-short-daily-recommendation.plist \
   ~/Library/LaunchAgents/

# 複製完整管道的 plist (如果還未複製)
cp /Users/sony/ml_stock/dilsy_short/com.sony.mlstock.dilsy-short-pipeline.plist \
   ~/Library/LaunchAgents/

# 驗證複製成功
ls -la ~/Library/LaunchAgents/com.sony.mlstock.dilsy-short-*
```

### 步驟 3: 加載 Plist 檔案

```bash
# 加載每日推薦任務
launchctl load ~/Library/LaunchAgents/com.sony.mlstock.dilsy-short-daily-recommendation.plist

# 加載完整管道任務 (如需要)
launchctl load ~/Library/LaunchAgents/com.sony.mlstock.dilsy-short-pipeline.plist

# 驗證已加載
launchctl list | grep "com.sony.mlstock"
```

### 步驟 4: 驗證排程

```bash
# 查看已加載的任務
launchctl list | grep dilsy-short

# 結果應顯示：
# com.sony.mlstock.dilsy-short-daily-recommendation
# com.sony.mlstock.dilsy-short-pipeline
```

---

## 🔧 日常管理

### 查看執行日誌

```bash
# 查看推薦清單生成的日誌
tail -f /Users/sony/ml_stock/dilsy_short/logs/launchd_daily_recommendation.log

# 查看推薦清單錯誤日誌
tail -f /Users/sony/ml_stock/dilsy_short/logs/launchd_daily_recommendation_error.log

# 查看完整管道的日誌
tail -f /Users/sony/ml_stock/dilsy_short/logs/launchd_stdout.log
```

### 手動測試執行

```bash
# 測試推薦清單生成（不需等待排程時間）
cd /Users/sony/ml_stock/dilsy_short && python3 generate_daily_recommendation.py

# 檢查生成的推薦清單
ls -la data/reports/daily_recommendations/
```

### 查看任務詳細資訊

```bash
# 查看推薦任務的詳細配置
launchctl list -l com.sony.mlstock.dilsy-short-daily-recommendation

# 查看管道任務的詳細配置
launchctl list -l com.sony.mlstock.dilsy-short-pipeline
```

---

## 🛠️ 修改排程時間

如果要修改執行時間，編輯相應的 plist 檔案：

### 修改推薦生成時間

```bash
# 編輯推薦清單的排程
nano ~/Library/LaunchAgents/com.sony.mlstock.dilsy-short-daily-recommendation.plist

# 找到 StartCalendarInterval 部分，修改 Hour 和 Minute
# 例如，改為 14:30 (下午 2:30)
<key>Hour</key>
<integer>14</integer>  <!-- 改這裡 -->
<key>Minute</key>
<integer>30</integer>  <!-- 改這裡 -->

# 保存後重新加載
launchctl unload ~/Library/LaunchAgents/com.sony.mlstock.dilsy-short-daily-recommendation.plist
launchctl load ~/Library/LaunchAgents/com.sony.mlstock.dilsy-short-daily-recommendation.plist
```

### 修改管道執行時間

```bash
nano ~/Library/LaunchAgents/com.sony.mlstock.dilsy-short-pipeline.plist

# 修改 StartCalendarInterval 中的時間

launchctl unload ~/Library/LaunchAgents/com.sony.mlstock.dilsy-short-pipeline.plist
launchctl load ~/Library/LaunchAgents/com.sony.mlstock.dilsy-short-pipeline.plist
```

---

## 🚀 常用命令速查表

```bash
# ===== 加載與卸載 =====

# 加載排程
launchctl load ~/Library/LaunchAgents/com.sony.mlstock.dilsy-short-daily-recommendation.plist

# 卸載排程
launchctl unload ~/Library/LaunchAgents/com.sony.mlstock.dilsy-short-daily-recommendation.plist

# 重新加載 (修改 plist 後需要執行)
launchctl unload ~/Library/LaunchAgents/com.sony.mlstock.dilsy-short-daily-recommendation.plist
launchctl load ~/Library/LaunchAgents/com.sony.mlstock.dilsy-short-daily-recommendation.plist


# ===== 查看狀態 =====

# 列出所有已加載的服務
launchctl list | grep dilsy-short

# 查看特定服務是否在運行
launchctl list com.sony.mlstock.dilsy-short-daily-recommendation

# 查看服務的詳細資訊
launchctl list -l com.sony.mlstock.dilsy-short-daily-recommendation


# ===== 日誌管理 =====

# 即時查看日誌
tail -f /Users/sony/ml_stock/dilsy_short/logs/launchd_daily_recommendation.log

# 查看最後 50 行
tail -50 /Users/sony/ml_stock/dilsy_short/logs/launchd_daily_recommendation.log

# 搜索特定日期的日誌
grep "2025-12-29" /Users/sony/ml_stock/dilsy_short/logs/launchd_daily_recommendation.log


# ===== 測試與調試 =====

# 手動執行推薦生成
cd /Users/sony/ml_stock/dilsy_short && python3 generate_daily_recommendation.py

# 檢查 Python 環境
which python3
python3 --version

# 檢查所需的 Python 依賴
cd /Users/sony/ml_stock/dilsy_short && python3 -c "import polars; import numpy; print('✓ Dependencies OK')"
```

---

## ⚠️ 常見問題與解決方案

### Q1: 排程不執行
```
症狀: launchctl list 顯示已加載，但沒有執行

檢查清單:
1. 確認 plist 檔案在正確位置
   ls -la ~/Library/LaunchAgents/com.sony.mlstock.dilsy-short-*

2. 檢查 plist 檔案格式是否正確
   plutil -lint ~/Library/LaunchAgents/com.sony.mlstock.dilsy-short-daily-recommendation.plist

3. 查看錯誤日誌
   cat /Users/sony/ml_stock/dilsy_short/logs/launchd_daily_recommendation_error.log

4. 重新加載
   launchctl unload ~/Library/LaunchAgents/com.sony.mlstock.dilsy-short-daily-recommendation.plist
   launchctl load ~/Library/LaunchAgents/com.sony.mlstock.dilsy-short-daily-recommendation.plist

5. 檢查系統日誌
   log show --predicate 'process == "launchd"' --last 1h | grep dilsy-short
```

### Q2: Python 找不到模組
```
症狀: launchd_daily_recommendation_error.log 顯示 ModuleNotFoundError

原因:
  • Plist 的 PATH 環境變數不完整
  • Python 虛擬環境未激活

解決:
  1. 編輯 plist，添加完整的 PATH
     <key>EnvironmentVariables</key>
     <dict>
         <key>PATH</key>
         <string>/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin</string>
     </dict>

  2. 或者，在命令前激活虛擬環境
     <string>cd /Users/sony/ml_stock/dilsy_short && source venv/bin/activate && python3 generate_daily_recommendation.py</string>

  3. 重新加載並測試
     launchctl unload ~/Library/LaunchAgents/com.sony.mlstock.dilsy-short-daily-recommendation.plist
     launchctl load ~/Library/LaunchAgents/com.sony.mlstock.dilsy-short-daily-recommendation.plist
```

### Q3: 日誌檔案過大
```
症狀: 日誌檔案佔用大量磁碟空間

解決:
  1. 清理舊日誌
     rm /Users/sony/ml_stock/dilsy_short/logs/launchd_*.log

  2. 建立日誌輪轉 (每月清理)
     編輯 crontab: crontab -e
     添加: 0 2 1 * * rm -f /Users/sony/ml_stock/dilsy_short/logs/launchd_*.log

  3. 或使用 launchd 內置的壓縮
     加入 plist:
     <key>TimeOut</key>
     <integer>300</integer>
```

### Q4: 電腦重啟後排程未自動加載
```
症狀: 電腦重開後 launchctl list 不顯示任務

原因: RunAtLoad 設為 false (預設行為)

解決:
  1. 如要開機自動加載，編輯 plist:
     <key>RunAtLoad</key>
     <true/>

  2. 重新加載:
     launchctl unload ~/Library/LaunchAgents/com.sony.mlstock.dilsy-short-daily-recommendation.plist
     launchctl load ~/Library/LaunchAgents/com.sony.mlstock.dilsy-short-daily-recommendation.plist

  3. 重啟電腦驗證
```

---

## 📊 排程時間表

### 目前配置

| 任務 | 時間 | 頻率 | 檔案 |
|:---|:---:|:---:|:---|
| 每日推薦生成 | **15:00** | 週一~週五 | com.sony.mlstock.dilsy-short-daily-recommendation.plist |
| 完整管道執行 | **20:00** | 週一~週五 | com.sony.mlstock.dilsy-short-pipeline.plist |

### 推薦時間表

```
時間軸:
  14:00        市場收盤
  15:00        ✓ 自動生成隔日推薦
           ├─ 讀取 14:00 收盤數據
           ├─ 計算 13 項因子
           ├─ 應用動態權重
           └─ 輸出推薦清單

  隔日 09:00    ✓ 根據推薦進場
  隔日 13:30    ✓ 收盤回補
```

---

## 🔍 驗證排程是否工作

### 方法 1: 檢查日誌

```bash
# 每次排程執行都會寫入日誌
tail -f /Users/sony/ml_stock/dilsy_short/logs/launchd_daily_recommendation.log

# 應該看到類似的輸出:
# 2025-12-29 15:00:01 - INFO - 生成推薦清單: 2025-12-26
# 2025-12-29 15:00:05 - INFO - ✓ 推薦清單已保存: data/reports/daily_recommendations/recommendation_2025-12-26.csv
```

### 方法 2: 檢查推薦輸出

```bash
# 推薦應該在指定時間產生
ls -lht /Users/sony/ml_stock/dilsy_short/data/reports/daily_recommendations/

# 查看最新的推薦清單
cat /Users/sony/ml_stock/dilsy_short/data/reports/daily_recommendations/recommendation_*.csv | head
```

### 方法 3: 使用 System Events

```bash
# 查看 launchd 的系統日誌
log show --predicate 'eventMessage contains[cd] "dilsy-short"' --last 1h
```

---

## 📝 備註

- Plist 檔案修改後必須重新加載才能生效
- 確保 Python 環境變數設置正確，否則 launchd 找不到依賴
- 日誌檔案會累積，建議定期清理或設置輪轉
- 電腦進入睡眠模式不會執行排程，但喚醒後仍會執行

---

**最後更新**: 2025-12-27
**推薦安裝時間**: 現在立即執行下方安裝命令
