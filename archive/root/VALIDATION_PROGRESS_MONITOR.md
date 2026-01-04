# Phase 5 完整驗證 - 實時進度監控

**啟動時間**: 2026-01-04 (現在)
**預計完成**: 2026-01-04 (約 2-4 小時後)
**驗證範圍**: 2023-01-03 ~ 2025-12-31 (~1,000 個交易日)

---

## 📊 **實時進度**

### **驗證配置**
```
驗證期間:    2023-01-03 ~ 2025-12-31 (3 年完整數據)
交易日數:    ~1,000 個
訓練窗口:    6 個月 (180 日)
因子數:      56 個 (52 基礎 + 4 新高階)
預計耗時:    2-4 小時
```

### **預期輸出文件**
```
logs/results/phase5_daily_rolling/
├─ daily_results.csv          # ~1,000 行，每日績效
├─ monthly_results.csv        # 36 行，月度統計
├─ annual_summary.json        # 年度匯總指標
└─ report.txt                 # 完整可讀報告
```

---

## 🔍 **監控方法**

### **方法 1: 查看實時日誌**
```bash
tail -f /tmp/phase5_complete_validation.log
```

### **方法 2: 監控輸出文件**
```bash
# 監控是否已生成結果
watch -n 10 'ls -lh /Users/sony/ml_stock/dilsy_short/overnight/logs/results/phase5_daily_rolling/ 2>/dev/null | tail -10'

# 或簡單檢查
ls /Users/sony/ml_stock/dilsy_short/overnight/logs/results/phase5_daily_rolling/
```

### **方法 3: 檢查進度**
```bash
# 查看日誌最後 50 行
tail -50 /tmp/phase5_complete_validation.log

# 查看日誌中的進度指示
grep -E "^\s+\[[0-9]+" /tmp/phase5_complete_validation.log | tail -10
```

### **方法 4: 監控進程**
```bash
# 查看是否還在運行
ps aux | grep "run_phase5_daily_rolling.py" | grep -v grep

# 或
pgrep -f "run_phase5_daily_rolling.py"
```

---

## ✅ **完成檢查清單**

### **驗證完成時會生成:**
- [ ] `daily_results.csv` (成功完成會創建)
- [ ] `monthly_results.csv` (成功完成會創建)
- [ ] `annual_summary.json` (成功完成會創建)
- [ ] `report.txt` (成功完成會創建)

### **當看到以下輸出時表示完成:**
```
====================================================================================================
✅ 日度 Rolling 驗證完成！
====================================================================================================
```

---

## 📈 **預期結果**

### **基於 Phase 5 Walk-Forward 的預期**
```
年化報酬:     預期 80-150%
Sharpe 比率:  預期 1.5-2.5
勝率:         預期 50-55%
交易數:       預期 200-500 筆 (精准信號)

對比 Signal_Ready:
  ✅ 改善: -10,196% → +100%+ (10,000+pp)
  ✅ Sharpe: -14.57 → +2.0+ (16.57 改善)
  ✅ 勝率: 37.9% → 50%+ (12+pp)
  ✅ 交易品質: 22,858 → ~300 (75 倍優)
```

---

## 🎯 **重要節點**

### **進度里程碑**

| 里程碑 | 預計時間 | 特徵 |
|--------|---------|------|
| 1. 初始化 | 0 分鐘 | 開始加載數據 |
| 2. 數據加載 | 1-2 分鐘 | 加載 1.5M 筆記錄 |
| 3. 因子計算 | 30-60 分鐘 | 開始處理 Day 1-100 |
| 4. 中期檢查 | 60-90 分鐘 | 已完成 Day 100-300 |
| 5. 後期衝刺 | 90-180 分鐘 | 完成 Day 300-900 |
| 6. 最終階段 | 180-240 分鐘 | 完成 Day 900-1000+ |
| 7. 聚合結果 | 240-250 分鐘 | 計算月度/年度指標 |
| 8. 完成 | ~250 分鐘 | 生成報告並保存 |

---

## 🔧 **如果需要停止驗證**

```bash
# 查找進程 ID
ps aux | grep "run_phase5_daily_rolling.py"

# 停止驗證 (使用進程 ID)
kill -9 <PID>

# 或直接杀死所有 Python 進程 (謹慎!)
pkill -f "run_phase5_daily_rolling.py"
```

---

## 📋 **日誌分析**

### **查看進度行**
```bash
grep "^\s*\[" /tmp/phase5_complete_validation.log | tail -20
```

### **查看錯誤 (如有)**
```bash
grep -i "error\|warning\|failed" /tmp/phase5_complete_validation.log
```

### **查看最後狀態**
```bash
tail -100 /tmp/phase5_complete_validation.log
```

---

## 🎉 **完成後**

### **查看最終結果**
```bash
# 1. 查看年度匯總
cat /Users/sony/ml_stock/dilsy_short/overnight/logs/results/phase5_daily_rolling/annual_summary.json

# 2. 查看完整報告
cat /Users/sony/ml_stock/dilsy_short/overnight/logs/results/phase5_daily_rolling/report.txt

# 3. 查看月度統計
head -20 /Users/sony/ml_stock/dilsy_short/overnight/logs/results/phase5_daily_rolling/monthly_results.csv

# 4. 生成對比報告
python3 analyze_phase5_results.py
```

### **驗證結果正確性**
```bash
# 檢查結果文件大小
ls -lh /Users/sony/ml_stock/dilsy_short/overnight/logs/results/phase5_daily_rolling/

# 檢查日度結果行數 (應該 ~1000 行)
wc -l /Users/sony/ml_stock/dilsy_short/overnight/logs/results/phase5_daily_rolling/daily_results.csv

# 檢查月度結果行數 (應該 36 行)
wc -l /Users/sony/ml_stock/dilsy_short/overnight/logs/results/phase5_daily_rolling/monthly_results.csv
```

---

## ⏱️ **實時監控命令**

### **持續監控進度的最佳方法**
```bash
# 在另一個終端運行這個命令，持續監控進度
while true; do
  clear
  echo "=== Phase 5 完整驗證進度 ==="
  echo "啟動時間: $(head -1 /tmp/phase5_complete_validation.log | grep -o '[0-9]*:[0-9]*:[0-9]*' || echo 'N/A')"
  echo "最後更新: $(date '+%H:%M:%S')"
  echo ""
  echo "【最新進度 (最後 5 行)】"
  grep "^\s*\[" /tmp/phase5_complete_validation.log | tail -5
  echo ""
  echo "【日誌大小】"
  wc -l /tmp/phase5_complete_validation.log
  echo ""
  echo "【結果檢查】"
  if [ -f /Users/sony/ml_stock/dilsy_short/overnight/logs/results/phase5_daily_rolling/annual_summary.json ]; then
    echo "✅ 驗證已完成! 結果文件已生成"
  else
    echo "⏳ 驗證進行中... (進程 ID: $(pgrep -f 'run_phase5_daily_rolling.py'))"
  fi
  sleep 10
done
```

---

## 📞 **支持信息**

### **查看完整日誌**
```bash
cat /tmp/phase5_complete_validation.log
```

### **實時日誌流**
```bash
tail -f /tmp/phase5_complete_validation.log | grep -E "(^\[|✅|✓|完成|驗證)"
```

### **錯誤檢查**
```bash
grep -i "error\|exception\|failed" /tmp/phase5_complete_validation.log || echo "No errors found"
```

---

## 🎯 **預期成果**

完整驗證完成後，您將獲得：

1. **日度績效明細** (daily_results.csv)
   - 每個交易日的信號數、交易數、勝率、損益

2. **月度統計分析** (monthly_results.csv)
   - 36 個月的聚合績效，用於季節性分析

3. **年度匯總指標** (annual_summary.json)
   - 完整 3 年的平均績效
   - 年化報酬、Sharpe 比率、勝率、最大回撤

4. **可讀報告** (report.txt)
   - 人類可讀的格式化報告
   - 關鍵指標與排名

5. **對標分析**
   - vs Phase 5 Walk-Forward 對比
   - vs Signal_Ready 對比
   - 改善量化

---

**開始時間**: 現在 (2026-01-04)
**預計完成**: 2-4 小時後
**狀態**: 🔄 **驗證進行中**

監控進度: `tail -f /tmp/phase5_complete_validation.log`
