"""Build out/muni.json: municipality code -> income per taxpayer and population projection.

Inputs (all paths given as arguments; downloads are read as data only):
  --income   Soumu 市町村税課税状況等の調 第11表 市町村別内訳 (J51-25-b.xlsx)
  --pop      e-Stat 社会・人口統計体系 市区町村 0000020101 JSON (A1101,A1303,A1419,A1910xx)
  --age      e-Stat 0000020101 JSON (A1301,A1302) for the age-known denominator
  --pref     e-Stat 社会・人口統計体系 都道府県 0000010101 JSON (national and Fukushima totals)
  --ipss     社人研 令和5年推計 全都道府県・市区町村別の男女・年齢（5歳）階級別の推計結果 (suikei_kekka.xlsx)
             → old65/old75 の 2020 と 2050（同じ表の総数を分母にする。2020 は推計の基準人口＝国勢調査）
  --out      output JSON path

usage: python3 -I build_muni.py --income F --pop F --age F --pref F --ipss F --out F
"""
import argparse
import json
import sys

PROJ_TIME = "2023100000"   # 社会・人口統計体系の「2023年度」= 社人研 令和5(2023)年推計
CENSUS_TIME = "2020100000"  # 令和2年国勢調査
PROJ_CODES = {"2030": "A191003", "2035": "A191004", "2040": "A191005", "2045": "A191006", "2050": "A191007"}
YEARS = ["2020", "2030", "2035", "2040", "2045", "2050"]

INCOME_URL = "https://www.soumu.go.jp/main_sosiki/jichi_zeisei/czaisei/czaisei_seido/ichiran09_25.html"
INCOME_FILE_URL = "https://www.soumu.go.jp/main_sosiki/jichi_zeisei/czaisei/czaisei_seido/xls/J51-25-b.xlsx"
IPSS_URL = "https://www.ipss.go.jp/pp-shicyoson/j/shicyoson23/t-page.asp"
IPSS_FILE_URL = "https://www.ipss.go.jp/pp-shicyoson/j/shicyoson23/3kekka/suikei_kekka.xlsx"
ESTAT_URL = "https://www.e-stat.go.jp/stat-search/database?statdisp_id=0000020101"

# 浜松市は2024-01-01に7区→3区へ再編。推計（2023年12月公表）は旧7区で出ている。
HAMAMATSU_NEW = {
    "22138": ("浜松市中央区", None, "旧中区・東区・西区・南区と旧北区の一部（三方原地区）。推計は旧区単位のため null、市全体は parent を引く"),
    "22139": ("浜松市浜名区", None, "旧北区（三方原地区を除く）と旧浜北区。推計は旧区単位のため null、市全体は parent を引く"),
    "22140": ("浜松市天竜区", "22137", "区域は旧天竜区と同じため旧天竜区(22137)の推計・国勢調査値を充てた"),
}
HAMAMATSU_OLD = {"22131", "22132", "22133", "22134", "22135", "22136", "22137"}


def load_income(path):
    import openpyxl
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    ws = wb.worksheets[0]
    header = None
    out, fy = {}, None
    for row in ws.iter_rows(values_only=True):
        if header is None:
            if row and row[0] == "年度":
                header = list(row)
                i_code = header.index("団体コード")
                i_pref = header.index("都道府県名")
                i_name = header.index("団体名")
                i_kind = header.index("表側")
                i_n = header.index("所得割の納税義務者数")
                i_inc = header.index("課税対象所得")
            continue
        if not row or row[i_code] is None:
            continue
        if row[i_kind] != "市町村民税":
            continue
        code6 = str(row[i_code]).strip()
        assert len(code6) == 6, code6
        fy = row[0]
        out[code6[:5]] = {
            "pref": row[i_pref], "name": row[i_name],
            "taxpayers": int(row[i_n]), "taxableIncome_k": int(row[i_inc]),
        }
    return out, fy


def load_estat(path):
    with open(path) as f:
        d = json.load(f)
    areas = {}
    for o in d["meta"]["CLASS_INF"]["CLASS_OBJ"]:
        if o["@id"] == "area":
            cl = o["CLASS"] if isinstance(o["CLASS"], list) else [o["CLASS"]]
            for c in cl:
                areas[c["@code"]] = {"name": c["@name"], "level": c.get("@level"), "parent": c.get("@parentCode")}
    vals = {}
    for v in d["VALUE"]:
        s = v["$"]
        vals[(v["@area"], v["@cat01"], v["@time"])] = int(s) if s.lstrip("-").isdigit() and s != "-" else None
    return areas, vals


def load_ipss(path):
    """社人研の年齢別推計表 → {5桁コード: {"kind", "name", 年: {"tot", "o65", "o75"}}}（2020 と 2050 だけ）"""
    import openpyxl
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    ws = wb.worksheets[0]
    rows = ws.iter_rows(values_only=True)
    head = None
    for r in rows:
        if r and r[0] == "コード":
            next_r = next(rows)  # 2行目に年齢階級の見出し
            head = list(next_r)
            break
    assert head, "header row not found"
    i_tot = head.index("計")
    i65 = head.index("65～69歳")
    i75 = head.index("75～79歳")
    i_last = head.index("95歳～")
    assert i_tot < i65 < i75 < i_last
    out = {}
    for r in rows:
        if not r or r[0] is None or r[4] not in ("2020年", "2050年"):
            continue
        code = str(int(r[0])).zfill(5)
        y = r[4][:4]
        bands = r[i_tot + 1:i_last + 1]
        tot = r[i_tot]
        assert abs(sum(bands) - tot) <= 2, (code, y, sum(bands), tot)  # 年齢不詳なし（基準人口は不詳補完値）
        o = out.setdefault(code, {"kind": str(r[1]), "name": r[3] or r[2]})
        o[y] = {"tot": tot, "o65": sum(r[i65:i_last + 1]), "o75": sum(r[i75:i_last + 1])}
    return out


def pct(num, den):
    if num is None or not den:
        return None
    return round(100.0 * num / den, 1)


def main():
    ap = argparse.ArgumentParser()
    for k in ("income", "pop", "age", "pref", "ipss", "out"):
        ap.add_argument("--" + k, required=True)
    a = ap.parse_args()

    income, fy = load_income(a.income)
    areas, vals = load_estat(a.pop)
    _, agevals = load_estat(a.age)
    vals.update(agevals)
    _, prefvals = load_estat(a.pref)
    ipss = load_ipss(a.ipss)

    def v(code, cat, t):
        return vals.get((code, cat, t))

    # target codes: municipalities (level 2, minus 東京都特別区部 13100 and （旧） entries) + wards (level 3, current)
    targets = []
    for code, ar in areas.items():
        if ar["name"].startswith("（旧）") or code == "13100":
            continue
        if ar["level"] not in ("2", "3"):
            continue
        if v(code, "A1101", CENSUS_TIME) is None and code not in HAMAMATSU_NEW:
            continue
        targets.append(code)
    targets.sort()

    fukushima_missing = []
    missing_age = []
    muni = {}
    for code in targets:
        ar = areas[code]
        parts = ar["name"].split(" ")
        pref = parts[0]
        is_designated_ward = ar["level"] == "3" and ar["parent"] != "13100"
        name = "".join(parts[1:])
        src = code
        note = None
        if code in HAMAMATSU_NEW:
            name, src, note = HAMAMATSU_NEW[code]
        row = {"name": name, "pref": pref, "incomePer": None,
               "pop": {y: None for y in YEARS},
               "old65": {"2020": None, "2050": None},
               "old75": {"2020": None, "2050": None},
               "parent": ar["parent"] if is_designated_ward else None}
        inc = income.get(code)
        if inc:
            if inc["name"] != name and not is_designated_ward:
                print("name differs (Soumu name used):", code, inc["name"], name, file=sys.stderr)
                row["name"] = inc["name"]
            row["incomePer"] = round(inc["taxableIncome_k"] * 1000 / inc["taxpayers"]) if inc["taxpayers"] else None
        if src:
            row["pop"]["2020"] = v(src, "A1101", CENSUS_TIME)
            for y, c in PROJ_CODES.items():
                row["pop"][y] = v(src, c, PROJ_TIME)
            known = [v(src, c, CENSUS_TIME) for c in ("A1301", "A1302", "A1303")]
            den = sum(known) if all(x is not None for x in known) else None
            ip = ipss.get(src)
            if ip and "2020" in ip:
                for y in ("2020", "2050"):
                    if y in ip:
                        row["old65"][y] = pct(ip[y]["o65"], ip[y]["tot"])
                        row["old75"][y] = pct(ip[y]["o75"], ip[y]["tot"])
            else:
                # 年齢別推計の無いところ（浜通り13市町村）は 2020 だけ国勢調査の年齢既知人口から
                row["old65"]["2020"] = pct(v(src, "A1303", CENSUS_TIME), den)
                row["old75"]["2020"] = pct(v(src, "A1419", CENSUS_TIME), den)
                missing_age.append(code)
            if pref == "福島県" and row["pop"]["2050"] is None:
                fukushima_missing.append(code)
                note = "社人研 令和5年推計は浜通り13市町村を一括推計（市町村別の推計値なし）。2020は国勢調査。一括値は meta.projection.groups.hamadori13"
        if note:
            row["note"] = note
        muni[code] = row

    # 所得データにあって推計側に無いコード
    for code, inc in income.items():
        if code not in muni:
            print("income-only code:", code, inc["name"], file=sys.stderr)
            muni[code] = {"name": inc["name"], "pref": inc["pref"],
                          "incomePer": round(inc["taxableIncome_k"] * 1000 / inc["taxpayers"]),
                          "pop": {y: None for y in YEARS}, "old65": {"2020": None, "2050": None},
                          "old75": {"2020": None, "2050": None}, "parent": None,
                          "note": "推計人口の対応コードなし"}

    # Fukushima 浜通り13: group = 福島県計 − 県内の他市町村の和
    fk_others = [c for c in muni if c.startswith("07") and c not in fukushima_missing]
    group = {"members": fukushima_missing, "names": [muni[c]["name"] for c in fukushima_missing], "pop": {}}
    group["pop"]["2020"] = sum(muni[c]["pop"]["2020"] for c in fukushima_missing)
    for y, c in PROJ_CODES.items():
        pref_total = prefvals.get(("07000", c, PROJ_TIME))
        others = sum(muni[o]["pop"][y] for o in fk_others)
        group["pop"][y] = pref_total - others if pref_total is not None else None
    hm = next((c for c, o in ipss.items() if o["kind"] == "9"), None)
    if hm:
        group["old65"] = {y: pct(ipss[hm][y]["o65"], ipss[hm][y]["tot"]) for y in ("2020", "2050")}
    group["method"] = ("2020は13市町村の国勢調査の和。2030以降は社会・人口統計体系の福島県計から県内他46市町村の和を引いた導出値"
                       "（福島県計の2050年は 1,247,000 と切りのよい値で、丸め値なら±500人の誤差を含む。全国計 104,686,386 との和は一致）")

    # national
    tot_inc = sum(x["taxableIncome_k"] for x in income.values())
    tot_n = sum(x["taxpayers"] for x in income.values())
    national = {
        "incomePer": round(tot_inc * 1000 / tot_n),
        "taxableIncomeTotal_k": tot_inc, "taxpayersTotal": tot_n,
        "pop2020": prefvals.get(("00000", "A1101", CENSUS_TIME)),
        "pop2050": prefvals.get(("00000", "A191007", PROJ_TIME)),
    }
    prefs = [o for o in ipss.values() if o["kind"] == "a"]
    assert len(prefs) == 47, len(prefs)
    for y in ("2020", "2050"):
        tot = sum(o[y]["tot"] for o in prefs)
        national["old65_" + y] = pct(sum(o[y]["o65"] for o in prefs), tot)
        national["old75_" + y] = pct(sum(o[y]["o75"] for o in prefs), tot)

    meta = {
        "income": {
            "survey": "総務省 市町村税課税状況等の調 第11表 課税標準額段階別所得割額等に関する調（合計）市町村別内訳",
            "fiscalYear": int(fy),
            "incomeYear": int(fy) - 1,
            "url": INCOME_URL, "file": INCOME_FILE_URL,
            "definition": "incomePer = 課税対象所得（市町村民税）÷ 所得割の納税義務者数、円/人。政令市は市単位でだけ公表されるため区は null、parent の市を引く。東京23区は区ごとに値あり",
        },
        "projection": {
            "survey": "国立社会保障・人口問題研究所 日本の地域別将来推計人口（令和5(2023)年推計）",
            "url": IPSS_URL,
            "via": "e-Stat 社会・人口統計体系 市区町村データ 0000020101（A191003〜A191007 将来推計人口、調査年『2023年度』）",
            "viaUrl": ESTAT_URL,
            "pop2020": "2020 は令和2年国勢調査の総人口（推計の基準人口と同じ値）",
            "old65": ("old65/old75 は %（小数1桁）。2020・2050 とも社人研の年齢別推計表（suikei_kekka.xlsx）の総数を分母にした値。"
                      "2020 は推計の基準人口（国勢調査の年齢不詳を補完した値）なので、年齢既知人口を分母にした割合とは少し違う。"
                      "年齢別推計の無い浜通り13市町村は 2020 だけ国勢調査の年齢既知人口から出し、2050 は null（一括値は groups.hamadori13.old65）。"
                      "national の old65_* は47都道府県の和から出した値"),
            "ageFile": IPSS_FILE_URL,
            "groups": {"hamadori13": group},
            "notes": [
                "福島県の浜通り13市町村（いわき市・相馬市・南相馬市・広野町・楢葉町・富岡町・川内村・大熊町・双葉町・浪江町・葛尾村・新地町・飯舘村）は一括推計のため市町村別の2030〜2050は null",
                "浜松市は2024-01-01に7区→3区へ再編。推計は旧区単位。中央区・浜名区は null（parent 22130 を引く）、天竜区は旧天竜区の値",
            ],
        },
        "muniCdFormat": "国土地理院逆ジオコーダの muniCd は5桁の文字列（先頭ゼロ保持、例 01101）でチェックディジットなし、政令市は区コード（例 14101 横浜市鶴見区）、東京23区は区コード（131xx）、浜松市は再編後の新区コード（22138〜22140）を返す。この JSON のキーも同じ5桁",
        "geocoderNote": "同じ地点でも空の {} が返ることがあった（2026-12-07、数秒おきの再試行で取れた）。フロントは {} なら再試行する",
        "builtFrom": ["J51-25-b.xlsx", "e-Stat 0000020101", "e-Stat 0000010101", "社人研 suikei_kekka.xlsx"],
    }

    out = {"meta": meta, "national": national, "muni": muni}
    with open(a.out, "w") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
    print("muni rows:", len(muni), "income rows:", len(income), "fiscalYear:", fy, file=sys.stderr)
    print("no age projection (2020 from census):", len(missing_age), missing_age, file=sys.stderr)


if __name__ == "__main__":
    main()
