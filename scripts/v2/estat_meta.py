"""Fetch e-Stat getMetaInfo for a statsDataId and save it. appId is read from ~/.estat_appid, never printed.

usage: python3 -I estat_meta.py STATS_DATA_ID OUT_JSON [GREP]
"""
import json
import os
import sys
import urllib.parse
import urllib.request


def appid():
    with open(os.path.expanduser("~/.estat_appid")) as f:
        return f.read().strip()


def main():
    sid, out = sys.argv[1], sys.argv[2]
    grep = sys.argv[3] if len(sys.argv) > 3 else None
    q = urllib.parse.urlencode({"appId": appid(), "statsDataId": sid})
    url = "https://api.e-stat.go.jp/rest/3.0/app/json/getMetaInfo?" + q
    with urllib.request.urlopen(url, timeout=120) as r:
        data = json.load(r)
    with open(out, "w") as f:
        json.dump(data, f, ensure_ascii=False)
    objs = data["GET_META_INFO"]["METADATA_INF"]["CLASS_INF"]["CLASS_OBJ"]
    for o in objs:
        cls = o.get("CLASS", [])
        if isinstance(cls, dict):
            cls = [cls]
        print("==", o["@id"], o["@name"], len(cls))
        for c in cls:
            name = c.get("@name", "")
            if o["@id"] == "area":
                continue
            if grep is None or grep in name:
                print("  ", c.get("@code"), name, c.get("@unit", ""))


if __name__ == "__main__":
    main()
