"""手動除錯用：印出各資料來源的原始欄位和前幾筆，方便確認格式。"""
import json, sys, urllib.parse, urllib.request
UA = "Mozilla/5.0 (Stock-Toolkits probe)"
URLS = [
    ("finmind margin 2330", "https://api.finmindtrade.com/api/v4/data", {"dataset": "TaiwanStockMarginPurchaseShortSale", "data_id": "2330", "start_date": "2026-12-22"}),
    ("twse MI_MARGN", "https://www.twse.com.tw/rwd/zh/marginTrading/MI_MARGN", {"date": "20261224", "selectType": "ALL", "response": "json"}),
]
for name, url, params in URLS:
    full = url + "?" + urllib.parse.urlencode(params)
    print("=" * 10, name)
    try:
        with urllib.request.urlopen(urllib.request.Request(full, headers={"User-Agent": UA}), timeout=30) as r:
            d = json.loads(r.read().decode("utf-8"))
    except Exception as e:
        print("ERROR", e); continue
    if isinstance(d, dict) and "tables" in d:
        print("keys:", list(d))
        for t in d["tables"]:
            print("-- table", t.get("title"), "fields:", t.get("fields"), "groups:", t.get("groups"), "count:", len(t.get("data", [])))
            rows = [r for r in t.get("data", []) if r and str(r[0]).strip() in ("0050", "2330")] or t.get("data", [])[:2]
            for r in rows[:3]:
                print(json.dumps(r, ensure_ascii=False))
        continue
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
