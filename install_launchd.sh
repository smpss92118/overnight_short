#!/bin/bash

################################################################################
# launchd 安裝腳本 - 用於自動化台股當沖做空策略 Pipeline
#
# 功能：安裝、卸載、查看狀態 launchd 服務
# 用法：
#   bash install_launchd.sh install     # 安裝服務
#   bash install_launchd.sh uninstall   # 卸載服務
#   bash install_launchd.sh status      # 查看狀態
#   bash install_launchd.sh logs        # 查看日誌
#
################################################################################

# 設定變數
SCRIPT_DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" && pwd )"
PLIST_FILE="$SCRIPT_DIR/com.sony.mlstock.dilsy-short-pipeline.plist"
LAUNCHD_DIR="$HOME/Library/LaunchAgents"
LAUNCHD_PLIST="$LAUNCHD_DIR/com.sony.mlstock.dilsy-short-pipeline.plist"
SERVICE_LABEL="com.sony.mlstock.dilsy-short-pipeline"
LOGS_DIR="$SCRIPT_DIR/logs"

# 色彩定義
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

################################################################################
# 函數定義
################################################################################

print_header() {
    echo -e "${BLUE}╔════════════════════════════════════════════════════════════╗${NC}"
    echo -e "${BLUE}║$1${NC}"
    echo -e "${BLUE}╚════════════════════════════════════════════════════════════╝${NC}"
}

print_success() {
    echo -e "${GREEN}✓ $1${NC}"
}

print_error() {
    echo -e "${RED}✗ $1${NC}"
}

print_info() {
    echo -e "${BLUE}ℹ $1${NC}"
}

print_warning() {
    echo -e "${YELLOW}⚠ $1${NC}"
}

install_service() {
    print_header " 安裝 launchd 服務 "

    # 檢查 plist 檔案是否存在
    if [ ! -f "$PLIST_FILE" ]; then
        print_error "找不到 plist 檔案：$PLIST_FILE"
        exit 1
    fi

    print_info "源文件：$PLIST_FILE"

    # 建立 LaunchAgents 目錄（如果不存在）
    if [ ! -d "$LAUNCHD_DIR" ]; then
        print_info "建立目錄：$LAUNCHD_DIR"
        mkdir -p "$LAUNCHD_DIR"
    fi

    # 建立日誌目錄
    if [ ! -d "$LOGS_DIR" ]; then
        print_info "建立日誌目錄：$LOGS_DIR"
        mkdir -p "$LOGS_DIR"
    fi

    # 檢查是否已安裝
    if [ -f "$LAUNCHD_PLIST" ]; then
        print_warning "服務已存在，將卸載舊版本..."
        launchctl unload "$LAUNCHD_PLIST" 2>/dev/null
        rm -f "$LAUNCHD_PLIST"
    fi

    # 複製 plist 檔案
    print_info "複製 plist 檔案..."
    cp "$PLIST_FILE" "$LAUNCHD_PLIST"

    if [ $? -eq 0 ]; then
        print_success "plist 檔案已複製：$LAUNCHD_PLIST"
    else
        print_error "複製 plist 檔案失敗"
        exit 1
    fi

    # 設定權限
    chmod 644 "$LAUNCHD_PLIST"
    print_success "設定檔案權限"

    # 載入服務
    print_info "載入 launchd 服務..."
    launchctl load "$LAUNCHD_PLIST"

    if [ $? -eq 0 ]; then
        print_success "服務載入成功"
    else
        print_error "服務載入失敗"
        exit 1
    fi

    # 驗證
    sleep 1
    if launchctl list | grep -q "$SERVICE_LABEL"; then
        print_success "服務已啟動並運行"
    else
        print_error "無法驗證服務狀態"
        exit 1
    fi

    print_info "下一步："
    echo "  • 查看狀態：      bash install_launchd.sh status"
    echo "  • 查看日誌：      bash install_launchd.sh logs"
    echo "  • 卸載服務：      bash install_launchd.sh uninstall"
    echo ""
    echo "⏰ 排程時間：每個交易日（週一至週五）晚上 20:00"
    echo "📁 執行目錄：$SCRIPT_DIR"
    echo "📋 日誌文件：$LOGS_DIR/{launchd_stdout,launchd_stderr}.log"
}

uninstall_service() {
    print_header " 卸載 launchd 服務 "

    # 檢查服務是否已安裝
    if [ ! -f "$LAUNCHD_PLIST" ]; then
        print_warning "服務未安裝"
        exit 0
    fi

    # 卸載服務
    print_info "卸載服務..."
    launchctl unload "$LAUNCHD_PLIST" 2>/dev/null

    # 刪除 plist 檔案
    rm -f "$LAUNCHD_PLIST"
    print_success "plist 檔案已刪除：$LAUNCHD_PLIST"

    # 驗證
    sleep 1
    if ! launchctl list | grep -q "$SERVICE_LABEL"; then
        print_success "服務已卸載"
    else
        print_warning "無法完全卸載服務，請手動執行："
        echo "  launchctl unload $LAUNCHD_PLIST"
    fi

    echo ""
    echo "提示：如需重新安裝，執行："
    echo "  bash install_launchd.sh install"
}

show_status() {
    print_header " 服務狀態 "

    echo "服務標籤：$SERVICE_LABEL"
    echo ""

    # 檢查服務是否已載入
    if launchctl list | grep -q "$SERVICE_LABEL"; then
        print_success "服務已載入"
        echo ""
        echo "詳細狀態："
        launchctl list | grep "$SERVICE_LABEL"
    else
        print_warning "服務未載入"
    fi

    echo ""
    echo "plist 位置："
    if [ -f "$LAUNCHD_PLIST" ]; then
        print_success "$LAUNCHD_PLIST"
    else
        print_error "$LAUNCHD_PLIST（不存在）"
    fi

    echo ""
    echo "日誌位置："
    echo "  標準輸出：$LOGS_DIR/launchd_stdout.log"
    echo "  標準錯誤：$LOGS_DIR/launchd_stderr.log"

    if [ -f "$LOGS_DIR/launchd_stdout.log" ]; then
        echo ""
        echo "最後執行結果（stdout）："
        tail -5 "$LOGS_DIR/launchd_stdout.log" | sed 's/^/  /'
    fi
}

show_logs() {
    print_header " 查看日誌 "

    STDOUT_LOG="$LOGS_DIR/launchd_stdout.log"
    STDERR_LOG="$LOGS_DIR/launchd_stderr.log"

    if [ ! -f "$STDOUT_LOG" ]; then
        print_warning "暫無日誌記錄"
        return
    fi

    echo -e "${YELLOW}=== 標準輸出（stdout）===${NC}"
    if [ -f "$STDOUT_LOG" ]; then
        tail -50 "$STDOUT_LOG"
    else
        echo "（無記錄）"
    fi

    echo ""
    echo -e "${YELLOW}=== 標準錯誤（stderr）===${NC}"
    if [ -f "$STDERR_LOG" ]; then
        tail -50 "$STDERR_LOG"
    else
        echo "（無記錄）"
    fi

    echo ""
    echo "提示：實時監控日誌："
    echo "  tail -f $STDOUT_LOG"
}

show_help() {
    print_header " launchd 安裝工具 "

    echo "用法："
    echo "  bash install_launchd.sh [命令]"
    echo ""
    echo "命令："
    echo "  install   - 安裝並啟動 launchd 服務"
    echo "  uninstall - 卸載 launchd 服務"
    echo "  status    - 查看服務狀態"
    echo "  logs      - 查看執行日誌"
    echo "  help      - 顯示此幫助訊息"
    echo ""
    echo "範例："
    echo "  bash install_launchd.sh install"
    echo "  bash install_launchd.sh status"
    echo "  bash install_launchd.sh logs"
    echo ""
    echo "launchd 優勢："
    echo "  ✓ macOS 原生機制，比 crontab 更可靠"
    echo "  ✓ 更好的日誌記錄"
    echo "  ✓ 不依賴 cron daemon"
    echo "  ✓ 可設定依賴和條件"
    echo "  ✓ 自動重試機制"
    echo ""
    echo "排程時間："
    echo "  每個交易日（週一至週五）晚上 20:00"
    echo ""
}

################################################################################
# 主程式
################################################################################

# 若無參數，顯示幫助
if [ $# -eq 0 ]; then
    show_help
    exit 0
fi

# 根據參數執行相應函數
case "$1" in
    install)
        install_service
        ;;
    uninstall)
        uninstall_service
        ;;
    status)
        show_status
        ;;
    logs)
        show_logs
        ;;
    help)
        show_help
        ;;
    *)
        print_error "未知命令：$1"
        echo "執行 'bash install_launchd.sh help' 查看幫助"
        exit 1
        ;;
esac
