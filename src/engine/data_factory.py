import polars as pl
import logging
from pathlib import Path

# 配置日誌
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger("DataFactory")

class DataFactory:
    """
    研究數據工廠：負責數據標準化、標籤生成與環境過濾。
    """
    def __init__(self, base_dir: str):
        self.base_dir = Path(base_dir)
        self.raw_quotes_dir = self.base_dir / "data/raw/daily_quotes_parquet"
        self.raw_inst_dir = self.base_dir / "data/raw/institutional_parquet"
        self.processed_dir = self.base_dir / "data/processed"
        self.processed_dir.mkdir(parents=True, exist_ok=True)

    def load_raw_data(self):
        """讀取行情與籌碼數據並合併"""
        logger.info("正在載入原始數據...")
        
        def safe_load(directory, rename_map):
            files = sorted(Path(directory).glob("*.parquet"))
            dfs = []
            for f in files:
                try:
                    df_tmp = pl.read_parquet(f)
                    
                    # 統一欄位名稱
                    current_cols = df_tmp.columns
                    current_rename = {k: v for k, v in rename_map.items() if k in current_cols}
                    if "Date" in current_cols and "date" not in current_rename.values():
                        current_rename["Date"] = "date"
                    df_tmp = df_tmp.rename(current_rename)
                    
                    # 轉型與基本清理
                    cols_to_float = [c for c in df_tmp.columns if c not in ["date", "stock_id", "name", "exchange"]]
                    
                    # 使用 select 確保不產生冗餘欄位
                    df_tmp = df_tmp.with_columns([
                        pl.col("date").cast(pl.String),
                        *[pl.col(c).cast(pl.Float64) for c in cols_to_float]
                    ])
                    
                    dfs.append(df_tmp)
                except Exception as e:
                    logger.warning(f"跳過損壞檔案 {f}: {e}")
            
            if not dfs: return pl.DataFrame()
            df_concat = pl.concat(dfs, how="diagonal")
            if "date" in df_concat.columns:
                df_concat = df_concat.with_columns(pl.col("date").str.to_date(strict=False))
            
            # 確保主鍵唯一
            if "stock_id" in df_concat.columns and "date" in df_concat.columns:
                df_concat = df_concat.unique(subset=["stock_id", "date"])
            return df_concat

        quotes_map = {"sid": "stock_id", "open": "open_price", "high": "high_price", "low": "low_price", "close": "close_price", "volume": "trade_volume"}
        inst_map = {"sid": "stock_id", "investment_net": "trust_net"}

        quotes = safe_load(self.raw_quotes_dir, quotes_map)
        inst = safe_load(self.raw_inst_dir, inst_map)
        
        # 轉型 stock_id
        quotes = quotes.with_columns(pl.col("stock_id").cast(pl.String))
        inst = inst.with_columns(pl.col("stock_id").cast(pl.String))

        # 補全 trade_value
        if "trade_value" not in quotes.columns:
             quotes = quotes.with_columns((pl.col("close_price") * pl.col("trade_volume")).alias("trade_value"))

        # 合併
        df = quotes.join(inst, on=["stock_id", "date"], how="left").fill_null(0)
        return df

    def produce_research_data(self):
        """執行標籤修正 (T+1) 與實務回補 (Limit Up) 邏輯"""
        df = self.load_raw_data()
        df = df.sort(["stock_id", "date"])
        
        logger.info("執行實務標籤修正 (漲停限制)...")
        
        # 1. 準備 T+1 與 T+2 資訊
        df = df.with_columns([
            pl.col("close_price").shift(1).over("stock_id").alias("prev_close"),
            pl.col("open_price").shift(-1).over("stock_id").alias("open_t1"),
            pl.col("close_price").shift(-1).over("stock_id").alias("close_t1"),
            pl.col("close_price").shift(-2).over("stock_id").alias("close_t2")
        ])
        
        # 2. 漲停判定
        df = df.with_columns([((pl.col("close_t1") / pl.col("close_price")) >= 1.097).alias("is_limit_up_t1")])
        
        # 3. 真實報酬
        df = df.with_columns([
            pl.when(pl.col("is_limit_up_t1"))
              .then((pl.col("open_t1") - pl.col("close_t2")) / pl.col("open_t1"))
              .otherwise((pl.col("open_t1") - pl.col("close_t1")) / pl.col("open_t1"))
              .alias("ret_raw")
        ])
        
        # 4. 淨報酬
        df = df.with_columns([(pl.col("ret_raw") - 0.0025).alias("ret_net")])
        
        # 5. Universe Filter
        df = df.filter((pl.col("close_price") >= 10) & (pl.col("trade_volume") >= 1000))
        
        # 6. 目標排名 (分解以避免 Nested Window Error)
        df = df.with_columns([pl.col("ret_net").rank().over("date").alias("_rank_tmp")])
        df = df.with_columns([(pl.col("_rank_tmp") / (pl.col("_rank_tmp").max().over("date") + 1e-9)).alias("target_rank")])
        df = df.drop("_rank_tmp")
        
        output_path = self.processed_dir / "research_data.parquet"
        df.write_parquet(output_path)
        logger.info(f"✓ 研究基石數據已產出: {output_path}")
        return df

if __name__ == "__main__":
    factory = DataFactory("/Users/sony/ml_stock/dilsy_short")
    factory.produce_research_data()
