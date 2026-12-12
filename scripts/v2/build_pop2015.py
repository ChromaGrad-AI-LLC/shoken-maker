#!/usr/bin/env python3
"""2015年の500mメッシュ人口: web/data2/pop2015/{1次メッシュ}.json  [[メッシュ9桁, 2015年人口], ...]

円の中の 2015→2020年の増減を出すため。入力は raw/T001177_{1次}.zip
（e-Stat 統計GIS 平成27年国勢調査 500mメッシュ 5歳階級別人口。scripts/fetch_mesh.py で STATS_ID=T001177）。
総数は秘匿されない（秘匿は内訳だけ）ので、総数だけ使えば合算の影響を受けない。

ponytail: 2015年は世界測地系（JGD2000）版しか無く、2020年（JGD2011）と同じコードで指す範囲がわずかにずれる。
円の集計どうしの比なので影響は小さい（東日本の地殻変動ぶん、最大で数m〜数十m）。

usage: python3 -I scripts/v2/build_pop2015.py
"""
import csv
import io
import json
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "raw"
OUT = ROOT / "web" / "data2" / "pop2015"


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    total = n = 0
    for z in sorted(RAW.glob("T001177_*.zip")):
        code1 = z.stem.split("_")[1]
        with zipfile.ZipFile(z) as zf:
            name = next(x for x in zf.namelist() if x.endswith(".txt"))
            rows = list(csv.reader(io.TextIOWrapper(zf.open(name), encoding="cp932")))
        out = []
        for r in rows[2:]:
            if len(r) > 4 and r[0].isdigit():
                try:
                    p = int(r[4])
                except ValueError:
                    continue
                out.append([r[0], p])
                total += p
        (OUT / f"{code1}.json").write_text(json.dumps(out, separators=(",", ":")))
        n += 1
    print(f"1次メッシュ {n}  2015年人口の合計 {total:,}（国勢調査2015の確定値 127,094,745）")


if __name__ == "__main__":
    main()
