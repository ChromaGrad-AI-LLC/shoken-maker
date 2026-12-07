"""Fetch e-Stat getStatsData (all pages) for given cat01 codes and save the raw VALUE list as JSON.
appId is read from ~/.estat_appid and never printed or saved.

usage: python3 -I estat_fetch.py STATS_DATA_ID CAT01_CODES(comma) OUT_JSON
"""
import json
import os
import sys
import time
import urllib.parse
import urllib.request


def appid():
    with open(os.path.expanduser("~/.estat_appid")) as f:
        return f.read().strip()


def main():
    sid, cats, out = sys.argv[1], sys.argv[2], sys.argv[3]
    key = appid()
    values, start, meta = [], 1, None
    while True:
        q = urllib.parse.urlencode({
            "appId": key, "statsDataId": sid, "cdCat01": cats,
            "startPosition": start, "limit": 100000, "metaGetFlg": "Y" if meta is None else "N",
        })
        url = "https://api.e-stat.go.jp/rest/3.0/app/json/getStatsData?" + q
        with urllib.request.urlopen(url, timeout=300) as r:
            data = json.load(r)
        res = data["GET_STATS_DATA"]
        st = res["RESULT"]
        if str(st["STATUS"]) not in ("0",):
            print("status", st["STATUS"], st.get("ERROR_MSG"))
            if not values:
                sys.exit(1)
        sd = res["STATISTICAL_DATA"]
        if meta is None:
            meta = {"TABLE_INF": sd.get("TABLE_INF"), "CLASS_INF": sd.get("CLASS_INF")}
        v = sd["DATA_INF"]["VALUE"]
        values.extend(v if isinstance(v, list) else [v])
        nk = sd["RESULT_INF"].get("NEXT_KEY")
        print("got", len(values), "next", nk)
        if not nk:
            break
        start = nk
        time.sleep(1)
    with open(out, "w") as f:
        json.dump({"statsDataId": sid, "cdCat01": cats, "meta": meta, "VALUE": values}, f, ensure_ascii=False)


if __name__ == "__main__":
    main()
