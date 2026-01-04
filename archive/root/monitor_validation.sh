#!/bin/bash

# Phase 5 Complete Validation - Real-time Progress Monitor
# Usage: bash monitor_validation.sh

clear
echo "╔════════════════════════════════════════════════════════════════════════╗"
echo "║       Phase 5 完整驗證 - 實時進度監控                                 ║"
echo "║       Complete Validation Real-time Progress Monitor                   ║"
echo "╚════════════════════════════════════════════════════════════════════════╝"
echo ""

VALIDATION_LOG="/tmp/phase5_complete_validation.log"
RESULTS_DIR="/Users/sony/ml_stock/dilsy_short/overnight/logs/results/phase5_daily_rolling"
RESULTS_FILE="$RESULTS_DIR/annual_summary.json"

# Monitor loop
iteration=0
while true; do
    iteration=$((iteration + 1))
    clear

    echo "╔════════════════════════════════════════════════════════════════════════╗"
    echo "║       Phase 5 完整驗證進度監控  (第 $iteration 次更新)                    ║"
    echo "╚════════════════════════════════════════════════════════════════════════╝"
    echo ""

    # 1. 時間信息
    echo "【時間信息】"
    echo "  當前時間: $(date '+%Y-%m-%d %H:%M:%S')"
    echo "  日誌大小: $(wc -l < $VALIDATION_LOG 2>/dev/null || echo '0') 行"
    echo ""

    # 2. 進程狀態
    echo "【進程狀態】"
    PID=$(pgrep -f "run_phase5_daily_rolling.py" | head -1)
    if [ -n "$PID" ]; then
        echo "  ✅ 驗證進行中 (PID: $PID)"
        # 顯示進程內存使用
        ps -p $PID -o %mem,rss,vsz 2>/dev/null | tail -1 | awk '{print "  內存: "$2" MB (虛擬: "$3" MB), CPU: "$1"%"}'
    else
        echo "  ⏳ 進程已結束或未運行"
    fi
    echo ""

    # 3. 最新進度
    echo "【最新進度 (最後 10 行)】"
    grep "^\s*\[" $VALIDATION_LOG 2>/dev/null | tail -10 || echo "  等待進度信息..."
    echo ""

    # 4. 結果狀態
    echo "【結果狀態】"
    if [ -f "$RESULTS_FILE" ]; then
        echo "  ✅ 驗證已完成！結果文件已生成"
        echo ""
        echo "  檔案清單:"
        ls -lh $RESULTS_DIR/ 2>/dev/null | grep -v "^total" | awk '{print "    " $9 " (" $5 ")"}'
        echo ""
        echo "【年度匯總預覽】"
        cat "$RESULTS_FILE" | head -20
        break
    else
        echo "  ⏳ 驗證進行中，尚未生成結果"

        # 檢查中間輸出
        if [ -f "$RESULTS_DIR/daily_results.csv" ]; then
            DAILY_LINES=$(wc -l < "$RESULTS_DIR/daily_results.csv")
            echo "  📊 已處理日數: $(($DAILY_LINES - 1)) 天 (預計 ~1000 天)"
            PROGRESS=$((($DAILY_LINES - 1) * 100 / 1000))
            echo "  進度: $PROGRESS% ["$(printf '█%.0s' $(seq 1 $PROGRESS) | cut -c1-50)"]"
        fi
    fi
    echo ""

    # 5. 預期時間
    echo "【預期時間】"
    echo "  啟動時間: ~00:00 (2026-01-04)"
    echo "  預計完成: ~02:00 ~ 04:00 (2026-01-04)"
    echo "  已耗時: $(date -d@$(($(date +%s) - $(stat -f%B $VALIDATION_LOG 2>/dev/null | head -1 || echo 0))) +%H:%M:%S 2>/dev/null || echo '計算中...')"
    echo ""

    # 6. 日誌摘要
    echo "【日誌摘要】"
    ERROR_COUNT=$(grep -c "ERROR\|Exception\|Failed" $VALIDATION_LOG 2>/dev/null || echo 0)
    WARNING_COUNT=$(grep -c "WARNING" $VALIDATION_LOG 2>/dev/null || echo 0)
    echo "  錯誤數: $ERROR_COUNT, 警告數: $WARNING_COUNT"
    echo ""

    # 7. 控制信息
    echo "【控制信息】"
    echo "  按 Ctrl+C 停止監控"
    echo "  按 q 進入查看日誌模式"
    echo "  監控更新間隔: 10 秒"
    echo ""

    # 等待或檢查輸入
    read -t 10 -n 1 input
    if [ "$input" = "q" ]; then
        echo ""
        echo "進入日誌查看模式 (按 q 返回):"
        tail -100 -f $VALIDATION_LOG | grep -E "(^\[|✅|✓|完成|驗證|錯誤|異常)" &
        TAIL_PID=$!
        read -t 0 input
        while [ "$input" != "q" ]; do
            read -t 1 input
        done
        kill $TAIL_PID 2>/dev/null
    fi
done

echo ""
echo "╔════════════════════════════════════════════════════════════════════════╗"
echo "║       驗證完成！查看結果:                                               ║"
echo "║       cat $RESULTS_FILE         ║"
echo "║       cat $RESULTS_DIR/report.txt                  ║"
echo "╚════════════════════════════════════════════════════════════════════════╝"
