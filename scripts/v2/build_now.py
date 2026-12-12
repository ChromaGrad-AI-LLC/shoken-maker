#!/usr/bin/env python3
"""2020年のメッシュを「今」に寄せる比: web/data2/now.json

市区町村ごと・男女ごと・5歳階級ごとに 2025年国勢調査 ÷ 2020年国勢調査。
どちらも「不詳補完値」（年齢不詳を按分済み）の 第2-7表 を使う。原数値どうしだと、年齢不詳の率の差
（都心で2020年は約15%）がそのまま年齢別の比に混ざるため。

入力（raw/census2025/、e-Stat ファイルダウンロード。statInfId はファイル名）:
  000040506659.xlsx  令和7年国勢調査 人口等基本集計 参考表 第2-7表（不詳補完値）男女・年齢(5歳)・市区町村
  000040317626.xlsx  令和2年国勢調査 不詳補完値 第2-7表（令和7年公表の組替えと同じ形）

出力: { meta, muni: { "13104": { pop, hh, sm, sf, m:[20], f:[20] } } }
  20階級は mesh.js の 0-4 … 90-94, 95+（95-99 と 100歳以上 を足す）。
  hh: 第2-7表に世帯が無いので人口の比で代える（ponytail: 世帯は人口より速く増えるので控えめに出る。
      第1表の世帯数を足せば直せる）
浜松市は2024年に7区→3区へ再編したので、新3区（22138〜22140）には市全体（22130）の比を入れる。

usage: python3 -I scripts/v2/build_now.py
"""
import json
from pathlib import Path

import openpyxl

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "raw" / "census2025"
OUT = ROOT / "web" / "data2" / "now.json"
F2025, F2020 = "000040506659", "000040317626"
URL = "https://www.e-stat.go.jp/stat-search/file-download?statInfId={}&fileKind=0"


def num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return 0.0  # "-" は 0


def load(stat_id):
    ws = openpyxl.load_workbook(RAW / f"{stat_id}.xlsx", read_only=True, data_only=True).worksheets[0]
    t = {}
    for r in ws.iter_rows(min_row=12, values_only=True):
        if r[0] != "0_国籍総数" or r[2] == "9":  # 日本人の再掲と、2000年境域の旧市町村は使わない
            continue
        code, sex = str(r[7]), str(r[1])[0]  # 0総数 1男 2女
        bands = [num(r[10 + i]) for i in range(20)]
        bands[19] += num(r[30])  # 95+ = 95-99 + 100歳以上
        t.setdefault(code, {})[sex] = {"tot": num(r[9]), "b": bands}
    return t


def main():
    a, b = load(F2025), load(F2020)
    ratio = lambda x, y: round(x / y, 4) if y > 0 else 1.0
    muni = {}
    for code, now in a.items():
        old = b.get(code)
        if not old or code.endswith("000"):  # 全国・都道府県の行は使わない
            continue
        m = [ratio(x, y) for x, y in zip(now["1"]["b"], old["1"]["b"])]
        f = [ratio(x, y) for x, y in zip(now["2"]["b"], old["2"]["b"])]
        pop = ratio(now["0"]["tot"], old["0"]["tot"])
        muni[code] = {"pop": pop, "hh": pop, "sm": ratio(now["1"]["tot"], old["1"]["tot"]),
                      "sf": ratio(now["2"]["tot"], old["2"]["tot"]), "m": m, "f": f}
    for code in ("22138", "22139", "22140"):
        muni[code] = muni["22130"]
    nat = (a["00000"]["0"]["tot"], b["00000"]["0"]["tot"])
    out = {
        "meta": {
            "label": "2025年国勢調査",
            "survey": "総務省統計局 令和7年国勢調査 人口等基本集計 第2-7表（不詳補完値）÷ 令和2年国勢調査 同表（不詳補完値）",
            "files": [URL.format(F2025), URL.format(F2020)],
            "how": "市区町村×男女×5歳階級の 2025年÷2020年。同じ年齢階級どうしの比なので、5年分の高齢化と転入出をまとめて含む。円の中心の市区町村の比を、その円の2020年メッシュ集計に掛ける",
            "hh": "世帯数は人口の比で代えている（表に世帯が無いため）",
            "national": {"2025": nat[0], "2020": nat[1]},
        },
        "muni": muni,
    }
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")))
    print(f"muni {len(muni)}  全国 {nat[1]:,.0f} → {nat[0]:,.0f} ({(nat[0] / nat[1] - 1) * 100:+.2f}%)  {OUT.stat().st_size:,} bytes")
    for c in ("13104", "13101", "01101", "47201", "22140"):
        v = muni.get(c)
        print(c, v and (v["pop"], v["m"][0], v["m"][13], v["f"][17]))


if __name__ == "__main__":
    main()
