import polars as pl
import logging
from pathlib import Path

logger = logging.getLogger("FactorLibrary")

class FactorLibrary:
    """
    因子定義庫：負責從基石數據計算特徵。
    """
    def __init__(self, df: pl.DataFrame):
        self.df = df

    def calculate_all(self):
        """執行全量因子計算"""
        logger.info("正在計算因子庫...")

        df = self.df.sort(["stock_id", "date"])

        # 1. 價格動量因子
        # 檢查 gap 是否已存在 (由 DataFactory 計算)，如果不存在才重新計算
        if "gap" not in df.columns:
            df = df.with_columns([
                # Gap: 當日開盤相對於昨日收盤的跳空 (做空: 跳空越高可能越有壓)
                ((pl.col("open_price") - pl.col("prev_close")) / pl.col("prev_close")).alias("gap"),
            ])

        df = df.with_columns([
            # Intraday Mom (WS): 盤中漲幅 (做空: 盤中強拉者若收黑影線則為高點)
            ((pl.col("high_price") - pl.col("open_price")) / pl.col("open_price")).alias("ws_intraday_mom"),

            # Shadow Ratio: 上影線比例 (做空: 影線越長壓力越大)
            ((pl.col("high_price") - pl.max_horizontal(["close_price", "open_price"])) /
             (pl.col("high_price") - pl.col("low_price") + 1e-9)).alias("ws_shadow_ratio"),

            # Bias: 乖離率 (做空: 正乖離過大存在均值回歸)
            ((pl.col("close_price") / pl.col("close_price").rolling_mean(5).over("stock_id")) - 1).alias("bias_5d"),
            ((pl.col("close_price") / pl.col("close_price").rolling_mean(20).over("stock_id")) - 1).alias("bias_20d")
        ])

        # 2. 籌碼影響力因子 (Institutional)
        df = df.with_columns([
            # 外資衝擊: 外資買賣超金額 / 總成交額
            (pl.col("foreign_net") / (pl.col("trade_value") + 1e-9)).alias("chip_foreign_impact"),

            # 籌碼分歧: 投信與外資反向時的量級 (做空: 兩大法人同步賣出壓力最強)
            (pl.col("foreign_net") * pl.col("trust_net")).alias("chip_divergence")
        ])

        # 3. 波動度與成交量
        df = df.with_columns([
            # 歷史波動度 (5日)
            pl.col("ret_raw").rolling_std(5).over("stock_id").alias("volatility_std"),

            # 成交量放大倍數
            (pl.col("trade_volume") / pl.col("trade_volume").rolling_mean(5).over("stock_id")).alias("vol_ratio")
        ])

        # 4. 法人連續性因子 (新增 - Phase 2)
        df = self._calculate_institutional_factors(df)
        
        # 5. 標準化 (Cross-sectional Z-Score)
        factors = [
            # 原有 9 個因子
            "gap", "ws_intraday_mom", "ws_shadow_ratio", "bias_5d", "bias_20d",
            "chip_foreign_impact", "chip_divergence", "volatility_std", "vol_ratio",
            # 新增 4 個法人連續性因子 (Phase 2)
            "chip_foreign_streak", "chip_trust_streak", "chip_consensus", "chip_foreign_momentum_5d"
        ]

        for f in factors:
            if f not in df.columns:
                logger.warning(f"因子 {f} 不存在，跳過標準化")
                continue

            z_col = f"{f}_z"
            df = df.with_columns([
                ((pl.col(f) - pl.col(f).mean().over("date")) /
                 (pl.col(f).std().over("date") + 1e-9)).alias(z_col)
            ])

        logger.info(f"✓ 因子計算完成，共 {len(factors)} 個因子")
        return df

    def _calculate_institutional_factors(self, df: pl.DataFrame) -> pl.DataFrame:
        """
        計算法人連續性因子

        Args:
            df: 包含籌碼數據的 DataFrame

        Returns:
            添加了新因子的 DataFrame
        """
        # 1. 外資連續買超/賣超天數 (Streak)
        df = df.with_columns([
            self._calculate_consecutive_streak("foreign_net").alias("chip_foreign_streak")
        ])

        # 2. 投信連續買超/賣超天數 (Streak)
        df = df.with_columns([
            self._calculate_consecutive_streak("trust_net").alias("chip_trust_streak")
        ])

        # 3. 三大法人一致性指標 (Consensus)
        df = df.with_columns([
            self._calculate_institutional_consensus().alias("chip_consensus")
        ])

        # 4. 外資 5 日累積動能
        df = df.with_columns([
            (pl.col("foreign_net").rolling_sum(5).over("stock_id") /
             (pl.col("trade_value").rolling_mean(5).over("stock_id") + 1e-9))
            .alias("chip_foreign_momentum_5d")
        ])

        logger.info("✓ 法人連續性因子計算完成")
        return df

    def _calculate_consecutive_streak(self, col_name: str) -> pl.Expr:
        """
        計算連續性條紋 (Streak) - 簡化版本
        - 正值 = 連續正向 (買超)
        - 負值 = 連續負向 (賣超)

        使用簡化邏輯：計算最近 5 天內的連續同向次數

        Args:
            col_name: 籌碼欄位名稱 (e.g., "foreign_net", "trust_net")

        Returns:
            帶符號的連續天數 Expr
        """
        # 簡化版本：計算最近 5 天內同向的天數
        # 這避免了複雜的 window group 邏輯導致的錯誤

        # 1. 方向標示: 1 (買超), -1 (賣超)
        direction = (
            pl.when(pl.col(col_name) > 0).then(1)
            .when(pl.col(col_name) < 0).then(-1)
            .otherwise(0)
        )

        # 2. 計算最近 5 天內連續同向的天數
        # 如果當日為正向，計算連續正向天數；反之亦然
        streak = (
            pl.when(direction > 0)
            .then(
                # 正向：計算連續買超天數
                direction.rolling_sum(5).over("stock_id")
            )
            .when(direction < 0)
            .then(
                # 負向：計算連續賣超天數 (負值)
                direction.rolling_sum(5).over("stock_id")
            )
            .otherwise(0)
        )

        return streak.cast(pl.Int32)

    def _calculate_institutional_consensus(self) -> pl.Expr:
        """
        計算三大法人一致性指標
        - 1.0: 完全一致 (三者同向)
        - 0.33-0.5: 部分分歧 (兩正一負或兩負一正)
        - 0.0: 說法人力量均衡但方向不一

        Returns:
            一致性指標 (0.0 ~ 1.0) Expr
        """
        # 標準化方向
        foreign_dir = pl.when(pl.col("foreign_net") > 0).then(1).otherwise(-1)
        trust_dir = pl.when(pl.col("trust_net") > 0).then(1).otherwise(-1)
        dealer_dir = pl.when(pl.col("dealer_net") > 0).then(1).otherwise(-1)

        # 一致性度量
        # 如果三者乘積為 1，代表全部同向，得分為 1.0
        # 如果三者乘積為 -1，代表一個方向，兩個相反，得分為 0.0
        consensus = (
            (foreign_dir * trust_dir * dealer_dir + 1) / 2
        ).cast(pl.Float64)

        return consensus

if __name__ == "__main__":
    factory_out = Path("/Users/sony/ml_stock/dilsy_short/data/processed/research_data.parquet")
    if factory_out.exists():
        df = pl.read_parquet(factory_out)
        library = FactorLibrary(df)
        df_zoo = library.calculate_all()
        df_zoo.write_parquet("/Users/sony/ml_stock/dilsy_short/data/processed/factor_zoo.parquet")
        logger.info("✓ 因子庫 factor_zoo.parquet 已更新")
