// US version of the map UI. Same layout as ../app.js; data = Census block groups (see calc.js).
import {
  carShare, reachFor, N_BANDS, BAND_LABELS, US_INDUSTRIES, tilesFor, aggregate, bandSum, decay, demand,
  establishments, competition, townType,
} from "./calc.js";

// Radius slider is in quarter miles; r is always meters inside the code and in the URL
const QMI = 402.336;
const rOf = () => Math.round(+els.radius.value * QMI);
const miles = (r) => { const q = Math.round(r / QMI) / 4; return `${q % 1 ? q.toFixed(2).replace(/0$/, "") : q} mi`; };
const dist = (m) => (m < 800 ? `${fmt(Math.round(m / 10) * 10)} m` : `${(m / 1609.34).toFixed(1)} mi`);
const byId = (id) => US_INDUSTRIES.find((x) => x.id === id) || null;
const fmt = (n) => Math.round(n).toLocaleString("en-US");
const approx = (n) => (n >= 1000 ? fmt(Math.round(n / 10) * 10) : fmt(n));
const usd = (n) => (n >= 1e6 ? `$${(n / 1e6).toFixed(1)}M` : `$${fmt(Math.round(n / 1000))}k`);
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
const badge = (b) => `<span class="basis basis-${b}">${{ official: "Official", derived: "Derived", provisional: "Provisional" }[b]}</span>`;

const map = L.map("map").setView([40.758, -73.9855], 13);
// USGS The National Map: public domain, no key
const usgs = (name) => L.tileLayer(`https://basemap.nationalmap.gov/arcgis/rest/services/${name}/MapServer/tile/{z}/{y}/{x}`, {
  maxZoom: 19, maxNativeZoom: 16,
  attribution: '<a href="https://www.usgs.gov/programs/national-geospatial-program/national-map" target="_blank" rel="noopener">USGS The National Map</a>',
});
const baseLayers = { Topo: usgs("USGSTopo"), Imagery: usgs("USGSImageryOnly"), "Imagery + labels": usgs("USGSImageryTopo") };
baseLayers.Topo.addTo(map);
L.control.layers(baseLayers, null, { position: "topright" }).addTo(map);

const $ = (id) => document.getElementById(id);
const els = Object.fromEntries(["radius", "radiusOut", "status", "results", "single", "compare", "pop", "hh", "mf", "meanAge",
  "pyramid", "cmpTable", "pyramidA", "pyramidB", "cmpToggle", "moveTarget", "maskNote", "missingNote", "meta", "nowNote",
  "industry", "targetTile", "industryNote", "report", "reportBox"].map((k) => [k, $(k)]));

els.industry.append(new Option("(pick a business type for a site report)", ""));
for (const ind of US_INDUSTRIES) els.industry.append(new Option(ind.label, ind.id));
$("printBtn").addEventListener("click", () => window.print());

const COLOR = { A: "#2a78d6", B: "#4a3aa7" };
const centers = { A: null, B: null }, circles = { A: null, B: null };
let compareMode = false, moveTarget = "A", computeSeq = 0;

const cache = new Map();
const getJSON = (url) => {
  if (!cache.has(url)) cache.set(url, fetch(url).then((r) => (r.ok ? r.json() : null)).catch(() => null));
  return cache.get(url);
};
let nat = null;

async function rowsFor(dir, center, r) {
  const have = new Set(dir === "data" ? nat.tiles : nat.bizTiles);
  const parts = await Promise.all(tilesFor(center.lat, center.lng, r).filter((t) => have.has(t)).map((t) => getJSON(`${dir}/${t}.json`)));
  return parts.flatMap((x) => x || []);
}

async function aggregateAt(center, r) {
  const rows = await rowsFor("data", center, r);
  return { agg: aggregate(rows, center.lat, center.lng, r), rows };
}

function renderPyramid(container, bands, total, hi = null) {
  container.replaceChildren();
  if (total <= 0) return;
  const maxPct = Math.max(0.1, ...bands.map((b) => (Math.max(b.m, b.f) / total) * 100));
  for (let i = N_BANDS - 1; i >= 0; i--) {
    const { m, f } = bands[i];
    const row = document.createElement("div");
    row.className = hi && i >= hi.from && i <= hi.to ? "pyr-row target" : "pyr-row";
    row.title = `Age ${BAND_LABELS[i]}: male ${fmt(m)} / female ${fmt(f)}`;
    row.innerHTML = `
      <div class="pyr-side"><div class="pyr-bar male" style="width:${(((m / total) * 100) / maxPct) * 100}%"></div></div>
      <span class="pyr-lbl">${BAND_LABELS[i]}</span>
      <div class="pyr-side right"><div class="pyr-bar female" style="width:${(((f / total) * 100) / maxPct) * 100}%"></div></div>`;
    container.append(row);
  }
}

function renderSingle(agg) {
  els.pop.textContent = fmt(agg.pop);
  els.hh.textContent = fmt(agg.hh);
  els.mf.textContent = `${fmt(agg.male)} / ${fmt(agg.female)}`;
  els.meanAge.textContent = agg.meanAge == null ? "–" : agg.meanAge.toFixed(1);
  els.targetTile.hidden = true;
  els.industryNote.hidden = true;
  const d = byId(els.industry.value)?.demand;
  renderPyramid(els.pyramid, agg.bands, agg.pop, d?.kind === "band" ? d : null);
}

const sec = (no, title, body, reading) => `<section class="rp-sec"><h3><span class="rp-no">${no}</span>${title}</h3>${body}${reading ? `<p class="rp-read">→ ${reading}</p>` : ""}</section>`;

async function whereIsUS(c) {
  try {
    const j = await getJSON(`https://photon.komoot.io/reverse?lat=${c.lat.toFixed(5)}&lon=${c.lng.toFixed(5)}&limit=1`);
    const p = j?.features?.[0]?.properties;
    return p ? [p.district || p.locality || p.name, p.city || p.county, p.state].filter(Boolean).join(", ") : null;
  } catch { return null; }
}

async function buildReportUS({ center, r, ind, agg, rows }) {
  const [biz, sales, county, place] = await Promise.all([
    rowsFor("biz", center, r), getJSON("sales.json"), getJSON("county.json"), whereIsUS(center),
  ]);
  const reach = reachFor(ind, agg.mode), car = carShare(agg.mode);
  const w = decay(reach);
  const dem = demand(agg, ind);
  const demW = demand(aggregate(rows, center.lat, center.lng, r, w), ind);
  const natDem = demand(nat, ind);
  const est = establishments(biz, center.lat, center.lng, r, ind.naics);
  const natEst = ind.naics.reduce((t, c) => t + (nat.est[c] || 0), 0);
  const comp = competition(dem, est, natDem, natEst);
  const town = townType(agg.pop, agg.workers, nat.pop, nat.workers);
  const st = agg.county?.slice(0, 2);
  const s = sales?.[ind.id];
  const ss = (st && s?.st?.[st]) || s?.nat;
  const cty = county?.[agg.county];

  const lead = comp.index == null
    ? `About ${approx(dem)} ${esc(ind.demand.who)} live within ${miles(r)}, and no ${esc(ind.label.toLowerCase())} businesses are counted here.`
    : `About ${approx(dem)} ${esc(ind.demand.who)} within ${miles(r)} and about ${approx(est)} competitors: ${approx(comp.perStore)} per business, ${comp.index.toFixed(2)}× the US average.`;

  const parts = [];
  parts.push(sec(1, "How many likely customers",
    `<div class="rp-big">${approx(dem)} ${badge("derived")}</div>
     <p class="rp-sub">${esc(ind.demand.who)} / population ${fmt(agg.pop)}, ${fmt(agg.hh)} households, ${agg.bgs} block groups</p>
     <p class="rp-sub">Weighted by distance: about ${approx(demW)} ${badge("provisional")} (someone ${dist(reach)} away counts half as much as someone next door${reach < ind.reach * 0.95 ? `; shorter than the usual ${dist(ind.reach)} because ${Math.round((1 - car) * 100)}% of people here who travel to work take transit, walk or bike` : ""})</p>
     <p class="rp-how">ACS 2020–2024 5-year estimates by block group. A block group counts if its population center is inside the circle.</p>`));
  parts.push(sec(2, "How many competitors",
    `<table class="rp-tbl">
       <tr><th>Businesses in the circle</th><td>about ${approx(est)} ${badge("derived")}</td></tr>
       <tr><th>Customers per business</th><td>${comp.perStore == null ? "–" : approx(comp.perStore)} (US ${comp.natPerStore == null ? "–" : approx(comp.natPerStore)})</td></tr>
       <tr><th>vs the US</th><td>${comp.index == null ? "–" : `${comp.index.toFixed(2)}×`}</td></tr>
     </table><p class="rp-how">ZIP Code Business Patterns 2023 (NAICS ${ind.naics.join(", ")}). A ZIP counts by the share of its area inside the circle. Below 1× = more businesses per customer than average. Excludes the self-employed.</p>`,
    comp.level === "crowded" ? "Crowded: more competitors per customer than the US average. You need a clear reason to be chosen."
      : comp.level === "sparse" ? "Room to grow: fewer competitors per customer than the US average."
        : comp.level === "even" ? "About average competition." : ""));
  const md = agg.mode, natCar = carShare(nat.mode), pct = (x) => `${Math.round(x * 100)}%`;
  if (md[4] > 0) parts.push(sec(3, "How people get around",
    `<table class="rp-tbl">
       <tr><th>Drive (car, truck, van)</th><td>${pct(md[0] / md[4])} (US ${pct(nat.mode[0] / nat.mode[4])})</td></tr>
       <tr><th>Public transit</th><td>${pct(md[1] / md[4])} (US ${pct(nat.mode[1] / nat.mode[4])})</td></tr>
       <tr><th>Walk or bike</th><td>${pct(md[2] / md[4])} (US ${pct(nat.mode[2] / nat.mode[4])})</td></tr>
       <tr><th>Work from home</th><td>${pct(md[3] / md[4])} (US ${pct(nat.mode[3] / nat.mode[4])})</td></tr>
     </table><p class="rp-how">How residents get to work, ACS B08301. A stand-in for how they shop: there is no official survey of shopping trips by block group.</p>`,
    car >= 0.85 ? "A driving area: parking and visibility from the main road matter more than foot traffic. Customers can come from several miles away."
      : car >= 0.6 ? "Mostly driving, with some walking and transit. Parking still matters."
        : "A walking and transit area: foot traffic and closeness to stations matter; customers come from a shorter distance."));
  if (town) parts.push(sec(4, "Homes or jobs",
    `<table class="rp-tbl">
       <tr><th>Residents</th><td>${fmt(agg.pop)}</td></tr>
       <tr><th>People who work here</th><td>${fmt(agg.workers)}</td></tr>
       <tr><th>Daytime ÷ residents</th><td>${town.ratio.toFixed(2)} (US ${town.natRatio.toFixed(2)})</td></tr>
     </table><p class="rp-how">Jobs by workplace from LEHD LODES8 (latest year per state).</p>`,
    { home: "Mostly homes: weekday daytime is quiet, evenings and weekends are busy.", mixed: "A mix of homes and workplaces.", work: "A job center: busy on weekday daytime, quiet on weekends." }[town.kind]));
  if (ss) parts.push(sec(5, "Typical sales",
    `<div class="rp-big">${usd(ss.rpe * ss.size)}<span class="unit"> / year</span> ${badge("derived")}</div>
     <p class="rp-sub">An average ${esc(ind.label.toLowerCase())} in ${st && s?.st?.[st] ? "this state" : "the US"}: ${ss.size.toFixed(1)} employees × ${usd(ss.rpe)} per employee (US ${usd(s.nat.rpe * s.nat.size)}).</p>
     <p class="rp-how">2022 Economic Census, receipts ÷ establishments. Not the sales of any specific business.</p>`));
  parts.push(sec(6, "Income",
    `<table class="rp-tbl">
       <tr><th>Median household income</th><td>${agg.income ? `about ${usd(agg.income)}` : "–"} (US ${usd(nat.income)})</td></tr>
       <tr><th>vs the US</th><td>${agg.income ? `${(agg.income / nat.income).toFixed(2)}×` : "–"}</td></tr>
     </table><p class="rp-how">ACS B19013, household-weighted mean of the block group medians in the circle (an approximation of the circle's median).</p>`));
  if (cty) parts.push(sec(7, "Population trend",
    `<table class="rp-tbl"><tr><th>${esc(cty.name)}</th><td>2020→2025 ${cty.g >= 1 ? "+" : ""}${((cty.g - 1) * 100).toFixed(1)}%</td></tr></table>
     <p class="rp-how">Census Bureau county population estimates, Vintage 2025 (April 2020 base to July 2025). County, not the circle.</p>`,
    cty.g >= 1.03 ? "The county is growing." : cty.g < 0.99 ? "The county is shrinking. Plan for a smaller market." : "The county is roughly flat."));

  const today = new Date().toLocaleDateString("en-US");
  return `<div class="rp-head">
      <div class="rp-kicker">Site report | ${esc(ind.label)}</div>
      <div class="rp-place">${esc(place || `${center.lat.toFixed(4)}, ${center.lng.toFixed(4)}`)} · radius ${miles(r)}</div>
      <p class="rp-lead">${lead}</p>
    </div>${parts.join("")}
    <p class="rp-foot">Made ${today} | Trade Area Maker (US) | Sources: ${Object.values(nat.meta).map(esc).join("; ")}. Labels: Official = the published value; Derived = computed only from published values; Provisional = an uncalibrated assumption.</p>`;
}

let reportSeq = 0;
async function renderReport(res, r) {
  const ind = byId(els.industry.value), seq = ++reportSeq;
  if (!ind || !centers.A || compareMode) { els.reportBox.hidden = true; return; }
  els.reportBox.hidden = false;
  els.report.innerHTML = '<p class="status">Building the report…</p>';
  try {
    const html = await buildReportUS({ center: centers.A, r, ind, agg: res.agg, rows: res.rows });
    if (seq === reportSeq) els.report.innerHTML = html;
  } catch (e) {
    if (seq === reportSeq) els.report.innerHTML = '<p class="note warn">Could not build the report. Try again later.</p>';
    console.error(e);
  }
}

function renderCompare(a, b) {
  const row = (l, x, y) => `<tr><td>${l}</td><td>${x}</td><td>${y}</td></tr>`;
  const age = (x) => (x.meanAge == null ? "–" : x.meanAge.toFixed(1));
  const old = (x) => (x.pop > 0 ? `${((bandSum(x.bands, 13, N_BANDS - 1) / x.pop) * 100).toFixed(1)}%` : "–");
  const diff = a.pop > 0 ? ((b.pop - a.pop) / a.pop) * 100 : null;
  els.cmpTable.innerHTML = `
    <tr><th></th><th><span class="dot" style="background:${COLOR.A}"></span>Spot A</th><th><span class="dot" style="background:${COLOR.B}"></span>Spot B</th></tr>
    ${row("Population", fmt(a.pop), fmt(b.pop) + (diff == null ? "" : ` <span class="delta">(${diff >= 0 ? "+" : ""}${diff.toFixed(0)}%)</span>`))}
    ${row("Households", fmt(a.hh), fmt(b.hh))}
    ${row("Mean age", age(a), age(b))}
    ${row("Aged 65+", old(a), old(b))}
    ${row("Drive to work", a.mode[4] ? `${Math.round((a.mode[0] / a.mode[4]) * 100)}%` : "–", b.mode[4] ? `${Math.round((b.mode[0] / b.mode[4]) * 100)}%` : "–")}
    ${row("Median household income", a.income ? usd(a.income) : "–", b.income ? usd(b.income) : "–")}`;
  renderPyramid(els.pyramidA, a.bands, a.pop);
  renderPyramid(els.pyramidB, b.bands, b.pop);
}

async function recompute() {
  if (!centers.A || !nat) return;
  const seq = ++computeSeq, r = rOf();
  els.status.textContent = "Calculating…";
  els.status.hidden = false;
  const resA = await aggregateAt(centers.A, r);
  const resB = compareMode && centers.B ? await aggregateAt(centers.B, r) : null;
  if (seq !== computeSeq) return;
  els.status.hidden = true;
  els.results.hidden = false;
  els.single.hidden = !!resB;
  els.compare.hidden = !resB;
  if (resB) {
    renderCompare(resA.agg, resB.agg);
    els.reportBox.hidden = true;
  } else {
    renderSingle(resA.agg);
    renderReport(resA, r);
    if (compareMode) els.status.hidden = false, els.status.textContent = "Click the map to set spot B";
  }
  els.maskNote.hidden = true;
  els.missingNote.hidden = resA.agg.bgs > 0;
  els.missingNote.textContent = "⚠ No block group center is inside this circle. Make the radius larger.";
  els.nowNote.hidden = !(r < 1200 && resA.agg.bgs > 0);
  els.nowNote.textContent = "Small circle: block groups count whole (in or out by their population center), so the numbers are rough.";
  els.meta.textContent = `Radius ${miles(r)} / center A ${centers.A.lat.toFixed(4)}, ${centers.A.lng.toFixed(4)}` +
    (resB ? ` / center B ${centers.B.lat.toFixed(4)}, ${centers.B.lng.toFixed(4)}` : "");
  syncUrl();
}

function setPoint(key, ll) {
  centers[key] = ll;
  const r = rOf();
  if (!circles[key]) circles[key] = L.circle(ll, { radius: r, color: COLOR[key], weight: 2, fillOpacity: 0.08 }).addTo(map);
  else circles[key].setLatLng(ll).setRadius(r);
  recompute();
}
function removePoint(key) {
  centers[key] = null;
  circles[key]?.remove();
  circles[key] = null;
}
function setCompareMode(on) {
  compareMode = on;
  els.cmpToggle.textContent = on ? "End comparison" : "Compare another spot";
  els.cmpToggle.classList.toggle("active", on);
  els.moveTarget.hidden = !on;
  moveTarget = on ? "B" : "A";
  updateMoveTargetUI();
  if (!on) removePoint("B");
  recompute();
}
function updateMoveTargetUI() {
  for (const b of els.moveTarget.querySelectorAll("button")) b.classList.toggle("active", b.dataset.t === moveTarget);
}

function applyUrlState() {
  const p = new URLSearchParams(location.search);
  if (byId(p.get("ind"))) els.industry.value = p.get("ind");
  const lat = parseFloat(p.get("lat")), lng = parseFloat(p.get("lng")), r = parseInt(p.get("r"), 10);
  if (!Number.isFinite(lat) || !Number.isFinite(lng)) return;
  if (r >= 300 && r <= 25000) { els.radius.value = Math.max(1, Math.min(60, Math.round(r / QMI))); els.radiusOut.textContent = miles(rOf()); }
  map.setView([lat, lng], r > 5000 ? 11 : 13);
  setPoint("A", L.latLng(lat, lng));
  const lat2 = parseFloat(p.get("lat2")), lng2 = parseFloat(p.get("lng2"));
  if (Number.isFinite(lat2) && Number.isFinite(lng2)) { setCompareMode(true); setPoint("B", L.latLng(lat2, lng2)); }
}
function syncUrl() {
  if (!centers.A) return;
  const p = new URLSearchParams({ lat: centers.A.lat.toFixed(5), lng: centers.A.lng.toFixed(5), r: rOf() });
  if (els.industry.value) p.set("ind", els.industry.value);
  if (compareMode && centers.B) { p.set("lat2", centers.B.lat.toFixed(5)); p.set("lng2", centers.B.lng.toFixed(5)); }
  history.replaceState(null, "", `?${p}`);
}

getJSON("national.json").then((n) => {
  if (!n) { els.status.textContent = "Cannot read national.json. Run scripts/us/build_us.py."; return; }
  nat = n;
  applyUrlState();
});

els.cmpToggle.addEventListener("click", () => setCompareMode(!compareMode));
els.moveTarget.addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  moveTarget = b.dataset.t;
  updateMoveTargetUI();
});
map.on("click", (e) => setPoint(compareMode ? moveTarget : "A", e.latlng));
els.industry.addEventListener("change", () => { recompute(); syncUrl(); });
let debounce = null;
els.radius.addEventListener("input", () => {
  els.radiusOut.textContent = miles(rOf());
  for (const k of ["A", "B"]) circles[k]?.setRadius(rOf());
  clearTimeout(debounce);
  debounce = setTimeout(recompute, 120);
});

// ---- search (Photon, OpenStreetMap data; CORS-enabled, no key) ----
const addrInput = $("addr"), addrList = $("addrList");
let addrSeq = 0, addrDebounce = null;
const closeAddrList = () => { addrList.hidden = true; addrList.replaceChildren(); };
async function searchAddress(q) {
  const seq = ++addrSeq;
  const j = await fetch(`https://photon.komoot.io/api/?q=${encodeURIComponent(q)}&limit=8&lang=en&bbox=-180,17,-64,72`).then((r) => r.json()).catch(() => null);
  if (seq !== addrSeq) return;
  addrList.replaceChildren();
  for (const f of (j?.features || []).filter((f) => f.properties.countrycode === "US")) {
    const p = f.properties, [lon, lat] = f.geometry.coordinates;
    const li = document.createElement("li");
    li.innerHTML = `${esc(p.name || [p.housenumber, p.street].filter(Boolean).join(" "))} <span class="cand-sub">${esc([p.city, p.state].filter(Boolean).join(", "))}</span>`;
    li.addEventListener("click", () => { closeAddrList(); map.setView([lat, lon], 14); setPoint(compareMode ? moveTarget : "A", L.latLng(lat, lon)); });
    addrList.append(li);
  }
  if (!addrList.children.length) {
    const li = document.createElement("li");
    li.className = "empty";
    li.textContent = "Nothing found";
    addrList.append(li);
  }
  addrList.hidden = false;
}
addrInput.addEventListener("input", () => {
  clearTimeout(addrDebounce);
  const q = addrInput.value.trim();
  if (q.length < 3) return closeAddrList();
  addrDebounce = setTimeout(() => searchAddress(q), 400);
});
addrInput.addEventListener("keydown", (e) => {
  if (e.key === "Enter") { clearTimeout(addrDebounce); if (addrInput.value.trim()) searchAddress(addrInput.value.trim()); }
  else if (e.key === "Escape") closeAddrList();
});
document.addEventListener("click", (e) => { if (!e.target.closest(".search")) closeAddrList(); });
