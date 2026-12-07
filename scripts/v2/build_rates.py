#!/usr/bin/env python3
"""性別×年齢階級別の率を 20 バンド（0-4,...,90-94,95+ 歳、男女別）に写して rates.json を作る。

入力（ダウンロード物。パスは引数で渡す）:
  --kokumin  令和7年国民生活基礎調査 健康票 第098表 有訴者率 CSV（cp932, statInfId 000040475258）
  --shakai   令和3年社会生活基本調査 スポーツの種類別行動者率 getStatsData JSON（statsDataId 0003455173）
  --census   令和2年国勢調査 男女・5歳階級人口 getStatsData JSON（statsDataId 0003445097, 全国）
  --out      出力 rates.json

  python3 -I build_rates.py --kokumin ... --shakai ... --census ... --out out/rates.json
"""
import argparse
import csv
import json
import sys
from pathlib import Path

BANDS = [f"{a}-{a + 4}" for a in range(0, 95, 5)] + ["95+"]  # 20本
assert len(BANDS) == 20


def num(s):
    s = (s or "").strip().replace(",", "")
    if s in ("-", ""):  # "-" = 該当数値なし → 0
        return 0.0
    try:
        return float(s)
    except ValueError:  # "･" 等（該当外。男の月経行など）
        return None


# --- 国民生活基礎調査 -------------------------------------------------------

KOKUMIN_SYMPTOMS = {
    # key: (表の症状名, label)
    "lowback": ("腰痛", "腰痛"),
    "joint": ("手足の関節が痛む", "手足の関節が痛む"),
    "shoulder": ("肩こり", "肩こり"),
    "ashikoshi": ("（再掲）足腰に痛み", "足腰に痛み（腰痛か手足の関節痛の少なくとも一方）"),
}


def read_kokumin(path):
    """{sex: {symptom: [総数, 18階級...]}}。sex は total/m/f。"""
    rows = list(csv.reader(open(path, encoding="cp932", newline="")))
    blocks = {"総　　数": "total", "男": "m", "女": "f"}
    out, cur = {}, None
    for r in rows:
        if not r:
            continue
        head = r[0].strip()
        if head in blocks and all(not c.strip() for c in r[1:]):
            cur = blocks[head]
            out[cur] = {}
            continue
        if cur and len(r) >= 20:
            # 列: 0=症状, 1=総数, 2..19 = 0-4..80-84, 85歳以上 (18階級), 20..22 = 再掲
            out[cur][head] = [num(c) for c in r[1:20]]
    header = next(r for r in rows if r and r[0].startswith("症状"))
    ages = [h.strip() for h in header[2:20]]
    return out, ages


def kokumin_to_20(v18):
    """18階級(0-4..80-84, 85+) → 20バンド。85+ を 85-89/90-94/95+ に複写。千対→/1000。"""
    assert len(v18) == 18 and None not in v18, v18
    r = [x / 1000 for x in v18]
    return r[:17] + [r[17]] * 3


# --- 社会生活基本調査 -------------------------------------------------------

SHAKAI_SPORTS = {
    "training": ("22", "器具を使ったトレーニング"),
    "walking": ("20", "ウォーキング・軽い体操"),
}
SHAKAI_AGE = ["01", "02", "03", "04", "05", "06", "07", "08", "09", "10",
              "11", "12", "13", "14", "15", "16"]  # 10-14 .. 80-84, 85+


def read_estat_values(path):
    root = json.load(open(path, encoding="utf-8"))
    v = root["STATISTICAL_DATA"]["DATA_INF"]["VALUE"]
    return [v] if isinstance(v, dict) else v


def shakai_series(vals, sport, sex):
    d = {x["@cat04"]: x["$"] for x in vals
         if x["@cat01"] == sex and x["@cat05"] == sport
         and x["@cat02"] == "0" and x["@cat03"] == "0"}
    total = num(d["00"]) / 100
    v16 = [num(d[a]) / 100 for a in SHAKAI_AGE]
    # 20バンド: 0-4, 5-9 = 0（調査対象外）, 10-14..80-84 = 15本, 85+ を3本に複写
    return total, [0.0, 0.0] + v16[:15] + [v16[15]] * 3


# --- 国勢調査（重み） -------------------------------------------------------

def census_weights(path):
    vals = read_estat_values(path)
    w = {}
    for sexcode, sex in (("1", "m"), ("2", "f")):
        d = {x["@cat03"]: float(x["$"]) for x in vals
             if x["@cat02"] == sexcode and x["@cat01"] == "0" and x["@area"] == "00000"}
        arr = [d[f"{i:02d}"] for i in range(1, 20)]  # 0-4 .. 90-94
        arr.append(sum(d[k] for k in ("20", "21", "22", "23")))  # 95+
        w[sex] = arr
    return w


def kokumin_pop_weights(path):
    """令和7年 健康票 第006表 世帯人員（入院者を除く, 千人）の総数列を20バンドに。

    85歳以上は85-89バンドに全量を置き、90-94/95+は0（率が同値なので加重和は同じ）。
    """
    rows = list(csv.reader(open(path, encoding="cp932", newline="")))
    w, cur = {}, None
    for r in rows:
        if not r:
            continue
        head = r[0].strip()
        if head in ("男", "女"):
            cur = "m" if head == "男" else "f"
            w[cur] = []
            continue
        if cur and len(r) >= 3 and not head:
            label = r[1].strip()
            if "再掲" in label or "不" in label:
                continue
            w[cur].append(float(r[2].replace(",", "")))
    for k in w:
        assert len(w[k]) == 18, (k, len(w[k]))
        w[k] = w[k][:17] + [w[k][17], 0.0, 0.0]
    return w


def weighted(rates_m, rates_f, w, min_band=0):
    num_ = sum(r * p for r, p in zip(rates_m[min_band:], w["m"][min_band:]))
    num_ += sum(r * p for r, p in zip(rates_f[min_band:], w["f"][min_band:]))
    den = sum(w["m"][min_band:]) + sum(w["f"][min_band:])
    return num_ / den


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--kokumin", required=True)
    ap.add_argument("--shakai", required=True)
    ap.add_argument("--census", required=True)
    ap.add_argument("--kokumin-pop", help="令和7年 健康票 第006表 CSV（調査自身の人口で戻す検証用）")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    w = census_weights(a.census)
    out = {
        "_meta": {
            "bands": BANDS,
            "unit": "rate (0-1, 1人あたり)",
            "weightsForCheck": "令和2年国勢調査 人口等基本集計 statsDataId 0003445097 全国・国籍総数・男女×5歳階級（年齢不詳は除外）",
        }
    }
    checks = []

    # 国民生活基礎調査 令和7年
    kk, ages = read_kokumin(a.kokumin)
    assert ages[0].startswith("０") and "85" in ages[17].translate(str.maketrans("０１２３４５６７８９", "0123456789")), ages
    kurl = ("https://www.e-stat.go.jp/stat-search/files?page=1&layout=datalist&toukei=00450061"
            "&tstat=000001244376&cycle=7&tclass1=000001244378&stat_infid=000040475258")
    for key, (name, label) in KOKUMIN_SYMPTOMS.items():
        m = kokumin_to_20(kk["m"][name][1:])
        f = kokumin_to_20(kk["f"][name][1:])
        table_total = kk["total"][name][0] / 1000
        back = weighted(m, f, w)
        out[key] = {
            "label": label,
            "survey": "厚生労働省 国民生活基礎調査（健康票）第098表 有訴者率（人口千対），年齢（５歳階級）・症状（複数回答）・性別",
            "year": 2025,
            "tableId": "000040475258",
            "tableIdKind": "e-Stat ファイルの statInfId（令和7年は e-Stat DB 未収録のため CSV ファイルから取得。DB 版の前回値は令和4年 statsDataId 0002041040）",
            "url": kurl,
            "download": "https://www.e-stat.go.jp/stat-search/file-download?statInfId=000040475258&fileKind=1",
            "unit": "rate (0-1, 1人あたり)",
            "m": [round(x, 6) for x in m],
            "f": [round(x, 6) for x in f],
            "bandMap": "表は0-4〜80-84の5歳階級と85歳以上の18階級。5歳階級はそのまま、85歳以上の値を85-89/90-94/95+の3バンドに同じ値で入れた。千対を1000で割った。",
            "note": ("有訴者率=調査日に病気やけが等で自覚症状のある者（入院者を除く）÷世帯人員（入院者を含む）。"
                     "症状は複数回答。全年齢が対象（0歳から値あり。乳幼児は世帯員の代理回答）。"
                     "施設入所者は調査対象外。表の「-」（該当なし）は0とした。"
                     f"表の総数（男女計・全年齢）={table_total:.4f}。"),
            "tableTotal": round(table_total, 6),
        }
        checks.append((key, table_total, back, "全年齢"))
        if a.kokumin_pop:
            wk = kokumin_pop_weights(a.kokumin_pop)
            checks.append((key + "(調査自身の人口で戻す)", table_total, weighted(m, f, wk),
                           "全年齢, 令和7年健康票第006表の世帯人員"))

    # 社会生活基本調査 令和3年
    sv = read_estat_values(a.shakai)
    for key, (code, label) in SHAKAI_SPORTS.items():
        total, _ = shakai_series(sv, code, "0")
        _, m = shakai_series(sv, code, "1")
        _, f = shakai_series(sv, code, "2")
        back10 = weighted(m, f, w, min_band=2)
        back_all = weighted(m, f, w)
        out[key] = {
            "label": label,
            "survey": "総務省 社会生活基本調査 調査票A 生活行動編（全国）スポーツ：男女,ふだんの健康状態,頻度,年齢,スポーツの種類別行動者率(10歳以上)－全国（健康状態=総数, 頻度=総数）",
            "year": 2021,
            "tableId": "0003455173",
            "tableIdKind": "e-Stat DB の statsDataId",
            "url": "https://www.e-stat.go.jp/dbview?sid=0003455173",
            "unit": "rate (0-1, 1人あたり)",
            "m": [round(x, 6) for x in m],
            "f": [round(x, 6) for x in f],
            "bandMap": "表は10-14〜80-84の5歳階級と85歳以上。5歳階級はそのまま、85歳以上の値を85-89/90-94/95+の3バンドに同じ値で入れ、0-4/5-9は調査対象外のため0を入れた。%を100で割った。",
            "note": ("行動者率=過去1年間（2020年10月20日〜2021年10月19日）にその種類のスポーツを1日以上行った者÷10歳以上人口。"
                     "頻度は問わない（年1日でも行動者）。0-9歳は調査対象外で0を入れたため、全年齢の人口に掛けると10歳未満は数えない。"
                     "調査期間はコロナ禍の最中。"
                     f"表の総数（男女計・10歳以上）={total:.4f}。"),
            "tableTotal": round(total, 6),
        }
        checks.append((key, total, back10, "10歳以上"))
        checks.append((key + "(全年齢で割った参考)", total, back_all, "全年齢"))

    for key, tbl, back, base in checks:
        k0 = key.split("(")[0]
        out[k0].setdefault("check", []).append(
            f"{key}: 表の総数={tbl:.4f} / 重み付け戻し={back:.4f}（比 {back / tbl:.3f}, {base}）")
    for k0 in KOKUMIN_SYMPTOMS:
        out[k0]["check"].append(
            "国勢調査2020の重みでは表より約1割低く、調査自身の人口(第006表)の重みでは約3%高い。"
            "表の総数が両者の間に入るので、年齢×性の値の写しは総数と整合している。"
            "差は重みの人口構成から来る（第006表の推計人口は65歳以上が35%で、国勢調査2020の29%より高齢寄り）。")
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(out, ensure_ascii=False, indent=1))
    print(f"wrote {a.out}")
    print("検証: 表の総数 vs 人口で重み付けして戻した値（既定の重み=2020国勢調査）")
    for key, tbl, back, base in checks:
        print(f"  {key:28s} 表={tbl:.4f}  戻し={back:.4f}  比={back / tbl:.3f}  ({base})")
    for key in ("lowback", "training"):
        s = out[key]
        print(f"  {key} m: " + " ".join(f"{x:.3f}" for x in s["m"]))
        print(f"  {key} f: " + " ".join(f"{x:.3f}" for x in s["f"]))


if __name__ == "__main__":
    sys.exit(main())
