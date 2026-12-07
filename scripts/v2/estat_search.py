"""Search e-Stat statistics list. The appId is read from ~/.estat_appid and never printed.

usage: python3 -I estat_search.py "検索語" [OUT_JSON]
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
    word = sys.argv[1]
    out = sys.argv[2] if len(sys.argv) > 2 else None
    q = urllib.parse.urlencode({"appId": appid(), "searchWord": word, "limit": 100})
    url = "https://api.e-stat.go.jp/rest/3.0/app/json/getStatsList?" + q
    with urllib.request.urlopen(url, timeout=60) as r:
        data = json.load(r)
    if out:
        with open(out, "w") as f:
            json.dump(data, f, ensure_ascii=False)
    res = data.get("GET_STATS_LIST", {})
    print("status:", res.get("RESULT", {}).get("STATUS"), res.get("RESULT", {}).get("ERROR_MSG"))
    tables = res.get("DATALIST_INF", {}).get("TABLE_INF", [])
    if isinstance(tables, dict):
        tables = [tables]
    print("count:", res.get("DATALIST_INF", {}).get("NUMBER"))
    for t in tables:
        title = t.get("TITLE")
        if isinstance(title, dict):
            title = title.get("$")
        org = t.get("GOV_ORG", {}).get("$")
        stat = t.get("STAT_NAME", {}).get("$")
        print(t.get("@id"), "|", org, "|", stat, "|", t.get("SURVEY_DATE"), "|", title, "|", t.get("OVERALL_TOTAL_NUMBER"))


if __name__ == "__main__":
    main()
