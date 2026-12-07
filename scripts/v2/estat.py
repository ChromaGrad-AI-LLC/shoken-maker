#!/usr/bin/env python3
"""e-Stat API の薄いヘルパー（rates.json 用）。

appId は ~/.estat_appid からこのプロセス内で読むだけ。表示・ログ・保存はしない
（保存する応答本文からも念のため除去する）。

  python3 -I estat.py search <statsCode> [語...]
  python3 -I estat.py meta <statsDataId>
  python3 -I estat.py data <statsDataId> <保存先.json> [key=value ...]
"""
import json
import sys
import urllib.parse
import urllib.request
from pathlib import Path

API = "https://api.e-stat.go.jp/rest/3.0/app/json"
KEYFILE = Path.home() / ".estat_appid"


def _appid():
    v = KEYFILE.read_text().strip() if KEYFILE.exists() else ""
    if not v:
        raise SystemExit("APIキーがありません (~/.estat_appid)")
    return v


def call(endpoint, **params):
    key = _appid()
    params["appId"] = key
    url = f"{API}/{endpoint}?" + urllib.parse.urlencode(params)
    try:
        with urllib.request.urlopen(url, timeout=180) as r:
            text = r.read().decode("utf-8")
    except Exception as e:  # URL(=appId入り)を表示しない
        raise SystemExit(f"HTTP error on {endpoint}: {type(e).__name__} {getattr(e, 'code', '')}")
    text = text.replace(key, "<APPID>")
    body = json.loads(text)
    root = body[next(iter(body))]
    root.pop("PARAMETER", None)
    st = root["RESULT"]["STATUS"]
    if st not in (0, 1):
        raise SystemExit(f"e-Stat error {st}: {root['RESULT'].get('ERROR_MSG')}")
    return root


def aslist(x):
    if x is None:
        return []
    return [x] if isinstance(x, dict) else x


def search(code, words):
    params = dict(statsCode=code, limit=500)
    if words:
        params["searchWord"] = " AND ".join(words)
    root = call("getStatsList", **params)
    for t in aslist(root.get("DATALIST_INF", {}).get("TABLE_INF")):
        title = t.get("TITLE")
        title = title.get("$") if isinstance(title, dict) else title
        stat = t.get("STATISTICS_NAME", "")
        print(f"{t['@id']} [{t.get('SURVEY_DATE','')}] {stat} / {title}")


def meta(sid):
    root = call("getMetaInfo", statsDataId=sid)
    ti = root["METADATA_INF"]["TABLE_INF"]
    title = ti.get("TITLE")
    title = title.get("$") if isinstance(title, dict) else title
    print(f"# {sid} {ti.get('STATISTICS_NAME')} / {title} [{ti.get('SURVEY_DATE')}]")
    for o in aslist(root["METADATA_INF"]["CLASS_INF"]["CLASS_OBJ"]):
        cls = aslist(o.get("CLASS"))
        print(f"\n== @{o['@id']} {o['@name']} ({len(cls)}件)")
        for c in cls[:120]:
            print(f"   {c['@code']:>12} {c['@name']} {c.get('@unit','')}")
        if len(cls) > 120:
            print(f"   ...他{len(cls)-120}")


def data(sid, out, extra):
    params = dict(statsDataId=sid, limit=100000, metaGetFlg="Y")
    for kv in extra:
        k, v = kv.split("=", 1)
        params[k] = v
    root = call("getStatsData", **params)
    Path(out).write_text(json.dumps(root, ensure_ascii=False))
    n = len(aslist(root.get("STATISTICAL_DATA", {}).get("DATA_INF", {}).get("VALUE")))
    print(f"saved {n} values -> {out}")


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "search":
        search(sys.argv[2], sys.argv[3:])
    elif cmd == "meta":
        meta(sys.argv[2])
    elif cmd == "data":
        data(sys.argv[2], sys.argv[3], sys.argv[4:])
