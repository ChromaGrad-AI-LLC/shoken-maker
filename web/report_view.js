// v2 出店レポートの組み立てと描画。計算は report.js / estimate.js / posting.js の純関数に任せ、
// ここはデータの取得（遅延・キャッシュ）とHTMLの組み立てだけを持つ。
import { meshCentroid, meshCentroid1k, primaryMeshesInBBox, circleBBox, aggregateCircle, distanceDecay } from "./mesh.js";
import {
  aggregateVec, demandCount, extraCounts, competition, similarBin, landInCircle, stationsNear, townType, muniRow, income, future, futureCircle,
  readCompetition, readTown, readGap, readFuture, approx,
} from "./report.js";
import { diagnose, BASIS_LABEL, PROVISIONAL as PROV } from "./estimate.js";
import { plan, DEFAULTS, INDUSTRIES as POSTING } from "./posting.js";

const D2 = "data2";
const cache = new Map();

async function json(url) {
  if (cache.has(url)) return cache.get(url);
  const p = fetch(url).then((r) => (r.ok ? r.json() : null)).catch(() => null);
  cache.set(url, p);
  return p;
}

let shared = null;
export async function loadShared() {
  if (shared) return shared;
  const [manifest, units, national, rates, muni, bins, pref, land, stations] = await Promise.all([
    json(`${D2}/manifest.json`), json(`${D2}/units.json`), json(`${D2}/national.json`),
    json(`${D2}/rates.json`), json(`${D2}/muni.json`), json(`${D2}/bins.json`), json(`${D2}/pref.json`),
    json(`${D2}/landprice.json`), json(`${D2}/stations2.json`),
  ]);
  shared = { manifest, units, national, rates, muni, bins, pref, land, stations };
  return shared;
}

async function cellsFor(path, code1, manifest) {
  if (manifest && !manifest.meshes.includes(code1)) return [];
  const rows = await json(`${D2}/${path}/${code1}.json`);
  if (!rows) return [];
  return rows.map((r) => {
    const [la, lo] = meshCentroid(r[0]);
    return { la, lo, v: r.slice(1) };
  });
}

/** 円内の 全産業従業者数 と、業種の 事業所数・従業者数 */
export async function supplyAt(center, r, lifespanId, manifest, decay = null) {
  const [a, b, c, d] = circleBBox(center.lat, center.lng, r);
  const codes = primaryMeshesInBBox(a, b, c, d);
  const base = (await Promise.all(codes.map((k) => cellsFor("base", k, manifest)))).flat();
  // base 行 = [pop, hh, allEst, allEmp]
  const [, , , allEmp] = aggregateVec(base, center.lat, center.lng, r, 4, decay);
  let est = null, emp = null;
  if (lifespanId) {
    const ind = (await Promise.all(codes.map((k) => cellsFor(`ind/${lifespanId}`, k, manifest)))).flat();
    [est, emp] = aggregateVec(ind, center.lat, center.lng, r, 2, decay).map(decay ? (x) => x : Math.round);
  }
  return { allEmp: Math.round(allEmp), est, emp };
}

/** 円に掛かる1kmメッシュの将来人口 */
async function futureCells(center, r) {
  const [a, b, c, d] = circleBBox(center.lat, center.lng, r + 500);
  const codes = primaryMeshesInBBox(a, b, c, d);
  const rows = (await Promise.all(codes.map((k) => json(`${D2}/future/${k}.json`)))).flat().filter(Boolean);
  return rows.map((x) => { const [la, lo] = meshCentroid1k(x[0]); return { la, lo, v: x.slice(1) }; });
}

const geoCache = new Map();
export async function whereIs(center) {
  const key = `${center.lat.toFixed(4)},${center.lng.toFixed(4)}`;
  if (geoCache.has(key)) return geoCache.get(key);
  // 逆ジオコーダは同じ地点でも空の {} を返すことがあるので、間をおいて3回まで取り直す
  const p = (async () => {
    for (let i = 0; i < 3; i++) {
      try {
        const j = await (await fetch(`https://mreversegeocoder.gsi.go.jp/reverse-geocoder/LonLatToAddress?lat=${center.lat}&lon=${center.lng}`)).json();
        if (j.results?.muniCd) return { muniCd: String(j.results.muniCd).padStart(5, "0"), town: j.results.lv01Nm ?? "" };
      } catch { /* 取り直す */ }
      await new Promise((r) => setTimeout(r, 1200));
    }
    return null;
  })();
  geoCache.set(key, p);
  return p;
}

// ---- 表記 ----
const fmt = (n) => Math.round(n).toLocaleString("ja-JP");
const man = (yen) => `${(Math.round(yen / 1000) / 10).toLocaleString("ja-JP")}万円`;
const times = (x) => `${x.toFixed(2)}倍`;
const badge = (basis) => (basis ? `<span class="basis basis-${basis}">${BASIS_LABEL[basis]}</span>` : "");
const span = (lo, hi) => (Math.round(lo) === Math.round(hi) ? `約${fmt(lo)}` : `${fmt(lo)}〜${fmt(hi)}`);
const pctSpan = (lo, hi) => (lo === hi ? `${lo}%前後` : `${lo}〜${hi}%`);
/** 65歳以上の割合: 「2020年 23% → 2050年 33%（全国 29% → 37%）」。2050 が無ければ 2020 だけ */
function oldCell(fut, nat) {
  const p = (x) => `${Math.round(x * 100)}%`;
  const n20 = nat?.old65_2020, n50 = nat?.old65_2050;
  if (fut.old2050 == null) return `2020年 ${p(fut.old2020)}${n20 != null ? `（全国 ${Math.round(n20)}%）` : ""}`;
  return `2020年 ${p(fut.old2020)} → 2050年 ${p(fut.old2050)}${n20 != null && n50 != null ? `（全国 ${Math.round(n20)}% → ${Math.round(n50)}%）` : ""}`;
}

const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

function section(no, title, body, reading) {
  return `<section class="rp-sec">
    <h3><span class="rp-no">${no}</span>${title}</h3>
    ${body}
    ${reading ? `<p class="rp-read">→ ${reading}</p>` : ""}
  </section>`;
}

/**
 * レポート全体を組み立てる。
 * agg = 商圏メーカーの円内集計 { pop, hh, bands, ... }
 */
export async function buildReport({ center, r, ind, agg, cells, past }) {
  const S = await loadShared();
  const decay = ind.reach && cells ? distanceDecay(ind.reach) : null;
  const [sup, geo, supW] = await Promise.all([
    supplyAt(center, r, ind.lifespan, S.manifest), whereIs(center),
    decay ? supplyAt(center, r, ind.lifespan, S.manifest, decay) : null,
  ]);
  const nat = S.national;
  const natAllEmp = nat.daytimePop - nat.pop;

  // 都道府県の補正（客の率・1人あたり売上）。逆ジオコーダが失敗したら全国値のまま
  const pc = geo?.muniCd?.slice(0, 2);
  const pf = (tab, key) => (pc && S.pref?.[tab]?.[key]?.[pc]) || 1;
  const rateFactor = ind.demand.kind === "rate" ? pf("rate", ind.demand.key) : 1;
  const dem = demandCount(agg, ind, { allEmp: sup.allEmp, rates: S.rates, rateFactor });
  const extras = extraCounts(agg, ind, S.rates, Object.fromEntries((ind.extra || []).map((e) => [e.key, pf("rate", e.key)])));
  const natDem = demandCount({ pop: nat.pop, hh: nat.hh, bands: nat.bands }, ind, { allEmp: natAllEmp, rates: S.rates });
  const unit0 = ind.lifespan ? S.units?.industries?.[ind.lifespan] : null;
  const salesFactor = ind.lifespan ? pf("sales", ind.lifespan) : 1;
  // 支出の側も同じ比で寄せる（売上だけ寄せると、県の物価の差が「食い合い」に見えてしまう）
  const unit = unit0 && { ...unit0, salesPerEmployee: unit0.salesPerEmployee * salesFactor, spendPerYen: unit0.spendPerYen * salesFactor };
  const comp = ind.lifespan ? competition(dem.n, sup.est, natDem.n, nat.industries[ind.lifespan].est) : null;
  // 近さで重みづけした客の数と、1軒あたり（同業も同じ重みで数える）
  const wagg = decay ? aggregateCircle(cells, center.lat, center.lng, r, decay) : null;
  const demW = wagg ? demandCount(wagg, ind, { allEmp: supW.allEmp, rates: S.rates, rateFactor }) : null;
  // 似た密度の街の平均と比べる（全国平均は都心で常に「多い」、郊外で常に「少ない」に寄るため）
  const sim = similarBin(S.bins, agg.pop, sup.allEmp, r);
  const simDem = sim ? demandCount({ pop: sim.pop, hh: sim.hh, bands: sim.bands }, ind, { allEmp: sim.allEmp, rates: S.rates }) : null;
  const compSim = comp && sim && sim.est[ind.lifespan] > 0 ? competition(dem.n, sup.est, simDem.n, sim.est[ind.lifespan]) : null;
  const town = townType(agg.pop, sup.allEmp, nat.pop, natAllEmp);
  const diag = unit && sup.est > 0
    ? diagnose({ pop: agg.pop, hh: agg.hh, daytimePop: agg.pop + sup.allEmp, est: sup.est, emp: sup.emp }, unit)
    : null;
  const post = ind.posting ? POSTING.find((p) => p.id === ind.posting) : null;
  const pl = plan({
    households: agg.hh, coverage: DEFAULTS.coverage, spare: DEFAULTS.spare,
    unitPrint: DEFAULTS.unitPrint, unitDeliver: DEFAULTS.unitDeliver,
    rateLo: post ? post.lo : 0, rateHi: post ? post.hi : 0,
  });
  const mrow = geo ? muniRow(S.muni, geo.muniCd) : null;
  const inc = income(mrow, S.muni?.national);
  const fut = futureCircle(await futureCells(center, r), center.lat, center.lng, r, agg.base2020 || agg) || future(mrow);

  const place = mrow ? `${mrow.pref}${mrow.name}${geo.town ? " " + geo.town : ""}` : `${center.lat.toFixed(4)}, ${center.lng.toFixed(4)}`;
  const km = (r / 1000).toFixed(1);
  const today = new Date().toLocaleDateString("ja-JP");

  // ---- 要点（いちばん上の1行） ----
  let head = `半径${km}kmに<b>${esc(dem.who)}</b>が<b>およそ${approx(dem.n)}人</b>`;
  if (comp && comp.est > 0) head += `、${esc(ind.short)}は<b>${fmt(comp.est)}軒</b>（1軒あたり約${approx(comp.perStore)}人・${compSim ? `似た街の平均の${times(compSim.index)}` : `全国平均の${times(comp.index)}`}）`;
  head += "。";

  const secs = [];
  let no = 1;

  // 1 客は何人いるか
  secs.push(section(no++, "客になりそうな人は何人いるか",
    `<div class="rp-big">${approx(dem.n)}<span class="unit">人</span> ${badge(dem.basis)}</div>
     <p class="rp-sub">${esc(dem.who)}／圏内人口 ${fmt(agg.pop)}人・${fmt(agg.hh)}世帯</p>
     ${extras.length ? `<p class="rp-sub">あわせて: ${extras.map((e) => `${esc(e.who)}を自覚 約${approx(e.n)}人`).join("／")}（同じ人が重なる）</p>` : ""}
     ${demW ? `<p class="rp-sub">近さで重みづけすると 約${approx(demW.n)}人 ${badge(PROV)}（中心から${fmt(ind.reach)}mの人は、すぐそばの人の半分しか来ないとして数えた）</p>` : ""}
     <p class="rp-how">${esc(dem.how)}</p>`,
    ind.note || ""));

  // 2 誰と取り合うか
  if (comp) {
    const body = comp.est > 0
      ? `<table class="rp-tbl">
          <tr><th>円の中の${esc(ind.short)}</th><td>${fmt(comp.est)}軒</td></tr>
          <tr><th>1軒あたりの${esc(dem.who)}</th><td>約${approx(comp.perStore)}人</td></tr>
          ${compSim ? `<tr><th>似た街の平均</th><td>約${approx(compSim.natPerStore)}人（この場所は${times(compSim.index)}）</td></tr>` : ""}
          <tr><th>全国平均</th><td>約${approx(comp.natPerStore)}人（この場所は${times(comp.index)}）</td></tr>
          ${demW && supW.est > 0 ? `<tr><th>近さで重みづけした1軒あたり</th><td>約${approx(demW.n / supW.est)}人 ${badge(PROV)}</td></tr>` : ""}
        </table><p class="rp-how">経済センサス（2021年）の事業所数。1倍未満＝店が多い。${sim ? `似た街＝住む人と働く人が1km²あたり${fmt(sim.lo)}${sim.hi ? `〜${fmt(sim.hi)}人` : "人以上"}の地域の合計（この円は${fmt(sim.density)}人）。` : ""}</p>`
      : `<p>円の中に${esc(ind.short)}の事業所は記録されていない（経済センサス 2021年）。</p>`;
    secs.push(section(no++, "誰と取り合うか", body, readCompetition(compSim || comp, ind, !!compSim)));
  }

  // 3 住宅地か勤め先か
  if (town) {
    secs.push(section(no++, "住宅地か、勤め先の街か",
      `<table class="rp-tbl">
        <tr><th>住む人</th><td>${fmt(agg.pop)}人</td></tr>
        <tr><th>働く人</th><td>${fmt(sup.allEmp)}人</td></tr>
        <tr><th>（住む人＋働く人）÷住む人</th><td>${town.ratio.toFixed(2)}（全国 ${town.natRatio.toFixed(2)}）</td></tr>
      </table>`,
      readTown(town)));
  }

  // 4 売上の見込み
  if (diag && diag.range) {
    secs.push(section(no++, "売上はどれくらいか",
      `<div class="rp-big">${man(diag.range.lowMonthly)}〜${man(diag.range.highMonthly)}<span class="unit">／月</span></div>
       <p class="rp-sub">同業の平均的な規模の店（従業者 ${diag.supply.avgSize.toFixed(1)}人）の月商。中心 ${man(diag.range.centerMonthly)} ${badge(diag.range.centerBasis)}／幅 ${badge(diag.range.basis)}</p>
       <p class="rp-how">円の中の同業の従業者数 × ${salesFactor !== 1 ? `この都道府県の従業者1人あたり売上（全国の${salesFactor.toFixed(2)}倍）` : "全国の従業者1人あたり売上"}（経済センサス）。特定の店の売上ではない。</p>`,
      readGap(diag.gap)));
  }

  // 5 いくら使える街か
  if (inc) {
    secs.push(section(no++, "いくら使える街か",
      `<table class="rp-tbl">
        <tr><th>${esc(inc.from)}の1人あたり課税対象所得</th><td>${man(inc.per)}</td></tr>
        <tr><th>全国</th><td>${man(inc.natPer)}（この市区町村は${times(inc.ratio)}）</td></tr>
      </table><p class="rp-how">総務省「市町村税課税状況等の調」${S.muni.meta?.income?.fiscalYear ? `${S.muni.meta.income.fiscalYear}年度` : ""}。課税対象所得÷納税している人。円の中でなく市区町村の値。</p>`,
      inc.ratio >= 1.15 ? "全国より所得が高い。価格より質や時間の短さで選ばれやすい。"
        : inc.ratio <= 0.9 ? "全国より所得が低め。通いやすい価格と回数券などの組み方が効きやすい。"
          : "所得は全国並み。"));
  }

  // 地価と駅（家賃の目安と、人の流れ）
  const lp = S.land ? landInCircle(S.land.p, center.lat, center.lng, r) : null;
  const st = S.stations ? stationsNear(S.stations.s, center.lat, center.lng, r) : null;
  if (lp || st) {
    const yen = (v) => `${fmt(v)}円/㎡`;
    const chg = (v) => (v == null ? "" : `（前年比 ${v >= 0 ? "+" : ""}${v.toFixed(1)}%）`);
    const landRow = (label, x) => x.n ? `<tr><th>${label}の地価（中央値・${x.n}地点）</th><td>${yen(x.median)}${chg(x.change)}</td></tr>` : "";
    const stRows = st && st.inside.length
      ? st.inside.slice(0, 5).map((s) => `<tr><th>${esc(s.name)}駅（${fmt(s.d)}m）</th><td>${s.n ? `1日 ${fmt(s.n)}人` : "乗降の公表なし"}</td></tr>`).join("")
      : st ? `<tr><th>最寄り駅</th><td>${esc(st.nearest.name)}駅（${fmt(st.nearest.d)}m・円の外）${st.nearest.n ? `／1日 ${fmt(st.nearest.n)}人` : ""}</td></tr>` : "";
    const com = lp?.com.median, res = lp?.res.median;
    secs.push(section(no++, "家賃の目安と、人の流れ",
      `<table class="rp-tbl">${lp ? landRow("商業地", lp.com) + landRow("住宅地", lp.res) : ""}${stRows}</table>
       ${lp && !lp.com.n && !lp.res.n ? `<p class="rp-sub">円の中に地価公示の地点はない。</p>` : ""}
       <p class="rp-how">地価は国土交通省「地価公示」2026年1月1日時点（国土数値情報 L01）。家賃そのものではなく、家賃の高さの目安。乗降客数は「駅別乗降客数」2024年度（国土数値情報 S12）、事業者をまたいで同じ駅はまとめた。</p>`,
      com ? (com >= 1e6 ? "商業地の地価が1㎡100万円を超える。家賃の高さを売上で回収できるかを先に確かめたい。"
        : com >= 3e5 ? "商業地の地価は高め。路面の1階にこだわらず、2階や少し外れた通りも比べたい。"
          : "商業地の地価は高くない。家賃より、人に気づいてもらう手段に予算を回しやすい。")
        : res ? "円の中は住宅地の地点だけ。住む人相手の商売が中心になる場所。" : ""));
  }

  // 6 どう届けるか
  secs.push(section(no++, "チラシで届けるなら",
    `<table class="rp-tbl">
      <tr><th>圏内の全世帯に配る</th><td>${fmt(pl.copies)}部（世帯 ${fmt(pl.deliverable)}・予備${DEFAULTS.spare}%）</td></tr>
      <tr><th>印刷＋配布の費用</th><td>約${man(pl.costTotal)}（印刷${DEFAULTS.unitPrint}円・配布${DEFAULTS.unitDeliver}円／部の目安）</td></tr>
      ${post ? `<tr><th>見込める反響</th><td>${span(pl.responsesLo, pl.responsesHi)}件（${esc(post.label)}の平均反響率 ${pctSpan(post.lo, post.hi)}）</td></tr>` : ""}
    </table><p class="rp-how">集合住宅のチラシお断りなどで、実際に配れるのはこれより少ない。単価と反響率は業界の公表目安。</p>`,
    post && pl.responsesHi > 0
      ? `全世帯に1回まくと約${man(pl.costTotal)}で${span(pl.responsesLo, pl.responsesHi)}件。まず客の多い町丁に絞って小さく試し、反響を見てから広げたい。`
      : "まず客の多い町丁に絞って小さく試し、反響を見てから広げたい。"));

  // 7 5年後・10年後
  if (fut) {
    const pct = (x) => (x == null ? "–" : `${Math.round(x * 100)}%`);
    secs.push(section(no++, "5年後・10年後",
      `<table class="rp-tbl">
        ${past?.growth != null ? `<tr><th>これまでの5年（円の中）</th><td>2015→2020年 ${past.growth >= 0 ? "+" : ""}${(past.growth * 100).toFixed(1)}%</td></tr>` : ""}
        ${past?.adj5 != null && mrow ? `<tr><th>直近の5年（${esc(mrow.name)}）</th><td>2020→2025年 ${past.adj5 >= 1 ? "+" : ""}${((past.adj5 - 1) * 100).toFixed(1)}%（2025年国勢調査）</td></tr>` : ""}
        <tr><th>${fut.circle ? "円の中" : esc(mrow.name)}の人口（2020年＝100%）</th><td>2035年 ${pct(fut.r2035)}／2050年 ${pct(fut.r2050)}</td></tr>
        ${fut.old2020 != null ? `<tr><th>65歳以上の割合</th><td>${oldCell(fut, S.muni.national)}</td></tr>` : ""}
      </table><p class="rp-how">${fut.circle ? "国土交通省「1kmメッシュ別将来推計人口（R6国政局推計）」を円の面積で按分。65歳以上の2020年は円の国勢調査。" : esc(S.muni.meta?.projection?.survey || "国立社会保障・人口問題研究所の将来推計人口") + "。市区町村の値。"}</p>`,
      readFuture(fut)));
  }

  return `
    <div class="rp-head">
      <div class="rp-kicker">出店レポート｜${esc(ind.label)}</div>
      <div class="rp-place">${esc(place)} ・ 半径${km}km</div>
      <p class="rp-lead">${head}</p>
    </div>
    ${secs.join("")}
    <p class="rp-foot">作成 ${today}｜商圏メーカー（shoken-maker.vercel.app）｜出典: 総務省統計局「令和2年国勢調査」500mメッシュ${agg.base2020 ? "（人口・年齢は「令和7年国勢調査」の市区町村の伸びで補正）" : ""}、総務省・経済産業省「令和3年経済センサス-活動調査」${S.rates ? "、厚生労働省「国民生活基礎調査」（2025年）、総務省「社会生活基本調査」（2021年）" : ""}${S.muni ? "、" + "総務省「市町村税課税状況等の調」、" + esc(S.muni.meta?.projection?.survey || "") : ""}${fut?.circle ? "、国土交通省「1kmメッシュ別将来推計人口（R6国政局推計）」" : ""}${S.land ? "、国土交通省「地価公示」（2026年）・国土数値情報「駅別乗降客数」（2024年度）" : ""}${S.pref ? "、都道府県の補正は 国民生活基礎調査2025・社会生活基本調査2021・経済センサス2021 の都道府県表" : ""}、チラシの単価・反響率は業界の公表目安。印の意味: 公表統計＝表の値そのもの／公表統計から導出＝表の値だけで計算／仮置き＝較正していない仮の値。</p>`;
}
