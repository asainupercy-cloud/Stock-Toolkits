"""手動除錯用：印出各資料來源的原始欄位和前幾筆，方便確認格式。"""
import json, sys, urllib.parse, urllib.request
UA = "Mozilla/5.0 (Stock-Toolkits probe)"
URLS = [
    ("finmind dividend result 2330", "https://api.finmindtrade.com/api/v4/data", {"dataset": "TaiwanStockDividendResult", "data_id": "2330", "start_date": "2024-01-01"}),
    ("finmind dividend result 0050", "https://api.finmindtrade.com/api/v4/data", {"dataset": "TaiwanStockDividendResult", "data_id": "0050", "start_date": "2024-01-01"}),
    ("finmind split 0050", "https://api.finmindtrade.com/api/v4/data", {"dataset": "TaiwanStockSplitPrice", "data_id": "0050", "start_date": "2024-01-01"}),
    ("finmind price 0050 2015", "https://api.finmindtrade.com/api/v4/data", {"dataset": "TaiwanStockPrice", "data_id": "0050", "start_date": "2015-01-01", "end_date": "2015-01-10"}),
    ("finmind price 0050 2025-06", "https://api.finmindtrade.com/api/v4/data", {"dataset": "TaiwanStockPrice", "data_id": "0050", "start_date": "2025-06-10", "end_date": "2025-06-25"}),
    ("twse TWT49U", "https://www.twse.com.tw/rwd/zh/exRight/TWT49U", {"startDate": "20250601", "endDate": "20250731", "response": "json"}),
    ("twse STOCK_DAY 2015-01", "https://www.twse.com.tw/rwd/zh/afterTrading/STOCK_DAY", {"date": "20150101", "stockNo": "0050", "response": "json"}),
]
for name, url, params in URLS:
    full = url + "?" + urllib.parse.urlencode(params)
    print("=" * 10, name)
    try:
        with urllib.request.urlopen(urllib.request.Request(full, headers={"User-Agent": UA}), timeout=30) as r:
            d = json.loads(r.read().decode("utf-8"))
    except Exception as e:
        print("ERROR", e); continue
    if isinstance(d, dict) and "data" in d:
        rows = d["data"]
        print("keys:", [k for k in d if k != "data"], "fields:", d.get("fields"))
        print("count:", len(rows))
        if name.startswith("twse TWT49U"):
            rows = [r for r in rows if any(c in json.dumps(r, ensure_ascii=False) for c in ("0050", "2330"))] or rows[:3]
        for r in rows[:6]:
            print(json.dumps(r, ensure_ascii=False))
    else:
        print(json.dumps(d, ensure_ascii=False)[:800])
