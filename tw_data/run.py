"""抓台股資料存成 CSV。

用法（在 repo 根目錄）：
    python -m tw_data.run daily                    # 每天收盤後：日成交、三大法人、融資融券、月營收、除權息、分割
    python -m tw_data.run backfill --since 2015-01-01   # 一次回補歷史（FinMind 為主、證交所補）

證交所是主要來源，FinMind 是備用。同一天兩邊都有時留證交所的（見 schema.SOURCE_PRIORITY）。
只用 Python 標準函式庫。
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import os
import sys
from pathlib import Path

from . import sources as S
from .store import merge_rows

TZ_TAIPEI = dt.timezone(dt.timedelta(hours=8))
ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CODES = "0050,006208,00878,2330"
LOG_FIELDS = ["run_at", "mode", "dataset", "code", "source", "rows_changed", "note"]


def is_etf(code: str) -> bool:
    return code.startswith("00")


def weekdays_back(today: dt.date, n: int) -> list[dt.date]:
    days, d = [], today
    while len(days) < n:
        if d.weekday() < 5:
            days.append(d)
        d -= dt.timedelta(days=1)
    return sorted(days)


def month_starts(start: dt.date, end: dt.date) -> list[dt.date]:
    out, d = [], start.replace(day=1)
    while d <= end:
        out.append(d)
        d = (d + dt.timedelta(days=32)).replace(day=1)
    return out


class Runner:
    def __init__(self, data_dir: Path, mode: str, source: str):
        self.data = data_dir
        self.mode = mode
        self.use_twse = source in ("auto", "twse")
        self.use_fm = source in ("auto", "finmind")
        self.run_at = dt.datetime.now(TZ_TAIPEI).isoformat(timespec="seconds")
        self.log: list[dict] = []
        self.failures = 0

    def path(self, dataset: str, code: str) -> Path:
        return self.data / dataset / f"{code}.csv"

    def record(self, dataset, code, source, changed, note=""):
        self.log.append({"run_at": self.run_at, "mode": self.mode, "dataset": dataset, "code": code,
                         "source": source, "rows_changed": changed, "note": note[:300]})
        print(f"[{dataset}] {code}: {source} 改了 {changed} 列 {note}".rstrip(), flush=True)

    def save(self, dataset, code, source, rows, note=""):
        self.record(dataset, code, source, merge_rows(dataset, self.path(dataset, code), rows), note)

    def try_sources(self, dataset, code, attempts, allow_empty=False):
        """attempts: [(來源名, 函式)]，依序試，前一個失敗才試下一個。"""
        notes, tried, errored = [], 0, 0
        for name, fn in attempts:
            if (name == "twse" and not self.use_twse) or (name == "finmind" and not self.use_fm):
                continue
            tried += 1
            try:
                rows = fn()
            except S.FetchError as e:
                notes.append(f"{name} 失敗：{e}")
                errored += 1
                continue
            if rows or allow_empty:
                self.save(dataset, code, name, rows, "; ".join(notes))
                return True
            notes.append(f"{name} 沒有資料")
        # 沒資料可以是正常的（例如最近沒除息），但每個來源都出錯就算失敗
        if not allow_empty or (tried and errored == tried):
            self.failures += 1
        self.record(dataset, code, "none", 0, "; ".join(notes))
        return False

    def write_log(self):
        path = self.data / "fetch_log.csv"
        old = []
        if path.exists():
            with path.open(newline="", encoding="utf-8") as fh:
                old = list(csv.DictReader(fh))
        rows = (old + self.log)[-2000:]  # 只留最近 2000 筆，避免檔案一直變大
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=LOG_FIELDS, lineterminator="\n", extrasaction="ignore")
            w.writeheader()
            w.writerows({k: r.get(k, "") for k in LOG_FIELDS} for r in rows)


def traded_dates(r: Runner, code: str) -> set[str]:
    from .store import read_csv
    return {row["date"] for row in read_csv(r.path("prices", code))}


def market_daily(r: Runner, codes, today, days, fm_start, dataset, twse_fetch, fm_dataset, fm_parse, zero_row):
    """證交所一天一張全市場表的資料。zero_row 不是 None 時，代號不在表上記成 0（例如沒有法人交易）。"""
    per_code: dict[str, list[dict]] = {c: [] for c in codes}
    failed_days = []
    if r.use_twse:
        for day in weekdays_back(today, days):
            try:
                table = twse_fetch(day)
            except S.FetchError as e:
                failed_days.append(f"{day} {e}")
                continue
            if table is None:  # 休市或還沒公布
                continue
            for c in codes:
                if c in table:
                    per_code[c].append(table[c])
                elif zero_row is not None and day.isoformat() in traded_dates(r, c):
                    # 當天有成交但不在表上，代表沒有法人交易；停牌日不補
                    per_code[c].append(dict(zero_row, date=day.isoformat(), source="twse"))
    for code in codes:
        if per_code[code]:
            note = "部分日期失敗：" + "; ".join(failed_days) if failed_days else ""
            r.save(dataset, code, "twse", per_code[code], note)
        if r.use_fm and (failed_days or not r.use_twse or not per_code[code]):
            r.try_sources(dataset, code, [
                ("finmind", lambda c=code: fm_parse(S.fetch_finmind(fm_dataset, c, fm_start)))],
                allow_empty=bool(per_code[code]))
        elif not per_code[code] and not r.use_fm:
            r.failures += 1
            r.record(dataset, code, "none", 0, "; ".join(failed_days) or "證交所這段期間沒有資料")


def daily(r: Runner, codes: list[str], today: dt.date, days: int):
    fm_start = today - dt.timedelta(days=max(days * 2, 45))

    # 1. 日成交：本月和上月
    months = month_starts(today - dt.timedelta(days=31), today)
    for code in codes:
        r.try_sources("prices", code, [
            ("twse", lambda c=code: [row for m in months for row in S.fetch_twse_stock_day(c, m)]),
            ("finmind", lambda c=code: S.parse_finmind_price(S.fetch_finmind("TaiwanStockPrice", c, fm_start))),
        ])

    # 2. 三大法人、融資融券：證交所每天一次請求涵蓋全市場；某天失敗就讓 FinMind 補那段
    market_daily(r, codes, today, days, fm_start, "institutional", S.fetch_twse_t86,
                 "TaiwanStockInstitutionalInvestorsBuySell", S.parse_finmind_institutional,
                 {"foreign_net": 0, "trust_net": 0, "dealer_net": 0, "total_net": 0})
    market_daily(r, codes, today, days, fm_start, "margin", S.fetch_twse_mi_margn,
                 "TaiwanStockMarginPurchaseShortSale", S.parse_finmind_margin, None)

    # 3. 月營收（ETF 沒有營收）
    rev_codes = [c for c in codes if not is_etf(c)]
    if rev_codes:
        table, err = None, None
        if r.use_twse:
            try:
                table = S.fetch_twse_revenue()
            except S.FetchError as e:
                err = e
        for code in rev_codes:
            def twse_fn(c=code):
                if err:
                    raise err
                return [table[c]] if table and c in table else []
            r.try_sources("revenue", code, [
                ("twse", twse_fn),
                ("finmind", lambda c=code: S.parse_finmind_revenue(
                    S.fetch_finmind("TaiwanStockMonthRevenue", c, today - dt.timedelta(days=800)))),
            ])

    # 4. 除權息：最近 60 天（沒有除權息很正常，不算失敗）
    div_start = today - dt.timedelta(days=60)
    div_table, div_err = None, None
    if r.use_twse:
        try:
            div_table = S.fetch_twse_twt49u(div_start, today, set(codes))
        except S.FetchError as e:
            div_err = e
    for code in codes:
        def twse_fn(c=code):
            if div_err:
                raise div_err
            return div_table.get(c, [])
        attempts = [("twse", twse_fn)] if r.use_twse and not div_err else []
        attempts.append(("finmind", lambda c=code: S.parse_finmind_dividends(
            S.fetch_finmind("TaiwanStockDividendResult", c, div_start))))
        r.try_sources("dividends", code, attempts, allow_empty=True)

    # 5. 分割（目前只有 FinMind 有）
    for code in codes:
        r.try_sources("splits", code, [
            ("finmind", lambda c=code: S.parse_finmind_splits(
                S.fetch_finmind("TaiwanStockSplitPrice", c, div_start)))], allow_empty=True)


def backfill(r: Runner, codes: list[str], since: dt.date, today: dt.date, datasets: list[str]):
    """FinMind 一次抓多年；FinMind 不行時，日成交和除權息改用證交所逐段抓。"""
    for code in codes:
        if "prices" in datasets:
            r.try_sources("prices", code, [
                ("finmind", lambda c=code: S.parse_finmind_price(S.fetch_finmind("TaiwanStockPrice", c, since, today))),
                ("twse", lambda c=code: [row for m in month_starts(since, today)
                                         for row in S.fetch_twse_stock_day(c, m)]),
            ])
        if "institutional" in datasets:
            r.try_sources("institutional", code, [
                ("finmind", lambda c=code: S.parse_finmind_institutional(
                    S.fetch_finmind("TaiwanStockInstitutionalInvestorsBuySell", c, since, today)))])
        if "margin" in datasets:
            r.try_sources("margin", code, [
                ("finmind", lambda c=code: S.parse_finmind_margin(
                    S.fetch_finmind("TaiwanStockMarginPurchaseShortSale", c, since, today)))])
        if "revenue" in datasets and not is_etf(code):
            r.try_sources("revenue", code, [
                ("finmind", lambda c=code: S.parse_finmind_revenue(
                    S.fetch_finmind("TaiwanStockMonthRevenue", c, since - dt.timedelta(days=400), today)))])
        if "dividends" in datasets:
            def twse_years(c=code):
                rows = []
                for y in range(since.year, today.year + 1):
                    rows += S.fetch_twse_twt49u(max(since, dt.date(y, 1, 1)), min(today, dt.date(y, 12, 31)), {c}).get(c, [])
                return rows
            r.try_sources("dividends", code, [
                ("finmind", lambda c=code: S.parse_finmind_dividends(
                    S.fetch_finmind("TaiwanStockDividendResult", c, since, today))),
                ("twse", twse_years)], allow_empty=True)
        if "splits" in datasets:
            r.try_sources("splits", code, [
                ("finmind", lambda c=code: S.parse_finmind_splits(
                    S.fetch_finmind("TaiwanStockSplitPrice", c, since, today)))], allow_empty=True)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="抓台股資料存成 CSV")
    p.add_argument("mode", choices=["daily", "backfill"])
    p.add_argument("--codes", default=os.environ.get("TW_CODES") or DEFAULT_CODES)
    p.add_argument("--days", type=int, default=int(os.environ.get("TW_DAYS") or 5),
                   help="daily：三大法人往回抓幾個平日")
    p.add_argument("--since", default=os.environ.get("TW_SINCE") or "2015-01-01", help="backfill：從哪天開始")
    p.add_argument("--datasets", default=os.environ.get("TW_DATASETS") or "prices,institutional,margin,revenue,dividends,splits",
                   help="backfill：要回補哪些資料")
    p.add_argument("--source", choices=["auto", "twse", "finmind"], default=os.environ.get("TW_SOURCE") or "auto")
    p.add_argument("--data-dir", default=str(ROOT / "data"))
    args = p.parse_args(argv)

    codes = [c.strip() for c in args.codes.split(",") if c.strip()]
    today = dt.datetime.now(TZ_TAIPEI).date()
    r = Runner(Path(args.data_dir), args.mode, args.source)
    try:
        if args.mode == "daily":
            daily(r, codes, today, args.days)
        else:
            backfill(r, codes, dt.date.fromisoformat(args.since), today,
                     [d.strip() for d in args.datasets.split(",")])
    finally:
        r.write_log()
    print(f"完成，失敗 {r.failures} 項")
    return 1 if r.failures else 0


if __name__ == "__main__":
    sys.exit(main())
