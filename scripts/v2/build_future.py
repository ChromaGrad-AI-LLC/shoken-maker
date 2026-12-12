#!/usr/bin/env python3
"""将来人口を円で引けるようにする: web/data2/future/{1次メッシュ}.json

  [[1kmメッシュ8桁, 2020年人口, 2035年, 2050年, 2035年の65歳以上, 2050年の65歳以上], ...]

入力: raw/ksj/1km_mesh_2024_GEOJSON.zip
  国土交通省 国土数値情報「1kmメッシュ別将来推計人口（R6国政局推計）」。都道府県別の zip が入れ子になっている。
  2020年国勢調査と社人研 令和5年推計を基にした推計で、男女計のみ。値は小数。

市区町村の将来人口（muni.json）は円が市区町村の端にあっても市全体の値になるので、円の中の1kmメッシュの値に置き換える。

usage: python3 -I scripts/v2/build_future.py
"""
import io
import json
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "raw" / "ksj" / "1km_mesh_2024_GEOJSON.zip"
OUT = ROOT / "web" / "data2" / "future"


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    by1 = {}
    outer = zipfile.ZipFile(SRC)
    for name in outer.namelist():
        if not name.endswith("_GEOJSON.zip"):
            continue
        inner = zipfile.ZipFile(io.BytesIO(outer.read(name)))
        gj = next(n for n in inner.namelist() if n.endswith(".geojson"))
        for f in json.loads(inner.read(gj))["features"]:
            p = f["properties"]
            v = lambda k: round(p.get(k) or 0, 1)
            row = [p["MESH_ID"], v("PTN_2020"), v("PT00_2035"), v("PT00_2050"), v("PTC_2035"), v("PTC_2050")]
            if row[1] or row[2] or row[3]:
                by1.setdefault(p["MESH_ID"][:4], {})[p["MESH_ID"]] = row  # 県境のメッシュは両県に出るので1つにする
    tot = [0.0] * 5
    for code1, rows in by1.items():
        (OUT / f"{code1}.json").write_text(json.dumps(list(rows.values()), separators=(",", ":")))
        for r in rows.values():
            for i in range(5):
                tot[i] += r[i + 1]
    print(f"1次メッシュ {len(by1)}  2020 {tot[0]:,.0f}  2035 {tot[1]:,.0f}  2050 {tot[2]:,.0f}  65+ 2050 {tot[4] / tot[2] * 100:.1f}%")


if __name__ == "__main__":
    main()
