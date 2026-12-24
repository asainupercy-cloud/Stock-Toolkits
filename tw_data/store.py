"""把資料整理成固定格式，並合併進 CSV。"""

from __future__ import annotations

import csv
from decimal import Decimal, InvalidOperation
from pathlib import Path

from .schema import DATASETS, NUMERIC, PCT_FIELDS, SOURCE_PRIORITY


def canon(value, field: str = "") -> str:
    """把數字統一寫法：去掉千分位逗號和正號、去掉多餘的 0，百分比留兩位小數。

    '1,065.00' -> '1065'、'+55.00' -> '55'、'47.160' -> '47.16'、'X0.00' -> '0'、'--' -> ''
    """
    if value is None:
        return ""
    s = str(value).strip().replace(",", "")
    if s.startswith("X"):  # 證交所用 X 標示不比價
        s = s[1:]
    if s in ("", "-", "--", "---", "N/A", "nan", "None"):
        return ""
    try:
        d = Decimal(s)
    except InvalidOperation:
        return ""
    if field in PCT_FIELDS:
        d = d.quantize(Decimal("0.01"))
    if d == d.to_integral_value():
        return str(int(d))
    return format(d.normalize(), "f")


def normalize_row(row: dict, fields: list[str]) -> dict:
    return {f: canon(row.get(f), f) if f in NUMERIC else str(row.get(f, "") or "").strip() for f in fields}


def read_csv(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def merge_rows(dataset: str, path: Path, rows: list[dict]) -> int:
    """合併新資料，回傳新增或改變的列數。

    規則：主鍵相同時，新資料來源的優先度 >= 舊資料才覆蓋，所以 FinMind 只會補證交所缺的列。
    """
    key, fields = DATASETS[dataset]
    existing = {r[key]: normalize_row(r, fields) for r in read_csv(path)}
    before = dict(existing)
    for r in rows:
        r = normalize_row(r, fields)
        if not r[key]:
            continue
        old = existing.get(r[key])
        if old is not None:
            if SOURCE_PRIORITY.get(r["source"], 0) < SOURCE_PRIORITY.get(old["source"], 0):
                continue
            # 新資料某欄空白（例如 FinMind 抓的區間不夠長，算不出年增率）時保留舊值
            r = {f: (old[f] if r[f] == "" and f != "source" else r[f]) for f in fields}
        existing[r[key]] = r
    changed = sum(1 for k, v in existing.items() if before.get(k) != v)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".csv.tmp")
    with tmp.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, lineterminator="\n")
        w.writeheader()
        for k in sorted(existing):
            w.writerow(existing[k])
    tmp.replace(path)
    return changed
