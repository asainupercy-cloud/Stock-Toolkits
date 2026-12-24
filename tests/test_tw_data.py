"""不連網的測試：用 tests/fixtures 的假資料檢查解析、合併、檢查和讀取。"""

import contextlib
import csv
import io
import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path

from tw_data import reader, sources as S, validate
from tw_data.schema import SCHEMA_VERSION
from tw_data.store import canon, merge_rows

FIX = Path(__file__).parent / "fixtures"


def fx(name):
    return json.loads((FIX / name).read_text(encoding="utf-8"))


class CanonTest(unittest.TestCase):
    def test_numbers(self):
        self.assertEqual(canon("1,065.00"), "1065")
        self.assertEqual(canon("+55.00"), "55")
        self.assertEqual(canon("-0.30"), "-0.3")
        self.assertEqual(canon("X0.00"), "0")
        self.assertEqual(canon("--"), "")
        self.assertEqual(canon(47.160), "47.16")
        self.assertEqual(canon("63.52851303685409", "yoy_pct"), "63.53")
        self.assertEqual(canon(1.0e10), "10000000000")


class ParseTest(unittest.TestCase):
    def test_twse_stock_day(self):
        rows = S.parse_twse_stock_day(fx("twse_stock_day.json"))
        self.assertEqual(rows[0]["date"], "2015-01-05")
        self.assertEqual(canon(rows[0]["close"]), "66.55")
        self.assertEqual(canon(rows[1]["change"]), "0.1")
        self.assertEqual(canon(rows[2]["change"]), "0")

    def test_no_trade_days_skipped(self):
        day = {"stat": "OK", "fields": ["日期", "成交股數", "成交金額", "開盤價", "最高價", "最低價", "收盤價", "漲跌價差", "成交筆數"],
               "data": [["104/01/05", "0", "0", "--", "--", "--", "--", " 0.00", "0"]]}
        self.assertEqual(S.parse_twse_stock_day(day), [])
        fm = [{"date": "2015-01-05", "open": 0, "max": 0, "min": 0, "close": 0, "spread": 0,
               "Trading_Volume": 0, "Trading_money": 0, "Trading_turnover": 0}]
        self.assertEqual(S.parse_finmind_price(fm), [])

    def test_twse_t86(self):
        table = S.parse_twse_t86(fx("twse_t86.json"), dt.date(2026, 12, 24))
        r = table["2330"]
        self.assertEqual(r["foreign_net"], 3014681)
        self.assertEqual(canon(r["total_net"]), "3801919")
        self.assertIsNone(S.parse_twse_t86(fx("twse_t86_empty.json"), dt.date(2026, 12, 25)))

    def test_twse_and_finmind_institutional_agree(self):
        twse = S.parse_twse_t86(fx("twse_t86.json"), dt.date(2026, 12, 24))["2330"]
        fm = S.parse_finmind_institutional(fx("finmind_institutional.json"))[0]
        for f in ("foreign_net", "trust_net", "dealer_net", "total_net"):
            self.assertEqual(canon(twse[f]), canon(fm[f]), f)

    def test_revenue_sources_agree(self):
        twse = S.parse_twse_revenue(fx("twse_revenue.json"))["2330"]
        fm = [r for r in S.parse_finmind_revenue(fx("finmind_revenue.json")) if r["month"] == "2026-11"][0]
        self.assertEqual(twse["month"], "2026-11")
        for f in ("revenue_k", "revenue_last_year_k", "yoy_pct", "mom_pct"):
            self.assertEqual(canon(twse[f], f), canon(fm[f], f), f)

    def test_margin_sources_agree(self):
        twse = S.parse_twse_mi_margn(fx("twse_mi_margn.json"), dt.date(2026, 12, 24))["2330"]
        fm = S.parse_finmind_margin(fx("finmind_margin.json"))[0]
        for f in ("margin_buy", "margin_sell", "margin_cash_repay", "margin_balance", "short_sell",
                  "short_cover", "short_stock_repay", "short_balance", "offset"):
            self.assertEqual(canon(twse[f]), canon(fm[f]), f)
        self.assertEqual(canon(twse["margin_balance"]), "27570")

    def test_margin_field_change_detected(self):
        data = fx("twse_mi_margn.json")
        data["tables"][1]["fields"][8] = "別的"
        with self.assertRaises(S.FetchError):
            S.parse_twse_mi_margn(data, dt.date(2026, 12, 24))

    def test_dividends(self):
        twse = S.parse_twse_twt49u(fx("twse_twt49u.json"), {"0050", "2330"})
        self.assertNotIn("9999", twse)
        self.assertEqual(twse["0050"][0]["ex_date"], "2025-07-21")
        fm = S.parse_finmind_dividends(fx("finmind_dividends.json"))[0]
        for f in ("cash_dividend_per_share", "before_close", "reference_price"):
            self.assertEqual(canon(twse["0050"][0][f]), canon(fm[f]), f)

    def test_splits(self):
        s = S.parse_finmind_splits(fx("finmind_splits.json"))[0]
        self.assertEqual(canon(s["ratio"]), "4")
        self.assertEqual(S.split_ratio(100, 40), 2.5)
        self.assertEqual(S.split_ratio(100, 37.37), 2.675943)


class MergeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.path = self.tmp / "prices" / "0050.csv"

    def test_idempotent_and_priority(self):
        twse = S.parse_twse_stock_day(fx("twse_stock_day.json"))
        self.assertEqual(merge_rows("prices", self.path, twse), 3)
        self.assertEqual(merge_rows("prices", self.path, twse), 0)
        # FinMind 不會蓋掉證交所的同一天
        fm = [dict(twse[0], close="1", source="finmind")]
        self.assertEqual(merge_rows("prices", self.path, fm), 0)
        # 但可以補證交所沒有的日子
        self.assertEqual(merge_rows("prices", self.path, [dict(twse[0], date="2015-01-06", source="finmind")]), 1)
        # 證交所可以蓋掉 FinMind
        self.assertEqual(merge_rows("prices", self.path, [dict(twse[0], date="2015-01-06")]), 1)
        with self.path.open(encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        self.assertEqual([r["date"] for r in rows], sorted(r["date"] for r in rows))
        self.assertTrue(all(r["source"] == "twse" for r in rows))


class MergeBlankTest(unittest.TestCase):
    def test_blank_keeps_old_value(self):
        path = Path(tempfile.mkdtemp()) / "revenue" / "2330.csv"
        full = {"month": "2025-10", "revenue_k": 1, "revenue_last_year_k": 2, "yoy_pct": 3, "mom_pct": 4, "source": "finmind"}
        merge_rows("revenue", path, [full])
        self.assertEqual(merge_rows("revenue", path, [dict(full, yoy_pct="", revenue_last_year_k="")]), 0)
        self.assertEqual(merge_rows("revenue", path, [dict(full, revenue_k=9)]), 1)
        with path.open(encoding="utf-8") as fh:
            row = next(csv.DictReader(fh))
        self.assertEqual((row["revenue_k"], row["yoy_pct"]), ("9", "3"))


class ValidateAndReaderTest(unittest.TestCase):
    def setUp(self):
        self.data = Path(tempfile.mkdtemp())
        (self.data / "SCHEMA_VERSION").write_text(f"{SCHEMA_VERSION}\n")
        merge_rows("prices", self.data / "prices" / "0050.csv", S.parse_finmind_price(fx("finmind_price.json")))
        merge_rows("dividends", self.data / "dividends" / "0050.csv", S.parse_finmind_dividends(fx("finmind_dividends.json")))
        merge_rows("splits", self.data / "splits" / "0050.csv", S.parse_finmind_splits(fx("finmind_splits.json")))
        merge_rows("institutional", self.data / "institutional" / "2330.csv",
                   S.parse_finmind_institutional(fx("finmind_institutional.json")))

    def run_validate(self):
        with contextlib.redirect_stdout(io.StringIO()):
            return validate.main([str(self.data)])

    def test_validate_ok(self):
        self.assertEqual(self.run_validate(), 0)

    def test_validate_catches_bad_total(self):
        p = self.data / "institutional" / "2330.csv"
        p.write_text(p.read_text().replace("3801919", "1"))
        self.assertEqual(self.run_validate(), 1)
        bad = self.data / "bad.txt"
        with contextlib.redirect_stdout(io.StringIO()):
            validate.main([str(self.data), "--bad-list", str(bad)])
        self.assertEqual(bad.read_text().split(), [str(p)])

    def test_reader_and_adjusted_close(self):
        reader.check_version(self.data)
        prices = reader.load("prices", "0050", base=self.data)
        self.assertEqual(prices[0]["close"], 188.65)
        self.assertIsInstance(prices[0]["volume_shares"], int)
        self.assertEqual(reader.load("prices", "9999", base=self.data), [])
        adj = reader.adjusted_close(prices, reader.load("dividends", "0050", base=self.data),
                                    reader.load("splits", "0050", base=self.data))
        # 分割後那天不調整；分割前一天 188.65 除以 4 左右
        self.assertEqual(adj[-1]["adj_close"], 47.57)
        self.assertAlmostEqual(adj[0]["adj_close"], 188.65 * 47.16 / 188.65, places=2)


if __name__ == "__main__":
    unittest.main()
