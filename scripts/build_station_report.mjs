// node scripts/build_station_report.mjs [--top 2000]
// 駅ページに載せる「出店の目安」（半径1km）を、地図の出店レポートと同じ関数で前計算する。
// 計算を web/report.js に一本化するため Python に移さない（数字が画面とずれない）。
//
// 入力: web/data/stations.json, web/data/{1次}.json, web/data2/{base,ind/*}, web/data2/{national,rates,muni}.json,
//       scripts/station_muni.json（geocode_stations.py の出力。無い駅は市区町村の行を出さない）
// 出力: scripts/out/station_report.json  {"駅名|緯度|経度": {...}}
import { readFileSync, writeFileSync, existsSync, mkdirSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import { meshCentroid, primaryMeshesInBBox, circleBBox, aggregateCircle } from "../web/mesh.js";
import {
  V2_INDUSTRIES, aggregateVec, demandCount, competition, townType, muniRow, income, future,
} from "../web/report.js";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");
const J = (p) => JSON.parse(readFileSync(join(ROOT, p), "utf8"));
const R = 1000;
const top = Number(process.argv[process.argv.indexOf("--top") + 1]) || 2000;

const stations = J("web/data/stations.json").filter((s) => s.p).slice(0, top);
const man2 = J("web/data2/manifest.json");
const national = J("web/data2/national.json");
const rates = J("web/data2/rates.json");
const muni = J("web/data2/muni.json");
const geo = existsSync(join(ROOT, "scripts/station_muni.json")) ? J("scripts/station_muni.json") : {};
const INDS = V2_INDUSTRIES.filter((i) => i.lifespan);

const natAllEmp = national.daytimePop - national.pop;
const natAgg = { pop: national.pop, hh: national.hh, bands: national.bands };
const natN = Object.fromEntries(INDS.map((i) => [i.id, demandCount(natAgg, i, { allEmp: natAllEmp, rates }).n]));

const cache = new Map();
function cells(path, code) {
  const k = `${path}/${code}`;
  if (cache.has(k)) return cache.get(k);
  const f = join(ROOT, path, `${code}.json`);
  // 人口メッシュには250mの人口の割合 q を付ける（地図と同じ）
  const qf = join(ROOT, "web/data2/q250", `${code}.json`);
  const q = path === "web/data" && existsSync(qf) ? new Map(JSON.parse(readFileSync(qf, "utf8")).map((x) => [x[0], x.slice(1)])) : null;
  const out = existsSync(f)
    ? JSON.parse(readFileSync(f, "utf8")).map((x) => { const [la, lo] = meshCentroid(x[0]); return { la, lo, v: x.slice(1), q: q?.get(x[0]) }; })
    : [];
  cache.set(k, out);
  return out;
}

const out = {};
let nMuni = 0;
for (const [idx, s] of stations.entries()) {
  const [a, b, c, d] = circleBBox(s.la, s.lo, R);
  const codes = primaryMeshesInBBox(a, b, c, d).filter((k) => man2.meshes.includes(k));
  const agg = aggregateCircle(codes.flatMap((k) => cells("web/data", k)), s.la, s.lo, R);
  if (!agg.pop) continue;
  const [, , , allEmpRaw] = aggregateVec(codes.flatMap((k) => cells("web/data2/base", k)), s.la, s.lo, R, 4);
  const allEmp = Math.round(allEmpRaw);
  const ind = {};
  for (const i of INDS) {
    const [est] = aggregateVec(codes.flatMap((k) => cells(`web/data2/ind/${i.lifespan}`, k)), s.la, s.lo, R, 2).map(Math.round);
    const dem = demandCount(agg, i, { allEmp, rates });
    const comp = competition(dem.n, est, natN[i.id], national.industries[i.lifespan].est);
    ind[i.id] = { est, n: Math.round(dem.n), perStore: comp.perStore, index: comp.index, level: comp.level };
  }
  const town = townType(agg.pop, allEmp, national.pop, natAllEmp);
  const g = geo[`${s.n}|${s.la}|${s.lo}`];
  const row = g ? muniRow(muni, g.muniCd) : null;
  let m = null;
  if (row) {
    nMuni++;
    const inc = income(row, muni.national);
    const fut = future(row);
    m = {
      code: row.code, name: row.name, pref: row.pref,
      incomePer: inc?.per ?? null, incomeRatio: inc?.ratio ?? null, incomeFrom: inc?.from ?? null,
      r2035: fut?.r2035 ?? null, r2050: fut?.r2050 ?? null, old2020: fut?.old2020 ?? null, old2050: fut?.old2050 ?? null,
    };
  }
  out[`${s.n}|${s.la}|${s.lo}`] = { pop: agg.pop, allEmp, town, ind, muni: m };
  if ((idx + 1) % 200 === 0) console.log(`${idx + 1}/${stations.length}`);
}
mkdirSync(join(ROOT, "scripts/out"), { recursive: true });
const meta = {
  radius: R,
  industries: INDS.map((i) => ({ id: i.id, label: i.label, short: i.short, who: i.demand.who })),
  note: "web/report.js の demandCount/competition と同じ計算。est=経済センサス2021の事業所数（公営含む）",
  national: { old65_2020: muni.national.old65_2020 ?? null, old65_2050: muni.national.old65_2050 ?? null },
};
writeFileSync(join(ROOT, "scripts/out/station_report.json"), JSON.stringify({ meta, stations: out }));
console.log(`stations ${Object.keys(out).length}  with muni ${nMuni}`);
