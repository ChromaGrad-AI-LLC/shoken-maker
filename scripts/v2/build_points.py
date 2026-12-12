#!/usr/bin/env python3
"""地価公示と駅の乗降客数を、円で引ける軽い点データにする。

  web/data2/landprice.json  [[lat, lon, 円/㎡, 用途(0住宅/5商業/9工業/他), 前年比%], ...]
  web/data2/stations2.json  [[駅名, lat, lon, 1日の乗降客数, "事業者・路線, ..."], ...]

入力（raw/ksj/、国土数値情報。zip の中の geojson を直接読む）:
  L01-26_GML.zip  地価公示 令和8年（2026年1月1日時点）
  S12-25_GML.zip  駅別乗降客数（2011〜2024年度。使うのは2024年度 S12_058〜061）

駅の乗降客数は「重複コード=1」（その駅に数字が載っている行）だけ足す。2 は別の路線の駅に載っている同じ数字。
同じ駅グループ（S12_001g）は1駅にまとめる（新宿のように事業者ごとに別の行がある駅）。

usage: python3 -I scripts/v2/build_points.py
"""
import json
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "raw" / "ksj"
D2 = ROOT / "web" / "data2"


def geojson(zname, inner):
    with zipfile.ZipFile(RAW / zname) as z:
        return json.loads(z.read(inner))["features"]


def land():
    out = []
    for f in geojson("L01-26_GML.zip", "L01-26_GML/L01-26.geojson"):
        p = f["properties"]
        lon, lat = f["geometry"]["coordinates"]
        out.append([round(lat, 5), round(lon, 5), p["L01_008"], int(p["L01_002"]), p["L01_009"]])
    return out


def stations():
    groups = {}
    for f in geojson("S12-25_GML.zip", "S12-25_GML/UTF-8/S12-25_NumberOfPassengers.geojson"):
        p = f["properties"]
        pts = f["geometry"]["coordinates"]
        g = groups.setdefault(p["S12_001g"], {"name": p["S12_001"], "pts": [], "n": 0, "lines": []})
        g["pts"] += pts
        g["lines"].append(f'{p["S12_002"]}{p["S12_003"]}')
        if p["S12_058"] == 1 and p["S12_059"] == 1 and p["S12_061"]:
            g["n"] += p["S12_061"]
    out = []
    for g in groups.values():
        lon = sum(x for x, _ in g["pts"]) / len(g["pts"])
        lat = sum(y for _, y in g["pts"]) / len(g["pts"])
        out.append([g["name"], round(lat, 5), round(lon, 5), g["n"], "・".join(dict.fromkeys(g["lines"]))])
    return out


def main():
    lp, st = land(), stations()
    meta = {
        "landprice": "国土交通省 国土数値情報 地価公示（L01）令和8年。価格は円/㎡、用途 0=住宅 5=商業 9=工業 3=宅地見込地 13=林地",
        "stations": "国土交通省 国土数値情報 駅別乗降客数（S12）2024年度。1日あたり。同じ駅グループは合算",
    }
    (D2 / "landprice.json").write_text(json.dumps({"meta": meta["landprice"], "p": lp}, ensure_ascii=False, separators=(",", ":")))
    (D2 / "stations2.json").write_text(json.dumps({"meta": meta["stations"], "s": st}, ensure_ascii=False, separators=(",", ":")))
    top = sorted(st, key=lambda s: -s[3])[:5]
    print(f"地価 {len(lp):,}点 / 駅 {len(st):,}（乗降データあり {sum(1 for s in st if s[3]):,}）")
    print("乗降の多い駅:", [(s[0], s[3]) for s in top])
    for f in ("landprice.json", "stations2.json"):
        print(f, f"{(D2 / f).stat().st_size:,} bytes")


if __name__ == "__main__":
    main()
