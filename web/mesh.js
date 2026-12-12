// 500mメッシュ(世界測地系)の座標計算と円内集計。純関数のみ(nodeテスト可能)。

export const DLAT = 15 / 3600;   // 500mメッシュの緯度幅
export const DLON = 22.5 / 3600; // 500mメッシュの経度幅

// 9桁メッシュコード → セル中心 [lat, lon]
export function meshCentroid(code) {
  const p = +code.slice(0, 2), q = +code.slice(2, 4);
  const a = +code[4], b = +code[5], c = +code[6], d = +code[7], m = +code[8];
  let lat = p / 1.5 + a * (5 / 60) + c * (1 / 120);
  let lon = 100 + q + b * (7.5 / 60) + d * (1 / 80);
  if (m === 3 || m === 4) lat += DLAT;
  if (m === 2 || m === 4) lon += DLON;
  return [lat + DLAT / 2, lon + DLON / 2];
}

// 8桁(1km)メッシュコード → セル中心 [lat, lon]。1kmセルは500mの2倍の大きさ（cellWeight の size=2）
export function meshCentroid1k(code) {
  const p = +code.slice(0, 2), q = +code.slice(2, 4);
  const a = +code[4], b = +code[5], c = +code[6], d = +code[7];
  return [p / 1.5 + a * (5 / 60) + c * (1 / 120) + DLAT, 100 + q + b * (7.5 / 60) + d * (1 / 80) + DLON];
}

// bboxに掛かる1次メッシュコード一覧
export function primaryMeshesInBBox(latMin, latMax, lonMin, lonMax) {
  const out = [];
  for (let p = Math.floor(latMin * 1.5); p <= Math.floor(latMax * 1.5); p++) {
    for (let q = Math.floor(lonMin) - 100; q <= Math.floor(lonMax) - 100; q++) {
      out.push(`${p}${String(q).padStart(2, "0")}`);
    }
  }
  return out;
}

// 円のbbox [latMin, latMax, lonMin, lonMax]（セル半対角のマージン付き）
export function circleBBox(lat, lon, r) {
  const margin = 400; // m: セル中心がbbox外でもサブ点が円に入る余地
  const dLat = (r + margin) / 110946;
  const dLon = (r + margin) / (111320 * Math.cos((lat * Math.PI) / 180));
  return [lat - dLat, lat + dLat, lon - dLon, lon + dLon];
}

export const N_BANDS = 20;

// セルのうち円に入る面積の割合 [0,1]。全部外・全部内は角の距離で即決し、
// 境界に掛かるセルだけ N×N のサブ点で数える。N はサブ点の間隔が r/16 以下になる値。
// 旧版は 2×2 固定で、半径300mだと人口が中央値13%・最悪100%（円がセルの中に収まると0人）ずれた。
export function cellWeight(c, clat, clon, r, size = 1) {
  const kx = 111320 * Math.cos((clat * Math.PI) / 180);
  const ky = 110946;
  const hx = (DLON / 2) * kx * size, hy = (DLAT / 2) * ky * size; // セルの半幅(m)。size=0.5 で250m
  const cx = Math.abs((c.lo - clon) * kx), cy = Math.abs((c.la - clat) * ky);
  const nx = Math.max(cx - hx, 0), ny = Math.max(cy - hy, 0);
  if (nx * nx + ny * ny >= r * r) return 0; // 一番近い点も円の外
  const fx = cx + hx, fy = cy + hy;
  if (fx * fx + fy * fy <= r * r) return 1; // 一番遠い角も円の中
  const n = Math.max(2, Math.ceil((2 * Math.max(hx, hy)) / (r / 16)));
  const x0 = (c.lo - clon) * kx - hx, y0 = (c.la - clat) * ky - hy;
  const sx = (2 * hx) / n, sy = (2 * hy) / n;
  let inside = 0;
  for (let i = 0; i < n; i++) {
    const dy = y0 + (i + 0.5) * sy;
    for (let j = 0; j < n; j++) {
      const dx = x0 + (j + 0.5) * sx;
      if (dx * dx + dy * dy <= r * r) inside++;
    }
  }
  return inside / (n * n);
}

/**
 * 250mメッシュの人口の割合 q=[南西,南東,北西,北東]（合計1）があるセルは、4つの250m区画ごとに
 * 円に入る面積の割合を出し、人口の割合で重みづけする。500mを一様とみなすより、団地や公園の偏りを拾える。
 * q が無ければ（人口0のセルなど）500m全体の面積の割合。
 */
export function cellWeightQ(c, clat, clon, r) {
  if (!c.q) return cellWeight(c, clat, clon, r);
  let w = 0;
  for (let k = 0; k < 4; k++) {
    if (!c.q[k]) continue;
    const sub = { la: c.la + (k >= 2 ? DLAT / 4 : -DLAT / 4), lo: c.lo + (k % 2 ? DLON / 4 : -DLON / 4) };
    w += c.q[k] * cellWeight(sub, clat, clon, r, 0.5);
  }
  return w;
}

/** 円の中心からセル中心までの距離(m) */
export function cellDist(c, clat, clon) {
  const dx = (c.lo - clon) * 111320 * Math.cos((clat * Math.PI) / 180);
  const dy = (c.la - clat) * 110946;
  return Math.sqrt(dx * dx + dy * dy);
}

/**
 * 来店の距離減衰。中心から d50 (m) の人は、すぐそばの人の半分しか来ない、とする形
 * f(d) = 1 / (1 + (d/d50)^2)。d50 は業種ごとの仮置き（report.js の reach）。
 */
export function distanceDecay(d50) {
  return (d) => 1 / (1 + (d / d50) ** 2);
}

// cells: [{la, lo, v}] (v = [総数,男,女,世帯,平均年齢, b0m,b0f,...,b19m,b19f])
// セルの円内面積の割合（cellWeight）で重み付き合計する。decay(距離m) を渡すと近い人ほど重く数える
export function aggregateCircle(cells, clat, clon, r, decay = null) {
  const nv = 5 + 2 * N_BANDS;
  const sum = new Array(nv).fill(0);
  let cellCount = 0, maskedPop = 0;
  let ageNum = 0, ageDen = 0;
  for (const c of cells) {
    let w = cellWeightQ(c, clat, clon, r);
    if (w === 0) continue;
    if (decay) w *= decay(cellDist(c, clat, clon));
    cellCount++;
    for (let i = 0; i < nv; i++) {
      if (i !== 4 && c.v[i] != null) sum[i] += c.v[i] * w;
    }
    if (c.v[4] != null && c.v[0] != null) {
      ageNum += c.v[4] * c.v[0] * w;
      ageDen += c.v[0] * w;
    }
    if (c.v[0] != null && c.v[5] == null) maskedPop += c.v[0] * w;
  }
  const bands = [];
  for (let i = 0; i < N_BANDS; i++) {
    bands.push({ m: Math.round(sum[5 + 2 * i]), f: Math.round(sum[6 + 2 * i]) });
  }
  return {
    pop: Math.round(sum[0]),
    male: Math.round(sum[1]),
    female: Math.round(sum[2]),
    hh: Math.round(sum[3]),
    meanAge: ageDen > 0 ? ageNum / ageDen : null,
    bands,
    cellCount,
    maskedPop: Math.round(maskedPop),
  };
}

// バンド範囲和(総数)。from/toはバンドindex(含む)
export function bandSum(bands, from, to) {
  let s = 0;
  for (let i = from; i <= to; i++) s += bands[i].m + bands[i].f;
  return s;
}

// ---------------------------------------------------------------------------
// 2020年のメッシュを「今」に寄せる。
// adj = 円の中心がある市区町村の 2025年÷2020年（国勢調査どうし）:
//   { m:[20], f:[20] 5歳階級×男女の比, pop, hh, sm, sf 総数・世帯・男・女の比 }
// 年齢の比は「同じ年齢階級どうし」なので、5年分の高齢化（コーホートのずれ）と転入出をまとめて含む。
// ponytail: 円が市区町村の境をまたいでも中心の市区町村の比を使う。2025年のメッシュが出たら差し替える
// ---------------------------------------------------------------------------
const MID = Array.from({ length: N_BANDS }, (_, i) => (i === N_BANDS - 1 ? 97.5 : 5 * i + 2.5));

function bandMean(bands) {
  let n = 0, s = 0;
  bands.forEach((b, i) => { n += b.m + b.f; s += (b.m + b.f) * MID[i]; });
  return n > 0 ? s / n : null;
}

export function adjustAgg(agg, adj) {
  if (!adj) return agg;
  const bands = agg.bands.map((b, i) => ({ m: Math.round(b.m * adj.m[i]), f: Math.round(b.f * adj.f[i]) }));
  const m0 = bandMean(agg.bands), m1 = bandMean(bands);
  return {
    ...agg,
    pop: Math.round(agg.pop * adj.pop),
    hh: Math.round(agg.hh * adj.hh),
    male: Math.round(agg.male * adj.sm),
    female: Math.round(agg.female * adj.sf),
    meanAge: agg.meanAge != null && m0 != null && m1 != null ? agg.meanAge + (m1 - m0) : agg.meanAge,
    bands,
    maskedPop: Math.round(agg.maskedPop * adj.pop),
    base2020: agg,
  };
}
