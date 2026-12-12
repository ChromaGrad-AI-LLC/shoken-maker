#!/usr/bin/env python3
"""500mセルの中の人口の偏り: web/data2/q250/{1次メッシュ}.json  [[500mメッシュ9桁, 南西, 南東, 北西, 北東], ...]

250mメッシュ（4つで500mの1セル）の人口の割合（合計1、小数2桁）。mesh.js の cellWeightQ が、円に入る面積の割合を
この割合で重みづけする。年齢などの中身は500mのデータのまま使うので、配る量は少なくて済む。
4区画が均等（どれも0.25前後）のセルは書かない（一様とみなしても同じため）。

入力: raw/T001196_{1次}.zip（e-Stat 統計GIS 令和2年国勢調査 250mメッシュ 5歳階級別人口 JGD2011。
      scripts/fetch_mesh.py で STATS_ID=T001196）。総数（秘匿されない）だけ使う。

usage: python3 -I scripts/v2/build_q250.py
"""
import csv
import io
import json
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "raw"
OUT = ROOT / "web" / "data2" / "q250"


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    n_files = n_cells = n_skip = 0
    for z in sorted(RAW.glob("T001196_*.zip")):
        code1 = z.stem.split("_")[1]
        with zipfile.ZipFile(z) as zf:
            name = next(x for x in zf.namelist() if x.endswith(".txt"))
            rows = list(csv.reader(io.TextIOWrapper(zf.open(name), encoding="cp932")))
        cells = {}
        for r in rows[2:]:
            if len(r) > 4 and len(r[0]) == 10 and r[0].isdigit():
                try:
                    cells.setdefault(r[0][:9], [0, 0, 0, 0])[int(r[0][9]) - 1] = int(r[4])
                except ValueError:
                    pass
        out = []
        for m9, q in cells.items():
            t = sum(q)
            if t <= 0:
                continue
            s = [round(x / t, 2) for x in q]
            if max(abs(x - 0.25) for x in s) < 0.05:
                n_skip += 1
                continue
            out.append([m9, *s])
        (OUT / f"{code1}.json").write_text(json.dumps(out, separators=(",", ":")))
        n_files += 1
        n_cells += len(out)
    print(f"1次メッシュ {n_files}  偏りのあるセル {n_cells:,}（均等で省いたセル {n_skip:,}）")


if __name__ == "__main__":
    main()
