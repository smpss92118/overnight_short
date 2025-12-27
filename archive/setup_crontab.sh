#!/bin/bash

# Crontab 設置腳本
# 用法：bash setup_crontab.sh

PROJECT_DIR="/Users/sony/ml_stock/dilsy_short"
PYTHON_BIN=$(which python3)

echo "====================================="
echo "台股做空策略 - Crontab 設置"
echo "====================================="

# 創建必要的目錄
mkdir -p "$PROJECT_DIR/logs"
mkdir -p "$PROJECT_DIR/data/daily_short_signals"

echo ""
echo "✓ 已建立必要目錄"
echo ""

# 打印 crontab 命令
echo "請執行以下命令將 Pipeline 加入 crontab："
echo ""
echo "crontab -e"
echo ""
echo "然後在打開的編輯器中添加以下行："
echo ""
echo "====================================="
echo "# 台股做空策略 - 每天收盤後執行"
echo "30 15 * * 1-5 cd $PROJECT_DIR && $PYTHON_BIN daily_pipeline.py >> logs/crontab.log 2>&1"
echo ""
echo "# 或者更詳細的執行（包含日期和時間）"
echo "30 15 * * 1-5 cd $PROJECT_DIR && $PYTHON_BIN daily_pipeline.py --date \$(date +\\%Y-\\%m-\\%d) >> logs/crontab.log 2>&1"
echo "====================================="
echo ""

echo "說明："
echo "  - 30 15：每天 15:30 執行（台灣時間，股市收盤後）"
echo "  - * * 1-5：週一到週五（排除假日）"
echo "  - cd $PROJECT_DIR：切換到項目目錄"
echo "  - $PYTHON_BIN daily_pipeline.py：執行 Pipeline"
echo "  - >> logs/crontab.log 2>&1：輸出到日誌文件"
echo ""

echo "提示："
echo "  1. 如果您經常在假日還需要執行，可改為 '* * * * *'（每天）"
echo "  2. 想改變執行時間，修改 '30 15' 部分"
echo "  3. 執行 'crontab -l' 檢查當前的 crontab 設置"
echo "  4. 執行 'tail -f logs/crontab.log' 查看實時日誌"
echo ""

echo "手動執行測試："
echo "  cd $PROJECT_DIR"
echo "  python3 daily_pipeline.py --date 2025-12-27"
echo ""
