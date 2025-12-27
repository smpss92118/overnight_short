#!/usr/bin/env python3
"""
快速查看做空清單
用法：
    python3 view_signals.py                    # 查看今天的清單
    python3 view_signals.py --date 2025-12-24 # 查看指定日期的清單
    python3 view_signals.py --latest           # 查看最新的清單
"""

import json
import argparse
from pathlib import Path
from datetime import datetime
from tabulate import tabulate

SIGNALS_DIR = Path(__file__).parent / 'data' / 'daily_short_signals'


def get_latest_signals():
    """獲取最新的做空清單"""
    if not SIGNALS_DIR.exists():
        print("❌ 信號目錄不存在")
        return None

    files = sorted(SIGNALS_DIR.glob('*.json'))
    if not files:
        print("❌ 沒有做空清單")
        return None

    return files[-1]


def view_signals(date_str=None, show_latest=False):
    """查看做空清單"""
    if show_latest:
        signal_file = get_latest_signals()
        if signal_file is None:
            return
        print(f"\n📅 最新清單：{signal_file.stem}\n")
    else:
        if date_str is None:
            date_str = datetime.now().strftime('%Y-%m-%d')

        signal_file = SIGNALS_DIR / f'{date_str}.json'
        if not signal_file.exists():
            print(f"❌ 找不到 {date_str} 的做空清單")
            print(f"   期望位置：{signal_file}")
            return

    # 讀取文件
    with open(signal_file, 'r', encoding='utf-8') as f:
        data = json.load(f)

    # 打印信息
    print("=" * 100)
    print(f"📊 做空清單 - {data['date']}")
    print(f"🕐 生成時間：{data['generated_at']}")
    print(f"📈 策略：{data['strategy']['name']}")
    print(f"🎯 股票數量：{data['total_count']} 支")
    print("=" * 100)

    # 打印參數
    params = data['strategy']['parameters']
    print(f"\n⚙️  篩選條件：")
    print(f"   • prev_return < {params['prev_return_threshold']*100:.1f}%")
    print(f"   • weighted_sharpe >= {params['min_weighted_sharpe']:.1f}")
    print(f"   • 每日最多 {params['max_positions']} 支")

    # 打印股票清單
    print(f"\n📋 股票清單：\n")

    table_data = []
    for idx, sig in enumerate(data['signals'], 1):
        table_data.append([
            idx,
            sig['stock_id'],
            sig['stock_name'][:10],  # 限制名稱長度
            f"{sig['prev_return']*100:.2f}%",
            f"{sig['weighted_sharpe']:.2f}",
            f"{sig['open_price']:.2f}",
            f"{sig['intraday_return']*100:.2f}%",
        ])

    headers = ['#', '代號', '名稱', '前日報酬', 'Sharpe', '開盤價', '今日漲幅']
    print(tabulate(table_data, headers=headers, tablefmt='grid', numalign='right'))

    # 進場策略
    print(f"\n📌 進場策略：")
    print(f"   • 開盤做空：下個交易日開盤時")
    print(f"   • 資金分配：100 萬 / {data['total_count']} = {1000000//data['total_count']:,} 元/支")
    print(f"   • 出場方式：收盤回補（或漲停隔日開盤回補）")

    # 統計信息
    prev_returns = [s['prev_return'] for s in data['signals']]
    sharpes = [s['weighted_sharpe'] for s in data['signals']]

    print(f"\n📊 統計信息：")
    print(f"   • 前日報酬平均：{sum(prev_returns)/len(prev_returns)*100:.2f}%")
    print(f"   • 前日報酬最低：{min(prev_returns)*100:.2f}%")
    print(f"   • Sharpe 評分平均：{sum(sharpes)/len(sharpes):.2f}")
    print(f"   • Sharpe 評分最高：{max(sharpes):.2f}")

    print("\n" + "=" * 100 + "\n")


def export_signals(date_str=None, format='csv'):
    """導出做空清單為 CSV"""
    if date_str is None:
        date_str = datetime.now().strftime('%Y-%m-%d')

    signal_file = SIGNALS_DIR / f'{date_str}.json'
    if not signal_file.exists():
        print(f"❌ 找不到 {date_str} 的做空清單")
        return

    with open(signal_file, 'r', encoding='utf-8') as f:
        data = json.load(f)

    # 導出為 CSV
    import csv
    output_file = SIGNALS_DIR / f'{date_str}_export.csv'

    with open(output_file, 'w', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=['stock_id', 'stock_name', 'prev_return', 'weighted_sharpe', 'open_price'])
        writer.writeheader()
        for sig in data['signals']:
            writer.writerow({
                'stock_id': sig['stock_id'],
                'stock_name': sig['stock_name'],
                'prev_return': f"{sig['prev_return']*100:.2f}%",
                'weighted_sharpe': f"{sig['weighted_sharpe']:.2f}",
                'open_price': f"{sig['open_price']:.2f}",
            })

    print(f"✅ 已導出到：{output_file}")


def main():
    parser = argparse.ArgumentParser(description='查看做空清單')
    parser.add_argument('--date', type=str, default=None, help='查看指定日期的清單 (YYYY-MM-DD)')
    parser.add_argument('--latest', action='store_true', help='查看最新的清單')
    parser.add_argument('--export', type=str, choices=['csv'], default=None, help='導出清單為指定格式')

    args = parser.parse_args()

    if args.export:
        export_signals(args.date, format=args.export)
    else:
        view_signals(args.date, show_latest=args.latest)


if __name__ == '__main__':
    main()
