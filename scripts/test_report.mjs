// node scripts/test_report.mjs — v2 出店レポートの純関数とデータの整合を確かめる
import { readFileSync, existsSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import { meshCentroid, primaryMeshesInBBox, circleBBox, aggregateCircle } from "../web/mesh.js";
import {
  V2_INDUSTRIES, LEGACY_IDS, v2ById, aggregateVec, demandCount, competition, townType,
  muniRow, income, future, approx, ageScale, readFuture,
} from "../web/report.js";
import { diagnose } from "../web/estimate.js";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");
const J = (p) => JSON.parse(readFileSync(join(ROOT, p), "utf8"));
let fails = 0;
const check = (name, cond, detail = "") => {
  console.log(`${cond ? "ok " : "NG "} ${name}${detail ? "  " + detail : ""}`);
  if (!cond) fails++;
};

// 1. 業種の定義とデータの対応
const man2 = J("web/data2/manifest.json");
const lifespanIds = V2_INDUSTRIES.map((i) => i.lifespan).filter(Boolean);
check("lifespan ID が data2 と一致", JSON.stringify([...lifespanIds].sort()) === JSON.stringify([...man2.industries].sort()),
  lifespanIds.join(","));
const units = J("web/data2/units.json");
check("units に全業種がある", lifespanIds.every((i) => units.industries[i]));
check("ID の重複なし", new Set(V2_INDUSTRIES.map((i) => i.id)).size === V2_INDUSTRIES.length);
check("v1 の業種IDが全部読み替わる", Object.keys(LEGACY_IDS).every((k) => v2ById(k)), Object.keys(LEGACY_IDS).join(","));
check("未知のIDは null", v2ById("nope") === null && v2ById("") === null);

// 2. 客の数（合成データ）
const bands = Array.from({ length: 20 }, () => ({ m: 100, f: 100 }));
const agg = { pop: 4400, hh: 2000, bands }; // 年齢内訳 4000 + 不詳 400
check("年齢不詳の按分係数", Math.abs(ageScale(agg) - 1.1) < 1e-9);
const cram = v2ById("cram");
const dc = demandCount(agg, cram, { allEmp: 0, rates: null });
check("年齢帯で数える(10〜19歳)", Math.abs(dc.n - 400 * 1.1) < 1e-9, `${dc.n}`);
const rates = { lowback: { survey: "テスト", m: Array(20).fill(0.1), f: Array(20).fill(0.2) } };
const th = v2ById("therapy");
const dr = demandCount(agg, th, { allEmp: 0, rates });
check("率で数える", Math.abs(dr.n - (2000 * 0.1 + 2000 * 0.2) * 1.1) < 1e-9, `${dr.n}`);
const df = demandCount(agg, th, { allEmp: 0, rates: {} });
check("率が無ければ年齢帯で代用", Math.abs(df.n - 1600 * 1.1) < 1e-9 && /代用/.test(df.how), `${df.n}`);
const dd = demandCount(agg, v2ById("food"), { allEmp: 1000, rates: null });
check("飲食は住む人＋働く人", dd.n === 5400);
check("スーパーは世帯", demandCount(agg, v2ById("supermkt"), {}).n === 2000);

{
  const { extraCounts } = await import("../web/report.js");
  const ex = extraCounts(agg, th, { shoulder: { m: Array(20).fill(0.05), f: Array(20).fill(0.1) } });
  check("添える人数は率のある分だけ", ex.length === 1 && Math.abs(ex[0].n - (2000 * 0.05 + 2000 * 0.1) * 1.1) < 1e-9, JSON.stringify(ex));
}

// 3. 取り合い・街の性格
const c1 = competition(1000, 10, 100000, 1000);
check("全国並み", c1.level === "even" && Math.abs(c1.index - 1) < 1e-9);
check("店が多い", competition(1000, 20, 100000, 1000).level === "crowded");
check("店が少ない", competition(1000, 5, 100000, 1000).level === "sparse");
check("0軒は1軒あたりなし", competition(1000, 0, 100000, 1000).perStore === null);
check("住宅地", townType(1000, 100, 100, 50).kind === "home");
check("勤め先の街", townType(1000, 5000, 100, 50).kind === "work");

// 4. 市区町村
const muni = { national: { incomePer: 3500000 }, muni: {
  "14100": { name: "横浜市", pref: "神奈川県", incomePer: 4000000, pop: { 2020: 100, 2035: 95, 2050: 85 }, old65: { 2020: 25, 2050: 35 } },
  "14101": { name: "横浜市鶴見区", pref: "神奈川県", incomePer: null, pop: { 2020: 10, 2035: 9, 2050: 8 }, old65: null, parent: "14100" },
} };
const row = muniRow(muni, "14101");
check("区の所得は市の値を引く", row.incomePer === 4000000 && row.incomeFrom === "横浜市");
check("区の人口は区の値", row.pop[2035] === 9);
check("所得の比", Math.abs(income(row, muni.national).ratio - 4 / 3.5) < 1e-9);
check("将来の比", Math.abs(future(row).r2035 - 0.9) < 1e-9);
check("65歳以上は%から0〜1へ（区は市の値）", Math.abs(future(row).old2020 - 0.25) < 1e-9, `${future(row).old2020}`);
check("無いコードは null", muniRow(muni, "99999") === null);
check("2050年の65歳以上も0〜1へ", Math.abs(future(row).old2050 - 0.35) < 1e-9, `${future(row).old2050}`);
check("読みに2050年の65歳以上が入る", readFuture(future(row)).includes("2050年には住む人の35%が65歳以上"), readFuture(future(row)));
check("2050が無ければ従来の読み", readFuture({ r2035: 0.95, old2020: 0.2, old2050: null }).includes("客層の高齢化"));

// 5. 表記
check("概数 万", approx(12345) === "1.2万", approx(12345));
check("概数 千", approx(8764) === "8,760", approx(8764));
check("概数 小", approx(312) === "312");

// 6. 実データ: 立地余命のメッシュと商圏メーカーのメッシュで、同じ円の人口が一致する
{
  const lat = 35.681, lng = 139.767, r = 1000;
  const [a, b, c, d] = circleBBox(lat, lng, r);
  const codes = primaryMeshesInBBox(a, b, c, d);
  const sCells = codes.flatMap((k) => J(`web/data/${k}.json`).map((x) => { const [la, lo] = meshCentroid(x[0]); return { la, lo, v: x.slice(1) }; }));
  const bCells = codes.flatMap((k) => J(`web/data2/base/${k}.json`).map((x) => { const [la, lo] = meshCentroid(x[0]); return { la, lo, v: x.slice(1) }; }));
  const pS = aggregateCircle(sCells, lat, lng, r).pop;
  const [pB, , , emp] = aggregateVec(bCells, lat, lng, r, 4);
  check("東京駅1km: 2つのメッシュの人口が一致", Math.abs(pS - Math.round(pB)) <= 1, `${pS} vs ${Math.round(pB)}`);
  check("東京駅1km: 働く人が住む人より桁違いに多い", emp > pS * 20, `働く${Math.round(emp)} / 住む${pS}`);
  const ind = (k) => J(`web/data2/ind/food/${k}.json`).map((x) => { const [la, lo] = meshCentroid(x[0]); return { la, lo, v: x.slice(1) }; });
  const [est, e2] = aggregateVec(codes.flatMap(ind), lat, lng, r, 2);
  const dg = diagnose({ pop: pS, hh: 0, daytimePop: pS + emp, est, emp: e2 }, units.industries.food);
  check("東京駅1km: 飲食の推定月商が出る", dg.range && dg.range.centerMonthly > 0, `${Math.round(dg.range.centerMonthly / 1e4)}万円/月 店${Math.round(est)}`);
}

// 7. 全国値
const nat = J("web/data2/national.json");
check("全国人口が国勢調査と一致", nat.pop === 126146090, `${nat.pop}`);
check("全国の年齢内訳が97%以上", nat.bands.reduce((s, b) => s + b.m + b.f, 0) / nat.pop > 0.97);
if (existsSync(join(ROOT, "web/data2/rates.json"))) {
  const rt = J("web/data2/rates.json");
  for (const ind of V2_INDUSTRIES.filter((i) => i.demand.kind === "rate")) {
    const x = rt[ind.demand.key];
    check(`率 ${ind.demand.key} が20バンド×男女`, x && x.m?.length === 20 && x.f?.length === 20 && [...x.m, ...x.f].every((v) => v >= 0 && v <= 1));
  }
}

if (existsSync(join(ROOT, "web/data2/muni.json"))) {
  const mj = J("web/data2/muni.json");
  const r1 = muniRow(mj, "23236"), r2 = muniRow(mj, "14101"), r3 = muniRow(mj, "01101");
  check("みよし市が引ける", r1 && r1.name === "みよし市" && r1.incomePer > 0, r1 && `${r1.incomePer}`);
  check("政令市の区は市の所得を引く", r2 && r2.incomePer > 0 && r2.incomeFrom === "横浜市", r2 && r2.incomeFrom);
  check("先頭0のコード(札幌市中央区)", r3 && r3.name === "札幌市中央区");
  check("全国の所得がある", mj.national.incomePer > 3e6, `${mj.national.incomePer}`);
  const f1 = future(r1);
  check("みよし市の65歳以上 2020→2050 が入っている", f1.old2020 > 0.1 && f1.old2050 > f1.old2020, `${f1.old2020}→${f1.old2050}`);
  check("全国の65歳以上 2050 は社人研の全国推計 37.1%", mj.national.old65_2050 === 37.1, `${mj.national.old65_2050}`);
  const tenryu = muniRow(mj, "22140"), chuo = muniRow(mj, "22138");
  check("浜松市天竜区は旧天竜区の値", tenryu.old65["2050"] > 0.5, `${tenryu.old65["2050"]}`);
  check("浜松市中央区は市の値", Math.abs(chuo.old65["2050"] - mj.muni["22130"].old65["2050"] / 100) < 1e-9, `${chuo.old65["2050"]}`);
}

console.log(fails === 0 ? "\nALL OK" : `\n${fails} NG`);
process.exit(fails === 0 ? 0 : 1);
