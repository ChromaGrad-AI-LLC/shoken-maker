#!/usr/bin/env python3
"""US version data: web/us/data/{lat}_{lon}.json, web/us/biz/{lat}_{lon}.json, web/us/national.json, web/us/county.json

Inputs (raw/us/, all from census.gov / lehd.ces.census.gov, keyless):
  acsdt5y2024-b01001.dat  ACS 2020-2024 5-year, sex by age (block groups)
  acsdt5y2024-b11001.dat  households
  acsdt5y2024-b19013.dat  median household income
  CenPop2020_Mean_BG.txt  population-weighted BG centroids (2020 geography)
  tl_2024_09_bg.zip       Connecticut BG internal points (CT switched to planning regions in 2022, so
                          CenPop2020 county codes do not match ACS 2024 GEOIDs there)
  lodes/{st}_wac.csv.gz   LODES8 WAC, jobs by workplace block (latest year per state)
  zbp23detail.zip         ZIP Code Business Patterns 2023, establishments by NAICS
  2025_Gaz_zcta_national.zip  ZCTA internal points and land area
  cc-est2025-agesex-all.csv   county population estimates (YEAR 1 = 2020-04-01 base, 7 = 2025-07-01)

usage: python3 -I scripts/us/build_us.py
"""
import csv
import gzip
import io
import json
import math
import struct
import zipfile
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "raw" / "us"
OUT = ROOT / "web" / "us"
NAICS = {"621340", "621310", "713940", "722511", "722513", "812111", "812112", "611691", "624410",
         "621111", "621210", "623311", "623312", "621610", "445110", "446110", "531210"}
# ACS B01001 line numbers → 18 five-year bands (0-4 … 80-84, 85+). Male 3..25, female 27..49
BAND_LINES = [[3], [4], [5], [6, 7], [8, 9, 10], [11], [12], [13], [14], [15], [16], [17], [18, 19],
              [20, 21], [22], [23], [24], [25]]


def acs(table):
    out = {}
    with open(RAW / f"acsdt5y2024-{table}.dat", encoding="utf-8") as f:
        head = f.readline().rstrip("\n").split("|")
        idx = {h: i for i, h in enumerate(head)}
        for line in f:
            r = line.rstrip("\n").split("|")
            g = r[0]
            if g.startswith("1500000US") or g == "0100000US":
                out[g.replace("1500000US", "")] = (r, idx)
    return out


def num(r, idx, col):
    v = r[idx[col]]
    try:
        x = float(v)
    except ValueError:
        return None
    return None if x < 0 else x  # -666666666 etc. = not computable


def dbf_points(zpath):
    """GEOID → (lat, lon) from a TIGER shapefile's DBF (stdlib only)."""
    z = zipfile.ZipFile(zpath)
    data = z.read(next(n for n in z.namelist() if n.endswith(".dbf")))
    n, hlen, rlen = struct.unpack("<IHH", data[4:12])
    fields, pos = [], 32
    while data[pos] != 0x0D:
        name = data[pos:pos + 11].split(b"\0")[0].decode()
        fields.append((name, data[pos + 16]))
        pos += 32
    out = {}
    for i in range(n):
        rec, off, row = data[hlen + i * rlen: hlen + (i + 1) * rlen], 1, {}
        for name, ln in fields:
            row[name] = rec[off:off + ln].decode("latin-1").strip()
            off += ln
        out[row["GEOID"]] = (float(row["INTPTLAT"]), float(row["INTPTLON"]))
    return out


# industry id → NAICS 2022 codes in the Economic Census (pharmacies are 456110 in NAICS 2022, 446110 in ZBP 2023)
EC_NAICS = {
    "therapy": ["621340", "621310"], "fitness": ["713940"], "food": ["722511"], "takeout": ["722513"],
    "beauty": ["812111", "812112"], "cram": ["611691"], "daycare": ["624410"], "clinic": ["621111"],
    "dental": ["621210"], "nursing": ["623311", "623312"], "homecare": ["621610"], "supermkt": ["445110"],
    "drugstore": ["456110"], "realestate": ["531210"],
}


def build_sales():
    """Revenue per establishment by state: Economic Census 2022 (RCPTOT $1,000, ESTAB, EMP).
    Returns {id: {"nat": {"rpe":..., "size":...}, "st": {"06": {"rpe":..., "size":...}}}}.
    rpe = receipts per employee ($), size = employees per establishment. Suppressed states are left out
    (the page falls back to the national values)."""
    rows = defaultdict(lambda: defaultdict(lambda: [0.0, 0.0, 0.0]))  # (id) -> geo -> [rcp, emp, estab]
    want = {c: iid for iid, cs in EC_NAICS.items() for c in cs}
    for z in sorted((RAW / "ec").glob("EC22*BASIC.zip")):
        zf = zipfile.ZipFile(z)
        name = next(n for n in zf.namelist() if n.endswith("BASIC.dat"))
        with zf.open(name) as fh:
            rd = csv.reader(io.TextIOWrapper(fh, encoding="latin-1"), delimiter="|")
            head = next(rd)
            ix = {h.lstrip("#"): i for i, h in enumerate(head)}
            for r in rd:
                if r[ix["GEOTYPE"]] not in ("01", "02") or r[ix["NAICS2022"]] not in want:
                    continue
                if "TAXSTAT" in ix and r[ix["TAXSTAT"]] not in ("00", ""):
                    continue
                try:
                    rcp, emp, est = float(r[ix["RCPTOT"]]), float(r[ix["EMP"]]), float(r[ix["ESTAB"]])
                except ValueError:
                    continue
                geo = "US" if r[ix["GEOTYPE"]] == "01" else r[ix["ST"]]
                acc = rows[want[r[ix["NAICS2022"]]]][geo]
                acc[0] += rcp * 1000; acc[1] += emp; acc[2] += est
    out = {}
    for iid, geos in rows.items():
        def fmt(v):
            return {"rpe": round(v[0] / v[1]), "size": round(v[1] / v[2], 2)} if v[1] > 0 and v[2] > 0 and v[0] > 0 else None
        out[iid] = {"nat": fmt(geos["US"]), "st": {g: fmt(v) for g, v in geos.items() if g != "US" and fmt(v)}}
    for iid, v in out.items():
        print(f"  sales {iid:10s} ${v['nat']['rpe']:>9,}/employee  {v['nat']['size']:>6} emp/estab  states {len(v['st'])}")
    return out


def main():
    pts = {}
    with open(RAW / "CenPop2020_Mean_BG.txt", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            if r["STATEFP"] != "09":
                pts[r["STATEFP"] + r["COUNTYFP"] + r["TRACTCE"] + r["BLKGRPCE"]] = (float(r["LATITUDE"]), float(r["LONGITUDE"]))
    pts.update(dbf_points(RAW / "tl_2024_09_bg.zip"))

    jobs = defaultdict(float)
    states_lodes = []
    for gz in sorted((RAW / "lodes").glob("*_wac.csv.gz")):
        states_lodes.append(gz.name[:2])
        with gzip.open(gz, "rt") as f:
            for r in csv.DictReader(f):
                jobs[r["w_geocode"][:12]] += float(r["C000"])

    age, hhs, inc, mode = acs("b01001"), acs("b11001"), acs("b19013"), acs("b08301")
    tiles = defaultdict(list)
    nat = {"pop": 0, "hh": 0, "workers": 0, "bands": [[0, 0] for _ in range(18)], "mode": [0, 0, 0, 0, 0]}
    missing = 0
    for g, (r, idx) in age.items():
        if g == "0100000US" or g not in pts:
            missing += g != "0100000US"
            continue
        pop = num(r, idx, "B01001_E001") or 0
        bands = []
        for lines in BAND_LINES:
            m = sum(num(r, idx, f"B01001_E{l:03d}") or 0 for l in lines)
            f_ = sum(num(r, idx, f"B01001_E{l + 24:03d}") or 0 for l in lines)
            bands += [int(m), int(f_)]
        hr, hi = hhs.get(g, (None, None))
        hh = (num(hr, hi, "B11001_E001") or 0) if hr else 0
        ir, ii = inc.get(g, (None, None))
        income = num(ir, ii, "B19013_E001") if ir else None
        wk = jobs.get(g, 0)
        # commute mode of residents (B08301): car/truck/van, public transit, walk+bike, work from home, all workers
        mr, mi = mode.get(g, (None, None))
        mv = [int(sum(num(mr, mi, f"B08301_E{l:03d}") or 0 for l in ls)) for ls in ([2], [10], [18, 19], [21], [1])] if mr else [0] * 5
        if pop == 0 and wk == 0:
            continue
        lat, lon = pts[g]
        tiles[f"{math.floor(lat)}_{math.floor(lon)}"].append(
            [round(lat, 5), round(lon, 5), int(pop), int(hh), income and int(income), round(wk), *bands, g[:5], *mv])
        nat["pop"] += pop; nat["hh"] += hh; nat["workers"] += wk
        nat["mode"] = [a + b for a, b in zip(nat["mode"], mv)]
        for i in range(18):
            nat["bands"][i][0] += bands[2 * i]; nat["bands"][i][1] += bands[2 * i + 1]
    us_inc = num(*inc["0100000US"], "B19013_E001")

    (OUT / "data").mkdir(parents=True, exist_ok=True)
    for k, rows in tiles.items():
        (OUT / "data" / f"{k}.json").write_text(json.dumps(rows, separators=(",", ":")))

    # businesses by ZIP, located at ZCTA point, sized as a disk of the ZCTA land area
    z = zipfile.ZipFile(RAW / "2025_Gaz_zcta_national.zip")
    zcta = {}
    for r in csv.DictReader(io.TextIOWrapper(z.open(z.namelist()[0]), encoding="utf-8"), delimiter="|"):
        r = {k.strip(): v for k, v in r.items()}
        zcta[r["GEOID"]] = (float(r["INTPTLAT"]), float(r["INTPTLONG"]), math.sqrt(max(float(r["ALAND"]), 1e4) / math.pi))
    est = defaultdict(dict)
    nat_est = defaultdict(int)
    z = zipfile.ZipFile(RAW / "zbp23detail.zip")
    for r in csv.DictReader(io.TextIOWrapper(z.open(z.namelist()[0]), encoding="latin-1")):
        if r["naics"] in NAICS:
            e = int(r["est"])
            est[r["zip"]][r["naics"]] = e
            nat_est[r["naics"]] += e
    btiles = defaultdict(list)
    nozcta = 0
    for zp, d in est.items():
        if zp not in zcta:
            nozcta += sum(d.values())
            continue
        lat, lon, rad = zcta[zp]
        btiles[f"{math.floor(lat)}_{math.floor(lon)}"].append([round(lat, 5), round(lon, 5), round(rad), d])
    (OUT / "biz").mkdir(exist_ok=True)
    for k, rows in btiles.items():
        (OUT / "biz" / f"{k}.json").write_text(json.dumps(rows, separators=(",", ":")))

    county = {}
    with open(RAW / "cc-est2025-agesex-all.csv", encoding="latin-1") as f:
        by = defaultdict(dict)
        for r in csv.DictReader(f):
            by[r["STATE"] + r["COUNTY"]][r["YEAR"]] = (int(r["POPESTIMATE"]), r["CTYNAME"], r["STNAME"])
        for fips, y in by.items():
            if "1" in y and "7" in y:
                county[fips] = {"name": f'{y["7"][1]}, {y["7"][2]}', "g": round(y["7"][0] / y["1"][0], 4)}
    (OUT / "county.json").write_text(json.dumps(county, separators=(",", ":")))

    sales = build_sales()
    (OUT / "sales.json").write_text(json.dumps(sales, separators=(",", ":")))

    national = {
        "pop": round(nat["pop"]), "hh": round(nat["hh"]), "workers": round(nat["workers"]),
        "bands": [{"m": m, "f": f} for m, f in nat["bands"]], "income": us_inc, "mode": nat["mode"], "est": dict(nat_est),
        "tiles": sorted(tiles), "bizTiles": sorted(btiles),
        "meta": {
            "acs": "U.S. Census Bureau, American Community Survey 2020-2024 5-year estimates (B01001, B11001, B19013, B08301), block groups",
            "points": "Census 2020 population-weighted block group centroids; Connecticut from TIGER/Line 2024 BG internal points",
            "workers": f"LEHD LODES8 WAC (jobs by workplace), latest year per state; {len(states_lodes)} states",
            "biz": "ZIP Code Business Patterns 2023 (establishments; excludes self-employed and most government)",
            "county": "Census Bureau county population estimates, Vintage 2025 (2020-04-01 base to 2025-07-01)",
            "sales": "U.S. Census Bureau, 2022 Economic Census, basic statistics by state (receipts, employees, establishments)",
        },
    }
    (OUT / "national.json").write_text(json.dumps(national, separators=(",", ":")))
    print(f"BG {sum(len(v) for v in tiles.values()):,} in {len(tiles)} tiles (no point: {missing})  pop {nat['pop']:,.0f}  hh {nat['hh']:,.0f}  workers {nat['workers']:,.0f}")
    print(f"ZIPs with biz {sum(len(v) for v in btiles.values()):,} (est without ZCTA: {nozcta:,})  counties {len(county)}  US median income {us_inc}")


if __name__ == "__main__":
    main()
