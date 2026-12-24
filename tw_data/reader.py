"""讀取 Stock-Toolkits 的台股 CSV，給其他專案用。只用標準函式庫。

    from tw_data import reader
    prices = reader.load("prices", "2330")              # 預設從 GitHub 讀最新資料
    prices = reader.load("prices", "2330", base="path/to/data")   # 或讀本機資料夾（測試不用連網）
    adj = reader.adjusted_close(prices, reader.load("dividends", "2330"), reader.load("splits", "2330"))

數字欄位會轉成 float（股數、金額轉 int），空值是 None。欄位意義見 data/README.md。
"""

from __future__ import annotations

import csv
import io
import urllib.error
import urllib.request
from pathlib import Path

from .schema import DATASETS, NUMERIC, SCHEMA_VERSION

RAW_BASE = "https://raw.githubusercontent.com/asainupercy-cloud/Stock-Toolkits/main/data"
INT_FIELDS = {"volume_shares", "turnover_ntd", "transactions", "foreign_net", "trust_net",
              "dealer_net", "total_net", "revenue_k", "revenue_last_year_k"}


def _read_text(base: str | Path, rel: str) -> str | None:
    base = str(base)
    if base.startswith(("http://", "https://")):
        try:
            with urllib.request.urlopen(f"{base.rstrip('/')}/{rel}", timeout=30) as r:
                return r.read().decode("utf-8")
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            raise
    p = Path(base) / rel
    return p.read_text(encoding="utf-8") if p.exists() else None


def check_version(base: str | Path = RAW_BASE) -> None:
    text = _read_text(base, "SCHEMA_VERSION")
    if text is None or text.strip() != str(SCHEMA_VERSION):
        raise RuntimeError(f"資料格式版本是 {text and text.strip()}，這份讀取程式只支援 {SCHEMA_VERSION}")


def _convert(field: str, value: str):
    if field not in NUMERIC:
        return value
    if value == "":
        return None
    return int(value) if field in INT_FIELDS else float(value)


def load(dataset: str, code: str, base: str | Path = RAW_BASE) -> list[dict]:
    """讀一個代號的一種資料，依日期（或月份）由舊到新。檔案不存在回傳空串列。"""
    if dataset not in DATASETS:
        raise ValueError(f"不認得的資料集 {dataset}，可用：{list(DATASETS)}")
    text = _read_text(base, f"{dataset}/{code}.csv")
    if text is None:
        return []
    return [{k: _convert(k, v) for k, v in row.items()} for row in csv.DictReader(io.StringIO(text))]


def adjusted_close(prices: list[dict], dividends: list[dict] = (), splits: list[dict] = ()) -> list[dict]:
    """回傳 [{'date', 'close', 'adj_close'}]：把配息和分割還原進股價（往回調整）。

    最新一天 adj_close == close；越早的價格乘上越小的係數，所以用 adj_close 算報酬就是含息、
    且不受分割影響（例如 0050 在 2025-06-18 一拆四）。
    除權息係數 = 除權息參考價 / 除權息前收盤價；分割係數 = 1 / ratio。
    """
    events: dict[str, float] = {}
    for d in dividends:
        if d.get("before_close") and d.get("reference_price"):
            events[d["ex_date"]] = events.get(d["ex_date"], 1.0) * d["reference_price"] / d["before_close"]
    for s in splits:
        if s.get("ratio"):
            events[s["date"]] = events.get(s["date"], 1.0) / s["ratio"]
    rows = sorted((p for p in prices if p.get("close") is not None), key=lambda p: p["date"])
    if not rows:
        return []
    out, factor = [], 1.0
    last = rows[-1]["date"]
    pending = sorted(((d, f) for d, f in events.items() if d <= last), reverse=True)
    for p in reversed(rows):
        # 事件當天以前（不含當天）的價格要乘上係數
        while pending and pending[0][0] > p["date"]:
            factor *= pending.pop(0)[1]
        out.append({"date": p["date"], "close": p["close"], "adj_close": round(p["close"] * factor, 4)})
    return list(reversed(out))
