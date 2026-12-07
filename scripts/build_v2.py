#!/usr/bin/env python3
"""v2 出店レポート用のデータを web/data2/ に組み立てる。

入力（どれも再生成可能な既存物）:
  ~/business_lifespan/web/data/base/{1次}.json  [[mesh, pop, hh, allEst, allEmp], ...]   立地余命の生成物
  ~/business_lifespan/web/data/ind/{id}/{1次}.json [[mesh, est, emp], ...]                同上（業種別・疎）
  ~/business_lifespan/web/data/units.json                                               業種の原単位
  web/data/{1次}.json                                                                    商圏メーカーの5歳階級×男女
  scripts/v2/out/rates.json  (任意)  性×年齢の率（腰痛の有訴者率など）
  scripts/v2/out/muni.json   (任意)  市区町村の所得・将来人口

出力:
  web/data2/base/, web/data2/ind/{id}/   立地余命の生成物をそのまま写す（同じ国勢調査・経済センサスのメッシュ）
  web/data2/units.json                   使う業種だけの原単位
  web/data2/national.json                全国の分母（円の集計と同じデータから足し上げる＝比が揃う）
  web/data2/rates.json, muni.json        あれば写す

全国の事業所数を units.json の national.est（民営のみ）でなくメッシュの足し上げで取るのは、
円内の数（国・地方公共団体の事業所を含む）と同じ定義で割るため。保育所のように公営が多い業種で効く。
"""
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = Path.home() / "business_lifespan" / "web" / "data"
OUT = ROOT / "web" / "data2"
V2 = ROOT / "scripts" / "v2" / "out"

# report.js の V2_INDUSTRIES[].lifespan と一致させる（test_report.mjs が固定する）
IDS = ["food", "takeout", "beauty", "therapy", "fitness", "cram", "daycare",
       "clinic", "dental", "nursing", "homecare", "supermkt", "drugstore"]


def load(p):
    return json.loads(Path(p).read_text())


def main():
    if OUT.exists():
        shutil.rmtree(OUT)
    (OUT / "base").mkdir(parents=True)
    meshes = load(SRC / "manifest.json")["meshes"]

    nat = {"pop": 0, "hh": 0, "allEmp": 0}
    for code in meshes:
        rows = load(SRC / "base" / f"{code}.json")
        for _, p, h, _e, w in rows:
            nat["pop"] += p
            nat["hh"] += h
            nat["allEmp"] += w
        shutil.copy(SRC / "base" / f"{code}.json", OUT / "base" / f"{code}.json")

    est = {}
    for iid in IDS:
        d = OUT / "ind" / iid
        d.mkdir(parents=True)
        e_sum = w_sum = 0
        for code in meshes:
            f = SRC / "ind" / iid / f"{code}.json"
            if not f.exists():
                continue
            rows = load(f)
            for _, e, w in rows:
                e_sum += e
                w_sum += w
            shutil.copy(f, d / f"{code}.json")
        est[iid] = {"est": e_sum, "emp": w_sum}

    units = load(SRC / "units.json")
    sub = {"meta": units["meta"], "industries": {i: units["industries"][i] for i in IDS}}
    (OUT / "units.json").write_text(json.dumps(sub, ensure_ascii=False, separators=(",", ":")))

    # 5歳階級×男女の全国計（商圏メーカーのメッシュ。秘匿セルは年齢内訳なしで入らない）
    bands_m = [0.0] * 20
    bands_f = [0.0] * 20
    for f in sorted((ROOT / "web" / "data").glob("[0-9]*.json")):
        for r in load(f):
            v = r[1:]
            if v[5] is None:
                continue
            for i in range(20):
                bands_m[i] += v[5 + 2 * i] or 0
                bands_f[i] += v[6 + 2 * i] or 0

    national = {
        "pop": nat["pop"],
        "hh": nat["hh"],
        "daytimePop": nat["pop"] + nat["allEmp"],
        "bands": [{"m": round(m), "f": round(f)} for m, f in zip(bands_m, bands_f)],
        "industries": est,
        "note": "円の集計と同じメッシュの足し上げ。事業所数は国・地方公共団体を含む。",
    }
    (OUT / "national.json").write_text(json.dumps(national, ensure_ascii=False, separators=(",", ":")))
    (OUT / "manifest.json").write_text(json.dumps({"meshes": meshes, "industries": IDS}))

    for name in ("rates.json", "muni.json"):
        if (V2 / name).exists():
            shutil.copy(V2 / name, OUT / name)
            print(f"copied {name}")
        else:
            print(f"(まだ無い) {V2 / name}")

    band_total = sum(bands_m) + sum(bands_f)
    print(f"meshes {len(meshes)}  pop {nat['pop']:,}  hh {nat['hh']:,}  daytime {national['daytimePop']:,}")
    print(f"年齢内訳のある人口 {band_total:,.0f} ({band_total / nat['pop'] * 100:.1f}%)")
    for i in IDS:
        print(f"  {i:10s} est {est[i]['est']:>8,}  emp {est[i]['emp']:>9,}")


if __name__ == "__main__":
    main()
