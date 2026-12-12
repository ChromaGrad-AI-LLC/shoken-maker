#!/usr/bin/env python3
"""「似た街」の分母を作る: web/data2/bins.json

同業の混み具合を全国平均と比べると、都心は常に「店が多い」、郊外は常に「店が少ない」に寄る。
そこで 500mメッシュを密度（(住む人＋働く人)/km²）で段に分け、段ごとに
人口・世帯・働く人・5歳階級×男女・業種別の事業所数を足し上げる。
円の密度と同じ段の合計で demandCount / competition を計算すれば「似た密度の街の平均」と比べられる。

入力: web/data/{1次}.json（5歳階級）, web/data2/base/{1次}.json, web/data2/ind/{id}/{1次}.json
usage: python3 scripts/build_bins.py
"""
import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
D1, D2 = ROOT / "web" / "data", ROOT / "web" / "data2"
DLAT, DLON = 15 / 3600, 22.5 / 3600
# (住む人＋働く人)/km² の段の境目。郊外〜都心を6段に分ける
EDGES = [500, 2000, 5000, 10000, 20000]


def lat_of(code):
    p, a, c, m = int(code[:2]), int(code[4]), int(code[6]), int(code[8])
    lat = p / 1.5 + a * (5 / 60) + c * (1 / 120) + (DLAT if m in (3, 4) else 0)
    return lat + DLAT / 2


def area_km2(code):
    return (DLAT * 110.946) * (DLON * 111.32 * math.cos(math.radians(lat_of(code))))


def bin_of(density):
    return sum(density > e for e in EDGES)


def main():
    manifest = json.loads((D2 / "manifest.json").read_text())
    ids = manifest["industries"]
    bins = [{"pop": 0, "hh": 0, "allEmp": 0, "bands": [[0, 0] for _ in range(20)], "est": {i: 0 for i in ids}, "cells": 0}
            for _ in range(len(EDGES) + 1)]
    cell_bin = {}
    for code1 in manifest["meshes"]:
        base = {r[0]: r for r in json.loads((D2 / "base" / f"{code1}.json").read_text())}
        ages = {}
        f1 = D1 / f"{code1}.json"
        if f1.exists():
            ages = {r[0]: r for r in json.loads(f1.read_text())}
        for code, (_, pop, hh, _est, emp) in base.items():
            b = bins[bin_of((pop + emp) / area_km2(code))]
            cell_bin[code] = b
            b["pop"] += pop
            b["hh"] += hh
            b["allEmp"] += emp
            b["cells"] += 1
            a = ages.get(code)
            if a and a[6] is not None:
                for i in range(20):
                    b["bands"][i][0] += a[6 + 2 * i] or 0
                    b["bands"][i][1] += a[7 + 2 * i] or 0
        for iid in ids:
            f = D2 / "ind" / iid / f"{code1}.json"
            if not f.exists():
                continue
            for code, est, _emp in json.loads(f.read_text()):
                b = cell_bin.get(code)
                if b is not None:
                    b["est"][iid] += est
    out = {
        "edges": EDGES,
        "unit": "(住む人＋働く人)/km²。500mメッシュごとに段を決めて足し上げた",
        "bins": [{**b, "bands": [{"m": m, "f": f} for m, f in b["bands"]]} for b in bins],
    }
    (D2 / "bins.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")))
    for i, b in enumerate(bins):
        lo = EDGES[i - 1] if i else 0
        print(f"bin{i} >{lo:>6}/km²  cells {b['cells']:>7,}  pop {b['pop']:>12,}  emp {b['allEmp']:>12,}  food {b['est'].get('food', 0):>7,}")


if __name__ == "__main__":
    main()
