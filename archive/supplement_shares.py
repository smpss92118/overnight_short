#!/usr/bin/env python3
"""
補充股本資訊工具
讓用戶手動補充缺失的股本資訊
"""
import csv
from pathlib import Path
import pandas as pd


def find_missing_stocks(data_file: str = 'data/raw/daily_quotes/2024-12-20.csv') -> list:
    """找出缺少股本資訊的股票"""
    if not Path(data_file).exists():
        print(f"資料檔案不存在: {data_file}")
        return []

    df = pd.read_csv(data_file)
    missing = df[df['turnover_ratio'].isna()][['stock_id', 'stock_name']].drop_duplicates()
    return missing.sort_values('stock_id').values.tolist()


def add_shares_manual():
    """手動添加股本資訊"""
    shares_file = Path('data/raw/shares_outstanding.csv')

    # 讀取現有資訊
    if shares_file.exists():
        existing_df = pd.read_csv(shares_file)
        existing_ids = set(existing_df['stock_id'].astype(str))
    else:
        existing_ids = set()

    # 找出缺失的股票
    missing = find_missing_stocks()

    if not missing:
        print("✓ 所有股票都有股本資訊")
        return

    print(f"找到 {len(missing)} 支缺少股本資訊的股票")
    print("\n請從以下來源補充股本資訊：")
    print("1. 台灣證交所: https://mops.twse.com.tw/")
    print("2. 各公司年報")
    print("3. 股市資訊網站\n")

    # 建立補充範本
    supplement_data = []
    for stock_id, stock_name in missing[:20]:  # 只顯示前 20 支
        supplement_data.append({
            'stock_id': stock_id,
            'stock_name': stock_name,
            'shares_outstanding': '請填入（如：100000000）'
        })

    template_file = Path('supplement_template.csv')
    pd.DataFrame(supplement_data).to_csv(template_file, index=False)
    print(f"✓ 已生成補充範本: {template_file}")
    print("請編輯此檔案後，執行: python merge_supplements.py\n")


def merge_supplements():
    """合併補充資訊"""
    existing_file = Path('data/raw/shares_outstanding.csv')
    supplement_file = Path('supplement_template.csv')

    if not supplement_file.exists():
        print("找不到補充檔案")
        return False

    # 讀取現有和補充資訊
    if existing_file.exists():
        existing_df = pd.read_csv(existing_file)
    else:
        existing_df = pd.DataFrame(columns=['stock_id', 'shares_outstanding'])

    supp_df = pd.read_csv(supplement_file)

    # 移除不完整的行
    supp_df = supp_df.dropna()

    # 合併
    combined = pd.concat([existing_df, supp_df], ignore_index=True)

    # 移除重複（保留最新的）
    combined = combined.drop_duplicates(subset=['stock_id'], keep='last')

    # 儲存
    combined.to_csv(existing_file, index=False)
    print(f"✓ 已更新股本資訊，共 {len(combined)} 筆")

    return True


if __name__ == '__main__':
    import sys

    if len(sys.argv) > 1 and sys.argv[1] == 'merge':
        merge_supplements()
    else:
        add_shares_manual()
