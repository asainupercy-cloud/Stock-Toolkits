"""每天收盤後抓台股資料，存成 CSV。

主要來源：證交所（www.twse.com.tw、openapi.twse.com.tw）
備用來源：FinMind（api.finmindtrade.com，不用 token 也能用，但有次數限制）

抓三種資料：
- 日成交資訊（開高低收、成交量）       -> data/prices/<代號>.csv
- 三大法人買賣超（股數）               -> data/institutional/<代號>.csv
- 月營收（千元，ETF 沒有營收會跳過）   -> data/revenue/<代號>.csv

每次執行的結果記在 data/fetch_log.csv，看得出每筆資料用了哪個來源、有沒有失敗。
只用 Python 標準函式庫，不需要安裝任何套件。
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import os
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

TZ_TAIPEI = dt.timezone(dt.timedelta(hours=8))
ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
UA = "Mozilla/5.0 (Stock-Toolkits data fetcher)"
TWSE_PAUSE = 3.0  # 證交所對太密集的請求會暫時封鎖，每次請求間隔幾秒

PRICE_FIELDS = ["date", "open", "high", "low", "close", "change", "volume_shares", "turnover_ntd", "transactions", "source"]
INST_FIELDS = ["date", "foreign_net", "trust_net", "dealer_net", "total_net", "source"]
REV_FIELDS = ["month", "revenue_k", "revenue_last_year_k", "yoy_pct", "mom_pct", "source"]


class FetchError(Exception):
    pass


def http_json(url: str, params: dict | None = None, timeout: int = 30):
    if params:
        url = url + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8")
    except Exception as e:  # noqa: BLE001
        raise FetchError(f"{type(e).__name__}: {e}") from e
    try:
        return json.loads(body)
    except json.JSONDecodeError as e:
        raise FetchError(f"回傳不是 JSON：{body[:120]!r}") from e


def num(s) -> str:
    """把 '1,234.50'、'+5.00'、'X0.00' 這類字串整理成純數字字串。"""
    if s is None:
        return ""
    s = str(s).strip().replace(",", "")
    if s.startswith("X"):
        s = s[1:]
    if s in ("", "--", "---", "-"):
        return ""
    return s


def roc_to_iso(s: str) -> str:
    y, m, d = s.strip().split("/")
    return f"{int(y) + 1911:04d}-{int(m):02d}-{int(d):02d}"


# ---------------- 證交所 ----------------

def twse_prices(code: str, month: dt.date) -> list[dict]:
    data = http_json(
        "https://www.twse.com.tw/rwd/zh/afterTrading/STOCK_DAY",
        {"date": month.strftime("%Y%m01"), "stockNo": code, "response": "json"},
    )
    if data.get("stat") != "OK":
        raise FetchError(f"證交所回應：{data.get('stat')}")
    f = data["fields"]
    idx = {name: i for i, name in enumerate(f)}
    rows = []
    for r in data.get("data", []):
        rows.append({
            "date": roc_to_iso(r[idx["日期"]]),
            "open": num(r[idx["開盤價"]]),
            "high": num(r[idx["最高價"]]),
            "low": num(r[idx["最低價"]]),
            "close": num(r[idx["收盤價"]]),
            "change": num(r[idx["漲跌價差"]]),
            "volume_shares": num(r[idx["成交股數"]]),
            "turnover_ntd": num(r[idx["成交金額"]]),
            "transactions": num(r[idx["成交筆數"]]),
            "source": "twse",
        })
    return rows


def twse_institutional(day: dt.date) -> dict[str, dict] | None:
    """回傳 {代號: 一列}；當天沒資料（休市或還沒公布）回傳 None。"""
    data = http_json(
        "https://www.twse.com.tw/rwd/zh/fund/T86",
        {"date": day.strftime("%Y%m%d"), "selectType": "ALLBUT0999", "response": "json"},
    )
    if data.get("stat") != "OK":
        if "沒有符合條件" in str(data.get("stat")):
            return None
        raise FetchError(f"證交所回應：{data.get('stat')}")
    f = data["fields"]
    i_code = f.index("證券代號")
    foreign_cols = [i for i, n in enumerate(f) if "外" in n and "買賣超" in n]
    i_trust = f.index("投信買賣超股數")
    i_dealer = f.index("自營商買賣超股數")
    i_total = f.index("三大法人買賣超股數")
    out = {}
    for r in data.get("data", []):
        foreign = sum(int(num(r[i]) or 0) for i in foreign_cols)
        out[r[i_code].strip()] = {
            "date": day.isoformat(),
            "foreign_net": str(foreign),
            "trust_net": num(r[i_trust]),
            "dealer_net": num(r[i_dealer]),
            "total_net": num(r[i_total]),
            "source": "twse",
        }
    return out


def twse_revenue_latest() -> dict[str, dict]:
    data = http_json("https://openapi.twse.com.tw/v1/opendata/t187ap05_L")
    if not isinstance(data, list) or not data:
        raise FetchError("月營收資料是空的")
    out = {}
    for r in data:
        ym = str(r.get("資料年月", "")).strip()
        if len(ym) < 4:
            continue
        month = f"{int(ym[:-2]) + 1911:04d}-{int(ym[-2:]):02d}"
        out[str(r.get("公司代號", "")).strip()] = {
            "month": month,
            "revenue_k": num(r.get("營業收入-當月營收")),
            "revenue_last_year_k": num(r.get("營業收入-去年當月營收")),
            "yoy_pct": num(r.get("營業收入-去年同月增減(%)")),
            "mom_pct": num(r.get("營業收入-上月比較增減(%)")),
            "source": "twse-openapi",
        }
    return out


# ---------------- FinMind（備用） ----------------

def finmind(dataset: str, code: str, start: dt.date) -> list[dict]:
    params = {"dataset": dataset, "data_id": code, "start_date": start.isoformat()}
    token = os.environ.get("FINMIND_TOKEN")
    if token:
        params["token"] = token
    data = http_json("https://api.finmindtrade.com/api/v4/data", params)
    if data.get("status") != 200:
        raise FetchError(f"FinMind 回應：{data.get('status')} {data.get('msg')}")
    return data.get("data", [])


def finmind_prices(code: str, start: dt.date) -> list[dict]:
    return [{
        "date": r["date"], "open": str(r["open"]), "high": str(r["max"]), "low": str(r["min"]),
        "close": str(r["close"]), "change": str(r["spread"]), "volume_shares": str(r["Trading_Volume"]),
        "turnover_ntd": str(r["Trading_money"]), "transactions": str(r["Trading_turnover"]), "source": "finmind",
    } for r in finmind("TaiwanStockPrice", code, start)]


def finmind_institutional(code: str, start: dt.date) -> list[dict]:
    by_day: dict[str, dict] = {}
    for r in finmind("TaiwanStockInstitutionalInvestorsBuySell", code, start):
        d = by_day.setdefault(r["date"], {"foreign": 0, "trust": 0, "dealer": 0})
        net = int(r["buy"]) - int(r["sell"])
        name = r["name"]
        if name.startswith("Foreign"):
            d["foreign"] += net
        elif name == "Investment_Trust":
            d["trust"] += net
        elif name.startswith("Dealer"):
            d["dealer"] += net
    return [{
        "date": day, "foreign_net": str(v["foreign"]), "trust_net": str(v["trust"]),
        "dealer_net": str(v["dealer"]), "total_net": str(v["foreign"] + v["trust"] + v["dealer"]),
        "source": "finmind",
    } for day, v in sorted(by_day.items())]


def finmind_revenue(code: str, start: dt.date) -> list[dict]:
    rows = finmind("TaiwanStockMonthRevenue", code, start)
    by_month = {f"{r['revenue_year']:04d}-{r['revenue_month']:02d}": r for r in rows}
    out = []
    for month, r in sorted(by_month.items()):
        y, m = map(int, month.split("-"))
        last = by_month.get(f"{y - 1:04d}-{m:02d}")
        rev = int(r["revenue"]) / 1000
        row = {"month": month, "revenue_k": f"{rev:.0f}", "revenue_last_year_k": "", "yoy_pct": "",
               "mom_pct": "", "source": "finmind"}
        if last:
            prev = int(last["revenue"]) / 1000
            row["revenue_last_year_k"] = f"{prev:.0f}"
            if prev:
                row["yoy_pct"] = f"{(rev / prev - 1) * 100:.2f}"
        out.append(row)
    return out


# ---------------- 存檔 ----------------

def merge_csv(path: Path, fields: list[str], key: str, rows: list[dict]) -> int:
    """依 key 合併新舊資料（新的蓋掉舊的），回傳新增或更新的列數。"""
    existing: dict[str, dict] = {}
    if path.exists():
        with path.open(newline="", encoding="utf-8") as fh:
            for r in csv.DictReader(fh):
                existing[r[key]] = r
    changed = 0
    for r in rows:
        r = {k: r.get(k, "") for k in fields}
        if existing.get(r[key]) != r:
            existing[r[key]] = r
            changed += 1
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        for k in sorted(existing):
            w.writerow(existing[k])
    return changed


LOG_FIELDS = ["run_at", "dataset", "code", "source", "rows_changed", "note"]


def log(entries: list[dict]) -> None:
    path = DATA / "fetch_log.csv"
    new = not path.exists()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=LOG_FIELDS)
        if new:
            w.writeheader()
        w.writerows(entries)


# ---------------- 主流程 ----------------

def weekdays_back(today: dt.date, n: int) -> list[dt.date]:
    days, d = [], today
    while len(days) < n:
        if d.weekday() < 5:
            days.append(d)
        d -= dt.timedelta(days=1)
    return sorted(days)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--codes", default=os.environ.get("TW_CODES", "0050,2330"))
    p.add_argument("--days", type=int, default=int(os.environ.get("TW_DAYS", "5")),
                   help="三大法人往回抓幾個平日（預設 5）")
    p.add_argument("--source", choices=["auto", "twse", "finmind"], default="auto")
    args = p.parse_args(argv)

    codes = [c.strip() for c in args.codes.split(",") if c.strip()]
    now = dt.datetime.now(TZ_TAIPEI)
    today = now.date()
    run_at = now.isoformat(timespec="seconds")
    start = today - dt.timedelta(days=max(args.days * 2, 40))
    use_twse = args.source in ("auto", "twse")
    use_fm = args.source in ("auto", "finmind")
    entries: list[dict] = []
    failures = 0

    def record(dataset, code, source, changed, note=""):
        entries.append({"run_at": run_at, "dataset": dataset, "code": code, "source": source,
                        "rows_changed": changed, "note": note})
        print(f"[{dataset}] {code}: {source} {changed} 列 {note}".rstrip())

    def attempt(dataset, code, twse_fn, fm_fn, path, fields, key):
        nonlocal failures
        notes = []
        for name, fn, ok in (("twse", twse_fn, use_twse), ("finmind", fm_fn, use_fm)):
            if not ok or fn is None:
                continue
            try:
                rows = fn()
                if not rows:
                    raise FetchError("沒有資料")
                record(dataset, code, name, merge_csv(path, fields, key, rows), "; ".join(notes))
                return
            except FetchError as e:
                notes.append(f"{name} 失敗：{e}")
        failures += 1
        record(dataset, code, "none", 0, "; ".join(notes))

    # 1. 日成交資訊：本月和上月
    months = sorted({today.replace(day=1), (today.replace(day=1) - dt.timedelta(days=1)).replace(day=1)})
    for code in codes:
        def twse_fn(code=code):
            rows = []
            for m in months:
                rows += twse_prices(code, m)
                time.sleep(TWSE_PAUSE)
            return rows
        attempt("prices", code, twse_fn, lambda code=code: finmind_prices(code, start),
                DATA / "prices" / f"{code}.csv", PRICE_FIELDS, "date")

    # 2. 三大法人：證交所一天一次抓全市場，再分給各代號
    t86_rows: dict[str, list[dict]] = {c: [] for c in codes}
    t86_error = None
    if use_twse:
        try:
            for day in weekdays_back(today, args.days):
                table = twse_institutional(day)
                time.sleep(TWSE_PAUSE)
                if table is None:
                    continue
                for c in codes:
                    if c in table:
                        t86_rows[c].append(table[c])
        except FetchError as e:
            t86_error = e
    for code in codes:
        twse_fn = None
        if use_twse:
            def twse_fn(code=code):
                if t86_error:
                    raise t86_error
                return t86_rows[code]
        attempt("institutional", code, twse_fn, lambda code=code: finmind_institutional(code, start),
                DATA / "institutional" / f"{code}.csv", INST_FIELDS, "date")

    # 3. 月營收（ETF 代號 00 開頭沒有營收）
    rev_codes = [c for c in codes if not c.startswith("00")]
    rev_table, rev_error = None, None
    if rev_codes and use_twse:
        try:
            rev_table = twse_revenue_latest()
        except FetchError as e:
            rev_error = e
    for code in rev_codes:
        twse_fn = None
        if use_twse:
            def twse_fn(code=code):
                if rev_error:
                    raise rev_error
                return [rev_table[code]] if code in rev_table else []
        attempt("revenue", code, twse_fn,
                lambda code=code: finmind_revenue(code, today.replace(day=1) - dt.timedelta(days=430)),
                DATA / "revenue" / f"{code}.csv", REV_FIELDS, "month")

    log(entries)
    print(f"完成，失敗 {failures} 項")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
