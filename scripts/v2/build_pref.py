#!/usr/bin/env python3
"""都道府県ごとの補正係数: web/data2/pref.json

客の率（腰痛・肩こり・関節・器具トレーニング）と、従業者1人あたり売上を、全国値から都道府県値に寄せる。
どれも「年齢構成の違いを除いた比」にして、report.js が全国の性×年齢の率や全国の原単位に掛ける。

  率の係数   = (その県の実際の人数 ÷ 全国の年齢別の率で見込んだ人数) ÷ (全国で同じ計算をした比)
               ＝間接法の標準化比。年寄りの多い県が「腰痛が多い県」に見えるのを除く
  売上の係数 = (その県の売上÷従業者) ÷ (全国の売上÷従業者)  ※同じ表の中で割るので定義の差は打ち消し合う

入力（raw/pref/、e-Stat のファイルダウンロード。statInfId はファイル名）:
  000040475293.csv  国民生活基礎調査2025 健康票 第133表 総症状数（性・年齢3区分・症状・都道府県）千人
  000040475278.csv  同 第118表 世帯人員（都道府県・性－年齢5歳）千人
  000032260603.xlsx 社会生活基本調査2021 第85-6表 スポーツの種類別行動者率（男女・都道府県・年齢）
  000040032976.xlsx 経済センサス2021 産業別集計 サービス関連産業 第1表（小分類×都道府県）
  000040032857.xlsx 同 卸売業,小売業 産業編（都道府県表）第2表（細分類×都道府県）
  000040067940.xlsx 同 産業横断的集計 第1-1表（中分類×経営組織×都道府県）

usage: python3 -I scripts/v2/build_pref.py
"""
import json
import re
from pathlib import Path

import openpyxl

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "raw" / "pref"
D2 = ROOT / "web" / "data2"
URL = "https://www.e-stat.go.jp/stat-search/file-download?statInfId={}"

SYMPTOMS = {"lowback": "腰痛", "shoulder": "肩こり", "joint": "手足の関節が痛む"}
# 業種ID → (表, 産業コード)。療術業(835)・診療所(832)・歯科(833)は県別の売上が無いので中分類83(医療業)で代える
SALES = {
    "food": ("svc", "76"), "takeout": ("svc", "771"), "beauty": ("svc", "78"),
    "fitness": ("svc", "80H"), "cram": ("svc", "823"),
    "supermkt": ("retail", "581"), "drugstore": ("retail", "603"),
    "therapy": ("cross", "83"), "clinic": ("cross", "83"), "dental": ("cross", "83"),
}


def num(x):
    try:
        return float(str(x).replace(",", ""))
    except ValueError:
        return None


def blocks(path):
    """国民生活基礎調査CSVを 地域名 → {行見出し: [値...]} に分ける。最初の48ブロック=全国+47都道府県"""
    out, cur = [], None
    for line in path.read_text(encoding="cp932", errors="replace").splitlines():
        cells = [c.strip() for c in line.split(",")]
        if len(cells) == 1 or all(c == "" for c in cells[1:]):
            name = cells[0].replace("　", "").strip()
            if name and not name.startswith(("注", "2025", "２")):
                cur = {}
                out.append((name, cur))
            continue
        if cur is not None and cells[0]:
            cur[cells[0].replace("　", "").replace(" ", "")] = [num(c) for c in cells[1:]]
    return out[:48]


def symptom_factors(rates, national):
    # 全国の年齢別の率（男女計）: 性×年齢の率を国勢調査2020の男女の人数で重みづけ
    nb = national["bands"]
    r_age = []
    for i in range(18):  # 0-4 … 80-84, 85+
        if i < 17:
            m, f = nb[i]["m"], nb[i]["f"]
            r_age.append({k: (rates[k]["m"][i] * m + rates[k]["f"][i] * f) / (m + f) for k in SYMPTOMS})
        else:
            m = sum(b["m"] for b in nb[17:]); f = sum(b["f"] for b in nb[17:])
            r_age.append({k: (rates[k]["m"][17] * m + rates[k]["f"][17] * f) / (m + f) for k in SYMPTOMS})
    obs = blocks(RAW / "000040475293.csv")
    pop = blocks(RAW / "000040475278.csv")
    age_rows = [k for k in pop[0][1] if re.search(r"歳", k) and "再掲" not in k][:18]
    assert len(age_rows) == 18, age_rows

    def smr(o, p, key):
        exp = sum(p[a][0] * r_age[i][key] for i, a in enumerate(age_rows) if p[a][0] is not None)
        v = o[SYMPTOMS[key]][0]
        return v / exp if v and exp else None

    out = {k: {} for k in SYMPTOMS}
    for k in SYMPTOMS:
        base = smr(obs[0][1], pop[0][1], k)
        for code in range(1, 48):
            s = smr(obs[code][1], pop[code][1], k)
            out[k][f"{code:02d}"] = round(s / base, 3) if s else None
    return out


def training_factors():
    ws = openpyxl.load_workbook(RAW / "000032260603.xlsx", read_only=True, data_only=True).worksheets[0]
    rows = {}
    for r in ws.iter_rows(min_row=10, values_only=True):
        sex, area, health, age, popk, rate = r[0], r[1], r[2], r[3], num(r[4]), num(r[27])  # AB=22_器具を使ったトレーニング
        if health != "0_総数" or sex not in ("1_男", "2_女") or age in (None, "0_総数") or "再掲" in str(age):
            continue
        rows.setdefault(area[:2], {})[(sex, age)] = (popk, rate)
    nat = rows["00"]
    out = {}
    for code in range(1, 48):
        p = rows.get(f"{code:02d}", {})
        obs = sum(pk * rt for pk, rt in p.values() if pk and rt is not None)
        exp = sum(pk * nat[key][1] for key, (pk, rt) in p.items() if pk and key in nat)
        out[f"{code:02d}"] = round(obs / exp, 3) if exp else None
    return out


def sales_factors():
    def read(fname, area_col, code_col, kind_col, emp_col, sales_col, start):
        ws = openpyxl.load_workbook(RAW / fname, read_only=True, data_only=True).worksheets[0]
        t = {}
        for r in ws.iter_rows(min_row=start, values_only=True):
            area, ind = str(r[area_col] or ""), str(r[code_col] or "")
            if not re.match(r"^\d\d_", area) or (kind_col is not None and r[kind_col] != "0_総数"):
                continue
            emp, sales = num(r[emp_col]), num(r[sales_col])
            if emp and sales:
                t[(area[:2], ind.split("_")[0])] = sales / emp
        return t

    tabs = {
        "svc": read("000040032976.xlsx", 0, 3, 4, 6, 7, 11),
        "retail": read("000040032857.xlsx", 1, 3, None, 13, 14, 12),
        "cross": read("000040067940.xlsx", 0, 3, 4, 6, 7, 11),
    }
    out = {}
    for iid, (tab, code) in SALES.items():
        t = tabs[tab]
        nat = t.get(("00", code))
        assert nat, (iid, tab, code)
        out[iid] = {f"{p:02d}": (round(t[(f"{p:02d}", code)] / nat, 3) if (f"{p:02d}", code) in t else None) for p in range(1, 48)}
    return out


def main():
    rates = json.loads((D2 / "rates.json").read_text())
    national = json.loads((D2 / "national.json").read_text())
    rate = symptom_factors(rates, national)
    rate["training"] = training_factors()
    out = {
        "meta": {
            "rate": "間接法の標準化比（その県の実数÷全国の年齢別の率で見込んだ数）を全国の同じ比で割った値。report.js が全国の性×年齢の率に掛ける",
            "rateSources": {
                "lowback/shoulder/joint": "厚生労働省 国民生活基礎調査2025 健康票 第133表（総症状数）÷ 第118表（世帯人員）。千人単位の表なので小さい県は粗い",
                "training": "総務省 社会生活基本調査2021 第85-6表（器具を使ったトレーニングの行動者率、男女×年齢×都道府県）",
            },
            "sales": "その県の売上÷従業者を全国の同じ値で割った値。療術業・診療所・歯科は県別の売上が無いため中分類83（医療業）で代用。保育・介護は県別の値なし（全国値のまま）",
            "salesSources": "総務省・経済産業省 令和3年経済センサス-活動調査（サービス関連産業 第1表／卸売業,小売業 都道府県表 第2表／産業横断的集計 第1-1表）。民営のみ",
            "files": {f: URL.format(f.split(".")[0]) for f in sorted(p.name for p in RAW.iterdir())},
        },
        "rate": rate,
        "sales": sales_factors(),
    }
    (D2 / "pref.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")))
    for k, v in {**out["rate"], **out["sales"]}.items():
        xs = [x for x in v.values() if x]
        print(f"{k:10s} n={len(xs):2d}  min {min(xs):.2f}  max {max(xs):.2f}  東京 {v.get('13')}  北海道 {v.get('01')}  沖縄 {v.get('47')}")


if __name__ == "__main__":
    main()
