#!/bin/bash

# 設置每日信號生成管道的自動化調度
# 使用 cron job 在每個交易日晚上 8:00 執行

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PIPELINE_SCRIPT="${PROJECT_ROOT}/src/pipeline/daily_signal_generator.py"
LOG_FILE="${PROJECT_ROOT}/logs/cron_execution.log"

# 創建日誌目錄
mkdir -p "${PROJECT_ROOT}/logs"

# 檢查 Python 環境
if ! command -v python3 &> /dev/null; then
    echo "❌ Python 3 not found!"
    exit 1
fi

echo "✅ Python 3 found: $(python3 --version)"
echo "✅ Project root: ${PROJECT_ROOT}"
echo "✅ Pipeline script: ${PIPELINE_SCRIPT}"
echo "✅ Log file: ${LOG_FILE}"

# 顯示當前的 cron jobs
echo ""
echo "【Current Cron Jobs】"
crontab -l | grep "daily_signal_generator" || echo "No existing pipeline cron jobs"

# 提供設置說明
echo ""
echo "【Setup Instructions】"
echo ""
echo "1. 編輯 crontab:"
echo "   crontab -e"
echo ""
echo "2. 添加以下行 (每個交易日晚上 8:00 執行):"
echo ""
echo "   # Daily Signal Generation - 08:00 PM on weekdays"
echo "   0 20 * * 1-5 cd ${PROJECT_ROOT} && python3 ${PIPELINE_SCRIPT} >> ${LOG_FILE} 2>&1"
echo ""
echo "3. 驗證 crontab 設置:"
echo "   crontab -l"
echo ""
echo "4. 監控執行日誌:"
echo "   tail -f ${LOG_FILE}"
echo ""

# 可選: 自動設置 cron
if [ "$1" == "--auto-setup" ]; then
    echo "【Auto Setup Mode】"

    # 檢查是否已存在
    if crontab -l 2>/dev/null | grep -q "daily_signal_generator"; then
        echo "⚠️  Cron job already exists. Removing old version..."
        crontab -l | grep -v "daily_signal_generator" | crontab -
    fi

    # 添加新的 cron job
    CRON_CMD="0 20 * * 1-5 cd ${PROJECT_ROOT} && python3 ${PIPELINE_SCRIPT} >> ${LOG_FILE} 2>&1"
    (crontab -l 2>/dev/null; echo "$CRON_CMD") | crontab -

    echo "✅ Cron job setup completed!"
    echo ""
    echo "驗證:"
    crontab -l | grep "daily_signal_generator"
fi
