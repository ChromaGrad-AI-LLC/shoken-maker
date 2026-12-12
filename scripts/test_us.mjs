// node scripts/test_us.mjs — US version checks against the built data in web/us/
import { readFileSync, existsSync } from "node:fs";
import {
  carShare, reachFor, tilesFor, aggregate, decay, demand, establishments, competition, lensArea, US_INDUSTRIES, bandSum, N_BANDS,
} from "../web/us/calc.js";

const J = (p) => JSON.parse(readFileSync(new URL(`../${p}`, import.meta.url)));
let fails = 0;
const check = (name, ok, info = "") => { console.log(`${ok ? "ok" : "NG"}  ${name}  ${info}`); if (!ok) fails++; };

const nat = J("web/us/national.json");
const rows = (lat, lon, r, dir = "data") => tilesFor(lat, lon, r).filter((t) => existsSync(`web/us/${dir}/${t}.json`)).flatMap((t) => J(`web/us/${dir}/${t}.json`));

check("US population 330M–345M (ACS 2024 5-year)", nat.pop > 330e6 && nat.pop < 345e6, nat.pop.toLocaleString());
check("age bands add up to the population", Math.abs(bandSum(nat.bands, 0, N_BANDS - 1) - nat.pop) < 1, "");
check("workers 140M–165M (LODES)", nat.workers > 140e6 && nat.workers < 165e6, nat.workers.toLocaleString());

// whole-country circle = national total
{
  const all = nat.tiles.flatMap((t) => J(`web/us/data/${t}.json`));
  const a = aggregate(all, 39.8, -98.6, 2e7);
  check("a circle covering the US sums to the national total", Math.abs(a.pop - nat.pop) < 1, a.pop.toLocaleString());
}

// Times Square 1 km
const ts = [40.758, -73.9855];
const a = aggregate(rows(...ts, 1000), ...ts, 1000);
check("Times Square 1km: 40k–200k residents", a.pop > 40e3 && a.pop < 200e3, Math.round(a.pop).toLocaleString());
check("Times Square 1km: far more workers than residents", a.workers > 5 * a.pop, Math.round(a.workers).toLocaleString());
check("Times Square 1km: county is New York County", a.county === "36061", a.county);
const w = aggregate(rows(...ts, 1000), ...ts, 1000, decay(800));
check("distance weighting lowers the count", w.pop < a.pop && w.pop > 0.3 * a.pop, Math.round(w.pop).toLocaleString());

const food = US_INDUSTRIES.find((x) => x.id === "food");
const biz = rows(...ts, 1000, "biz");
const est = establishments(biz, ...ts, 1000, food.naics);
check("Times Square 1km: hundreds of restaurants", est > 200 && est < 5000, Math.round(est));
const natEst = food.naics.reduce((t, c) => t + (nat.est[c] || 0), 0);
check("US full-service restaurants 150k–300k (ZBP 2023)", natEst > 150e3 && natEst < 300e3, natEst.toLocaleString());
const c = competition(demand(a, food), est, demand(nat, food), natEst);
check("competition index is a positive number", c.index > 0, c.index.toFixed(2));

check("lens: same circle = full area", Math.abs(lensArea(1000, 1000, 0) - Math.PI * 1e6) < 1);
check("lens: far apart = 0", lensArea(1000, 500, 2000) === 0);
check("lens: small inside big = small area", Math.abs(lensArea(5000, 100, 1000) - Math.PI * 1e4) < 1);

// rural circle with no BG centers inside
const empty = aggregate(rows(38.5, -117.0, 300), 38.5, -117.0, 300);
check("empty desert circle = 0 people but a nearest county", empty.pop === 0 && empty.county, empty.county);

const sales = J("web/us/sales.json"), county = J("web/us/county.json");
check("every industry has national sales", US_INDUSTRIES.every((i) => sales[i.id]?.nat?.rpe > 0));
check("counties 3,100+ with 2020→2025 ratios 0.7–1.5", Object.keys(county).length > 3100 && Object.values(county).every((x) => x.g > 0.7 && x.g < 1.5));

// driving vs transit
{
  check("US: about 3/4 of commuters drive (excl. work from home ~90%)", carShare(nat.mode) > 0.85 && carShare(nat.mode) < 0.95, carShare(nat.mode).toFixed(3));
  const tsCar = carShare(a.mode);
  check("Times Square 1km: few drive to work", tsCar < 0.25, tsCar.toFixed(2));
  const hou = [29.73, -95.55]; // west Houston suburbs
  const h = aggregate(rows(...hou, 5000), ...hou, 5000);
  check("Houston suburbs 5km: most drive", carShare(h.mode) > 0.85, carShare(h.mode).toFixed(2));
  check("reach shrinks in Manhattan, stays in Houston", reachFor(food, a.mode) < 0.6 * food.reach && reachFor(food, h.mode) > 0.9 * food.reach,
    `${reachFor(food, a.mode)} / ${reachFor(food, h.mode)}`);
  check("no commuters → reach unchanged", reachFor(food, [0, 0, 0, 0, 0]) === food.reach);
  const big = aggregate(rows(...hou, 24000), ...hou, 24000);
  check("15-mile circle in Houston: 1M–4M people", big.pop > 1e6 && big.pop < 4e6, Math.round(big.pop).toLocaleString());
}

console.log(fails === 0 ? "\nALL OK" : `\n${fails} NG`);
process.exit(fails ? 1 : 0);
