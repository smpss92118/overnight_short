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
        df = df.with_columns([
            # Gap: 當日開盤相對於昨日收盤的跳空 (做空: 跳空越高可能越有壓)
            ((pl.col("open_price") - pl.col("prev_close")) / pl.col("prev_close")).alias("gap"),
            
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
        
        # 4. 標準化 (Cross-sectional Z-Score)
        factors = ["gap", "ws_intraday_mom", "ws_shadow_ratio", "bias_5d", "bias_20d", 
                   "chip_foreign_impact", "chip_divergence", "volatility_std", "vol_ratio"]
        
        for f in factors:
            z_col = f"{f}_z"
            df = df.with_columns([
                ((pl.col(f) - pl.col(f).mean().over("date")) / 
                 (pl.col(f).std().over("date") + 1e-9)).alias(z_col)
            ])
            
        return df

if __name__ == "__main__":
    factory_out = Path("/Users/sony/ml_stock/dilsy_short/data/processed/research_data.parquet")
    if factory_out.exists():
        df = pl.read_parquet(factory_out)
        library = FactorLibrary(df)
        df_zoo = library.calculate_all()
        df_zoo.write_parquet("/Users/sony/ml_stock/dilsy_short/data/processed/factor_zoo.parquet")
        logger.info("✓ 因子庫 factor_zoo.parquet 已更新")
