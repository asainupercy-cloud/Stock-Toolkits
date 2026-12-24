"""CSV 欄位定義。抓取、檢查和讀取程式共用這一份。

欄位或意義一改就把 SCHEMA_VERSION 加一，並在 data/README.md 的變更紀錄寫下來。
"""

SCHEMA_VERSION = 1

# 資料集名稱 -> (主鍵欄位, 欄位順序)
DATASETS = {
    "prices": ("date", ["date", "open", "high", "low", "close", "change", "volume_shares",
                        "turnover_ntd", "transactions", "source"]),
    "institutional": ("date", ["date", "foreign_net", "trust_net", "dealer_net", "total_net", "source"]),
    "revenue": ("month", ["month", "revenue_k", "revenue_last_year_k", "yoy_pct", "mom_pct", "source"]),
    "dividends": ("ex_date", ["ex_date", "cash_dividend_per_share", "type", "rights_and_dividend",
                              "before_close", "reference_price", "source"]),
    "margin": ("date", ["date", "margin_buy", "margin_sell", "margin_cash_repay", "margin_balance",
                        "short_sell", "short_cover", "short_stock_repay", "short_balance", "offset", "source"]),
    "splits": ("date", ["date", "type", "before_price", "after_price", "ratio", "source"]),
}

# 同一列兩個來源都有時，優先度高的留下；優先度一樣時用新抓的
SOURCE_PRIORITY = {"twse": 2, "twse-openapi": 2, "finmind": 1}

# 數字欄位（其餘是文字）
NUMERIC = {
    "open", "high", "low", "close", "change", "volume_shares", "turnover_ntd", "transactions",
    "foreign_net", "trust_net", "dealer_net", "total_net",
    "revenue_k", "revenue_last_year_k", "yoy_pct", "mom_pct",
    "cash_dividend_per_share", "rights_and_dividend", "before_close", "reference_price",
    "before_price", "after_price", "ratio",
    "margin_buy", "margin_sell", "margin_cash_repay", "margin_balance",
    "short_sell", "short_cover", "short_stock_repay", "short_balance", "offset",
}
PCT_FIELDS = {"yoy_pct", "mom_pct"}
