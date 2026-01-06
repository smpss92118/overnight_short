import argparse
import re
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd


def _extract_tag(path: Path) -> str:
    match = re.search(r"_(\d{8})_(\d{8})", path.name)
    if match:
        return f"{match.group(1)}_{match.group(2)}"
    return datetime.now().strftime("%Y%m%d")


def _score_distribution(scores: pd.Series) -> dict:
    quantiles = {
        "p01": 0.01,
        "p05": 0.05,
        "p10": 0.10,
        "p25": 0.25,
        "p50": 0.50,
        "p75": 0.75,
        "p90": 0.90,
        "p95": 0.95,
        "p99": 0.99,
    }
    stats = {
        "count": int(scores.shape[0]),
        "mean": float(scores.mean()),
        "std": float(scores.std(ddof=0)),
        "min": float(scores.min()),
        "max": float(scores.max()),
    }
    for label, q in quantiles.items():
        stats[label] = float(scores.quantile(q))
    return stats


def _score_histogram(scores: pd.Series, bins: int = 20) -> pd.DataFrame:
    counts, edges = np.histogram(scores, bins=bins)
    return pd.DataFrame({
        "bin_left": edges[:-1],
        "bin_right": edges[1:],
        "count": counts,
    })


def _rank_stats(trades: pd.DataFrame, max_rank: int = 10) -> pd.DataFrame:
    subset = trades[trades["selected_rank"].between(1, max_rank)].copy()
    if subset.empty:
        return pd.DataFrame(columns=[
            "rank", "trades", "win_rate_pct", "avg_return_pct",
            "avg_pnl", "total_pnl", "avg_score",
        ])

    subset["is_win"] = subset["net_return_pct"] > 0
    grouped = subset.groupby("selected_rank")
    stats = grouped.agg(
        trades=("selected_rank", "count"),
        win_rate_pct=("is_win", lambda s: float(s.mean() * 100)),
        avg_return_pct=("net_return_pct", "mean"),
        avg_pnl=("pnl", "mean"),
        total_pnl=("pnl", "sum"),
        avg_score=("combined_score", "mean"),
    ).reset_index().rename(columns={"selected_rank": "rank"})
    return stats


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Phase 5 回測分數分布與排名績效分析"
    )
    parser.add_argument(
        "--trades-csv",
        required=True,
        help="回測交易明細 CSV 路徑",
    )
    parser.add_argument(
        "--bins",
        type=int,
        default=20,
        help="分數直方圖 bin 數",
    )
    args = parser.parse_args()

    trades_path = Path(args.trades_csv)
    if not trades_path.exists():
        raise FileNotFoundError(trades_path)

    trades = pd.read_csv(trades_path)
    required = {"combined_score", "selected_rank", "net_return_pct", "pnl"}
    missing = required - set(trades.columns)
    if missing:
        raise ValueError(f"Missing columns in trades CSV: {sorted(missing)}")

    scores = trades["combined_score"].dropna()
    if scores.empty:
        raise ValueError("No combined_score values to analyze")

    tag = _extract_tag(trades_path)
    output_dir = trades_path.parent.parent.parent / "research"
    output_dir.mkdir(parents=True, exist_ok=True)

    distribution = _score_distribution(scores)
    histogram = _score_histogram(scores, bins=args.bins)
    rank_stats = _rank_stats(trades, max_rank=10)

    dist_path = output_dir / f"phase5_score_distribution_{tag}.csv"
    histogram.to_csv(dist_path, index=False)

    rank_path = output_dir / f"phase5_score_rank_stats_{tag}.csv"
    rank_stats.to_csv(rank_path, index=False)

    report_path = output_dir / f"phase5_score_rank_report_{tag}.md"
    with open(report_path, "w", encoding="utf-8") as f:
        f.write("# Phase 5 分數分佈與排名績效報告（繁體中文）\n\n")
        f.write(f"- 交易明細來源：`{trades_path}`\n")
        f.write(f"- 報告生成時間：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n\n")

        f.write("## 分數分佈摘要\n")
        f.write(f"- 筆數：{distribution['count']}\n")
        f.write(f"- 平均：{distribution['mean']:.6f}\n")
        f.write(f"- 標準差：{distribution['std']:.6f}\n")
        f.write(f"- 最小值：{distribution['min']:.6f}\n")
        f.write(f"- 最大值：{distribution['max']:.6f}\n")
        f.write(
            "- 分位數："
            f"p01={distribution['p01']:.6f}, "
            f"p05={distribution['p05']:.6f}, "
            f"p10={distribution['p10']:.6f}, "
            f"p25={distribution['p25']:.6f}, "
            f"p50={distribution['p50']:.6f}, "
            f"p75={distribution['p75']:.6f}, "
            f"p90={distribution['p90']:.6f}, "
            f"p95={distribution['p95']:.6f}, "
            f"p99={distribution['p99']:.6f}\n"
        )
        f.write(f"- 直方圖檔案：`{dist_path}`\n\n")

        f.write("## 排名 1~10 回測績效摘要\n")
        if rank_stats.empty:
            f.write("（沒有足夠的交易資料）\n")
        else:
            f.write(f"- 明細 CSV：`{rank_path}`\n\n")
            f.write("| 排名 | 交易數 | 勝率(%) | 平均報酬(%) | 平均P&L | 總P&L | 平均分數 |\n")
            f.write("| --- | --- | --- | --- | --- | --- | --- |\n")
            for _, row in rank_stats.iterrows():
                f.write(
                    f"| {int(row['rank'])} | {int(row['trades'])} | "
                    f"{row['win_rate_pct']:.2f} | {row['avg_return_pct']:.4f} | "
                    f"{row['avg_pnl']:.2f} | {row['total_pnl']:.2f} | "
                    f"{row['avg_score']:.6f} |\n"
                )

    print(f"Saved report: {report_path}")
    print(f"Saved distribution CSV: {dist_path}")
    print(f"Saved rank stats CSV: {rank_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
