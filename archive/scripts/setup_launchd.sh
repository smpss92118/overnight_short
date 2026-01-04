#!/bin/bash

# 設置 launchd 自動調度
# 每個交易日晚上 7:30 執行隔日做空訊號生成

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PLIST_FILE="${PROJECT_ROOT}/com.sony.mlstock.overnight-signals.plist"
LAUNCHD_DIR="$HOME/Library/LaunchAgents"

echo "=========================================="
echo "隔日做空訊號 - LaunchD 設置"
echo "=========================================="
echo ""
echo "項目目錄: $PROJECT_ROOT"
echo "Plist 文件: $PLIST_FILE"
echo "LaunchD 目錄: $LAUNCHD_DIR"
echo ""

# 檢查 plist 文件是否存在
if [ ! -f "$PLIST_FILE" ]; then
    echo "❌ 錯誤: Plist 文件不存在: $PLIST_FILE"
    exit 1
fi

echo "✅ 找到 plist 文件"

# 創建 LaunchAgents 目錄（如果不存在）
mkdir -p "$LAUNCHD_DIR"

# 複製 plist 文件到 LaunchAgents
DEST_FILE="$LAUNCHD_DIR/com.sony.mlstock.overnight-signals.plist"

echo ""
echo "【安裝 LaunchD】"

# 卸載舊版本（如果存在）
if [ -f "$DEST_FILE" ]; then
    echo "⚠️  找到舊版本的 plist 文件，正在卸載..."
    launchctl unload "$DEST_FILE" 2>/dev/null || true
    sleep 1
fi

# 複製新的 plist 文件
cp "$PLIST_FILE" "$DEST_FILE"
echo "✅ 已複製 plist 文件到 $DEST_FILE"

# 修改權限
chmod 644 "$DEST_FILE"

# 加載新的 plist 文件
echo ""
echo "【加載 LaunchD Agent】"
launchctl load "$DEST_FILE"

if [ $? -eq 0 ]; then
    echo "✅ LaunchD agent 加載成功"
else
    echo "❌ LaunchD agent 加載失敗"
    exit 1
fi

# 驗證加載
echo ""
echo "【驗證配置】"
launchctl list | grep "com.sony.mlstock.overnight-signals" > /dev/null

if [ $? -eq 0 ]; then
    echo "✅ LaunchD agent 已被激活"
else
    echo "⚠️  LaunchD agent 可能未被激活，請稍後檢查"
fi

# 顯示詳細信息
echo ""
echo "【調度信息】"
echo "服務標籤: com.sony.mlstock.overnight-signals"
echo "執行時間: 每個交易日 19:30 (晚上 7:30)"
echo "執行範圍: 週一至週五"
echo "執行腳本: src/pipeline/daily_signal_generator.py"
echo "工作目錄: $PROJECT_ROOT"
echo ""
echo "【日誌文件】"
echo "標準輸出: /Users/sony/ml_stock/logs/overnight_signals.log"
echo "標準錯誤: /Users/sony/ml_stock/logs/overnight_signals_error.log"
echo ""

# 提供管理命令
echo "【LaunchD 管理命令】"
echo ""
echo "查看狀態:"
echo "  launchctl list | grep 'com.sony.mlstock.overnight-signals'"
echo ""
echo "卸載服務:"
echo "  launchctl unload ~/Library/LaunchAgents/com.sony.mlstock.overnight-signals.plist"
echo ""
echo "重新加載服務:"
echo "  launchctl load ~/Library/LaunchAgents/com.sony.mlstock.overnight-signals.plist"
echo ""
echo "手動執行一次:"
echo "  cd $PROJECT_ROOT && python3 src/pipeline/daily_signal_generator.py"
echo ""
echo "監控日誌:"
echo "  tail -f /Users/sony/ml_stock/logs/overnight_signals.log"
echo ""

echo "=========================================="
echo "✅ 設置完成！"
echo "=========================================="
