"""各資料來源。parse_* 都是純函式（吃 JSON、吐列），方便用假資料測試；fetch_* 才會連網。"""

from __future__ import annotations

import datetime as dt
import json
import os
import time
import urllib.parse
import urllib.request

UA = "Mozilla/5.0 (Stock-Toolkits data fetcher)"
TWSE_PAUSE = float(os.environ.get("TWSE_PAUSE", "3"))  # 證交所對太密集的請求會暫時封鎖
_last_twse = 0.0


class FetchError(Exception):
    pass


def http_json(url: str, params: dict | None = None, timeout: int = 30, retries: int = 2):
    if params:
        url = url + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    last = None
    for attempt in range(retries + 1):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = resp.read().decode("utf-8")
            try:
                return json.loads(body)
            except json.JSONDecodeError:
                # 證交所封鎖時會回 HTML，等久一點再試
                last = FetchError(f"回傳不是 JSON：{body[:80]!r}")
        except Exception as e:  # noqa: BLE001
            last = FetchError(f"{type(e).__name__}: {e}")
        if attempt < retries:
            time.sleep(10 * (attempt + 1))
    raise last


def _twse_get(url: str, params: dict):
    global _last_twse
    wait = TWSE_PAUSE - (time.monotonic() - _last_twse)
    if wait > 0:
        time.sleep(wait)
    try:
        return http_json(url, params)
    finally:
        _last_twse = time.monotonic()


def roc_to_iso(s: str) -> str:
    """'115/12/24' 或 '115年12月24日' -> '2026-12-24'。"""
    s = s.strip().replace("年", "/").replace("月", "/").replace("日", "")
    y, m, d = s.split("/")
    return f"{int(y) + 1911:04d}-{int(m):02d}-{int(d):02d}"


# ---------------- 證交所：日成交 ----------------

def _traded(close) -> bool:
    """沒有成交的日子證交所寫 '--'、FinMind 寫 0，這種列不存。"""
    try:
        return float(str(close).replace(",", "")) > 0
    except ValueError:
        return False


def parse_twse_stock_day(data: dict) -> list[dict]:
    if data.get("stat") != "OK":
        if "沒有符合條件" in str(data.get("stat")):
            return []
        raise FetchError(f"證交所回應：{data.get('stat')}")
    idx = {name: i for i, name in enumerate(data["fields"])}
    return [{
        "date": roc_to_iso(r[idx["日期"]]),
        "open": r[idx["開盤價"]], "high": r[idx["最高價"]], "low": r[idx["最低價"]],
        "close": r[idx["收盤價"]], "change": r[idx["漲跌價差"]],
        "volume_shares": r[idx["成交股數"]], "turnover_ntd": r[idx["成交金額"]],
        "transactions": r[idx["成交筆數"]], "source": "twse",
    } for r in data.get("data", []) if _traded(r[idx["收盤價"]])]


def fetch_twse_stock_day(code: str, month: dt.date) -> list[dict]:
    return parse_twse_stock_day(_twse_get(
        "https://www.twse.com.tw/rwd/zh/afterTrading/STOCK_DAY",
        {"date": month.strftime("%Y%m01"), "stockNo": code, "response": "json"}))


# ---------------- 證交所：三大法人 ----------------

def parse_twse_t86(data: dict, day: dt.date) -> dict[str, dict] | None:
    """回傳 {代號: 一列}；當天休市或還沒公布回傳 None。"""
    if data.get("stat") != "OK":
        if "沒有符合條件" in str(data.get("stat")):
            return None
        raise FetchError(f"證交所回應：{data.get('stat')}")
    f = data["fields"]
    i_code = f.index("證券代號")
    foreign_cols = [i for i, n in enumerate(f) if "外" in n and "買賣超" in n]
    i_trust, i_dealer, i_total = f.index("投信買賣超股數"), f.index("自營商買賣超股數"), f.index("三大法人買賣超股數")

    def n(x):
        return int(str(x).replace(",", "").strip() or 0)

    out = {}
    for r in data.get("data", []):
        out[r[i_code].strip()] = {
            "date": day.isoformat(),
            "foreign_net": sum(n(r[i]) for i in foreign_cols),
            "trust_net": r[i_trust], "dealer_net": r[i_dealer], "total_net": r[i_total],
            "source": "twse",
        }
    return out


def fetch_twse_t86(day: dt.date):
    return parse_twse_t86(_twse_get(
        "https://www.twse.com.tw/rwd/zh/fund/T86",
        {"date": day.strftime("%Y%m%d"), "selectType": "ALLBUT0999", "response": "json"}), day)


# ---------------- 證交所：融資融券 ----------------

def parse_twse_mi_margn(data: dict, day: dt.date) -> dict[str, dict] | None:
    """回傳 {代號: 一列}，單位是張；當天休市或還沒公布回傳 None。"""
    if data.get("stat") != "OK":
        if "沒有符合條件" in str(data.get("stat")):
            return None
        raise FetchError(f"證交所回應：{data.get('stat')}")
    table = next((t for t in data.get("tables", []) if "融資融券彙總" in str(t.get("title"))), None)
    if table is None:
        return None
    f = table["fields"]
    # 欄位名稱重複（融資、融券都有「買進」「賣出」），用位置取，並先確認位置沒變
    expected = ["代號", "名稱", "買進", "賣出", "現金償還", "前日餘額", "今日餘額", "次一營業日限額",
                "買進", "賣出", "現券償還", "前日餘額", "今日餘額", "次一營業日限額", "資券互抵"]
    if f[:len(expected)] != expected:
        raise FetchError(f"融資融券欄位變了：{f}")
    out = {}
    for r in table.get("data", []):
        out[str(r[0]).strip()] = {
            "date": day.isoformat(),
            "margin_buy": r[2], "margin_sell": r[3], "margin_cash_repay": r[4], "margin_balance": r[6],
            "short_cover": r[8], "short_sell": r[9], "short_stock_repay": r[10], "short_balance": r[12],
            "offset": r[14], "source": "twse",
        }
    return out


def fetch_twse_mi_margn(day: dt.date):
    return parse_twse_mi_margn(_twse_get(
        "https://www.twse.com.tw/rwd/zh/marginTrading/MI_MARGN",
        {"date": day.strftime("%Y%m%d"), "selectType": "ALL", "response": "json"}), day)


# ---------------- 證交所：月營收（只有最新一個月） ----------------

def parse_twse_revenue(data: list) -> dict[str, dict]:
    if not isinstance(data, list) or not data:
        raise FetchError("月營收資料是空的")
    out = {}
    for r in data:
        ym = str(r.get("資料年月", "")).strip()
        if len(ym) < 4:
            continue
        out[str(r.get("公司代號", "")).strip()] = {
            "month": f"{int(ym[:-2]) + 1911:04d}-{int(ym[-2:]):02d}",
            "revenue_k": r.get("營業收入-當月營收"),
            "revenue_last_year_k": r.get("營業收入-去年當月營收"),
            "yoy_pct": r.get("營業收入-去年同月增減(%)"),
            "mom_pct": r.get("營業收入-上月比較增減(%)"),
            "source": "twse-openapi",
        }
    return out


def fetch_twse_revenue():
    return parse_twse_revenue(http_json("https://openapi.twse.com.tw/v1/opendata/t187ap05_L"))


# ---------------- 證交所：除權息 ----------------

def parse_twse_twt49u(data: dict, codes: set[str]) -> dict[str, list[dict]]:
    if data.get("stat") != "OK":
        if "沒有符合條件" in str(data.get("stat")):
            return {}
        raise FetchError(f"證交所回應：{data.get('stat')}")
    idx = {name: i for i, name in enumerate(data["fields"])}
    out: dict[str, list[dict]] = {}
    for r in data.get("data", []):
        code = str(r[idx["股票代號"]]).strip()
        if code not in codes:
            continue
        kind = str(r[idx["權/息"]]).strip()
        value = r[idx["權值+息值"]]
        out.setdefault(code, []).append({
            "ex_date": roc_to_iso(r[idx["資料日期"]]),
            "cash_dividend_per_share": value if kind == "息" else "",
            "type": kind, "rights_and_dividend": value,
            "before_close": r[idx["除權息前收盤價"]], "reference_price": r[idx["除權息參考價"]],
            "source": "twse",
        })
    return out


def fetch_twse_twt49u(start: dt.date, end: dt.date, codes: set[str]):
    return parse_twse_twt49u(_twse_get(
        "https://www.twse.com.tw/rwd/zh/exRight/TWT49U",
        {"startDate": start.strftime("%Y%m%d"), "endDate": end.strftime("%Y%m%d"), "response": "json"}), codes)


# ---------------- FinMind（備用，也用來回補歷史） ----------------

def fetch_finmind(dataset: str, code: str, start: dt.date, end: dt.date | None = None) -> list[dict]:
    params = {"dataset": dataset, "data_id": code, "start_date": start.isoformat()}
    if end:
        params["end_date"] = end.isoformat()
    token = os.environ.get("FINMIND_TOKEN")
    if token:
        params["token"] = token
    data = http_json("https://api.finmindtrade.com/api/v4/data", params, timeout=60)
    if data.get("status") != 200:
        raise FetchError(f"FinMind 回應：{data.get('status')} {data.get('msg')}")
    return data.get("data", [])


def parse_finmind_price(rows: list[dict]) -> list[dict]:
    return [{
        "date": r["date"], "open": r["open"], "high": r["max"], "low": r["min"], "close": r["close"],
        "change": r["spread"], "volume_shares": r["Trading_Volume"], "turnover_ntd": r["Trading_money"],
        "transactions": r["Trading_turnover"], "source": "finmind",
    } for r in rows if _traded(r["close"])]


def parse_finmind_institutional(rows: list[dict]) -> list[dict]:
    by_day: dict[str, dict] = {}
    for r in rows:
        d = by_day.setdefault(r["date"], {"foreign": 0, "trust": 0, "dealer": 0})
        net = int(r["buy"]) - int(r["sell"])
        if r["name"].startswith("Foreign"):
            d["foreign"] += net
        elif r["name"] == "Investment_Trust":
            d["trust"] += net
        elif r["name"].startswith("Dealer"):
            d["dealer"] += net
    return [{
        "date": day, "foreign_net": v["foreign"], "trust_net": v["trust"], "dealer_net": v["dealer"],
        "total_net": v["foreign"] + v["trust"] + v["dealer"], "source": "finmind",
    } for day, v in sorted(by_day.items())]


def parse_finmind_margin(rows: list[dict]) -> list[dict]:
    return [{
        "date": r["date"], "margin_buy": r["MarginPurchaseBuy"], "margin_sell": r["MarginPurchaseSell"],
        "margin_cash_repay": r["MarginPurchaseCashRepayment"], "margin_balance": r["MarginPurchaseTodayBalance"],
        "short_sell": r["ShortSaleSell"], "short_cover": r["ShortSaleBuy"],
        "short_stock_repay": r["ShortSaleCashRepayment"], "short_balance": r["ShortSaleTodayBalance"],
        "offset": r["OffsetLoanAndShort"], "source": "finmind",
    } for r in rows]


def parse_finmind_revenue(rows: list[dict]) -> list[dict]:
    by_month = {f"{int(r['revenue_year']):04d}-{int(r['revenue_month']):02d}": int(r["revenue"]) for r in rows}

    def shift(month: str, years: int = 0, months: int = 0) -> str:
        y, m = map(int, month.split("-"))
        total = y * 12 + (m - 1) + years * 12 + months
        return f"{total // 12:04d}-{total % 12 + 1:02d}"

    out = []
    for month, rev in sorted(by_month.items()):
        last_year = by_month.get(shift(month, years=-1))
        last_month = by_month.get(shift(month, months=-1))
        out.append({
            "month": month, "revenue_k": round(rev / 1000),
            "revenue_last_year_k": round(last_year / 1000) if last_year else "",
            "yoy_pct": (rev / last_year - 1) * 100 if last_year else "",
            "mom_pct": (rev / last_month - 1) * 100 if last_month else "",
            "source": "finmind",
        })
    return out


def parse_finmind_dividends(rows: list[dict]) -> list[dict]:
    out = []
    for r in rows:
        kind = str(r.get("stock_or_cache_dividend", "")).strip()
        value = r.get("stock_and_cache_dividend")
        out.append({
            "ex_date": r["date"], "cash_dividend_per_share": value if kind == "息" else "",
            "type": kind, "rights_and_dividend": value,
            "before_close": r.get("before_price"), "reference_price": r.get("after_price"),
            "source": "finmind",
        })
    return out


def split_ratio(before: float, after: float) -> float | str:
    """分割比例。參考價有四捨五入，188.65/47.16 = 4.0002，所以接近簡單分數（分母 10 以內、差 0.1% 內）就取分數。"""
    from fractions import Fraction
    if not after:
        return ""
    raw = before / after
    simple = Fraction(raw).limit_denominator(10)
    if abs(float(simple) - raw) / raw < 0.001:
        return round(float(simple), 6)
    return round(raw, 6)


def parse_finmind_splits(rows: list[dict]) -> list[dict]:
    out = []
    for r in rows:
        out.append({
            "date": r["date"], "type": r.get("type", ""), "before_price": r["before_price"],
            "after_price": r["after_price"], "ratio": split_ratio(float(r["before_price"]), float(r["after_price"])),
            "source": "finmind",
        })
    return out
