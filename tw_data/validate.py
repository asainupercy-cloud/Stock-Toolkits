"""檢查 data/ 底下的 CSV 格式正確。workflow 在 commit 前會跑，有錯就不存。

用法：python -m tw_data.validate [data 資料夾]
"""

from __future__ import annotations

import csv
import re
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path

from .schema import DATASETS, NUMERIC, SCHEMA_VERSION, SOURCE_PRIORITY

KEY_RE = {"date": re.compile(r"^\d{4}-\d{2}-\d{2}$"), "ex_date": re.compile(r"^\d{4}-\d{2}-\d{2}$"),
          "month": re.compile(r"^\d{4}-\d{2}$")}


def check_file(dataset: str, path: Path) -> list[str]:
    key, fields = DATASETS[dataset]
    errs = []
    with path.open(newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        if reader.fieldnames != fields:
            return [f"{path}: 表頭應為 {fields}，實際是 {reader.fieldnames}"]
        rows = list(reader)
    keys = [r[key] for r in rows]
    if keys != sorted(keys):
        errs.append(f"{path}: 沒有依 {key} 排序")
    if len(set(keys)) != len(keys):
        errs.append(f"{path}: {key} 有重複")
    for n, r in enumerate(rows, start=2):
        where = f"{path}:{n}"
        if not KEY_RE[key].match(r[key]):
            errs.append(f"{where}: {key} 格式不對：{r[key]!r}")
        if r["source"] not in SOURCE_PRIORITY:
            errs.append(f"{where}: 不認得的 source {r['source']!r}")
        vals = {}
        for f in fields:
            if f in NUMERIC and r[f] != "":
                try:
                    vals[f] = Decimal(r[f])
                except InvalidOperation:
                    errs.append(f"{where}: {f} 不是數字：{r[f]!r}")
        if dataset == "prices":
            if "close" not in vals or vals["close"] <= 0:
                errs.append(f"{where}: 收盤價缺少或不合理")
            elif all(k in vals for k in ("open", "high", "low")):
                if not (vals["low"] <= min(vals["open"], vals["close"]) and max(vals["open"], vals["close"]) <= vals["high"]):
                    errs.append(f"{where}: 開高低收不一致")
        if dataset == "institutional" and all(k in vals for k in ("foreign_net", "trust_net", "dealer_net", "total_net")):
            if vals["foreign_net"] + vals["trust_net"] + vals["dealer_net"] != vals["total_net"]:
                errs.append(f"{where}: 外資＋投信＋自營商 不等於 合計")
    return errs


def main(argv=None) -> int:
    import argparse
    p = argparse.ArgumentParser(description="檢查 data/ 底下的 CSV")
    p.add_argument("data", nargs="?", default=str(Path(__file__).resolve().parent.parent / "data"))
    p.add_argument("--bad-list", help="把有錯的檔案路徑寫進這個檔，一行一個（workflow 用來只退回壞掉的檔）")
    args = p.parse_args(argv if argv is not None else sys.argv[1:])
    data = Path(args.data)
    errs, bad = [], []
    ver = data / "SCHEMA_VERSION"
    if not ver.exists() or ver.read_text().strip() != str(SCHEMA_VERSION):
        errs.append(f"{ver}: 應為 {SCHEMA_VERSION}")
    count = 0
    for dataset in DATASETS:
        for path in sorted((data / dataset).glob("*.csv")):
            file_errs = check_file(dataset, path)
            if file_errs:
                bad.append(str(path))
            errs += file_errs
            count += 1
    if args.bad_list:
        Path(args.bad_list).write_text("".join(b + "\n" for b in bad), encoding="utf-8")
    for e in errs[:50]:
        print("錯誤：" + e)
    print(f"檢查了 {count} 個檔案，{len(errs)} 個錯誤")
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main())
