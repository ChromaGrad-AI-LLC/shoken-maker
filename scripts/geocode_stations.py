#!/usr/bin/env python3
"""駅ページの対象駅に市区町村コードを付ける（国土地理院の逆ジオコーダ）。

出力: scripts/station_muni.json  {"駅名|緯度|経度": {"muniCd": "23236", "town": "三好町"}}
- 何度走らせても、引けている駅は飛ばす（途中で止めても続きから）
- muniCd は先頭0を保った5桁（チェックディジットなし）。web/report_view.js の whereIs と同じ扱い
- 対象は gen_pages.py と同じ: 乗降客数のある駅を上から --top 件
"""
import argparse
import json
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "scripts" / "station_muni.json"
API = "https://mreversegeocoder.gsi.go.jp/reverse-geocoder/LonLatToAddress?lat={la}&lon={lo}"


def key(s) -> str:
    return f'{s["n"]}|{s["la"]}|{s["lo"]}'


def lookup(la: float, lo: float) -> dict | None:
    for attempt in range(4):
        try:
            req = urllib.request.Request(API.format(la=la, lo=lo), headers={"User-Agent": "shoken-maker-build"})
            with urllib.request.urlopen(req, timeout=15) as r:
                d = json.loads(r.read().decode())
            res = d.get("results") if isinstance(d, dict) else None
            if res and res.get("muniCd"):
                return {"muniCd": str(res["muniCd"]).zfill(5), "town": res.get("lv01Nm") or ""}
        except Exception:
            pass
        time.sleep(1.0 + attempt)
    return None


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--top", type=int, default=2000)
    args = ap.parse_args()
    stations = json.loads((ROOT / "web" / "data" / "stations.json").read_text())
    targets = [s for s in stations if s.get("p")][: args.top]
    have = json.loads(OUT.read_text()) if OUT.exists() else {}
    todo = [s for s in targets if key(s) not in have]
    print(f"targets {len(targets)}  cached {len(targets) - len(todo)}  todo {len(todo)}")
    miss = 0
    for i, s in enumerate(todo, 1):
        got = lookup(s["la"], s["lo"])
        if got:
            have[key(s)] = got
        else:
            miss += 1
        if i % 100 == 0:
            OUT.write_text(json.dumps(have, ensure_ascii=False, indent=0))
            print(f"{i}/{len(todo)}  miss {miss}", flush=True)
        time.sleep(0.15)
    OUT.write_text(json.dumps(have, ensure_ascii=False, indent=0))
    print(f"done  have {len(have)}  miss {miss}")


if __name__ == "__main__":
    main()
