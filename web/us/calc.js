// US version: pure functions (node-testable, scripts/test_us.mjs).
// Unit of data = Census block group (BG) internal point, not a mesh cell.
// ponytail: a BG counts fully if its point is inside the circle. BGs are ~1,500 people, so at
// r < ~800m in suburbs the count is lumpy. Upgrade path: BG polygons + area weighting.

export const N_BANDS = 18; // 0-4, 5-9, ..., 80-84, 85+ (ACS B01001)
export const BAND_LABELS = ["0-4", "5-9", "10-14", "15-19", "20-24", "25-29", "30-34", "35-39", "40-44",
  "45-49", "50-54", "55-59", "60-64", "65-69", "70-74", "75-79", "80-84", "85+"];

// Row layout of a BG in us/data/{tile}.json:
// [lat, lon, pop, hh, medianIncome|null, workers, b0m, b0f, ..., b17m, b17f, countyFips,
//  commute: car, transit, walk+bike, home, all]  (residents' way to work, ACS B08301)
export const COL = { lat: 0, lon: 1, pop: 2, hh: 3, inc: 4, wk: 5, bands: 6 };

export function distM(lat1, lon1, lat2, lon2) {
  const dx = (lon2 - lon1) * 111320 * Math.cos((lat1 * Math.PI) / 180);
  const dy = (lat2 - lat1) * 110946;
  return Math.sqrt(dx * dx + dy * dy);
}

/** 1-degree tiles a circle touches */
export function tilesFor(lat, lon, r) {
  const dLat = r / 110946, dLon = r / (111320 * Math.cos((lat * Math.PI) / 180));
  const out = [];
  for (let a = Math.floor(lat - dLat); a <= Math.floor(lat + dLat); a++)
    for (let b = Math.floor(lon - dLon); b <= Math.floor(lon + dLon); b++) out.push(`${a}_${b}`);
  return out;
}

export const decay = (d50) => (d) => 1 / (1 + (d / d50) ** 2);

/** Sum BG rows whose point is inside the circle. weight(d) optional (distance decay). */
export function aggregate(rows, lat, lon, r, weight = null) {
  const bands = Array.from({ length: N_BANDS }, () => ({ m: 0, f: 0 }));
  let pop = 0, hh = 0, wk = 0, incNum = 0, incDen = 0, n = 0, county = null, nearest = Infinity;
  const mode = [0, 0, 0, 0, 0];
  const M = COL.bands + 2 * N_BANDS + 1;
  for (const x of rows) {
    const d = distM(lat, lon, x[0], x[1]);
    if (d < nearest) { nearest = d; county = x[COL.bands + 2 * N_BANDS]; }
    if (d > r) continue;
    const w = weight ? weight(d) : 1;
    n++;
    pop += x[2] * w; hh += x[3] * w; wk += x[5] * w;
    if (x[4] != null && x[3] > 0) { incNum += x[4] * x[3] * w; incDen += x[3] * w; } // household-weighted
    for (let i = 0; i < N_BANDS; i++) { bands[i].m += x[6 + 2 * i] * w; bands[i].f += x[7 + 2 * i] * w; }
    for (let i = 0; i < 5; i++) mode[i] += (x[M + i] || 0) * w;
  }
  let male = 0, female = 0;
  for (const b of bands) { male += b.m; female += b.f; }
  const mid = BAND_LABELS.map((_, i) => (i === N_BANDS - 1 ? 90 : 5 * i + 2.5));
  const ageNum = bands.reduce((t, b, i) => t + (b.m + b.f) * mid[i], 0);
  return {
    pop, hh, workers: wk, male, female, bands, bgs: n, county, mode,
    meanAge: pop > 0 ? ageNum / (male + female) : null,
    // household-weighted mean of BG medians: an approximation of the circle's median
    income: incDen > 0 ? incNum / incDen : null,
  };
}

/** Share of commuters (excluding work from home) who drive. null if no commuters. */
export function carShare(mode) {
  const travel = mode[4] - mode[3];
  return travel > 0 ? mode[0] / travel : null;
}

/**
 * Distance-decay d50 for this circle: the industry's reach (set for driving) shrinks where people
 * don't drive. Someone on foot or transit counts as reaching 40% as far.
 * ponytail: one fixed 0.4, no calibration; a drive-time isochrone would replace this.
 */
export function reachFor(ind, mode) {
  const c = carShare(mode);
  return Math.round(ind.reach * (c == null ? 1 : c + (1 - c) * 0.4));
}

export const bandSum = (bands, from, to) => {
  let s = 0;
  for (let i = from; i <= to; i++) s += bands[i].m + bands[i].f;
  return s;
};

// Industries: same set as the Japanese tool. demand kinds as in report.js.
// naics: codes summed from ZIP Code Business Patterns. reach: distance-decay d50 in m for a
// driving customer (provisional; typical US trade areas are 3–10 miles). reachFor() shrinks it where people don't drive.
export const US_INDUSTRIES = [
  { id: "therapy", label: "Physical therapy / chiropractic", naics: ["621340", "621310"], reach: 5000, demand: { kind: "band", from: 8, to: 15, who: "people aged 40–79" } },
  { id: "fitness", label: "Fitness / gym", naics: ["713940"], reach: 5000, demand: { kind: "band", from: 4, to: 11, who: "people aged 20–59" } },
  { id: "food", label: "Full-service restaurant", naics: ["722511"], reach: 4000, demand: { kind: "daytime", who: "people there in the daytime (residents + workers)" } },
  { id: "takeout", label: "Fast food / takeout", naics: ["722513"], reach: 3000, demand: { kind: "daytime", who: "people there in the daytime (residents + workers)" } },
  { id: "beauty", label: "Hair salon / barber", naics: ["812111", "812112"], reach: 5000, demand: { kind: "band", from: 3, to: 12, who: "people aged 15–64" } },
  { id: "cram", label: "Tutoring / test prep", naics: ["611691"], reach: 6000, demand: { kind: "band", from: 2, to: 3, who: "people aged 10–19" } },
  { id: "daycare", label: "Child care", naics: ["624410"], reach: 5000, demand: { kind: "band", from: 0, to: 0, who: "children aged 0–4" } },
  { id: "clinic", label: "Physician office", naics: ["621111"], reach: 8000, demand: { kind: "band", from: 13, to: 17, who: "people aged 65+" } },
  { id: "dental", label: "Dental office", naics: ["621210"], reach: 6000, demand: { kind: "total", who: "residents" } },
  { id: "nursing", label: "Nursing / assisted living", naics: ["623311", "623312"], reach: 15000, demand: { kind: "band", from: 15, to: 17, who: "people aged 75+" } },
  { id: "homecare", label: "Home health care", naics: ["621610"], reach: 15000, demand: { kind: "band", from: 15, to: 17, who: "people aged 75+" } },
  { id: "supermkt", label: "Supermarket / grocery", naics: ["445110"], reach: 4000, demand: { kind: "households", who: "households" } },
  { id: "drugstore", label: "Pharmacy / drugstore", naics: ["446110"], reach: 3000, demand: { kind: "total", who: "residents" } },
  { id: "realestate", label: "Real estate agent", naics: ["531210"], reach: 10000, demand: { kind: "band", from: 4, to: 7, who: "people aged 20–39" } },
];

export function demand(agg, ind) {
  const d = ind.demand;
  if (d.kind === "band") return bandSum(agg.bands, d.from, d.to);
  if (d.kind === "daytime") return agg.pop + agg.workers;
  if (d.kind === "households") return agg.hh;
  return agg.pop;
}

/** Area of the intersection of two circles (radii a, b, centers d apart), m² */
export function lensArea(a, b, d) {
  if (d >= a + b) return 0;
  if (d <= Math.abs(a - b)) return Math.PI * Math.min(a, b) ** 2;
  const x = (d * d + a * a - b * b) / (2 * d * a), y = (d * d + b * b - a * a) / (2 * d * b);
  return a * a * Math.acos(x) + b * b * Math.acos(y) - 0.5 * Math.sqrt((-d + a + b) * (d + a - b) * (d - a + b) * (d + a + b));
}

/**
 * Establishments in the circle from ZIP Code Business Patterns.
 * biz rows: [lat, lon, zipRadiusM, {naics: est}]. A ZIP is treated as a disk of its land area
 * around its ZCTA point; its establishments count by the share of that disk inside the circle.
 * ponytail: real ZIP shapes are not disks; upgrade with ZCTA polygons if it matters.
 */
export function establishments(biz, lat, lon, r, naics, weight = null) {
  let n = 0;
  for (const z of biz) {
    const d = distM(lat, lon, z[0], z[1]);
    const share = lensArea(r, z[2], d) / (Math.PI * z[2] ** 2);
    if (!(share > 0)) continue;
    const w = share * (weight ? weight(d) : 1);
    for (const c of naics) n += (z[3][c] || 0) * w;
  }
  return n;
}

export const CROWDED = 0.8, SPARSE = 1.25;
export function competition(dem, est, natDem, natEst) {
  const perStore = est > 0 ? dem / est : null;
  const natPerStore = natEst > 0 ? natDem / natEst : null;
  const index = perStore != null && natPerStore ? perStore / natPerStore : null;
  const level = index == null ? null : index < CROWDED ? "crowded" : index > SPARSE ? "sparse" : "even";
  return { est, perStore, natPerStore, index, level };
}

export function townType(pop, workers, natPop, natWorkers) {
  if (!(pop > 0)) return null;
  const ratio = (pop + workers) / pop;
  return { ratio, natRatio: (natPop + natWorkers) / natPop, kind: ratio < 1.3 ? "home" : ratio <= 2 ? "mixed" : "work" };
}
