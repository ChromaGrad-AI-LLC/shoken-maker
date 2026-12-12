#!/usr/bin/env python3
"""駅ごとの商圏ページ(静的HTML)を生成する。

使い方:
  python3 scripts/gen_pages.py --sample     # 上位5駅だけ生成(レビュー用)
  python3 scripts/gen_pages.py --top 2000   # 乗降客数上位2000駅を生成

出力: web/pages/eki/{slug}/index.html と web/pages/eki/sitemap.txt
slug: 駅名(同名衝突は乗降客数順に -2, -3 を付与)
"""
import argparse
import datetime
import hashlib
import json
import math
import sys
from pathlib import Path
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent))
from distinct import (corpus_stats, features_en, features_ja,  # noqa: E402
                      is_distinctive, title_suffix_en, title_suffix_ja)

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "web" / "data"
OUT = ROOT / "web" / "pages" / "eki"
EN_OUT = ROOT / "web" / "en" / "eki"
# 従業者数メッシュ(build_emp.py)。生成にしか使わないので web/ の外＝本番バンドルに載せない
EMP = ROOT / "data_emp"
# lastmod台帳: url -> {h: 本文ハッシュ, d: 最終更新日}。本文が変わった日だけ日付を進める
# (全ページに毎回ビルド日を打つとlastmodが嘘になり、クロール優先度の判断材料として無価値になる)
MANIFEST = Path(__file__).resolve().parent / "lastmod.json"
SITE = "https://shoken-maker.vercel.app"
# S4需要計器(scheme_funnel.md): 個別分析の事前登録フォーム。裏のサービスは未実装=純粋な需要温度計
# 日英で別フォーム=セグメント別のS4信号(実験01b)
FORM_URL = "https://docs.google.com/forms/d/e/1FAIpQLSeD1Kkc6iHgvICicMsXude3PE27iuOfWPCvRTtfJeHEr2S9JA/viewform"
# 運営と相談の入口（2026-12-09 決定: 商圏メーカーは ChromaGrad AI の集客・アプリ相談の入口に置く）
OPERATOR_URL = "https://chromagradai.com/"
OPERATOR_EN_URL = "https://chromagradai.com/english"
CONSULT_MAIL = "info@chromagradai.com"
OPERATOR_JA = f'運営 <a href="{OPERATOR_URL}">ChromaGrad AI</a>'
OPERATOR_EN = f'Operated by <a href="{OPERATOR_EN_URL}">ChromaGrad AI</a>'


def consult_href_en(topic: str) -> str:
    """英語面の相談メールのリンク。件名は英語で、入口を括弧に入れる。"""
    from urllib.parse import quote
    return f"mailto:{CONSULT_MAIL}?subject=" + quote(f"Shoken Maker inquiry ({topic})")


def consult_href(topic: str) -> str:
    """相談メールのリンク。件名に入口（駅名など）を入れて、どこから来たかを読めるようにする。"""
    from urllib.parse import quote
    return f"mailto:{CONSULT_MAIL}?subject=" + quote(f"商圏メーカーから相談（{topic}）")
# 日本語slug→ローマ字slug(build_en_slugs.pyで検証付き生成。手書き200＋Wikidata機械層)
EN_SLUGS: dict[str, str] = json.loads((Path(__file__).resolve().parent / "en_slugs.json").read_text())
# 機械層の表示名(Wikidataの英語ラベル由来)。手書き層はここに無く、slugからの復元にフォールバックする
# =公開済み200枚の見出し文字列を変えないための切り分け
EN_NAMES: dict[str, str] = json.loads((Path(__file__).resolve().parent / "en_names.json").read_text())

# Vercel Web Analytics。生成ページにも入れる: これが無いと駅ページの流入も
# 実験01bのAI referral(chatgpt.com/perplexity.ai)も観測できない。本番ホストでのみ発火。
ANALYTICS = """<script>
if (/\\.vercel\\.app$/.test(location.hostname)) {
  var s = document.createElement("script");
  s.defer = true;
  s.src = "/_vercel/insights/script.js";
  document.head.appendChild(s);
}
</script>"""

DLAT = 15 / 3600
DLON = 22.5 / 3600
N_BANDS = 20
BAND_LABELS = ["0-4", "5-9", "10-14", "15-19", "20-24", "25-29", "30-34", "35-39",
               "40-44", "45-49", "50-54", "55-59", "60-64", "65-69", "70-74",
               "75-79", "80-84", "85-89", "90-94", "95+"]
RADII = [500, 1000, 3000]

_mesh_cache: dict[str, list] = {}
_emp_cache: dict[str, list] = {}


def mesh_centroid(code: str) -> tuple[float, float]:
    p, q = int(code[:2]), int(code[2:4])
    a, b, c, d, m = (int(x) for x in code[4:9])
    lat = p / 1.5 + a * (5 / 60) + c * (1 / 120)
    lon = 100 + q + b * (7.5 / 60) + d * (1 / 80)
    if m in (3, 4):
        lat += DLAT
    if m in (2, 4):
        lon += DLON
    return lat + DLAT / 2, lon + DLON / 2


def cell_weight(la, lo, clat, clon, r, size=1.0):
    """Share of a 500m cell (size=0.5: 250m) inside the circle. Same as cellWeight in web/mesh.js."""
    kx, ky = 111320 * math.cos(math.radians(clat)), 110946
    hx, hy = DLON / 2 * kx * size, DLAT / 2 * ky * size
    cx, cy = abs((lo - clon) * kx), abs((la - clat) * ky)
    nx, ny = max(cx - hx, 0), max(cy - hy, 0)
    if nx * nx + ny * ny >= r * r:
        return 0.0
    fx, fy = cx + hx, cy + hy
    if fx * fx + fy * fy <= r * r:
        return 1.0
    n = max(2, math.ceil(2 * max(hx, hy) / (r / 16)))
    x0, y0 = (lo - clon) * kx - hx, (la - clat) * ky - hy
    sx, sy = 2 * hx / n, 2 * hy / n
    inside = sum(1 for i in range(n) for j in range(n)
                 if (x0 + (j + 0.5) * sx) ** 2 + (y0 + (i + 0.5) * sy) ** 2 <= r * r)
    return inside / (n * n)


def cell_weight_q(la, lo, q, clat, clon, r):
    """With 250m population shares q=[SW,SE,NW,NE]. Same as cellWeightQ in web/mesh.js."""
    if not q:
        return cell_weight(la, lo, clat, clon, r)
    return sum(q[k] * cell_weight(la + (DLAT / 4 if k >= 2 else -DLAT / 4), lo + (DLON / 4 if k % 2 else -DLON / 4),
                                  clat, clon, r, 0.5) for k in range(4) if q[k])


def load_mesh(code1: str):
    if code1 not in _mesh_cache:
        f = DATA / f"{code1}.json"
        if not f.exists():
            _mesh_cache[code1] = []
        else:
            rows = json.loads(f.read_text())
            qf = ROOT / "web" / "data2" / "q250" / f"{code1}.json"
            q = {x[0]: x[1:] for x in json.loads(qf.read_text())} if qf.exists() else {}
            _mesh_cache[code1] = [(*mesh_centroid(r[0]), r[1:], q.get(r[0])) for r in rows]
    return _mesh_cache[code1]


def load_emp(code1: str):
    """従業者数メッシュ。data_emp/（build_emp.py の出力）が無ければ web/data2/base の allEmp（同じ経済センサス2021）。"""
    if code1 not in _emp_cache:
        f = EMP / f"{code1}.json"
        b = ROOT / "web" / "data2" / "base" / f"{code1}.json"
        if f.exists():
            _emp_cache[code1] = [(*mesh_centroid(c), v) for c, v in json.loads(f.read_text()).items()]
        elif b.exists():
            _emp_cache[code1] = [(*mesh_centroid(r[0]), r[4]) for r in json.loads(b.read_text()) if r[4]]
        else:
            _emp_cache[code1] = []
    return _emp_cache[code1]


def aggregate_emp(clat: float, clon: float, r: float) -> int:
    """円内の従業者数。円に入る面積の割合で按分（web/mesh.js の cellWeight と同じ）。"""
    margin = 400
    dlat_r = (r + margin) / 110946
    dlon_r = (r + margin) / (111320 * math.cos(math.radians(clat)))
    cells = []
    for p in range(int((clat - dlat_r) * 1.5), int((clat + dlat_r) * 1.5) + 1):
        for q in range(int(clon - dlon_r) - 100, int(clon + dlon_r) - 100 + 1):
            cells += load_emp(f"{p}{q:02d}")
    total = 0.0
    for la, lo, v in cells:
        total += v * cell_weight(la, lo, clat, clon, r)
    return round(total)


def aggregate(clat: float, clon: float, r: float) -> dict:
    margin = 400
    dlat_r = (r + margin) / 110946
    dlon_r = (r + margin) / (111320 * math.cos(math.radians(clat)))
    cells = []
    for p in range(int((clat - dlat_r) * 1.5), int((clat + dlat_r) * 1.5) + 1):
        for q in range(int(clon - dlon_r) - 100, int(clon + dlon_r) - 100 + 1):
            cells += load_mesh(f"{p}{q:02d}")
    nv = 5 + 2 * N_BANDS
    s = [0.0] * nv
    age_num = age_den = 0.0
    lat_lo, lat_hi = clat - dlat_r, clat + dlat_r
    lon_lo, lon_hi = clon - dlon_r, clon + dlon_r
    for la, lo, v, q in cells:
        if not (lat_lo <= la <= lat_hi and lon_lo <= lo <= lon_hi):
            continue
        w = cell_weight_q(la, lo, q, clat, clon, r)
        if not w:
            continue
        for i in range(nv):
            if i != 4 and v[i] is not None:
                s[i] += v[i] * w
        if v[4] is not None and v[0] is not None:
            age_num += v[4] * v[0] * w
            age_den += v[0] * w
    bands = [(round(s[5 + 2 * i]), round(s[6 + 2 * i])) for i in range(N_BANDS)]
    return {
        "pop": round(s[0]), "male": round(s[1]), "female": round(s[2]), "hh": round(s[3]),
        "mean_age": age_num / age_den if age_den else None,
        "bands": bands,
    }


def en_name(en_slug: str) -> str:
    if en_slug in EN_NAMES:
        return EN_NAMES[en_slug]
    base = en_slug.rsplit("-", 1)[0] if en_slug.rsplit("-", 1)[-1].isdigit() else en_slug
    return "-".join(w.capitalize() for w in base.split("-"))


def hreflang(slug: str, en_slug: str) -> str:
    return (f'<link rel="alternate" hreflang="ja" href="{SITE}/pages/eki/{quote(slug)}/">\n'
            f'<link rel="alternate" hreflang="en" href="{SITE}/en/eki/{en_slug}/">\n'
            f'<link rel="alternate" hreflang="x-default" href="{SITE}/pages/eki/{quote(slug)}/">')


def pyramid_svg(bands, pop, aria="人口ピラミッド") -> str:
    if pop <= 0:
        return ""
    mx = max(max(m, f) for m, f in bands) or 1
    rows = []
    bar_h, gap, half_w, lbl_w = 10, 2, 150, 46
    hgt = N_BANDS * (bar_h + gap)
    for i, (m, f) in enumerate(reversed(bands)):
        y = i * (bar_h + gap)
        wm = m / mx * half_w
        wf = f / mx * half_w
        lbl = BAND_LABELS[N_BANDS - 1 - i]
        rows.append(
            f'<rect x="{half_w - wm:.1f}" y="{y}" width="{wm:.1f}" height="{bar_h}" rx="3" fill="#2a78d6"/>'
            f'<rect x="{half_w + lbl_w:.0f}" y="{y}" width="{wf:.1f}" height="{bar_h}" rx="3" fill="#eb6834"/>'
            f'<text x="{half_w + lbl_w / 2:.0f}" y="{y + bar_h - 1}" text-anchor="middle" font-size="8.5" fill="#898781">{lbl}</text>'
        )
    return (f'<svg viewBox="0 0 {2 * half_w + lbl_w} {hgt}" xmlns="http://www.w3.org/2000/svg" '
            f'role="img" aria-label="{aria}">{"".join(rows)}</svg>')


# 出店の目安（半径1km）: scripts/build_station_report.mjs が地図の出店レポートと同じ関数で前計算したもの。
# 無ければ節を出さない（ページの他の部分はこれに依存しない）
_SR_PATH = ROOT / "scripts" / "out" / "station_report.json"
_SR = json.loads(_SR_PATH.read_text()) if _SR_PATH.exists() else {"meta": {"industries": []}, "stations": {}}
LEVEL_JA = {"crowded": "店が多い", "even": "並み", "sparse": "店が少ない"}


def approx_ja(n: float) -> str:
    """web/report.js の approx と同じ概数: 12,345→1.2万、8,764→8,760、312→312"""
    if n >= 9950:
        return f"{round(n / 1000) / 10:g}万"
    if n >= 1000:
        return f"{round(n / 10) * 10:,}"
    return f"{round(n):,}"


def shop_section(st) -> tuple[str, str]:
    """駅ページの「出店するなら」の節と、description に足す短文を返す。データが無ければ空。"""
    rep_ = _SR["stations"].get(f'{st["n"]}|{st["la"]}|{st["lo"]}')
    inds = _SR["meta"]["industries"]
    if not rep_ or not inds:
        return "", ""
    name = st["n"]
    rows, sparse, none_, crowded = [], [], [], []
    for i in inds:
        v = rep_["ind"].get(i["id"])
        if not v:
            continue
        link = f'{SITE}/?lat={st["la"]}&lng={st["lo"]}&r=1000&ind={i["id"]}'
        if v["est"] == 0:
            none_.append(i["short"])
            per, ratio = "—", "店なし"
        else:
            per = f'約{approx_ja(v["perStore"])}人'
            ratio = f'{v["index"]:.2f}倍（{LEVEL_JA[v["level"]]}）'
            if v["level"] == "sparse":
                sparse.append(i["short"])
            elif v["level"] == "crowded":
                crowded.append(i["short"])
        rows.append(f'<tr><td><a href="{link}" rel="nofollow">{i["short"]}</a></td><td>{v["est"]:,}軒</td>'
                    f'<td>約{approx_ja(v["n"])}人</td><td>{per}</td><td>{ratio}</td></tr>')
    lead = []
    if sparse:
        lead.append(f'全国平均と比べて店が少ない業種は、{"・".join(sparse)}です（1軒あたりの客になりそうな人が全国の1.25倍を超える）。')
    else:
        lead.append("この表の業種で、全国平均より店が少ないものはありません。")
    if none_:
        lead.append(f'半径1kmに店が見つからない業種は、{"・".join(none_)}です。')
    if crowded:
        lead.append(f'店が多い（全国の0.8倍未満）のは、{"・".join(crowded)}です。')
    who = "／".join(f'{i["short"]}＝{i["who"]}' for i in inds)
    m = rep_.get("muni")
    muni_p = ""
    if m:
        bits = []
        if m.get("incomePer") and m.get("incomeRatio"):
            src = f'{m["incomeFrom"]}の値。' if m.get("incomeFrom") and m["incomeFrom"] != m["name"] else ""
            bits.append(f'{m["pref"]}{m["name"]}の1人あたり課税対象所得は約{m["incomePer"] / 1e4:,.0f}万円で、'
                        f'全国の{m["incomeRatio"]:.2f}倍です（{src}総務省「市町村税課税状況等の調」2025年度）。')
        if m.get("r2035"):
            n50 = (_SR["meta"].get("national") or {}).get("old65_2050")
            old = (f'、2050年には65歳以上が{m["old2050"] * 100:.0f}%'
                   + (f'（全国{n50:.0f}%）' if n50 else '') + 'になる') if m.get("old2050") else ''
            bits.append(f'人口は2035年に2020年の{m["r2035"] * 100:.0f}%になり{old}見込みです'
                        f'（国立社会保障・人口問題研究所 令和5年推計）。')
        if bits:
            muni_p = f'<p>{"".join(bits)}</p>\n'
    html = (f'<h2>{name}駅で出店するなら（半径1kmの同業と客の数）</h2>\n'
            f'<p>{"".join(lead)}</p>\n'
            f'<table>\n<tr><th>業種</th><th>店の数</th><th>客になりそうな人</th><th>1軒あたり</th><th>全国比</th></tr>\n'
            f'{"".join(rows)}\n</table>\n'
            f'{muni_p}'
            f'<p class="muted">客になりそうな人の数え方: {who}（腰痛・トレーニングは年代別・男女別の人口に国の調査の率を掛けた推定）。'
            f'店の数は経済センサス（2021年）の事業所数で、国・地方公共団体の事業所を含みます。'
            f'全国比は「1軒あたりの客になりそうな人」の全国平均に対する比で、0.8倍未満を「店が多い」、1.25倍超を「店が少ない」としています。'
            f'業種名から、その場所の出店レポート（推定月商・チラシの反響・将来人口）を開けます。</p>\n')
    desc = f'半径1kmで店が少ない業種: {"・".join(sparse)}。' if sparse else ""
    return html, desc


def fmt(n) -> str:
    return f"{n:,}"


def band_sum(bands, lo, hi) -> int:
    return sum(m + f for m, f in bands[lo:hi + 1])


def render(st, slug: str, aggs: dict, nearby: list, en_slug: str | None = None,
           feats: list[str] | None = None, tsuffix: str = "",
           ambiguous: bool = False) -> str:
    name = st["n"]
    lines = "・".join(st["l"][:4]) + ("ほか" if len(st["l"]) > 4 else "")
    a1 = aggs[1000]
    senior = band_sum(a1["bands"], 13, 19)
    senior_pct = senior / a1["pop"] * 100 if a1["pop"] else 0
    # 乗降客数は本文の1文に埋めていたが、「{駅名} 乗降客数」が実クエリの1クラス
    # (GSC 2026-08-09: 杉田/都立大学/大久保/大森/新潟の各駅で計10表示)なので、
    # 見出し付きの節に出して、答えとして取り出せる形にする。
    pax_block = (f'<h2>{name}駅の乗降客数</h2>\n'
                 f'<p>1日あたりの乗降客数は約<strong>{fmt(st["p"])}人</strong>です'
                 f'（2023年度・国土数値情報「駅別乗降客数データ」）。</p>' if st.get("p") else "")
    pax_desc = f'1日の乗降客数は約{fmt(st["p"])}人。' if st.get("p") else ""
    mean_age = f'{a1["mean_age"]:.1f}歳' if a1["mean_age"] else "—"

    rows = "".join(
        f'<tr><td>半径{r/1000:g}km</td><td>{fmt(a["pop"])}人</td><td>{fmt(a["hh"])}世帯</td>'
        f'<td>{a["mean_age"]:.1f}歳</td></tr>' if a["mean_age"] else
        f'<tr><td>半径{r/1000:g}km</td><td>{fmt(a["pop"])}人</td><td>{fmt(a["hh"])}世帯</td><td>—</td></tr>'
        for r, a in aggs.items()
    )
    near_links = "".join(
        f'<li><a href="../{nslug}/">{nst["n"]}駅の商圏人口</a>（約{dist:.1f}km）</li>'
        for nst, nslug, dist in nearby
    )
    tool = f'{SITE}/?lat={st["la"]}&lng={st["lo"]}&r=1000'
    # 特徴文はコーパス全体からしか出ない情報なので、要約(description)にも先頭1本を回す
    feats = feats or []
    feat_html = ("".join(f"<li>{x}</li>" for x in feats[1:])
                 if len(feats) > 1 else "")
    feat_block = (f'<h2>全国の駅の中での位置づけ</h2>\n<ul>{feat_html}</ul>'
                  if feat_html else "")
    lead = feats[0] if feats else ""
    emp = a1.get("emp") or 0
    work_line = (f'この圏内で働く人は約{fmt(emp)}人（常住人口の{emp / a1["pop"]:.2f}倍）です。'
                 if emp and a1["pop"] else "")
    # タイトル: 特徴が立つ駅は半径の羅列より特徴を出す(同型タイトルの解消)。
    # 同名駅(京橋・大久保・県庁前など)は路線名で区別する。これを入れないと
    # 別の駅のページが完全に同じタイトルになり、重複ページとして扱われる
    disamb = f"（{st['l'][0]}）" if ambiguous and st.get("l") else ""
    # タイトルは実際に聞かれている形に合わせる。
    # GSC実測(2026-08-09・28日): 上位は「{駅名} 人口」「"{駅名}" "半径1km" 人口」
    # 「{駅名} "1km圏" 人口」「{駅名} 商圏人口 1km」。表示587・平均掲載順位9に対して
    # クリック14(CTR2.4%)＝出てはいるが選ばれていない。旧タイトルの「商圏人口・年齢構成」は
    # こちら側の語彙で、問いの形になっていなかった。
    # 人口の実数をタイトルに入れるのは、答えが載っていることをSERP上で示すため。
    # tsuffix は外れ値の駅にだけ付く固有情報（同型タイトルの回避）。
    # 問いの形と実数を前に置いたうえで、付く駅ではブランド接尾辞と入れ替えて長さを抑える。
    shop_html, shop_desc = shop_section(st)
    if not a1["pop"]:
        title = f"{name}駅{disamb}の人口・商圏（半径500m/1km/3km）| 商圏メーカー"
    else:
        head = f"{name}駅{disamb}の人口は？半径1km圏で約{fmt(a1['pop'])}人"
        title = f"{head}{tsuffix}" if tsuffix else f"{head} | 商圏メーカー"
    return f"""<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<meta name="description" content="{name}駅（{lines}）の半径1km圏の人口は約{fmt(a1['pop'])}人・{fmt(a1['hh'])}世帯、平均年齢{mean_age}。{pax_desc}500m圏・3km圏の商圏人口と5歳階級の人口ピラミッドも。{shop_desc}2020年国勢調査500mメッシュによる無料の商圏分析。">
<link rel="canonical" href="{SITE}/pages/eki/{slug}/">
{hreflang(slug, en_slug) if en_slug else ""}
<script type="application/ld+json">{{"@context":"https://schema.org","@type":"BreadcrumbList","itemListElement":[{{"@type":"ListItem","position":1,"name":"商圏メーカー","item":"{SITE}/"}},{{"@type":"ListItem","position":2,"name":"駅一覧","item":"{SITE}/pages/eki/"}},{{"@type":"ListItem","position":3,"name":"{name}駅","item":"{SITE}/pages/eki/{slug}/"}}]}}</script>
<style>
body{{font-family:system-ui,-apple-system,"Segoe UI",sans-serif;color:#0b0b0b;background:#fcfcfb;max-width:720px;margin:0 auto;padding:20px 16px;line-height:1.7}}
h1{{font-size:22px}}h2{{font-size:16px;margin-top:28px}}
table{{border-collapse:collapse;width:100%;font-size:14px}}
td,th{{border-bottom:1px solid #e1e0d9;padding:8px 10px;text-align:right}}
td:first-child,th:first-child{{text-align:left}}
.cta{{display:inline-block;background:#2a78d6;color:#fff;padding:10px 18px;border-radius:8px;text-decoration:none;margin:14px 0}}
.muted{{color:#898781;font-size:12px}}
svg{{max-width:380px;width:100%}}
ul{{padding-left:20px}}
</style>
</head>
<body>
<p class="muted"><a href="{SITE}/">商圏メーカー</a> › <a href="{SITE}/pages/eki/">駅一覧</a> › {name}駅</p>
<h1>{name}駅の人口（半径500m/1km/3km圏）</h1>
<p>{name}駅（{lines}）周辺の常住人口を2020年国勢調査の500mメッシュ統計から集計しました。
半径1km圏の人口は<strong>約{fmt(a1["pop"])}人・{fmt(a1["hh"])}世帯</strong>、平均年齢は{mean_age}、
65歳以上の比率は{senior_pct:.1f}%です。{work_line}{lead}</p>
<a class="cta" href="{tool}">地図で円を動かして詳しく見る →</a>
{feat_block}
<h2>半径別の商圏規模</h2>
<table>
<tr><th>範囲</th><th>常住人口</th><th>世帯数</th><th>平均年齢</th></tr>
{rows}
</table>
{shop_html}<h2>人口ピラミッド（半径1km・5歳階級）</h2>
{pyramid_svg(a1["bands"], a1["pop"])}
<p class="muted">左=男性・右=女性。2020年国勢調査は都心部で年齢不詳率が高く、内訳合計は総数に一致しない場合があります。</p>
{pax_block}
<h2>近くの駅</h2>
<ul>{near_links}</ul>
<div style="border:1px solid #e1e0d9;border-radius:10px;padding:14px 16px;margin:24px 0;background:#fff">
<p style="margin:0 0 6px"><strong>📋 {name}駅周辺での出店を検討中ですか？</strong></p>
<p style="margin:0 0 10px;font-size:14px">商圏メーカーをつくっている ChromaGrad AI が、この場所でどう客を集めるかを一緒に考えます。集客やマーケティング、お店で使うアプリのこともご相談ください。</p>
<a class="cta" style="margin:0" href="{consult_href(name + '駅')}">ChromaGrad AI に相談する →</a>
</div>
<p class="muted">出典: 総務省統計局「令和2年国勢調査」500mメッシュ（e-Stat 統計GIS）・国土数値情報 駅別乗降客数(S12)を加工して作成。
数値は常住（夜間）人口の概算です。<a href="https://github.com/ChromaGrad-AI-LLC/shoken-maker">オープンソース(MIT)</a> ・ {OPERATOR_JA}</p>
{ANALYTICS}
</body>
</html>"""


def render_en(st, slug: str, en_slug: str, aggs: dict, nearby_en: list,
              feats: list[str] | None = None, tsuffix: str = "",
              ambiguous: bool = False) -> str:
    name = en_name(en_slug)
    a1 = aggs[1000]
    senior = band_sum(a1["bands"], 13, 19)
    senior_pct = senior / a1["pop"] * 100 if a1["pop"] else 0
    pax_block = (f'<h2>{name} Station daily ridership</h2>\n'
                 f'<p>About <strong>{fmt(st["p"])} passengers</strong> use the station daily '
                 f'(FY2023, MLIT National Land Numerical Information).</p>' if st.get("p") else "")
    pax_desc = f' About {fmt(st["p"])} passengers use it daily.' if st.get("p") else ""
    mean_age = f'{a1["mean_age"]:.1f}' if a1["mean_age"] else "—"

    rows = "".join(
        f'<tr><td>{r/1000:g} km radius</td><td>{fmt(a["pop"])}</td><td>{fmt(a["hh"])}</td>'
        + (f'<td>{a["mean_age"]:.1f}</td></tr>' if a["mean_age"] else "<td>—</td></tr>")
        for r, a in aggs.items()
    )
    near_links = "".join(
        f'<li><a href="../{nslug}/">{en_name(nslug)} Station demographics</a> ({dist:.1f} km away)</li>'
        for nslug, dist in nearby_en
    )
    tool = f'{SITE}/?lat={st["la"]}&lng={st["lo"]}&r=1000'
    feats = feats or []
    feat_html = ("".join(f"<li>{x}</li>" for x in feats[1:])
                 if len(feats) > 1 else "")
    feat_block = (f'<h2>How this station compares nationwide</h2>\n<ul>{feat_html}</ul>'
                  if feat_html else "")
    lead = f" {feats[0]}" if feats else ""
    emp = a1.get("emp") or 0
    work_line = (f' About {fmt(emp)} people work within the same 1 km radius '
                 f'({emp / a1["pop"]:.2f}x the resident population).'
                 if emp and a1["pop"] else "")
    # 同名駅(Okubo・Kyobashi など)の区別。日本語面は路線名で分けるが、英語の読者に
    # 日本語の路線名を出しても手がかりにならないので、1km圏人口という読める量で分ける
    # 英語面の実クエリ(GSC 2026-08-09・28日)は駅でなく**地名の人口**を聞く形:
    # 「kokura population」「osaka population」「population of osaka」
    # 「how many people live in osaka」「what is the population of osaka japan」で計約36表示。
    # そこで見出しも「{地名} Population」の形に寄せる。
    # ただし本ページが答えるのは市域人口ではなく**駅から1km圏**なので、
    # 「within 1 km of the station」を必ず併記して、query に寄せても主張は誇張しない。
    # （人口数がタイトルに入るので、同名駅の重複タイトルも自然に解消される）
    if not a1["pop"]:
        # 1km圏人口0のページは実在しない(2026-08-09実測: 1995枚中0件)ので、ここは防御分岐。
        # それでも同名駅が来たときのために、3km圏の実数で区別する。
        far = (aggs.get(3000) or {}).get("pop") or 0
        dis = f" — {fmt(far)} residents within 3 km" if ambiguous and far else ""
        title = f"{name} Station Area Demographics{dis} — Population within 500m/1km/3km | Shoken Maker"
    else:
        head = f"{name} Population — {fmt(a1['pop'])} residents within 1 km of the station"
        title = f"{head}{tsuffix}" if tsuffix else f"{head} | Shoken Maker"
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<meta name="description" content="How many people live near {name}, Japan? About {fmt(a1['pop'])} residents in {fmt(a1['hh'])} households live within 1 km of {name} Station, average age {mean_age}.{pax_desc} Population within 500 m and 3 km plus a 5-year age pyramid, from the 2020 Census of Japan.">
<link rel="canonical" href="{SITE}/en/eki/{en_slug}/">
{hreflang(slug, en_slug)}
<style>
body{{font-family:system-ui,-apple-system,"Segoe UI",sans-serif;color:#0b0b0b;background:#fcfcfb;max-width:720px;margin:0 auto;padding:20px 16px;line-height:1.7}}
h1{{font-size:22px}}h2{{font-size:16px;margin-top:28px}}
table{{border-collapse:collapse;width:100%;font-size:14px}}
td,th{{border-bottom:1px solid #e1e0d9;padding:8px 10px;text-align:right}}
td:first-child,th:first-child{{text-align:left}}
.cta{{display:inline-block;background:#2a78d6;color:#fff;padding:10px 18px;border-radius:8px;text-decoration:none;margin:14px 0}}
.muted{{color:#898781;font-size:12px}}
svg{{max-width:380px;width:100%}}
ul{{padding-left:20px}}
</style>
</head>
<body>
<p class="muted"><a href="{SITE}/en/">Shoken Maker</a> › <a href="{SITE}/en/eki/">Stations</a> › {name} Station</p>
<h1>How many people live near {name}, Japan?</h1>
<p>Residential population around {name} Station, aggregated from the 500m grid of the
2020 Population Census of Japan.
Within a 1 km radius there are <strong>about {fmt(a1["pop"])} residents in {fmt(a1["hh"])} households</strong>,
the average age is {mean_age}, and {senior_pct:.1f}% of residents are 65 or older.{work_line}{lead}</p>
<a class="cta" href="{tool}">Explore on the interactive map →</a>
<p class="muted">The map tool's interface is in Japanese; the circle and numbers work without reading it.</p>
{feat_block}
<h2>Trade-area size by radius</h2>
<table>
<tr><th>Radius</th><th>Residents</th><th>Households</th><th>Avg. age</th></tr>
{rows}
</table>
<h2>Population pyramid (1 km radius, 5-year age bands)</h2>
{pyramid_svg(a1["bands"], a1["pop"], aria="Population pyramid")}
<p class="muted">Left = male, right = female. In central Tokyo/Osaka the census has a high rate of unknown ages, so band totals may not add up to the total population.</p>
{pax_block}
<h2>Nearby stations</h2>
<ul>{near_links}</ul>
<div style="border:1px solid #e1e0d9;border-radius:10px;padding:14px 16px;margin:24px 0;background:#fff">
<p style="margin:0 0 6px"><strong>📋 Planning to open a business near {name} Station?</strong></p>
<p style="margin:0 0 10px;font-size:14px">ChromaGrad AI, the company behind Shoken Maker, can help you work out how to attract customers at this location — local marketing, and apps for your shop. Write to us in English or Japanese.</p>
<a class="cta" style="margin:0" href="{consult_href_en(name + ' Station')}">Contact ChromaGrad AI →</a>
</div>
<p class="muted">Source: 2020 Population Census 500m grid (Statistics Bureau of Japan, e-Stat) and MLIT station ridership data (S12). Figures are approximate residential (nighttime) population. <a href="https://github.com/ChromaGrad-AI-LLC/shoken-maker">Open source (MIT)</a> · {OPERATOR_EN}</p>
{ANALYTICS}
</body>
</html>"""


# ランキング面(施策4 / docs/spec_index_yield_v0.md)。
# 駅ページ1枚は「その駅を知っている人」しか探さないが、ランキングは
# 「どの駅が◯◯か」という、駅名を知らない側の検索に答えられる＝別種の入口になる。
RANKINGS = [
    {"slug": "population", "key": "pop", "desc": True, "unit": "人", "en_unit": "",
     "h1": "駅の商圏人口ランキング（半径1km・常住人口）",
     "lead": "半径1km圏の常住人口が多い駅を、2020年国勢調査の500mメッシュから集計して並べました。",
     "col": "半径1km圏人口",
     "en_h1": "Japan Station Trade-Area Population Ranking (1 km radius)",
     "en_lead": "Stations ranked by residential population within a 1 km radius, "
                "aggregated from the 500m grid of the 2020 Census of Japan.",
     "en_col": "Residents within 1 km"},
    {"slug": "senior", "key": "senior_pct", "desc": True, "unit": "%", "en_unit": "%",
     "h1": "65歳以上の比率が高い駅ランキング（半径1km）",
     "lead": "半径1km圏の常住人口に占める65歳以上の比率が高い駅です。"
             "高齢層向けの商材・サービスの立地検討に使えます。",
     "col": "65歳以上の比率",
     "en_h1": "Japanese Stations with the Highest Share of Residents Aged 65+",
     "en_lead": "Stations ranked by the share of residents aged 65 or older "
                "within a 1 km radius.",
     "en_col": "Share aged 65+"},
    {"slug": "young", "key": "senior_pct", "desc": False, "unit": "%", "en_unit": "%",
     "h1": "65歳以上の比率が低い駅ランキング（半径1km）",
     "lead": "半径1km圏で65歳以上の比率が低い＝現役世代が集中している駅です。",
     "col": "65歳以上の比率",
     "en_h1": "Japanese Stations with the Lowest Share of Residents Aged 65+",
     "en_lead": "Stations where residents aged 65 or older make up the smallest share "
                "within a 1 km radius — a working-age concentration.",
     "en_col": "Share aged 65+"},
]
RANK_TOP = 100
RANK_STYLE = """body{font-family:system-ui,-apple-system,"Segoe UI",sans-serif;color:#0b0b0b;background:#fcfcfb;max-width:720px;margin:0 auto;padding:20px 16px;line-height:1.7}
h1{font-size:22px}h2{font-size:16px;margin-top:28px}
table{border-collapse:collapse;width:100%;font-size:14px}
td,th{border-bottom:1px solid #e1e0d9;padding:8px 10px;text-align:right}
td:first-child,th:first-child{text-align:left}
.muted{color:#898781;font-size:12px}
.cta{display:inline-block;background:#2a78d6;color:#fff;padding:10px 18px;border-radius:8px;text-decoration:none;margin:14px 0}"""


def rank_rows(spec: dict, records: dict, names: dict, top: int) -> list[tuple]:
    """順位表の行(順位, slug, 表示名, 値)を返す。値の同順は slug で安定化する。"""
    ordered = sorted(records.values(),
                     key=lambda r: (-r[spec["key"]] if spec["desc"] else r[spec["key"]],
                                    r["slug"]))
    return [(i + 1, r["slug"], names[r["slug"]], r[spec["key"]])
            for i, r in enumerate(ordered[:top])]


def fmt_val(v: float, unit: str) -> str:
    return f"{v:,.1f}{unit}" if unit == "%" else f"{fmt(int(v))}{unit}"


def render_ranking(spec: dict, rows: list[tuple], n_total: int) -> str:
    body = "".join(
        f'<tr><td>{i}</td><td><a href="../../eki/{quote(slug)}/">{name}駅</a></td>'
        f'<td>{fmt_val(v, spec["unit"])}</td></tr>'
        for i, slug, name, v in rows)
    return f"""<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{spec["h1"]} 上位{len(rows)}駅 | 商圏メーカー</title>
<meta name="description" content="{spec["lead"]}全国{n_total:,}駅を集計した上位{len(rows)}駅。2020年国勢調査500mメッシュによる無料の商圏データ。">
<link rel="canonical" href="{SITE}/pages/ranking/{spec["slug"]}/">
<style>
{RANK_STYLE}
</style>
</head>
<body>
<p class="muted"><a href="{SITE}/">商圏メーカー</a> › <a href="{SITE}/pages/eki/">駅一覧</a> › ランキング</p>
<h1>{spec["h1"]}</h1>
<p>{spec["lead"]}対象は乗降客数の多い全国{n_total:,}駅です。</p>
<a class="cta" href="{SITE}/">地図で任意の場所の商圏を見る →</a>
<table>
<tr><th>順位</th><th>駅</th><th>{spec["col"]}</th></tr>
{body}
</table>
<h2>ほかのランキング</h2>
<ul>{"".join(f'<li><a href="../{s["slug"]}/">{s["h1"]}</a></li>' for s in RANKINGS if s["slug"] != spec["slug"])}</ul>
<p class="muted">出典: 総務省統計局「令和2年国勢調査」500mメッシュ（e-Stat 統計GIS）・国土数値情報 駅別乗降客数(S12)を加工して作成。
数値は常住（夜間）人口の概算です。<a href="https://github.com/ChromaGrad-AI-LLC/shoken-maker">オープンソース(MIT)</a> ・ {OPERATOR_JA}</p>
{ANALYTICS}
</body>
</html>"""


def render_ranking_en(spec: dict, rows: list[tuple], n_total: int, en_of: dict) -> str:
    body = "".join(
        f'<tr><td>{i}</td><td><a href="../../eki/{en_of[slug]}/">{en_name(en_of[slug])} Station</a></td>'
        f'<td>{fmt_val(v, spec["en_unit"])}</td></tr>'
        for i, slug, _, v in rows if slug in en_of)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{spec["en_h1"]} — Top {len(rows)} | Shoken Maker</title>
<meta name="description" content="{spec["en_lead"]} Top {len(rows)} of {n_total:,} major stations. Free data from the 2020 Census of Japan.">
<link rel="canonical" href="{SITE}/en/ranking/{spec["slug"]}/">
<style>
{RANK_STYLE}
</style>
</head>
<body>
<p class="muted"><a href="{SITE}/en/">Shoken Maker</a> › <a href="{SITE}/en/eki/">Stations</a> › Rankings</p>
<h1>{spec["en_h1"]}</h1>
<p>{spec["en_lead"]} Covering the {n_total:,} busiest stations in Japan.</p>
<a class="cta" href="{SITE}/">Explore any location on the map →</a>
<table>
<tr><th>#</th><th>Station</th><th>{spec["en_col"]}</th></tr>
{body}
</table>
<h2>Other rankings</h2>
<ul>{"".join(f'<li><a href="../{s["slug"]}/">{s["en_h1"]}</a></li>' for s in RANKINGS if s["slug"] != spec["slug"])}</ul>
<p class="muted">Source: 2020 Population Census 500m grid (Statistics Bureau of Japan, e-Stat) and MLIT station ridership data (S12). Figures are approximate residential (nighttime) population. <a href="https://github.com/ChromaGrad-AI-LLC/shoken-maker">Open source (MIT)</a> · {OPERATOR_EN}</p>
{ANALYTICS}
</body>
</html>"""


def render_en_index(items: list[str]) -> str:
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Japan Station Area Demographics in English ({len(items):,} stations) | Shoken Maker</title>
<meta name="description" content="Trade-area population, households and age structure around {len(items):,} Japanese train stations, within 500m/1km/3km. Free data from the 2020 Census of Japan.">
<link rel="canonical" href="{SITE}/en/eki/">
<style>
body{{font-family:system-ui,-apple-system,"Segoe UI",sans-serif;color:#0b0b0b;background:#fcfcfb;max-width:900px;margin:0 auto;padding:20px 16px;line-height:1.7}}
ul{{list-style:none;padding:0;display:grid;grid-template-columns:repeat(auto-fill,minmax(180px,1fr));gap:2px;font-size:13.5px}}
.muted{{color:#898781;font-size:12px}}
</style>
</head>
<body>
<p class="muted"><a href="{SITE}/en/">Shoken Maker (English)</a> › Stations</p>
<h1>Japan Station Area Demographics ({len(items):,} stations, by ridership)</h1>
<p>Residential population, households and age structure around Japanese train stations,
from the 2020 Population Census 500m grid. Or draw your own circle on the
<a href="{SITE}/">interactive map</a> (interface in Japanese) — see the
<a href="{SITE}/en/">English overview</a> for what the data means.</p>
<h2>Browse by ranking</h2>
<ul style="display:block">{"".join(f'<li><a href="{SITE}/en/ranking/{s["slug"]}/">{s["en_h1"]}</a></li>' for s in RANKINGS)}</ul>
<h2>All stations</h2>
<ul>{"".join(items)}</ul>
<p class="muted">Source: 2020 Population Census 500m grid (Statistics Bureau of Japan, e-Stat) and MLIT station data (S12). <a href="https://github.com/ChromaGrad-AI-LLC/shoken-maker">Open source (MIT)</a> · {OPERATOR_EN}</p>
{ANALYTICS}
</body>
</html>"""


def render_en_landing(n_en: int, n_ja: int) -> str:
    """/en/ の英語ランディング。ここが404だと英語面に入口が無い(ツール本体のUIは日本語)。"""
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Shoken Maker — Free Trade-Area Population Data for Japan (2020 Census)</title>
<meta name="description" content="Free, no-signup trade-area analysis for Japan. Draw a circle on the map and get the population, households and age structure inside it, from the official 2020 Census 500m grid. Plus English demographic pages for {n_en:,} train stations.">
<link rel="canonical" href="{SITE}/en/">
<link rel="alternate" hreflang="ja" href="{SITE}/">
<link rel="alternate" hreflang="en" href="{SITE}/en/">
<link rel="alternate" hreflang="x-default" href="{SITE}/">
<style>
body{{font-family:system-ui,-apple-system,"Segoe UI",sans-serif;color:#0b0b0b;background:#fcfcfb;max-width:720px;margin:0 auto;padding:20px 16px;line-height:1.7}}
h1{{font-size:23px}}h2{{font-size:16px;margin-top:28px}}
table{{border-collapse:collapse;width:100%;font-size:14px}}
td,th{{border-bottom:1px solid #e1e0d9;padding:8px 10px;text-align:left}}
.cta{{display:inline-block;background:#2a78d6;color:#fff;padding:10px 18px;border-radius:8px;text-decoration:none;margin:14px 0}}
.muted{{color:#898781;font-size:12px}}
ul{{padding-left:20px}}
</style>
</head>
<body>
<h1>How many people live within 1&nbsp;km of any point in Japan?</h1>
<p>Shoken Maker is a free, no-signup tool that answers that. Draw a circle anywhere on a map of
Japan (radius 500&nbsp;m–3&nbsp;km) and it returns the <strong>residential population, number of
households, gender split and 5-year age structure</strong> inside the circle — computed from the
official <strong>2020 Population Census 500&nbsp;m grid</strong> published by the Statistics Bureau
of Japan (e-Stat).</p>
<a class="cta" href="{SITE}/">Open the map tool →</a>
<p class="muted">The tool's interface is in Japanese, but the circle and the numbers work without
reading it: click the map, drag the radius slider, read the table.</p>
<h2>Station demographics in English</h2>
<p>Pre-computed pages for <strong>{n_en:,} train stations</strong>, each with population and age
structure at 500&nbsp;m / 1&nbsp;km / 3&nbsp;km, a population pyramid and nearby stations.</p>
<ul>
<li><a href="{SITE}/en/eki/">Browse all {n_en:,} stations (English)</a></li>
<li><a href="{SITE}/en/eki/shinjuku/">Shinjuku</a> ·
    <a href="{SITE}/en/eki/shibuya/">Shibuya</a> ·
    <a href="{SITE}/en/eki/umeda/">Umeda</a> ·
    <a href="{SITE}/en/eki/hakata/">Hakata</a> ·
    <a href="{SITE}/en/eki/sapporo/">Sapporo</a></li>
<li><a href="{SITE}/pages/eki/">Japanese station index ({n_ja:,} stations)</a></li>
</ul>
<h2>What the data is — and is not</h2>
<table>
<tr><th>Figure</th><th>Meaning</th></tr>
<tr><td>Population</td><td>Residential (nighttime) population — where people <em>live</em>, not daytime/worker population</td></tr>
<tr><td>Households</td><td>Census households whose dwelling falls in the grid cells inside the circle</td></tr>
<tr><td>Average age</td><td>From 5-year bands; central Tokyo/Osaka has a high share of unreported ages, so bands may not sum to the total</td></tr>
<tr><td>Vintage</td><td>2020 Census (the most recent confirmed figures; the next census is 2025)</td></tr>
</table>
<p>Each 500&nbsp;m cell counts by the share of its area inside the circle, and that share is weighted by
where people live inside the cell (2020 Census 250&nbsp;m grid), so parks, rail yards and rivers at the
edge of the circle are not counted as homes.</p>
<h2>Why use census grid data instead of a population API</h2>
<p>Japanese census figures are the ones banks and landlords accept in loan applications and
store-opening plans. The 500&nbsp;m grid is the finest official geography published for the whole
country, and it is free to redistribute with attribution — which is why this site can be free and
open source.</p>
<div style="border:1px solid #e1e0d9;border-radius:10px;padding:14px 16px;margin:24px 0;background:#fff">
<p style="margin:0 0 6px"><strong>📋 Opening a business in Japan?</strong></p>
<p style="margin:0 0 10px;font-size:14px">ChromaGrad AI, the company behind Shoken Maker, can help
you work out how to attract customers at the location you're considering — local marketing, and
apps for your shop. Write to us in English or Japanese.</p>
<a class="cta" style="margin:0" href="{consult_href_en('English site')}">Contact ChromaGrad AI →</a>
</div>
<p class="muted">Source: 2020 Population Census 500m grid (Statistics Bureau of Japan, e-Stat) and
MLIT National Land Numerical Information S12 (station locations &amp; ridership). Processed and
published by Shoken Maker. <a href="https://github.com/ChromaGrad-AI-LLC/shoken-maker">Open source (MIT)</a> · {OPERATOR_EN} ·
<a href="{SITE}/llms.txt">llms.txt</a></p>
{ANALYTICS}
</body>
</html>"""


def stamp_lastmod(hashes: dict[str, str], build_date: str) -> dict[str, str]:
    """url→lastmod。本文ハッシュが前回と同じURLは前回の日付を保つ(=lastmodを嘘にしない)。"""
    prev = json.loads(MANIFEST.read_text()) if MANIFEST.exists() else {}
    cur = {url: {"h": h, "d": (prev[url]["d"] if url in prev and prev[url].get("h") == h
                               else build_date)}
           for url, h in hashes.items()}
    MANIFEST.write_text(json.dumps(cur, ensure_ascii=False, sort_keys=True, indent=0) + "\n")
    # 「今日の日付が付いた数」と「前回ビルドから実際にハッシュが変わった数」は別物。
    # 同じ日に2回ビルドすると前者は前回分を含んだままになり、--changed が
    # 変わっていないURLまで再通知してしまう(実際に踏んだ)。両方を出して取り違えを防ぐ
    dated = sum(1 for v in cur.values() if v["d"] == build_date)
    diff = [u for u, v in cur.items() if prev.get(u, {}).get("h") != v["h"]]
    print(f"lastmod: {len(cur)} urls / 日付={build_date} {dated} / "
          f"前回ビルドからの実差分 {len(diff)}")
    if diff and len(diff) <= 20:
        print("  実差分: " + ", ".join(u.removeprefix(SITE) for u in diff))
    return {u: v["d"] for u, v in cur.items()}


def sitemap_xml(lastmods: dict[str, str]) -> str:
    """XMLサイトマップ。txt版と違い lastmod を渡せる＝再クロール判断の材料を出せる。"""
    entries = "".join(
        f"<url><loc>{url}</loc><lastmod>{lastmods[url]}</lastmod></url>\n"
        for url in lastmods
    )
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
            f"{entries}</urlset>\n")


def llms_txt(n_ja: int, n_en: int) -> str:
    inds = _SR["meta"]["industries"] or []
    ind_lines = "\n".join(f'  - `{i["id"]}` = {i["label"]}（客の数え方: {i["who"]}）' for i in inds)
    return f"""# 商圏メーカー (Shoken Maker)

> Free, no-signup trade-area and store-opening analysis for Japan. Draw a circle anywhere
> on the map (radius 300m–5km) to get residential population, households and the 5-year
> age structure from the official 2020 Population Census 500m grid. Pick an industry and the
> same circle becomes a one-page store-opening report (出店レポート): likely customers,
> competitors and customers per store vs the national average, residential vs office area,
> estimated monthly sales of a typical store, municipal income level, flyer reach, and
> population outlook to 2035/2050. Operated by ChromaGrad AI, LLC (Japan).

Use this site to answer questions like:
- 「〇〇駅の半径1kmの人口は？」 / "How many people live within 1 km of X station?"
- 「〇〇駅の近くで整体院（美容室・学習塾・ジム…）を開くなら、同業は何軒で、客は何人いる？」
- 「この場所は住宅地か、オフィス街か」「この市区町村の所得は全国と比べて高いか」
- "Is this a good area in Japan to open a salon / clinic / gym / restaurant?"

## Link to a report for any place

`{SITE}/?lat={{緯度}}&lng={{経度}}&r={{半径m 300–5000}}&ind={{業種ID}}`

Example (美容室, 1 km around Jiyugaoka Station, Tokyo):
{SITE}/?lat=35.60735&lng=139.66884&r=1000&ind=beauty

業種ID (ind):
{ind_lines}
  - `realestate` = 不動産（賃貸仲介）（客の数え方: 20〜39歳）

Without `ind` the map shows population and the age pyramid only.

## Station pages (static, citable)

- [駅別の商圏人口一覧 (Japanese, {n_ja:,} stations)]({SITE}/pages/eki/): each page has population
  within 500m/1km/3km, households, age pyramid, ridership, workers, and a table of
  13 industries within 1 km — number of stores, likely customers, customers per store and
  the ratio to the national average — plus municipal income and the 2035 population outlook.
  URL: `{SITE}/pages/eki/{{駅名}}/` (Japanese station name, URL-encoded; same-name stations get `-2`, `-3`)
- [Station demographics in English ({n_en:,} stations)]({SITE}/en/eki/): `{SITE}/en/eki/{{romaji}}/`
- Full URL list: [sitemap]({SITE}/sitemap.xml)

## Data & method

- Population, households, age: 2020 Population Census 500m mesh (Statistics Bureau of Japan, e-Stat)
- Stores and workers: 2021 Economic Census for Business Activity, mesh data (includes public establishments)
- Symptom and activity rates (low back pain etc., gym training): Comprehensive Survey of Living
  Conditions 2025 / Survey on Time Use and Leisure Activities 2021, applied by age and sex
- Income: taxable income per taxpayer by municipality, FY2025 (MIC); national average 3,874,963 yen
- Population outlook: IPSS regional projections (2023)
- Stations and ridership: MLIT National Land Numerical Information S12
- Population figures are residential (nighttime); circles are approximated on the 500m grid.
  Customer counts apply national rates to local age/sex structure, so they are estimates.
  Sales estimates are uncalibrated ranges. Income and outlook are municipality-level values.
- [Open source, MIT](https://github.com/ChromaGrad-AI-LLC/shoken-maker)

## Operator and contact

- ChromaGrad AI, LLC — https://chromagradai.com/
- Store-opening marketing support and apps for shops: info@chromagradai.com
"""


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sample", action="store_true")
    ap.add_argument("--top", type=int, default=0)
    ap.add_argument("--date", default=datetime.date.today().isoformat(),
                    help="lastmodに打つビルド日(既定=今日)")
    args = ap.parse_args()
    hashes: dict[str, str] = {}

    def emit(path: Path, url: str, html: str) -> None:
        """HTMLを書き、sitemapのlastmod判定用に本文ハッシュを覚える。"""
        path.write_text(html)
        hashes[url] = hashlib.sha1(html.encode()).hexdigest()[:12]

    stations = json.loads((DATA / "stations.json").read_text())
    n = 5 if args.sample else (args.top or 2000)
    targets = [s for s in stations if s.get("p")][:n]

    # slug割当(全駅対象・乗降客数順で衝突に-2,-3…)
    slugs: dict[int, str] = {}
    used: dict[str, int] = {}
    for i, s in enumerate(stations):
        k = used.get(s["n"], 0) + 1
        used[s["n"]] = k
        slugs[i] = s["n"] if k == 1 else f'{s["n"]}-{k}'
    idx = {id(s): i for i, s in enumerate(stations)}

    OUT.mkdir(parents=True, exist_ok=True)
    urls = []
    index_items = []
    en_pages = []

    # パス1: 全駅の集計だけ先に済ませる。特徴文は順位・中央値からの乖離＝コーパス全体の
    # 統計から作るので、1駅ずつ描きながらでは書けない(docs/spec_index_yield_v0.md)
    built = []
    for i, s in enumerate(targets):
        slug = slugs[idx[id(s)]]
        aggs = {r: aggregate(s["la"], s["lo"], r) for r in RADII}
        if aggs[1000]["pop"] == 0:
            continue
        # 従業者数は本文が見出しに使う半径1kmだけ集計する(全半径だと生成が倍近く遅くなる)
        aggs[1000]["emp"] = aggregate_emp(s["la"], s["lo"], 1000)
        built.append((s, slug, aggs))
        if (i + 1) % 200 == 0:
            print(f"{i + 1}/{len(targets)} aggregated")

    a1s = {slug: aggs[1000] for _, slug, aggs in built}
    records = {
        slug: {"slug": slug, "pop": a["pop"], "hh": a["hh"],
               "mean_age": a["mean_age"] or 0.0,
               "senior_pct": band_sum(a["bands"], 13, 19) / a["pop"] * 100 if a["pop"] else 0.0,
               "emp": a.get("emp", 0)}
        for slug, a in a1s.items()
    }
    stats = corpus_stats(list(records.values()))
    n_plain = 0

    # パス2: 特徴文を載せて描く
    for i, (s, slug, aggs) in enumerate(built):
        near = sorted(
            ((t, slugs[idx[id(t)]],
              math.hypot((t["lo"] - s["lo"]) * 111320 * math.cos(math.radians(s["la"])),
                         (t["la"] - s["la"]) * 110946) / 1000)
             for t in targets if t is not s),
            key=lambda x: x[2],
        )[:5]
        rec = records[slug]
        near_recs = [records[nslug] for _, nslug, _ in near if nslug in records]
        feats = features_ja(rec, stats, near_recs)
        if not is_distinctive(feats):
            n_plain += 1
        d = OUT / slug
        d.mkdir(parents=True, exist_ok=True)
        en_slug = EN_SLUGS.get(slug)
        emit(d / "index.html", f"{SITE}/pages/eki/{quote(slug)}/",
             render(s, slug, aggs, near, en_slug, feats, title_suffix_ja(rec, stats),
                    used.get(s["n"], 0) > 1))
        if en_slug:
            en_pages.append((s, slug, en_slug, aggs, near_recs))
        urls.append(f"{SITE}/pages/eki/{slug}/")
        index_items.append(f'<li><a href="{slug}/">{s["n"]}駅</a></li>')
        if (i + 1) % 200 == 0:
            print(f"{i + 1}/{len(targets)} generated")

    # 実験01b: 英語面(日本語ページと同じ駅集合＝日英対称)。近隣リンクは英語ページ同士で張る
    EN_OUT.mkdir(parents=True, exist_ok=True)
    en_index_items = []
    urls_en = []
    # 英語面の同名判定は表示名で行う。日本語名が違っても英語表記が衝突することがある
    # (札幌/さっぽろ→Sapporo、王子/王子-2→Oji)ので、日本語名の重複だけでは取りこぼす
    en_dup = {}
    for _, _, en_slug, _, _ in en_pages:
        k = en_name(en_slug)
        en_dup[k] = en_dup.get(k, 0) + 1
    for s, slug, en_slug, aggs, near_recs in en_pages:
        near_en = sorted(
            ((t_en, math.hypot((t["lo"] - s["lo"]) * 111320 * math.cos(math.radians(s["la"])),
                               (t["la"] - s["la"]) * 110946) / 1000)
             for t, _, t_en, _, _ in en_pages if t is not s),
            key=lambda x: x[1])[:5]
        d = EN_OUT / en_slug
        d.mkdir(parents=True, exist_ok=True)
        rec = records[slug]
        emit(d / "index.html", f"{SITE}/en/eki/{en_slug}/",
             render_en(s, slug, en_slug, aggs, near_en,
                       features_en(rec, stats, near_recs), title_suffix_en(rec, stats),
                       en_dup.get(en_name(en_slug), 0) > 1))
        urls_en.append(f"{SITE}/en/eki/{en_slug}/")
        en_index_items.append(f'<li><a href="{en_slug}/">{en_name(en_slug)} Station</a></li>')
    emit(EN_OUT / "index.html", f"{SITE}/en/eki/", render_en_index(en_index_items))

    # 施策4: ランキング面。駅名を知らない側の検索(「駅 人口 ランキング」等)の入口になる。
    # 日英とも作るのは、実験01bが日英の索引率の比較なので面の非対称を作らないため
    names = {slug: s["n"] for s, slug, _ in built}
    en_of = {slug: en_slug for _, slug, en_slug, _, _ in en_pages}
    rank_dir = ROOT / "web" / "pages" / "ranking"
    rank_dir_en = ROOT / "web" / "en" / "ranking"
    # urls/urls_en とは別に持つ。あちらは駅ページ専用の数(llms.txt・一覧の件数表示)であり、
    # sitemapを組むときに /pages/eki/ 前提のslug加工を通すため、混ぜるとURLが壊れる
    urls_rank, urls_rank_en = [], []
    for spec in RANKINGS:
        rows = rank_rows(spec, records, names, RANK_TOP)
        d = rank_dir / spec["slug"]
        d.mkdir(parents=True, exist_ok=True)
        emit(d / "index.html", f"{SITE}/pages/ranking/{spec['slug']}/",
             render_ranking(spec, rows, len(records)))
        urls_rank.append(f"{SITE}/pages/ranking/{spec['slug']}/")
        d_en = rank_dir_en / spec["slug"]
        d_en.mkdir(parents=True, exist_ok=True)
        emit(d_en / "index.html", f"{SITE}/en/ranking/{spec['slug']}/",
             render_ranking_en(spec, rows, len(records), en_of))
        urls_rank_en.append(f"{SITE}/en/ranking/{spec['slug']}/")
    # /en/ の入口(これが無いと英語面はハブしかなく、ツール本体の説明が英語で読めない)
    (ROOT / "web" / "en").mkdir(parents=True, exist_ok=True)
    emit(ROOT / "web" / "en" / "index.html", f"{SITE}/en/",
         render_en_landing(len(urls_en), len(urls)))
    (ROOT / "web" / "llms.txt").write_text(llms_txt(len(urls), len(urls_en)))
    # トップは手書きページなので、本文ハッシュだけ台帳に載せる(lastmodの対象にする)
    top_html = (ROOT / "web" / "index.html").read_text()
    hashes[f"{SITE}/"] = hashlib.sha1(top_html.encode()).hexdigest()[:12]
    emit(OUT / "index.html", f"{SITE}/pages/eki/", f"""<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>駅別の商圏人口データ一覧（乗降客数順） | 商圏メーカー</title>
<meta name="description" content="全国{len(urls)}駅の商圏人口・年齢構成データ。半径500m/1km/3kmの常住人口と人口ピラミッドを2020年国勢調査から集計。">
<link rel="canonical" href="{SITE}/pages/eki/">
<style>
body{{font-family:system-ui,-apple-system,"Segoe UI",sans-serif;color:#0b0b0b;background:#fcfcfb;max-width:900px;margin:0 auto;padding:20px 16px;line-height:1.7}}
ul{{list-style:none;padding:0;display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:2px;font-size:13.5px}}
.muted{{color:#898781;font-size:12px}}
</style>
</head>
<body>
<p class="muted"><a href="{SITE}/">商圏メーカー</a> › 駅一覧</p>
<h1>駅別の商圏人口データ（乗降客数順）</h1>
<p>地図で自由に円を描いて調べるには<a href="{SITE}/">商圏メーカー本体</a>へ。</p>
<h2>ランキングから探す</h2>
<ul style="display:block">{"".join(f'<li><a href="{SITE}/pages/ranking/{s["slug"]}/">{s["h1"]}</a></li>' for s in RANKINGS)}</ul>
<ul>{"".join(index_items)}</ul>
<p class="muted">出典: 総務省統計局「令和2年国勢調査」500mメッシュ（e-Stat 統計GIS）・国土数値情報 駅別乗降客数(S12)を加工して作成。</p>
{ANALYTICS}
</body>
</html>""")
    # sitemap: 日本語slugは%エンコード(仕様準拠)。ルート直下とeki/配下の両方に置く
    # (GSCにはルート版を登録。eki/版は旧登録・robots互換のため残す)
    encoded = [f"{SITE}/", f"{SITE}/en/", f"{SITE}/pages/eki/"]
    encoded += [f"{SITE}/pages/eki/{quote(slug)}/" for slug in
                (u.removeprefix(f"{SITE}/pages/eki/").rstrip("/") for u in urls)]
    encoded += urls_rank
    encoded += [f"{SITE}/en/eki/"] + urls_en + urls_rank_en
    if args.sample:
        # 5駅だけのsitemap/lastmod台帳を書くと本番の索引情報を壊すので、レビュー時は触らない
        print(f"sample: sitemap/robots/lastmodは更新しない({len(encoded)} urls)")
    else:
        sitemap_body = "\n".join(encoded) + "\n"
        (OUT / "sitemap.txt").write_text(sitemap_body)
        (ROOT / "web" / "sitemap.txt").write_text(sitemap_body)
        # XML版: lastmod付き。txt版は既にGSCへ送信済みなので消さず両方置く
        lastmods = stamp_lastmod({u: hashes[u] for u in encoded}, args.date)
        (ROOT / "web" / "sitemap.xml").write_text(sitemap_xml(lastmods))
        (ROOT / "web" / "robots.txt").write_text(
            "User-agent: *\nAllow: /\n\n"
            f"Sitemap: {SITE}/sitemap.xml\nSitemap: {SITE}/sitemap.txt\n")
    print(f"done: {len(urls)} ja pages -> {OUT}, {len(urls_en)} en pages -> {EN_OUT}, "
          f"sitemap {len(encoded)} urls")
    # 順位文しか立たなかった駅の数。docs/spec_index_yield_v0.md の足切り候補はここ
    print(f"distinctive: {len(urls) - n_plain}/{len(urls)} "
          f"(順位文のみ={n_plain})")
    if not args.sample:
        # publish-and-ping: デプロイ後に本文が変わったURLだけIndexNowへ通知する
        print("next: cd web && vercel --prod --yes && "
              "python3 scripts/indexnow.py --changed")


if __name__ == "__main__":
    main()
