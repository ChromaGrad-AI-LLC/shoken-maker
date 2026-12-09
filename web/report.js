// v2 出店レポートの純関数。nodeでテストできる（scripts/test_report.mjs）。
//
// 考え方: 円の中の人口は国の道具（jSTAT MAP など）でも無料で出る。払う価値があるのは
// 「自分の業種で、客になりそうな人が何人いて、何軒と取り合い、どう届けるか」への答え。
// なので章はデータの種類でなく、開業する人が決めたいことで分ける。
//
// 率・原単位・全国値・市区町村の値はすべて引数で受け取る（ここに数字を埋めない）。
// 根拠の印は estimate.js と同じ3段（公表統計 / 公表統計から導出 / 仮置き）を使う。

import { DLAT, DLON, bandSum, N_BANDS } from "./mesh.js";
import { OFFICIAL, DERIVED, PROVISIONAL } from "./estimate.js";

// demand.kind:
//   rate        性×年齢の率（rates.json の key）を年代別人口に掛ける。率が無ければ fallback の年齢帯
//   band        年齢帯の人口（バンド from..to、5歳刻み）
//   daytime     住む人＋働く人（昼間人口の代理）
//   households  世帯数
//   total       総人口
// lifespan: 立地余命の業種ID（同業の数・推定月商）。null なら同業の章を出さない。
// posting:  ポスティング部数計算機の業種ID（反響率）。null なら反響数を出さない。
export const V2_INDUSTRIES = [
  {
    id: "therapy", label: "整骨院・接骨院・整体・鍼灸", short: "整骨院・整体",
    lifespan: "therapy", posting: "medical",
    demand: { kind: "rate", key: "lowback", who: "腰痛を自覚している人", src: "国民生活基礎調査 2025年の腰痛の有訴者率", fallback: { from: 8, to: 15, who: "40〜79歳" } },
    extra: [{ key: "shoulder", who: "肩こり" }, { key: "joint", who: "手足の関節の痛み" }],
    note: "通院は徒歩・自転車が多いので、半径は1km前後から見るのが実態に近い。同業の数は療術業（整体・接骨院・鍼灸・マッサージ）の合計。",
  },
  {
    id: "fitness", label: "フィットネスジム", short: "ジム",
    lifespan: "fitness", posting: "gym",
    demand: { kind: "rate", key: "training", who: "器具を使ったトレーニングをする人", src: "社会生活基本調査 2021年の行動者率。過去1年に1回以上した人の割合で、通う頻度は問わない", fallback: { from: 4, to: 11, who: "20〜59歳" } },
    note: "続けて通う人は徒歩・自転車圏が多い。同業の数はフィットネスクラブ（経済センサスの分類）で、公共の体育館や小さなパーソナルジムは入らないことがある。",
  },
  {
    id: "food", label: "飲食店", short: "飲食店",
    lifespan: "food", posting: "food",
    demand: { kind: "daytime", who: "その場にいる人（住む人＋働く人）" },
    note: "飲食は住んでいる人より、その場にいる人が客になる。働く人の数を足して見る。",
  },
  {
    id: "takeout", label: "テイクアウト・持ち帰り", short: "テイクアウト",
    lifespan: "takeout", posting: "food",
    demand: { kind: "daytime", who: "その場にいる人（住む人＋働く人）" },
  },
  {
    id: "beauty", label: "美容室・理容室", short: "美容室",
    lifespan: "beauty", posting: "beauty",
    demand: { kind: "band", from: 3, to: 12, who: "15〜64歳" },
    note: "同業の数は経済センサスの「洗濯・理容・美容・浴場業」で、クリーニング店や銭湯を含む。",
  },
  {
    id: "cram", label: "学習塾", short: "学習塾",
    lifespan: "cram", posting: "school",
    demand: { kind: "band", from: 2, to: 3, who: "10〜19歳" },
    note: "通塾は小学校高学年から増え、中学生でいちばん多い。0〜9歳が厚い地域は数年後に客が増える。",
  },
  {
    id: "daycare", label: "保育・幼児教育", short: "保育",
    lifespan: "daycare", posting: null,
    demand: { kind: "band", from: 0, to: 0, who: "0〜4歳" },
    note: "0〜4歳は5年で全員入れ替わる。数年先は20〜39歳（親の世代）の厚みで見る。同業の数は公立の保育所を含む。",
  },
  {
    id: "clinic", label: "内科などの診療所", short: "診療所",
    lifespan: "clinic", posting: "medical",
    demand: { kind: "band", from: 13, to: 19, who: "65歳以上" },
  },
  {
    id: "dental", label: "歯科医院", short: "歯科",
    lifespan: "dental", posting: "medical",
    demand: { kind: "total", who: "住んでいる人" },
  },
  {
    id: "nursing", label: "介護施設（有料老人ホーム）", short: "介護施設",
    lifespan: "nursing", posting: "care",
    demand: { kind: "band", from: 15, to: 19, who: "75歳以上" },
  },
  {
    id: "homecare", label: "訪問介護", short: "訪問介護",
    lifespan: "homecare", posting: "care",
    demand: { kind: "band", from: 15, to: 19, who: "75歳以上" },
  },
  {
    id: "supermkt", label: "食品スーパー", short: "スーパー",
    lifespan: "supermkt", posting: "retail",
    demand: { kind: "households", who: "世帯" },
  },
  {
    id: "drugstore", label: "ドラッグストア", short: "ドラッグストア",
    lifespan: "drugstore", posting: "retail",
    demand: { kind: "total", who: "住んでいる人" },
  },
  {
    id: "realestate", label: "不動産（賃貸仲介）", short: "不動産",
    lifespan: null, posting: "estate",
    demand: { kind: "band", from: 4, to: 7, who: "20〜39歳" },
    note: "住み替えの中心は20〜39歳。世帯数÷人口が小さいほど一人暮らしが多い。",
  },
];

// v1 の業種ID（URLの ?ind=）を v2 に読み替える。共有されたリンクを壊さないため。
export const LEGACY_IDS = {
  seikotsu: "therapy", juku: "cram", kids: "daycare", kaigo: "nursing",
  grocery: "supermkt", cafe: "food",
};

export function v2ById(id) {
  const k = LEGACY_IDS[id] || id;
  return V2_INDUSTRIES.find((i) => i.id === k) || null;
}

// ---------------------------------------------------------------------------
// 円内の集計（疎なベクトル版）。mesh.js の aggregateCircle と同じ 2×2 サブ点の按分。
// cells: [{la, lo, v:[...]}]  返り値: 各列の重み付き和
// ---------------------------------------------------------------------------
export function aggregateVec(cells, clat, clon, r, width) {
  const kx = 111320 * Math.cos((clat * Math.PI) / 180);
  const ky = 110946;
  const r2 = r * r;
  const oLat = DLAT / 4, oLon = DLON / 4;
  const sum = new Array(width).fill(0);
  for (const c of cells) {
    let inside = 0;
    for (const sy of [-oLat, oLat]) {
      for (const sx of [-oLon, oLon]) {
        const dx = (c.lo + sx - clon) * kx;
        const dy = (c.la + sy - clat) * ky;
        if (dx * dx + dy * dy <= r2) inside++;
      }
    }
    if (inside === 0) continue;
    const w = inside / 4;
    for (let i = 0; i < width; i++) sum[i] += (c.v[i] || 0) * w;
  }
  return sum;
}

// ---------------------------------------------------------------------------
// 客になりそうな人
// ---------------------------------------------------------------------------

/** 年齢不詳・秘匿で年齢内訳の無い人を、同じ年齢構成と仮定して按分する係数 */
export function ageScale(agg) {
  const b = bandSum(agg.bands, 0, N_BANDS - 1);
  return b > 0 ? agg.pop / b : 1;
}

/**
 * agg  = { pop, hh, bands:[{m,f}×20] }
 * ctx  = { allEmp, rates }   allEmp=円内の全産業従業者数, rates=rates.json
 * 返り値 { n, who, basis, how }
 */
export function demandCount(agg, ind, ctx) {
  const d = ind.demand;
  const scale = ageScale(agg);
  if (d.kind === "rate") {
    const rt = ctx.rates && ctx.rates[d.key];
    if (rt && rt.m && rt.f) {
      let n = 0;
      for (let i = 0; i < N_BANDS; i++) n += agg.bands[i].m * rt.m[i] + agg.bands[i].f * rt.f[i];
      return {
        n: n * scale, who: d.who, basis: DERIVED,
        how: `年代別・男女別の人口に、全国の率（${d.src || rt.survey || "公的統計"}）を掛けた推定`,
      };
    }
    const fb = d.fallback;
    return {
      n: bandSum(agg.bands, fb.from, fb.to) * scale, who: fb.who, basis: DERIVED,
      how: "率のデータが読めないため、主な年齢帯の人口で代用",
    };
  }
  if (d.kind === "band") {
    return { n: bandSum(agg.bands, d.from, d.to) * scale, who: d.who, basis: DERIVED, how: "国勢調査の年齢別人口" };
  }
  if (d.kind === "daytime") {
    return { n: agg.pop + (ctx.allEmp || 0), who: d.who, basis: DERIVED, how: "住む人（国勢調査）＋働く人（経済センサス）。昼間人口の代理で、買い物客や観光客は入らない" };
  }
  if (d.kind === "households") {
    return { n: agg.hh, who: d.who, basis: OFFICIAL, how: "国勢調査の世帯数" };
  }
  return { n: agg.pop, who: d.who, basis: OFFICIAL, how: "国勢調査の人口" };
}

/** 主な客の数に添える別の症状などの人数（重なりあり）。率が無ければ空 */
export function extraCounts(agg, ind, rates) {
  if (!ind.extra || !rates) return [];
  const scale = ageScale(agg);
  const out = [];
  for (const e of ind.extra) {
    const rt = rates[e.key];
    if (!rt || !rt.m || !rt.f) continue;
    let n = 0;
    for (let i = 0; i < N_BANDS; i++) n += agg.bands[i].m * rt.m[i] + agg.bands[i].f * rt.f[i];
    out.push({ who: e.who, n: n * scale });
  }
  return out;
}

// ---------------------------------------------------------------------------
// 誰と取り合うか
// ---------------------------------------------------------------------------

// 競合チェッカーと同じ境界（全国平均の何倍か）
export const CROWDED = 0.8;
export const SPARSE = 1.25;

export function competition(n, est, natN, natEst) {
  const perStore = est > 0 ? n / est : null;
  const natPerStore = natEst > 0 ? natN / natEst : null;
  const index = perStore != null && natPerStore ? perStore / natPerStore : null;
  let level = null;
  if (index != null) level = index < CROWDED ? "crowded" : index > SPARSE ? "sparse" : "even";
  return { est, perStore, natPerStore, index, level };
}

// ---------------------------------------------------------------------------
// 住宅地か、勤め先の街か
// ---------------------------------------------------------------------------

/** (住む人＋働く人) ÷ 住む人。全国は約1.5。境界は目安（公表の区分ではない） */
export function townType(pop, allEmp, natPop, natAllEmp) {
  if (!(pop > 0)) return null;
  const ratio = (pop + allEmp) / pop;
  const natRatio = (natPop + natAllEmp) / natPop;
  const kind = ratio < 1.3 ? "home" : ratio <= 2 ? "mixed" : "work";
  return { ratio, natRatio, kind, basis: DERIVED };
}

// ---------------------------------------------------------------------------
// 市区町村（所得・将来人口）
// ---------------------------------------------------------------------------

/** 政令市の区で値が無ければ親（市）の値を引く */
export function muniRow(muni, code) {
  if (!muni || !muni.muni || !code) return null;
  const row = muni.muni[code];
  if (!row) return null;
  const parent = row.parent ? muni.muni[row.parent] : null;
  return {
    code,
    name: row.name,
    pref: row.pref,
    incomePer: row.incomePer ?? parent?.incomePer ?? null,
    incomeFrom: row.incomePer != null ? row.name : parent?.name ?? null,
    pop: row.pop && row.pop["2020"] ? row.pop : parent?.pop ?? null,
    old65: pctToRate(row.old65 && row.old65["2020"] != null ? row.old65 : parent?.old65 ?? null),
  };
}

// muni.json の old65 は % 表記（小数1桁）。ここで 0〜1 にそろえる
function pctToRate(o) {
  if (!o) return null;
  const f = (v) => (v == null ? null : v / 100);
  return { "2020": f(o["2020"]), "2050": f(o["2050"]) };
}

export function income(row, national) {
  if (!row || row.incomePer == null || !national?.incomePer) return null;
  return { per: row.incomePer, natPer: national.incomePer, ratio: row.incomePer / national.incomePer, from: row.incomeFrom };
}

export function future(row) {
  if (!row || !row.pop || !row.pop["2020"]) return null;
  const p = row.pop;
  const at = (y) => (p[y] != null ? p[y] / p["2020"] : null);
  return {
    r2035: at("2035"), r2050: at("2050"),
    old2020: row.old65?.["2020"] ?? null, old2050: row.old65?.["2050"] ?? null,
  };
}

// ---------------------------------------------------------------------------
// 読み（各章の最後に置く1文）。数字の言い換えでなく「だから何か」を書く。
// ---------------------------------------------------------------------------

/** 概数の表記: 12,345→「1.2万」、8,764→「8,760」、312→「312」 */
export function approx(n) {
  if (n >= 9950) return `${(Math.round(n / 1000) / 10).toLocaleString("ja-JP")}万`;
  if (n >= 1000) return (Math.round(n / 10) * 10).toLocaleString("ja-JP");
  return Math.round(n).toLocaleString("ja-JP");
}

export function readCompetition(c, ind) {
  if (c.est === 0) return `円の中に${ind.short}は見つからなかった。空白地か、需要が薄い理由がある場所。周りの駅も比べてから決めたい。`;
  if (c.level === "crowded") return `全国と比べて店が多い。取り合いになるので、近くの店にない強み（時間帯・専門・価格）を先に決めておきたい。`;
  if (c.level === "sparse") return `全国と比べて店が少ない。入る余地があるか、需要が薄い理由があるか。後者でないかを現地で確かめたい。`;
  return `全国並みの混み具合。立地そのものより、どの客を取りに行くかで差がつく。`;
}

export function readTown(t) {
  if (!t) return "";
  if (t.kind === "home") return "住む人が中心の街。平日の昼より、朝夕と土日に客が動く業態が合いやすい。";
  if (t.kind === "work") return "働きに来る人が多い街。平日の昼と仕事帰りが山になり、土日は静かになりやすい。";
  return "住む人と働く人が混ざる街。平日と土日で客層が入れ替わる。";
}

export function readGap(g) {
  if (g == null) return "";
  if (g < 0.8) return "この商圏が1軒に配れる額は、今の店の規模から見た売上より小さい＝すでに食い合っている。";
  if (g > 1.25) return "この商圏が1軒に配れる額は、今の店の規模から見た売上より大きい＝商圏に余裕がある。";
  return "この商圏が1軒に配れる額と、今の店の規模はおおむね釣り合っている。";
}

export function readFuture(f) {
  if (!f || f.r2035 == null) return "";
  const pct = Math.round(f.r2035 * 100);
  if (pct >= 100) return `人口は2035年まで減らない見込み。長く構える出店に向く。`;
  if (pct >= 90) {
    if (f.old2050 != null) return `人口は2035年に今の${pct}%とゆるやかに減り、2050年には住む人の${Math.round(f.old2050 * 100)}%が65歳以上になる。10年の計画なら、年配の客に合わせた手を用意したい。`;
    return `人口は2035年に今の${pct}%。ゆるやかに減るので、10年の計画なら客層の高齢化に合わせた手を用意したい。`;
  }
  return `人口は2035年に今の${pct}%まで減る見込み。投資の回収は短めに見積もりたい。`;
}

export const BASIS = { OFFICIAL, DERIVED, PROVISIONAL };
