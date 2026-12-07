"""Verify out/muni.json.

usage: python3 -I verify_muni.py MUNI_JSON
"""
import json
import sys
from collections import defaultdict

d = json.load(open(sys.argv[1]))
M, N, meta = d["muni"], d["national"], d["meta"]

print("rows:", len(M))
wards = {k: r for k, r in M.items() if r["parent"]}
top = {k: r for k, r in M.items() if not r["parent"]}
print("top-level (市町村+東京23区):", len(top), " 政令市の区:", len(wards))

# 3 points (muniCd observed from GSI reverse geocoder)
for label, cd in [("みよし市役所付近 35.0894,137.0745", "23236"),
                  ("明石市大久保駅 34.6821,134.9458", "28203"),
                  ("横浜市鶴見区役所付近 35.5085,139.6826", "14101")]:
    r = M.get(cd)
    inc = r["incomePer"] if r["incomePer"] is not None else (M[r["parent"]]["incomePer"] if r and r["parent"] else None)
    print(f"{label} -> {cd}: {r['pref']}{r['name']} incomePer={r['incomePer']} (resolved {inc}) "
          f"pop={r['pop']} old65={r['old65']} old75={r['old75']} parent={r['parent']}")

# national totals
s2020 = sum(r["pop"]["2020"] or 0 for r in top.values())
print("sum pop2020 (top-level, census):", s2020, " national.pop2020:", N["pop2020"])
g = meta["projection"]["groups"]["hamadori13"]
for y in ["2030", "2035", "2040", "2045", "2050"]:
    s = sum(r["pop"][y] or 0 for r in top.values())
    print(f"sum pop{y} top-level={s}  + hamadori13 group={g['pop'][y]}  => {s + g['pop'][y]}")
print("national.pop2050:", N["pop2050"])
print("national.incomePer:", N["incomePer"], " old65_2020:", N["old65_2020"])

# wards sum vs city
bad = []
bycity = defaultdict(list)
for k, r in wards.items():
    bycity[r["parent"]].append(r)
for city, ws in sorted(bycity.items()):
    for y in ["2020", "2050"]:
        vals = [w["pop"][y] for w in ws]
        if None in vals:
            bad.append((city, M[city]["name"], y, "ward null"))
            continue
        if sum(vals) != M[city]["pop"][y]:
            bad.append((city, M[city]["name"], y, sum(vals), M[city]["pop"][y]))
print("政令市:", len(bycity), " ward-sum mismatches:", bad)

# nulls
def nulls(field, sub=None):
    out = []
    for k, r in M.items():
        v = r[field] if sub is None else r[field][sub]
        if v is None:
            out.append(k)
    return out

print("incomePer null:", len(nulls("incomePer")), "(of which ward:", sum(1 for k in nulls("incomePer") if M[k]["parent"]), ")")
for y in ["2020", "2050"]:
    ks = nulls("pop", y)
    print(f"pop{y} null:", len(ks), [(k, M[k]["name"]) for k in ks])
ks = nulls("old65", "2020")
print("old65_2020 null:", len(ks), [(k, M[k]["name"]) for k in ks])
inc = sorted((r["incomePer"], k, r["name"]) for k, r in M.items() if r["incomePer"])
print("incomePer min:", inc[:2], " max:", inc[-3:])
