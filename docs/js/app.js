/* Suffolk County restaurant violations dashboard. Plain JavaScript; data are precomputed by the Python pipeline. */
(function () {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const EPOCH = Date.UTC(2011, 0, 1);
  const DAY = 864e5;
  const fmt = (n) => (n == null || isNaN(n) ? "–" : Number(n).toLocaleString("en-US"));
  const pct = (x) => (x == null || isNaN(x) ? "–" : (100 * x).toFixed(1) + "%");
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const dayToDate = (d) => new Date(EPOCH + d * DAY);
  const dayToISO = (d) => dayToDate(d).toISOString().slice(0, 10);
  const isoToDay = (s) => Math.round((Date.parse(s + "T00:00:00Z") - EPOCH) / DAY);
  const dayYear = (d) => dayToDate(d).getUTCFullYear();
  const dayMonthKey = (d) => { const x = dayToDate(d); return x.getUTCFullYear() + "-" + String(x.getUTCMonth() + 1).padStart(2, "0"); };
  const CAT_COLORS = ["#4e79a7", "#f28e2b", "#59a14f", "#b07aa1", "#9c755f", "#76b7b2", "#edc948", "#bab0ac",
    "#e15759", "#86bcb6", "#8cd17d", "#d37295", "#a0cbe8", "#ffbe7d", "#79706e", "#ff9d9a"];
  const PEST_LABEL = ["Observed pest activity", "Conducive condition", "Preventive deficiency", "Pesticide misuse"];

  const D = {};            // loaded data
  const S = {              // UI state
    years: new Set([2025]), useRange: false, from: null, to: null,
    city: "", zip: "", estId: -1, cats: null, pests: new Set([0, 1, 2, 3]), recurringOnly: false,
    mode: "raw", bw: 500, showEst: true, compare: false, cmpA: 2025, cmpB: 2024, tab: "map",
    animating: false, animMonths: null, animIdx: 0, animScale: null, explorerLimit: 120, explorerRows: [], selEst: -1
  };
  const MAPS = {};          // {a:{map,ready,canvas}, b:{...}}
  let texts = {};           // bucket cache

  /* ---------- loading ---------- */
  async function getJSON(path) {
    const r = await fetch(path);
    if (!r.ok) throw new Error(path + " → HTTP " + r.status);
    return r.json();
  }
  async function loadAll() {
    const [meta, grid, est, viol, ins, boundary, overview, temporal, recurrence, concentration, cooc, seq, chains,
      spatial, property, reporting, regression, outliers, validation] = await Promise.all([
      getJSON("data/meta.json"), getJSON("data/grid.json"), getJSON("data/establishments.json"),
      getJSON("data/violations.json"), getJSON("data/inspections.json"), getJSON("data/boundary.geojson"),
      getJSON("data/overview.json"), getJSON("data/temporal.json"), getJSON("data/recurrence.json"),
      getJSON("data/concentration.json"), getJSON("data/cooccurrence.json"), getJSON("data/sequential.json"),
      getJSON("data/chains.json"), getJSON("data/spatial.json"), getJSON("data/property.json"),
      getJSON("data/reporting.json"), getJSON("data/regression.json"), getJSON("data/outliers.json"),
      getJSON("data/validation.json")]);
    Object.assign(D, { meta, grid, E: est, V: viol, I: ins, boundary, overview, temporal, recurrence, concentration,
      cooc, seq, chains, spatial, property, reporting, regression, outliers, validation, findings: [] });
    try { D.findings = await getJSON("data/findings.json"); } catch (e) { D.findings = []; }
    D.build = await getJSON("data/build_summary.json");
    try { D.pest = await getJSON("data/pest_overlay.json"); } catch (e) { D.pest = null; }
    try { D.tips = await getJSON("data/tips.json"); } catch (e) { D.tips = null; }
    prepare();
  }

  /* ---------- derived lookups ---------- */
  function prepare() {
    const E = D.E, g = D.grid;
    D.N = D.V.d.length;
    D.NI = D.I.d.length;
    D.cities = ["(unknown)"]; const cityIdx = new Map([["", 0]]);
    D.zips = ["(unknown)"]; const zipIdx = new Map([["", 0]]);
    D.eCity = new Int32Array(E.length); D.eZip = new Int32Array(E.length);
    D.hasXY = new Uint8Array(E.length); D.cell = new Int32Array(E.length).fill(-1);
    D.NX = g.nx; D.NY = g.ny;
    E.forEach((r, i) => {
      if (!cityIdx.has(r.city)) { cityIdx.set(r.city, D.cities.length); D.cities.push(r.city); }
      if (!zipIdx.has(r.zip)) { zipIdx.set(r.zip, D.zips.length); D.zips.push(r.zip); }
      D.eCity[i] = cityIdx.get(r.city); D.eZip[i] = zipIdx.get(r.zip);
      if (r.x != null && r.y != null) {
        D.hasXY[i] = 1;
        const cx = Math.min(g.nx - 1, Math.max(0, Math.floor((r.x - g.x0) / g.cell_m)));
        const cy = Math.min(g.ny - 1, Math.max(0, Math.floor((r.y - g.y0) / g.cell_m)));
        D.cell[i] = cy * g.nx + cx;
      }
    });
    D.cityOptions = D.cities.map((c, i) => [c, i]).filter(([c, i]) => i > 0).sort((a, b) => a[0].localeCompare(b[0]));
    D.zipOptions = D.zips.map((z, i) => [z, i]).filter(([z, i]) => i > 0).sort((a, b) => a[0].localeCompare(b[0]));
    D.estByName = E.map((r, i) => [i, r.name + " — " + r.address + (r.city ? ", " + r.city : "")]);
    D.years = [];
    for (let y = 2011; y <= 2025; y++) D.years.push(y);
    S.cats = new Set(D.meta.categories);
  }

  /* ---------- selection ---------- */
  // scope: {years:Set} or {from,to} ; ignoreTime=true disables time filtering
  function currentScope() {
    return S.useRange ? { from: S.from, to: S.to } : { years: S.years };
  }
  function estAllowed(e, opts) {
    const city = opts.city !== undefined ? opts.city : S.city;
    const zip = opts.zip !== undefined ? opts.zip : S.zip;
    const estId = opts.estId !== undefined ? opts.estId : S.estId;
    if (estId >= 0 && e !== estId) return false;
    if (city && D.E[e].city !== city) return false;
    if (zip && D.E[e].zip !== zip) return false;
    return true;
  }
  function timeOK(d, y, sc) {
    if (!sc) return true;
    if (sc.from != null) return d >= sc.from && d <= sc.to;
    return sc.years.has(y);
  }
  function selectViolations(o = {}) {
    const sc = o.ignoreTime ? null : (o.scope || currentScope());
    const cats = o.cats || S.cats, pests = o.pests || S.pests;
    const rec = o.recurringOnly !== undefined ? o.recurringOnly : S.recurringOnly;
    const catOn = new Uint8Array(D.meta.categories.length);
    D.meta.categories.forEach((c, i) => { catOn[i] = cats.has(c) ? 1 : 0; });
    const pestOn = [pests.has(0), pests.has(1), pests.has(2), pests.has(3), true].map((b) => (b ? 1 : 0));
    const estOK = new Uint8Array(D.E.length);
    for (let e = 0; e < D.E.length; e++) estOK[e] = estAllowed(e, o) ? 1 : 0;
    const V = D.V, out = [];
    const useCat = !o.ignoreCategories;
    for (let i = 0; i < D.N; i++) {
      if (!timeOK(V.d[i], V.y[i], sc)) continue;
      if (!estOK[V.e[i]]) continue;
      if (useCat) {
        if (!catOn[V.c[i]]) continue;
        const p = V.p[i];
        if (p >= 0 && !pestOn[p]) continue;
      }
      if (rec && V.r[i] !== 1) continue;
      out.push(i);
    }
    return out;
  }
  function selectInspections(o = {}) {
    const sc = o.ignoreTime ? null : (o.scope || currentScope());
    const estOK = new Uint8Array(D.E.length);
    for (let e = 0; e < D.E.length; e++) estOK[e] = estAllowed(e, o) ? 1 : 0;
    const I = D.I, out = [];
    for (let j = 0; j < D.NI; j++) {
      if (!timeOK(I.d[j], I.y[j], sc)) continue;
      if (!estOK[I.e[j]]) continue;
      out.push(j);
    }
    return out;
  }

  /* ---------- density ---------- */
  function computeDensity(idxV, idxI, mode, bw) {
    const V = D.V, n = D.NX * D.NY;
    const wV = new Float32Array(n);
    let nEst = 0;
    if (mode === "unique") {
      const seen = new Uint8Array(D.E.length);
      for (const i of idxV) { const e = V.e[i]; if (D.hasXY[e] && !seen[e]) { seen[e] = 1; wV[D.cell[e]] += 1; nEst++; } }
    } else if (mode === "recurring") {
      for (const i of idxV) { if (V.r[i] === 1 && D.hasXY[V.e[i]]) wV[D.cell[V.e[i]]] += 1; }
    } else {
      for (const i of idxV) { const e = V.e[i]; if (D.hasXY[e]) wV[D.cell[e]] += 1; }
    }
    const dV = window.SuffolkKDE.kde(wV, D.grid, bw);
    let dens = dV, ratioMode = false;
    if (mode === "exposure") {
      const wI = new Float32Array(n);
      for (const j of idxI) { const e = D.I.e[j]; if (D.hasXY[e]) wI[D.cell[e]] += 1; }
      const dI = window.SuffolkKDE.kde(wI, D.grid, bw);
      const out = new Float32Array(n);
      const thr = 0.25; // inspections per km^2 needed before a ratio is shown
      for (let k = 0; k < n; k++) out[k] = dI[k] >= thr ? dV[k] / dI[k] : 0;
      dens = out; ratioMode = true;
    }
    let nVal = 0; for (const i of idxV) if (D.hasXY[V.e[i]]) nVal++;
    return { dens, ratioMode, nVal, nEst: mode === "unique" ? nEst : new Set(idxV.map((i) => V.e[i])).size };
  }
  function exposureAllowed(sc) {
    if (sc && sc.from != null) return false;
    const ys = sc ? [...sc.years] : [...S.years];
    return ys.length > 0 && ys.every((y) => y >= 2017 && y <= 2022);
  }

  /* ---------- maps ---------- */
  const STYLE = {
    version: 8,
    sources: { basemap: { type: "raster", tiles: ["https://tile.openstreetmap.org/{z}/{x}/{y}.png"], tileSize: 256,
      attribution: "© OpenStreetMap contributors" } },
    layers: [{ id: "bg", type: "background", paint: { "background-color": "#e9e7e2" } },
      { id: "basemap", type: "raster", source: "basemap", paint: { "raster-opacity": 0.75, "raster-saturation": -0.7, "raster-brightness-max": 0.98 } }]
  };
  function makeMap(key, containerId, canvasId) {
    const g = D.grid;
    const corners = g.corners_lonlat_nw_ne_se_sw;
    const map = new maplibregl.Map({ container: containerId, style: STYLE, center: [-72.9, 40.9], zoom: 9.2,
      minZoom: 8, maxZoom: 14, attributionControl: { compact: true }, preserveDrawingBuffer: true });
    map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
    map.fitBounds([[-73.55, 40.55], [-71.8, 41.33]], { padding: 14, duration: 0 });
    MAPS[key] = { map, ready: false, canvasId, popup: new maplibregl.Popup({ closeButton: false, closeOnClick: false, offset: 8 }) };
    map.on("load", () => {
      map.addSource("county", { type: "geojson", data: D.boundary });
      map.addLayer({ id: "county-fill", type: "fill", source: "county", paint: { "fill-color": "#f3f1ec", "fill-opacity": 0.55 } });
      map.addSource("kde", { type: "canvas", canvas: canvasId, coordinates: corners, animate: true });
      map.addLayer({ id: "kde-layer", type: "raster", source: "kde", paint: { "raster-fade-duration": 0, "raster-opacity": 0.95 } });
      map.addLayer({ id: "county-line", type: "line", source: "county", paint: { "line-color": "#6f6669", "line-width": 1.1, "line-dasharray": [3, 1.6] } });
      map.addSource("est", { type: "geojson", data: { type: "FeatureCollection", features: [] } });
      map.addLayer({ id: "est-circle", type: "circle", source: "est", paint: {
        "circle-radius": ["interpolate", ["linear"], ["get", "n"], 1, 2.6, 10, 4.5, 40, 7, 150, 11],
        "circle-color": "#1d1a1b", "circle-opacity": 0.55, "circle-stroke-color": "#ffffff", "circle-stroke-width": 0.6 } });
      map.on("mousemove", "est-circle", (ev) => {
        const f = ev.features[0];
        map.getCanvas().style.cursor = "pointer";
        const p = MAPS[key].popup;
        p.setLngLat(f.geometry.coordinates).setHTML(
          `<strong>${esc(f.properties.name)}</strong><br>${esc(f.properties.address)}, ${esc(f.properties.city)}<br>` +
          `${fmt(f.properties.n)} violations in view · ${fmt(f.properties.insp)} inspections in view`).addTo(map);
      });
      map.on("mouseleave", "est-circle", () => { map.getCanvas().style.cursor = ""; MAPS[key].popup.remove(); });
      map.on("click", "est-circle", (ev) => { openEstablishment(ev.features[0].properties.id); setTab("establishments"); });
      MAPS[key].ready = true;
      refresh();
    });
  }

  function drawMap(key, dens, ratioMode, vmax, idxV) {
    const M = MAPS[key];
    if (!M || !M.ready) return;
    const cv = document.getElementById(M.canvasId);
    window.SuffolkKDE.paint(cv, dens, D.grid, vmax);
    M.map.triggerRepaint();
    // establishment markers: those with at least one violation in view
    const counts = new Map();
    for (const i of idxV) { const e = D.V.e[i]; if (D.hasXY[e]) counts.set(e, (counts.get(e) || 0) + 1); }
    const insCounts = new Map();
    if (S.showEst) for (const j of selectInspections(scopeOpts(key))) { const e = D.I.e[j]; if (D.hasXY[e]) insCounts.set(e, (insCounts.get(e) || 0) + 1); }
    const features = [];
    if (S.showEst) for (const [e, n] of counts) {
      const r = D.E[e];
      features.push({ type: "Feature", geometry: { type: "Point", coordinates: [r.lon, r.lat] },
        properties: { id: e, n, name: r.name, address: r.address, city: r.city, insp: insCounts.get(e) || 0 } });
    }
    M.map.getSource("est").setData({ type: "FeatureCollection", features });
  }

  function scopeOpts(key) {
    if (S.compare) return { scope: { years: new Set([key === "b" ? S.cmpB : S.cmpA]) } };
    return {};
  }

  /* ---------- main refresh ---------- */
  function refresh() {
    syncModeUI();
    const twoMaps = S.compare;
    $("wrap-b").hidden = !twoMaps;
    $("maps").classList.toggle("two", twoMaps);
    const keys = twoMaps ? ["a", "b"] : ["a"];
    const bw = S.bw;
    let densities = {};
    for (const key of keys) {
      const opts = twoMaps ? scopeOpts(key) : {};
      const sc = opts.scope || currentScope();
      const idxV = selectViolations({ ...opts, scope: sc });
      const idxI = selectInspections({ ...opts, scope: sc });
      densities[key] = { res: computeDensity(idxV, idxI, S.mode, bw), idxV, idxI, sc };
    }
    // shared or local scale
    let vmax;
    if (S.animating && S.animScale) vmax = S.animScale;
    else {
      vmax = 0;
      for (const k of keys) vmax = Math.max(vmax, window.SuffolkKDE.scaleMax(densities[k].res.dens));
      vmax = vmax || 1;
    }
    for (const key of keys) {
      const r = densities[key];
      const label = twoMaps ? (key === "a" ? S.cmpA : S.cmpB) : (r.sc.from != null ? dayToISO(r.sc.from) + " to " + dayToISO(r.sc.to) : [...r.sc.years].sort().join(", "));
      $("title-" + key).textContent = `${modeLabel()} · ${label}`;
      drawMap(key, r.res.dens, r.res.ratioMode, vmax, r.idxV);
    }
    const r0 = densities.a;
    updateSummary(r0);
    updateLegend(vmax);
    renderActiveTab();
  }
  function modeLabel() {
    return { raw: "Raw violation density", unique: "Unique affected establishments", recurring: "Recurring violation density",
      exposure: "Violations per inspection" }[S.mode];
  }
  function updateSummary(r) {
    const V = D.V;
    const yrs = r.sc.from != null ? dayToISO(r.sc.from) + " to " + dayToISO(r.sc.to) : [...r.sc.years].sort((a, b) => a - b).join(", ");
    const estSet = new Set(r.idxV.map((i) => V.e[i]));
    const recCount = r.idxV.reduce((a, i) => a + (V.r[i] === 1 ? 1 : 0), 0);
    $("summary").innerHTML = `Showing <strong>${fmt(r.idxV.length)}</strong> violations at <strong>${fmt(estSet.size)}</strong> establishments` +
      ` and <strong>${fmt(r.idxI.length)}</strong> inspections · ${esc(yrs)} · ${pct(r.idxV.length ? recCount / r.idxV.length : 0)} recurring.`;
  }
  function updateLegend(vmax) {
    const r = { raw: "violations / km²", unique: "establishments / km²", recurring: "recurring violations / km²", exposure: "violations per inspection" }[S.mode];
    const ramp = window.SuffolkKDE.RAMP.map((s) => `rgba(${s[1]},${s[2]},${s[3]},${Math.max(0.12, s[4])}) ${Math.round(s[0] * 100)}%`).join(",");
    $("legend").innerHTML = `<div><div class="ramp" style="background:linear-gradient(to right, ${ramp})" role="img" aria-label="Colour scale from pale (few) to deep burgundy (many)"></div>` +
      `<div class="ramp-labels"><span>0</span><span>${fmtScale(Math.sqrt(0.25) * vmax)}</span><span>${fmtScale(vmax)}+ ${esc(r)}</span></div></div>` +
      `<div class="note" style="max-width:520px">Colour uses a square-root scale so single isolated occurrences stay visible and overlapping concentrations deepen toward burgundy. ` +
      `Bandwidth ${S.bw} m (σ). Scale is ${S.compare ? "shared by both maps" : "local to this view"}${S.animating ? ", fixed during animation" : ""}.</div>`;
  }
  function fmtScale(v) { return v >= 10 ? Math.round(v).toLocaleString() : v.toFixed(2); }
  function syncModeUI() {
    const sc = currentScope();
    const ok = exposureAllowed(sc);
    const opt = $("sel-mode").querySelector('option[value="exposure"]');
    opt.disabled = !ok;
    if (!ok && S.mode === "exposure") { S.mode = "raw"; $("sel-mode").value = "raw"; }
    $("mode-note").textContent = ok
      ? "Exposure-normalised view divides smoothed violations by smoothed inspections (2017–2022 only, when zero-violation inspections are recorded)."
      : "Exposure-normalised view is disabled for this scope: it needs complete inspection denominators, which exist only for 2017–2022 (zero-violation inspections are not recorded in 2023–2025).";
    $("bw-out").textContent = S.bw + " m";
  }

  /* ---------- controls ---------- */
  function buildControls() {
    const yc = $("year-chips");
    yc.innerHTML = "";
    for (const y of D.years) {
      const lbl = document.createElement("label"); lbl.className = "chip";
      const cb = document.createElement("input"); cb.type = "checkbox"; cb.value = y; cb.checked = S.years.has(y);
      cb.addEventListener("change", () => { cb.checked ? S.years.add(y) : S.years.delete(y); S.useRange = false; $("use-range").checked = false; syncRangeUI(); refresh(); });
      lbl.append(cb, document.createTextNode(" " + y)); yc.append(lbl);
    }
    const addOpts = (sel, list, first) => {
      sel.innerHTML = "";
      sel.append(new Option(first, ""));
      for (const [label, val] of list) sel.append(new Option(label, String(val)));
    };
    addOpts($("sel-city"), D.cityOptions.map(([c, i]) => [c, c]), "All municipalities");
    addOpts($("sel-zip"), D.zipOptions.map(([z]) => [z, z]), "All ZIP codes");
    $("sel-city").onchange = (e) => { S.city = e.target.value; refresh(); };
    $("sel-zip").onchange = (e) => { S.zip = e.target.value; refresh(); };
    const dl = $("est-list"); dl.innerHTML = "";
    D.estByName.forEach(([i, label]) => { const o = document.createElement("option"); o.value = label; o.dataset.id = i; dl.append(o); });
    $("sel-est").addEventListener("change", (e) => {
      const hit = [...dl.options].find((o) => o.value === e.target.value);
      S.estId = hit ? Number(hit.dataset.id) : -1;
      refresh();
    });
    $("btn-clear-est").onclick = () => { S.estId = -1; $("sel-est").value = ""; refresh(); };
    // categories and pest subtypes
    const cl = $("cat-list"); cl.innerHTML = "";
    D.meta.categories.forEach((c, i) => {
      const lab = document.createElement("label");
      const cb = document.createElement("input"); cb.type = "checkbox"; cb.checked = S.cats.has(c); cb.dataset.cat = c;
      cb.addEventListener("change", () => { cb.checked ? S.cats.add(c) : S.cats.delete(c); refresh(); });
      const sw = document.createElement("span"); sw.className = "cat-sw"; sw.style.background = CAT_COLORS[i % CAT_COLORS.length];
      lab.append(cb, sw, document.createTextNode(" " + c)); cl.append(lab);
    });
    const pl = $("pest-list"); pl.innerHTML = "";
    PEST_LABEL.forEach((t, i) => {
      const lab = document.createElement("label");
      const cb = document.createElement("input"); cb.type = "checkbox"; cb.checked = S.pests.has(i);
      cb.addEventListener("change", () => { cb.checked ? S.pests.add(i) : S.pests.delete(i); refresh(); });
      lab.append(cb, document.createTextNode(" " + t)); pl.append(lab);
    });
    $("cat-all").onclick = () => { S.cats = new Set(D.meta.categories); refresh(); buildControlsChecks(); };
    $("cat-none").onclick = () => { S.cats = new Set(); refresh(); buildControlsChecks(); };
    $("recurring-only").onchange = (e) => { S.recurringOnly = e.target.checked; refresh(); };
    $("sel-mode").onchange = (e) => { S.mode = e.target.value; refresh(); };
    $("bw").oninput = (e) => { S.bw = Number(e.target.value); $("bw-out").textContent = S.bw + " m"; };
    $("bw").onchange = () => refresh();
    $("show-est").onchange = (e) => { S.showEst = e.target.checked; refresh(); };
    $("use-range").onchange = (e) => {
      S.useRange = e.target.checked;
      if (S.useRange) { if (S.from == null) { S.from = isoToDay("2025-01-01"); S.to = isoToDay("2025-12-31"); }
        $("date-from").value = dayToISO(S.from); $("date-to").value = dayToISO(S.to); }
      syncRangeUI(); refresh();
    };
    $("date-from").onchange = (e) => { S.from = isoToDay(e.target.value); S.useRange = true; syncRangeUI(); refresh(); };
    $("date-to").onchange = (e) => { S.to = isoToDay(e.target.value); S.useRange = true; syncRangeUI(); refresh(); };
    $("btn-latest").onclick = () => { S.years = new Set([2025]); S.useRange = false; syncYearChips(); refresh(); };
    $("btn-all").onclick = () => { S.years = new Set(D.years); S.useRange = false; syncYearChips(); refresh(); };
    $("btn-2017-22").onclick = () => { S.years = new Set([2017, 2018, 2019, 2020, 2021, 2022]); S.useRange = false; syncYearChips(); refresh(); };
    $("compare-toggle").onchange = (e) => { S.compare = e.target.checked; $("compare-box").hidden = !S.compare; refresh(); };
    for (const [id, key] of [["cmp-a", "cmpA"], ["cmp-b", "cmpB"]]) {
      const sel = $(id); sel.innerHTML = "";
      D.years.forEach((y) => sel.append(new Option(String(y), String(y))));
      sel.value = String(S[key]);
      sel.onchange = (e) => { S[key] = Number(e.target.value); refresh(); };
    }
    $("btn-play").onclick = toggleAnimation;
    $("anim-speed").oninput = (e) => { animSpeed = Number(e.target.value); };
    $("btn-reset").onclick = resetFilters;
    $("dl-viol").onclick = downloadViolations;
    $("dl-est").onclick = downloadEstablishments;
    $("dl-png").onclick = downloadPNG;
    document.querySelectorAll("[data-goto]").forEach((a) => a.addEventListener("click", (e) => { e.preventDefault(); setTab(a.dataset.goto); }));
    syncYearChips(); syncRangeUI();
  }
  function buildControlsChecks() {
    document.querySelectorAll("#cat-list input").forEach((cb) => { cb.checked = S.cats.has(cb.dataset.cat); });
  }
  function syncYearChips() {
    document.querySelectorAll("#year-chips input").forEach((cb) => { cb.checked = S.years.has(Number(cb.value)); });
  }
  function syncRangeUI() {
    $("range-box").hidden = !S.useRange;
    $("use-range").checked = S.useRange;
  }
  function resetFilters() {
    S.years = new Set([2025]); S.useRange = false; S.city = ""; S.zip = ""; S.estId = -1; S.cats = new Set(D.meta.categories);
    S.pests = new Set([0, 1, 2, 3]); S.recurringOnly = false; S.mode = "raw"; S.bw = 500; S.showEst = true;
    $("sel-city").value = ""; $("sel-zip").value = ""; $("sel-est").value = ""; $("recurring-only").checked = false;
    $("sel-mode").value = "raw"; $("bw").value = 500; $("show-est").checked = true;
    document.querySelectorAll("#pest-list input").forEach((cb, i) => { cb.checked = true; });
    syncYearChips(); syncRangeUI(); buildControlsChecks(); refresh();
  }

  /* ---------- animation ---------- */
  let animTimer = null, animSpeed = 500;
  function toggleAnimation() {
    if (S.animating) return stopAnimation();
    const sc = currentScope();
    const start = sc.from != null ? sc.from : isoToDay(Math.min(...[...sc.years]) + "-01-01");
    const end = sc.from != null ? sc.to : isoToDay(Math.max(...[...sc.years]) + "-12-31");
    const months = [];
    let d = start; let seen = new Set();
    while (d <= end) { const k = dayMonthKey(d); if (!seen.has(k)) { seen.add(k); months.push(k); } d += 28; }
    // month windows
    S.animMonths = months.map((k) => {
      const [y, m] = k.split("-").map(Number);
      const from = Math.max(start, Math.round((Date.UTC(y, m - 1, 1) - EPOCH) / DAY));
      const to = Math.min(end, Math.round((Date.UTC(y, m, 0) - EPOCH) / DAY));
      return { k, from, to };
    });
    if (!S.animMonths.length) return;
    S.animating = true; S.animIdx = 0;
    const base = { ...currentScope() };
    S.animScale = null;
    // fix the colour scale to the full-scope maximum so frames are comparable
    const idxV = selectViolations({}); const idxI = selectInspections({});
    S.animScale = window.SuffolkKDE.scaleMax(computeDensity(idxV, idxI, S.mode, S.bw).dens) || 1;
    $("btn-play").textContent = "■ Stop animation"; $("btn-play").setAttribute("aria-pressed", "true");
    const step = () => {
      if (!S.animating) return;
      const m = S.animMonths[S.animIdx];
      S.animScope = { from: m.from, to: m.to };
      $("anim-label").textContent = m.k;
      animFrame(m);
      S.animIdx = (S.animIdx + 1) % S.animMonths.length;
      animTimer = setTimeout(step, animSpeed);
    };
    step();
  }
  function animFrame(m) {
    const scope = { from: m.from, to: m.to };
    const saveScope = S.useRange, saveFrom = S.from, saveTo = S.to;
    S.useRange = true; S.from = m.from; S.to = m.to;
    S.animating = true;
    refreshAnimFrame(scope);
    S.useRange = saveScope; S.from = saveFrom; S.to = saveTo;
  }
  function refreshAnimFrame(scope) {
    const keys = S.compare ? ["a", "b"] : ["a"];
    for (const key of keys) {
      const opts = S.compare ? scopeOpts(key) : {};
      const sc = opts.scope || scope;
      const idxV = selectViolations({ ...opts, scope: sc });
      const idxI = selectInspections({ ...opts, scope: sc });
      const res = computeDensity(idxV, idxI, S.mode, S.bw);
      drawMap(key, res.dens, res.ratioMode, S.animScale, idxV);
      $("title-" + key).textContent = `${modeLabel()} · ${S.animMonths[S.animIdx] ? S.animMonths[S.animIdx].k : ""}`;
    }
    updateLegend(S.animScale);
  }
  function stopAnimation() {
    S.animating = false; S.animScale = null;
    clearTimeout(animTimer);
    $("btn-play").textContent = "▶ Animate by month"; $("btn-play").setAttribute("aria-pressed", "false");
    $("anim-label").textContent = "";
    refresh();
  }

  /* ---------- tabs ---------- */
  function setTab(name) {
    S.tab = name;
    document.querySelectorAll(".tab").forEach((t) => { const on = t.dataset.tab === name; t.classList.toggle("is-active", on); t.setAttribute("aria-selected", on); });
    document.querySelectorAll(".panel").forEach((p) => p.classList.toggle("is-active", p.id === "panel-" + name));
    renderActiveTab();
    if (name === "map") setTimeout(() => Object.values(MAPS).forEach((m) => m.map.resize()), 30);
  }
  function renderActiveTab() {
    switch (S.tab) {
      case "overview": renderOverview(); break;
      case "temporal": renderTemporal(); break;
      case "relations": renderRelations(); renderPest(); break;
      case "establishments": renderExplorer(); break;
      case "findings": renderFindings(); break;
      case "method": renderMethod(); break;
      default: break;
    }
  }

  /* ---------- charts ---------- */
  function barRows(items, max, unit, opts = {}) {
    return items.map(([label, value, extra]) => {
      const w = max > 0 ? (100 * value / max).toFixed(1) : 0;
      return `<div class="bar-row"><div class="lbl">${esc(label)}</div><div class="bar-track"><div class="bar-fill" style="width:${w}%;${opts.color ? "background:" + opts.color(label) : ""}"></div></div>` +
        `<div class="bar-val">${fmt(value)}${unit || ""}${extra ? " <span class='note'>" + esc(extra) + "</span>" : ""}</div></div>`;
    }).join("");
  }
  function lineChartSVG(points, opts) {
    const W = opts.w || 860, H = opts.h || 260, P = { l: 52, r: 14, t: 16, b: 30 };
    const xs = points.map((p) => p.x), ys = points.flatMap((p) => [p.y, p.y2].filter((v) => v != null));
    const xmin = Math.min(...xs), xmax = Math.max(...xs), ymax = Math.max(1, ...ys) * 1.08;
    const X = (x) => P.l + (x - xmin) / Math.max(1e-9, xmax - xmin) * (W - P.l - P.r);
    const Y = (y) => H - P.b - (y / ymax) * (H - P.t - P.b);
    const path = (key) => points.filter((p) => p[key] != null).map((p, i) => (i ? "L" : "M") + X(p.x).toFixed(1) + "," + Y(p[key]).toFixed(1)).join(" ");
    let grid = "";
    for (let k = 0; k <= 4; k++) { const v = ymax * k / 4 / 1.08; grid += `<line x1="${P.l}" x2="${W - P.r}" y1="${Y(v)}" y2="${Y(v)}" stroke="#ebe5e1"/><text x="${P.l - 6}" y="${Y(v) + 4}" text-anchor="end" font-size="11" fill="#5d5657">${fmt(Math.round(v))}</text>`; }
    let ticks = "";
    const labelEvery = Math.max(1, Math.ceil(points.length / 12));
    points.forEach((p, i) => { if (i % labelEvery === 0) ticks += `<text x="${X(p.x)}" y="${H - 8}" text-anchor="middle" font-size="11" fill="#5d5657">${esc(p.label)}</text>`; });
    return `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(opts.label)}" style="width:100%;height:auto">${grid}${ticks}` +
      (path("y") ? `<path d="${path("y")}" fill="none" stroke="#a3384e" stroke-width="2"/>` : "") +
      (path("y2") ? `<path d="${path("y2")}" fill="none" stroke="#1d1a1b" stroke-width="1.6" stroke-dasharray="4 3"/>` : "") + `</svg>`;
  }

  /* ---------- overview ---------- */
  function renderOverview() {
    const V = D.V;
    const idxAll = selectViolations({ ignoreTime: true, ignoreCategories: true });
    const idxIAll = selectInspections({ ignoreTime: true });
    const scp = currentScope();
    const inScope = (y) => (scp.from != null ? (y >= dayYear(scp.from) && y <= dayYear(scp.to)) : scp.years.has(y));
    const idxV = selectViolations({ ignoreCategories: true });
    const idxI = selectInspections({});
    const byYear = new Map(); for (let y = 2014; y <= 2025; y++) byYear.set(y, { v: 0, i: 0 });
    for (const i of idxAll) { const y = V.y[i]; if (byYear.has(y)) byYear.get(y).v++; }
    for (const j of idxIAll) { const y = D.I.y[j]; if (byYear.has(y)) byYear.get(y).i++; }
    const years = [...byYear.entries()].filter(([y, x]) => x.v || x.i);
    const maxY = Math.max(1, ...years.map(([, x]) => x.v));
    $("ov-years").innerHTML = years.map(([y, x]) => {
      const note = y === 2016 ? "2016 layer = permit snapshot" : y === 2023 ? "ends 31 Oct" : y === 2014 || y === 2015 ? "from 2016 snapshot" : y === 2024 ? "ends 23 Dec" : "";
      return `<div class="bar-row" style="${inScope(y) ? "" : "opacity:.45"}"><div class="lbl"><strong>${y}</strong></div><div class="bar-track"><div class="bar-fill" style="width:${(100 * x.v / maxY).toFixed(1)}%"></div></div>` +
        `<div class="bar-val">${fmt(x.v)} violations · ${fmt(x.i)} inspections <span class="note">${note}</span></div></div>`;
    }).join("") + `<p class="note">Analysis year = calendar year of the inspection date; deduplicated. Bold/opaque rows are in the current time scope. Zero-violation inspections appear only in 2014–2022.</p>`;
    // categories (ignore category filter so the distribution is visible)
    const cnt = new Map();
    for (const i of idxV) { const c = D.meta.categories[V.c[i]]; if (c !== "Unclassified") cnt.set(c, (cnt.get(c) || 0) + 1); }
    const cats = [...cnt.entries()].sort((a, b) => b[1] - a[1]);
    const tot = cats.reduce((a, [, n]) => a + n, 0);
    $("ov-cats").innerHTML = barRows(cats.map(([c, n]) => [c, n, " " + pct(n / tot)]), cats[0] ? cats[0][1] : 1, "", {
      color: (lbl) => CAT_COLORS[D.meta.categories.indexOf(lbl) % CAT_COLORS.length] }) +
      `<p class="note">Excludes Unclassified rows (${fmt(idxV.length - tot)} in view are unclassified or are not violations).</p>`;
    // recurrence
    const estSet = new Set(idxV.map((i) => V.e[i]));
    const recN = idxV.reduce((a, i) => a + (V.r[i] === 1 ? 1 : 0), 0);
    const inspCount = new Map(); for (const j of idxI) { const e = D.I.e[j]; inspCount.set(e, (inspCount.get(e) || 0) + 1); }
    const multi = [...estSet].filter((e) => (inspCount.get(e) || 0) >= 2).length;
    const nzInsp = idxI.filter((j) => D.I.n[j] > 0).length;
    $("ov-recur").innerHTML = `<dl class="kv">
      <dt>Establishments with violations in view</dt><dd>${fmt(estSet.size)}</dd>
      <dt>Share of violations that repeat a section cited earlier at the same establishment</dt><dd>${pct(idxV.length ? recN / idxV.length : 0)}</dd>
      <dt>Establishments with ≥2 inspections in view</dt><dd>${fmt(multi)} (${pct(estSet.size ? multi / estSet.size : 0)})</dd>
      <dt>Inspections in view</dt><dd>${fmt(idxI.length)}</dd>
      <dt>Mean violations per inspection with violations</dt><dd>${nzInsp ? (idxV.length / nzInsp).toFixed(2) : "–"}</dd>
    </dl><p class="note">Repeat-violation share uses all years in the dataset for each establishment-section pair, so it does not depend on the time scope.</p>`;
    // sections
    const sc = new Map();
    for (const i of idxV) { const s = D.V.secs ? D.V.secs[V.s[i]] : ""; if (s) sc.set(s, (sc.get(s) || 0) + 1); }
    const top = [...sc.entries()].sort((a, b) => b[1] - a[1]).slice(0, 12);
    $("ov-sections").innerHTML = barRows(top.map(([s, n]) => [s, n, ""]), top[0] ? top[0][1] : 1, "");
    // coverage
    const lay = D.validation.layers;
    $("ov-coverage").innerHTML = `<table class="data"><thead><tr><th>Layer</th><th>Server count</th><th>Rows fetched</th><th>Reconciles</th><th>Geometry</th><th>Zero-violation records</th></tr></thead><tbody>` +
      lay.map((l) => `<tr><td>${l.year}</td><td class="num">${fmt(l.server_count)}</td><td class="num">${fmt(l.rows_fetched)}</td><td>${l.reconciles ? "yes" : "NO"}</td><td>${l.spatial ? "points" : "none (address only)"}</td><td>${[2016, 2017, 2018, 2019, 2020, 2021, 2022].includes(l.year) ? "recorded" : (l.year >= 2023 ? "not recorded" : "recorded (snapshot)")}</td></tr>`).join("") +
      `</tbody></table><p class="note">No 2026 layer was discoverable in the services directory on the retrieval date.</p>`;
  }

  /* ---------- temporal ---------- */
  function renderTemporal() {
    const V = D.V;
    const idxV = selectViolations({ ignoreTime: true });
    const months = []; for (let y = 2017; y <= 2025; y++) for (let m = 1; m <= 12; m++) months.push(y + "-" + String(m).padStart(2, "0"));
    const counts = new Map(months.map((m) => [m, 0]));
    for (const i of idxV) { const k = dayMonthKey(V.d[i]); if (counts.has(k)) counts.set(k, counts.get(k) + 1); }
    const raw = months.map((m) => counts.get(m));
    const roll = raw.map((_, i) => { const a = raw.slice(Math.max(0, i - 2), i + 1); return a.reduce((x, y) => x + y, 0) / a.length; });
    const pts = months.map((m, i) => ({ x: i, y: raw[i], y2: roll[i], label: i % 12 === 0 ? m.slice(0, 4) : "" }));
    $("tp-monthly").innerHTML = lineChartSVG(pts, { label: "Monthly violations" }) +
      `<p class="note">Solid burgundy: monthly violations in view. Dashed: 3-month rolling mean. Filters: place and categories (time is shown in full).</p>`;
    // seasonal index (precomputed on full data)
    const sv = D.temporal.violation_seasonal_index, si = D.temporal.inspection_seasonal_index;
    const mn = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
    const mx = Math.max(...Object.values(sv), 1.4);
    $("tp-season").innerHTML = mn.map((m, i) => {
      const v = sv[String(i + 1)], s = si[String(i + 1)];
      return `<div class="bar-row"><div class="lbl">${m}</div><div class="bar-track"><div class="bar-fill" style="width:${(100 * v / mx).toFixed(1)}%"></div></div><div class="bar-val">${v.toFixed(2)} <span class="note">inspections ${s.toFixed(2)}</span></div></div>`;
    }).join("");
    // category share by year (ignore category filter)
    const yrs = []; for (let y = 2017; y <= 2025; y++) yrs.push(y);
    const cells = new Map(); const yTot = new Map(yrs.map((y) => [y, 0]));
    const idxAll = selectViolations({ ignoreTime: true, ignoreCategories: true });
    for (const i of idxAll) { const y = V.y[i]; if (!yTot.has(y)) continue; yTot.set(y, yTot.get(y) + 1); const c = V.c[i]; const k = c + "|" + y; cells.set(k, (cells.get(k) || 0) + 1); }
    let heat = `<table class="heat"><thead><tr><th></th>${yrs.map((y) => `<th>${y}</th>`).join("")}</tr></thead><tbody>`;
    D.meta.categories.forEach((c, ci) => {
      if (c === "Unclassified") return;
      heat += `<tr><td class="rowh">${esc(c)}</td>` + yrs.map((y) => {
        const share = yTot.get(y) ? (cells.get(ci + "|" + y) || 0) / yTot.get(y) : 0;
        const a = Math.min(0.92, share / 0.25);
        return `<td title="${esc(c)} ${y}: ${pct(share)}" style="background:rgba(110,26,48,${a.toFixed(2)});color:${a > 0.5 ? "#fff" : "#1d1a1b"}">${(100 * share).toFixed(0)}</td>`;
      }).join("") + "</tr>";
    });
    $("tp-heat").innerHTML = heat + "</tbody></table><p class='note'>Share of each year's violations (place filters applied). Darker = larger share.</p>";
    // hotspot persistence
    const bi = D.spatial.persistence ? D.spatial.persistence.by_year : {};
    const hYears = Object.keys(bi).sort();
    $("tp-hot").innerHTML = barRows(hYears.map((y) => [y + " (" + fmt(bi[y].establishments) + " establishments)", bi[y].hot_cells, ""]),
      Math.max(...hYears.map((y) => bi[y].hot_cells)), " hot cells") +
      `<p class="note">Cells significant at FDR 0.05 on count-based Gi* (250 m grid, 500 m neighbourhood). ` +
      `${fmt(D.spatial.persistence["cells_hot_in_at_least_(n-2)_years"])} cells were hot in at least 7 of 9 years; ${fmt(D.spatial.persistence.cells_hot_in_2025_not_in_first_year)} cells were hot in 2025 but not in 2017. ` +
      `Counts reflect restaurant density; see the exposure-normalised test on the Data &amp; method tab.</p>`;
    // anomalies
    const an = D.temporal.monthly_anomalies_log_z_ge_2;
    $("tp-anom").innerHTML = an.length ? `<table class="data"><thead><tr><th>Month</th><th class="num">Violations</th><th class="num">log z</th></tr></thead><tbody>` +
      an.slice(0, 14).map((a) => `<tr><td>${a.ym}</td><td class="num">${fmt(a.violations)}</td><td class="num">${a.z_log.toFixed(2)}</td></tr>`).join("") +
      `</tbody></table><p class="note">Calendar-month z-scores on log counts across full years. Negative values in 2020–2021 coincide with the pandemic-era closures and reduced inspection activity; with only 6–8 years per calendar month these are screening flags, not tests.</p>` : "<p>No months beyond |z| ≥ 2.</p>";
  }

  /* ---------- relationships ---------- */
  function renderPest() {
    const el = $("rel-pest");
    if (!el) return;
    const P = D.pest;
    if (!P) { el.innerHTML = '<p class="note">Pest overlay not generated yet (run analysis/pest_overlay.py).</p>'; return; }
    const pv = (x) => (x == null ? "–" : x.toFixed(3));
    const pct1 = (x) => (x == null ? "–" : (100 * x).toFixed(1) + "%");
    const pq = (p) => (p < 0.001 ? "p < 0.001" : "p = " + p.toFixed(3));
    const row = (d, label) => `<tr><td>${esc(label)}</td><td class="num">${fmt(d.n)}</td><td class="num">${pv(d.pest_per_inspection)}</td><td class="num">${pct1(d.share_with_any_pest)}</td><td class="num">${pct1(d.pest_share_of_violations)}</td></tr>`;
    const head = `<thead><tr><th>Group</th><th class="num">Establishments</th><th class="num">Pest violations per inspection</th><th class="num">Share with any pest violation</th><th class="num">Pest share of violations</th></tr></thead>`;
    const T = P.tests;
    const cuisineRows = P.by_cuisine.map((d) => row(d, d.cuisine)).join("");
    const ageRows = P.by_age.map((d) => row(d, d.age_band)).join("");
    const vRows = P.by_violation_quartile.map((d) => row(d, `${d.violation_quartile} · ${d.viol_per_inspection_range[0]}–${d.viol_per_inspection_range[1]} violations/inspection`)).join("");
    el.innerHTML =
      `<p class="note">Pest-related violations are rodents, cockroaches, and flies or other insects. Rates use 2017–2022, the years with zero-violation records. Cuisine is inferred from names and web lookups (see the cuisine source for each establishment). Age is years since the first recorded inspection year, measured to 2025; ${fmt(P.age_left_censored.n)} establishments first recorded in ${P.censor_year} or earlier are excluded from the age comparison.</p>` +
      `<h3>By cuisine (inferred)</h3><table class="tbl">${head}<tbody>${cuisineRows}</tbody></table>` +
      `<p class="note">Kruskal–Wallis across cuisines: ${pq(T.cuisine_kruskal_pest_per_inspection.p)} (BH q ${T.cuisine_kruskal_bh_q.toExponential(1)}). Chi-square for any pest violation: ${pq(T.cuisine_chi2_any_pest.p)}. ${fmt(P.cuisine_unresolved_establishments)} establishments have no cuisine label and are excluded from this table.</p>` +
      `<h3>By age (years since first recorded inspection)</h3><table class="tbl">${head}<tbody>${ageRows}</tbody></table>` +
      `<p class="note">Spearman ρ (age vs pest rate) = ${T.age_spearman_pest_per_inspection.rho.toFixed(2)}, ${pq(T.age_spearman_pest_per_inspection.p)}. No establishment in the 2017–2022 window was first recorded after 2022, so the 0–2 year band is empty here.</p>` +
      `<h3>By violation volume (violations per inspection, quartiles)</h3><table class="tbl">${head}<tbody>${vRows}</tbody></table>` +
      `<p class="note">Spearman ρ (violations vs pest rate) = ${T.violations_spearman_pest_per_inspection.rho.toFixed(2)}, ${pq(T.violations_spearman_pest_per_inspection.p)}. Pest violations are part of the total, so this relationship is partly mechanical; the pest share column shows the share directly.</p>` +
      `<p class="note">${P.caveats.map(esc).join(" ")}</p>`;
  }

  function renderRelations() {
    const cats = D.cooc.categories.filter((c) => c !== "Unclassified");
    const phi = D.cooc.phi_matrix;
    let h = `<table class="heat"><thead><tr><th></th>${cats.map((c, i) => `<th title="${esc(c)}" style="writing-mode:vertical-rl;transform:rotate(180deg);font-size:11px;padding:4px 2px">${esc(c)}</th>`).join("")}</tr></thead><tbody>`;
    cats.forEach((a) => {
      h += `<tr><td class="rowh" style="font-size:11px">${esc(a)}</td>` + cats.map((b) => {
        const v = a === b ? null : phi[a][b];
        if (v == null) return `<td style="background:#f4f1ef">·</td>`;
        const t = Math.min(1, Math.abs(v) / 0.25);
        const col = v >= 0 ? `rgba(110,26,48,${(0.1 + 0.8 * t).toFixed(2)})` : `rgba(60,90,120,${(0.1 + 0.6 * t).toFixed(2)})`;
        return `<td title="${esc(a)} × ${esc(b)}: φ = ${v.toFixed(3)}" style="background:${col};color:${t > 0.55 ? "#fff" : "#1d1a1b"};min-width:26px">${v.toFixed(2)}</td>`;
      }).join("") + "</tr>";
    });
    $("rel-phi").innerHTML = h + `</tbody></table><p class="note">φ correlation between presence of two categories in the same inspection (burgundy positive, blue negative). ${D.cooc.pairs_significant_bh_0_05} of ${D.cooc.pairs_tested} pairs are significant after Benjamini–Hochberg correction (q &lt; 0.05).</p>`;
    const rows = D.cooc.top_rules_by_lift.slice(0, 20);
    $("rel-rules").innerHTML = `<table class="data"><thead><tr><th>If cited</th><th>Then also cited</th><th class="num">Support</th><th class="num">Conf.</th><th class="num">Lift</th><th class="num">φ</th><th class="num">q (BH)</th></tr></thead><tbody>` +
      rows.map((r) => `<tr><td>${esc(r.a)}</td><td>${esc(r.b)}</td><td class="num">${pct(r.support_pair)}</td><td class="num">${pct(r.conf_a_to_b)}</td><td class="num">${r.lift.toFixed(2)}</td><td class="num">${r.phi.toFixed(3)}</td><td class="num">${r.q_bh < 0.001 ? "<0.001" : r.q_bh.toFixed(3)}</td></tr>`).join("") +
      `</tbody></table><p class="note">Support = share of ${fmt(D.cooc.inspections_with_violations)} inspections with violations containing both categories. Confidence is shown in the direction "if → then". Lift &gt; 1 means co-citation above chance. Associations, not causes.</p>`;
    const sq = D.seq.top_significant_by_relative_risk.slice(0, 16);
    const pr = D.seq.minor_to_core_proxy;
    $("rel-seq").innerHTML = `<table class="data"><thead><tr><th>Previous inspection</th><th>Next inspection</th><th class="num">n</th><th class="num">P(next | prior)</th><th class="num">P(next | not prior)</th><th class="num">RR</th></tr></thead><tbody>` +
      sq.map((r) => `<tr><td>${esc(r.prior)}</td><td>${esc(r.next)}</td><td class="num">${fmt(r.n_prior)}</td><td class="num">${pct(r.p_next_given_prior)}</td><td class="num">${pct(r.p_next_given_not_prior)}</td><td class="num">${r.relative_risk.toFixed(2)}</td></tr>`).join("") +
      `</tbody></table><p class="note">${fmt(D.seq.significant_bh_0_05)} of ${fmt(D.seq.tests)} transitions are significant after BH correction. Same-category repeats dominate because establishments with recurring problems are inspected repeatedly (confounding by establishment). ` +
      `Proxy test (administrative or facility violation at inspection t, then core food-safety violation at t+1): P = ${pct(pr.p_core_next_given_minor_prior)} vs ${pct(pr.p_core_next_given_no_minor_prior)}, RR ${pr.relative_risk.toFixed(2)}. The source has no authoritative severity field, so this is a proxy only.</p>`;
    const ch = D.chains.summary;
    $("rel-chains").innerHTML = `<dl class="kv"><dt>Brands with ≥5 establishments</dt><dd>${fmt(ch.chain_brands)}</dd>
      <dt>Establishments matched to a brand</dt><dd>${fmt(ch.chain_establishments)}</dd>
      <dt>Mean violations per inspection, brand vs independent (2017–2022)</dt><dd>${ch.mean_viol_chain} vs ${ch.mean_viol_independent}</dd>
      <dt>Mann–Whitney p</dt><dd>${ch.mannwhitney_p < 1e-6 ? ch.mannwhitney_p.toExponential(1) : ch.mannwhitney_p.toFixed(4)}</dd></dl>` +
      `<table class="data" style="margin-top:10px"><thead><tr><th>Brand (first word)</th><th class="num">Establishments</th><th class="num">Inspections</th><th class="num">Mean / inspection</th></tr></thead><tbody>` +
      D.chains.by_brand.slice(0, 12).map((b) => `<tr><td>${esc(b.chain)}</td><td class="num">${fmt(b.establishments)}</td><td class="num">${fmt(b.inspections)}</td><td class="num">${b.mean_per_inspection.toFixed(2)}</td></tr>`).join("") +
      `</tbody></table><p class="note">Brand = first word of the establishment name shared by at least five establishments. This is a heuristic, not a verified franchise list: names such as BAGEL can mix chains and independents. Comparison is for 2017–2022.</p>`;
  }

  /* ---------- establishments explorer ---------- */
  function renderExplorer() {
    const q = ($("ex-search").value || "").trim().toLowerCase();
    const cityF = $("ex-city").value;
    const sort = $("ex-sort").value;
    if (!$("ex-city").options.length) {
      $("ex-city").append(new Option("All municipalities", ""));
      D.cityOptions.forEach(([c]) => $("ex-city").append(new Option(c, c)));
    }
    let rows = D.E.map((r, i) => ({ i, r })).filter(({ r }) => (!cityF || r.city === cityF) &&
      (!q || (r.name + " " + r.address).toLowerCase().includes(q)));
    const key = { viol: (a) => -a.r.viol, rec: (a) => -a.r.rec, insp: (a) => -a.r.insp, name: (a) => a.r.name };
    rows.sort((a, b) => { const x = key[sort](a), y = key[sort](b); return x < y ? -1 : x > y ? 1 : 0; });
    $("ex-count").textContent = fmt(rows.length) + " establishments";
    const shown = rows.slice(0, S.explorerLimit);
    const tb = document.querySelector("#ex-table tbody");
    tb.innerHTML = shown.map(({ i, r }) => {
      const flags = [];
      if (r.n_names > 1) flags.push('<span class="flag warn">name varies</span>');
      if (r.lat == null) flags.push('<span class="flag">no coordinates</span>');
      if (r.link === "name_address_match") flags.push('<span class="flag">linked by name+address</span>');
      if (r.link === "" || r.link === "unlinked_no_match") flags.push('<span class="flag warn">unlinked key</span>');
      return `<tr data-i="${i}" class="${S.selEst === i ? "sel" : ""}" tabindex="0"><td><strong>${esc(r.name)}</strong></td><td>${esc(r.address)}</td><td>${esc(r.city)}</td>` +
        `<td class="num">${fmt(r.insp)}</td><td class="num">${fmt(r.viol)}</td><td class="num">${r.viol ? pct(r.rec / r.viol) : "–"}</td>` +
        `<td>${r.first || ""}–${r.last || ""}</td><td>${flags.join(" ")}</td></tr>`;
    }).join("");
    tb.querySelectorAll("tr").forEach((tr) => {
      const open = () => openEstablishment(Number(tr.dataset.i));
      tr.addEventListener("click", open);
      tr.addEventListener("keydown", (e) => { if (e.key === "Enter") open(); });
    });
    $("ex-more").hidden = rows.length <= S.explorerLimit;
  }
  async function getBucket(k) {
    if (texts[k]) return texts[k];
    const r = await fetch(`data/texts/bucket_${k}.json.gz`);
    if (!r.ok) throw new Error("texts bucket " + k);
    const ds = r.body.pipeThrough(new DecompressionStream("gzip"));
    texts[k] = JSON.parse(await new Response(ds).text());
    return texts[k];
  }
  function tipHtml(section) {
    const t = D.tips && D.tips.suffolk_sections && D.tips.suffolk_sections[section];
    return t ? `<div class="tip"><strong>Why it matters:</strong> ${esc(t)}</div>` : "";
  }

  function longText(t) {
    const s = t || "";
    if (s.length <= 400) return `<div class="vtext">${esc(s)}</div>`;
    return `<div class="vtext">${esc(s.slice(0, 400))}…</div><details class="longtext"><summary>Show full remarks (${s.length.toLocaleString()} characters)</summary><div class="vtext">${esc(s)}</div></details>`;
  }

  async function openEstablishment(e) {
    S.selEst = e;
    renderExplorer();
    const r = D.E[e];
    const box = $("ex-detail");
    box.innerHTML = `<p class="note">Loading history…</p>`;
    const rows = await getBucket(e % 64);
    const mine = rows.filter((x) => x[0] === e);
    const insp = D.I; // all inspections
    const inspRows = [];
    for (let j = 0; j < D.NI; j++) if (insp.e[j] === e) inspRows.push(j);
    inspRows.sort((a, b) => insp.d[a] - insp.d[b]);
    const byDate = new Map();
    for (const x of mine) { const k = x[1]; if (!byDate.has(k)) byDate.set(k, []); byDate.get(k).push(x); }
    const years = [...new Set(inspRows.map((j) => dayYear(insp.d[j])))].sort();
    const srcLinks = [...new Set(mine.map((x) => x[2]))].sort().map((y) => `<a href="${esc(D.meta.service_urls[y])}" target="_blank" rel="noopener">${y} layer</a>`).join(" · ");
    const flags = [];
    if (r.n_names > 1) flags.push(`<span class="flag warn">${r.n_names} names on record for this ID</span>`);
    flags.push(r.lat != null ? '<span class="flag ok">coordinates</span>' : '<span class="flag warn">no coordinates</span>');
    flags.push(`<span class="flag">${r.link === "source_facility_id" ? "source facility ID" : r.link === "name_address_match" ? "linked by name+address" : "unlinked key"}</span>`);
    box.innerHTML = `<h3>${esc(r.name)}</h3><p>${esc(r.address)}, ${esc(r.city)} ${esc(r.zip)}</p>` +
      `<p>${flags.join(" ")}</p>` +
      `<dl class="kv" style="margin:10px 0"><dt>Inspections (deduplicated)</dt><dd>${fmt(r.insp)}</dd><dt>Violations</dt><dd>${fmt(r.viol)}</dd>` +
      `<dt>Recurring violations</dt><dd>${fmt(r.rec)} (${r.viol ? pct(r.rec / r.viol) : "–"})</dd><dt>Years with inspections</dt><dd>${years.join(", ") || "–"}</dd><dt>Cuisine (inferred)</dt><dd>${esc(r.cuisine || "unknown")}${r.cuisine_src ? ` <span class="note">(${esc(r.cuisine_src.replace(/_/g, " "))}, ${esc(r.cuisine_conf || "")} confidence)</span>` : ""}</dd><dt>Years in records</dt><dd>${r.age == null ? "–" : (r.left_censored ? "at least " : "") + r.age}</dd></dl>` +
      `<p class="note">Source layers: ${srcLinks || "–"} · <a href="${esc(D.meta.map_item)}" target="_blank" rel="noopener">ArcGIS map</a></p>` +
      `<p class="note">Inspection history. Original violation text is shown in full as published (whitespace collapsed only at ingestion). Long remarks are collapsed to a preview. Zero-violation inspections are listed when the source records them.</p>` +
      inspRows.map((j) => {
        const d = insp.d[j]; const k = d;
        const vs = byDate.get(k) || [];
        const zeroTag = insp.n[j] === 0 ? " · <em>no violations recorded</em>" : "";
        return `<details class="insp" ${inspRows.length <= 2 ? "open" : ""}><summary>${dayToISO(d)} — ${vs.length} violation${vs.length === 1 ? "" : "s"}${zeroTag}</summary>` +
          vs.map((x) => {
            const cat = D.meta.categories[x[5]];
            return `<div style="margin-top:8px"><span class="flag">${esc(cat)}</span> <span class="flag">${esc(x[4] || "no code")}</span> <span class="flag">layer ${x[2]}</span>` +
              longText(x[6]) + tipHtml(x[4]) + `</div>`;
          }).join("") + `</details>`;
      }).join("") || '<p class="note">No inspection records for this establishment.</p>';
    renderExplorerHighlight();
  }
  function renderExplorerHighlight() {
    document.querySelectorAll("#ex-table tbody tr").forEach((tr) => tr.classList.toggle("sel", Number(tr.dataset.i) === S.selEst));
  }

  /* ---------- findings ---------- */
  function renderFindings() {
    const box = $("findings");
    if (!D.findings.length) { box.innerHTML = '<p class="note">Findings file not generated yet.</p>'; return; }
    box.innerHTML = D.findings.map((f, n) => `<article class="finding" id="f-${esc(f.id)}"><h2>${n + 1}. ${esc(f.title)}</h2><p>${esc(f.finding)}</p>` +
      `<dl><dt>Evidence</dt><dd>${f.evidence.map((x) => esc(x)).join("<br>")}</dd>` +
      `<dt>Magnitude and significance</dt><dd>${esc(f.magnitude)}</dd>` +
      `<dt>Interpretation</dt><dd>${esc(f.interpretation)}</dd>` +
      `<dt>Alternative explanations</dt><dd>${esc(f.alternatives)}</dd>` +
      `<dt>Limitations</dt><dd>${esc(f.limitations)}</dd></dl>` +
      (f.view ? `<p style="margin-top:10px"><button class="btn" type="button" data-view="${n}">Open in map</button></p>` : "") + `</article>`).join("");
    box.querySelectorAll("[data-view]").forEach((b) => b.addEventListener("click", () => applyView(D.findings[Number(b.dataset.view)].view)));
  }
  function applyView(v) {
    S.years = new Set(v.years || [2025]); S.useRange = !!v.range; S.from = v.range ? isoToDay(v.range[0]) : null; S.to = v.range ? isoToDay(v.range[1]) : null;
    S.cats = new Set(v.categories || D.meta.categories); S.pests = new Set(v.pests || [0, 1, 2, 3]); S.recurringOnly = !!v.recurring;
    S.mode = v.mode || "raw"; $("sel-mode").value = S.mode; S.bw = v.bw || 500; $("bw").value = S.bw;
    S.city = v.city || ""; $("sel-city").value = S.city;
    syncYearChips(); syncRangeUI(); buildControlsChecks(); $("recurring-only").checked = S.recurringOnly; refresh(); setTab("map");
  }

  /* ---------- method ---------- */
  function renderMethod() {
    const v = D.validation, b = D.build || {};
    const ch = v.checks;
    const tab = (cols, rows) => `<table class="data"><thead><tr>${cols.map((c) => `<th>${esc(c)}</th>`).join("")}</tr></thead><tbody>` +
      rows.map((r) => `<tr>${r.map((c, i) => `<td class="${typeof c === "number" ? "num" : ""}">${typeof c === "number" ? fmt(c) : esc(c)}</td>`).join("")}</tr>`).join("") + `</tbody></table>`;
    $("method").innerHTML = `
      <div class="grid-2">
      <section class="card"><h2>Source layers and reconciliation</h2>${tab(["Year", "Server count", "Rows fetched", "Unique IDs", "Reconciles"],
        v.layers.map((l) => [l.year, l.server_count, l.rows_fetched, l.unique_oids, l.reconciles ? "yes" : "no"]))}
        <p class="note">All ${fmt(ch.total_rows_fetched)} rows reconcile to server counts. Raw snapshots are gzip-NDJSON with SHA-256 manifests (data/raw/).</p></section>
      <section class="card"><h2>Validation checks</h2><dl class="kv">
        <dt>Rows fetched equal rows standardised</dt><dd>${ch.rows_after_transform_equals_fetched ? "yes" : "no"}</dd>
        <dt>Unparseable or out-of-range dates</dt><dd>${fmt(ch.dates_unparseable_or_out_of_range)}</dd>
        <dt>Rows with ZIP outside 117xx–119xx / 06390</dt><dd>${fmt(ch.rows_with_suffolk_zip_flag_false)} (includes 1 Canadian postal code and out-of-county ZIPs)</dd>
        <dt>Exact duplicate rows excluded</dt><dd>${fmt(b.duplicate_rows_excluded)} (${fmt((b.duplicate_rows_by_layer || {})["2016"])} in the 2016 layer)</dd>
        <dt>Zero-violation markers</dt><dd>${fmt(b.zero_violation_markers)} marker rows; ${fmt(b.inspections_zero_violation)} zero-violation inspections</dd>
        <dt>Establishment IDs carrying more than one name</dt><dd>${fmt(b.id_name_conflict_ids)}</dd>
        <dt>Establishment keys without a source ID</dt><dd>${fmt(b.establishments_unlinked_key)}</dd>
      </dl></section></div>
      <div class="grid-2">
      <section class="card"><h2>Classification method and confidence</h2>${tab(["Method", "Confidence", "Rows"],
        v.classification_method_confidence.map((r) => [r.category_method, r.category_confidence, r.rows]))}
        <p class="note">Priority: narrative pest evidence (uppercase, product names excluded), then regulatory section rule (taxonomy/taxonomy.json), then keyword fallback, then Unclassified. No severity classification exists in the source, so severity weighting is disabled.</p></section>
      <section class="card"><h2>Pest-related subtypes</h2>${tab(["Subtype", "Rows"], v.pest_subtypes.map((r) => [r.pest_class, r.rows]))}
        <p class="note">Observed activity is read from uppercase narrative; conducive conditions and preventive deficiencies from narrative and the 760-1356 pest-prevention section. Pesticide misuse includes pesticide use provisions and narratives that describe pesticides in food areas.</p></section></div>
      <div class="grid-2">
      <section class="card"><h2>Section-citation parsing</h2>${tab(["Parse status", "Rows"], Object.entries(v.section_parse.reduce((a, r) => { for (const [k, x] of Object.entries(r)) if (k !== "source_year") a[k] = (a[k] || 0) + x; return a; }, {})).map(([k, n]) => [k, n]))}
        <p class="note">Section codes from the source field are authoritative. In 2017–2022, about 22% of rows have a leading citation in the narrative that differs from the section field; the field is used.</p></section>
      <section class="card"><h2>Coverage and geocoding</h2><dl class="kv">
        <dt>Violation rows with coordinates</dt><dd>${pct(v.coverage.violation_rows_with_coords_share)}</dd>
        <dt>Inspections with coordinates</dt><dd>${pct(v.coverage.inspections_with_coords_share)}</dd>
        <dt>Establishments with coordinates</dt><dd>${fmt(b.establishments_with_coords)} of ${fmt(b.establishments)}</dd>
        <dt>Coordinate source</dt><dd>2025 geometry layer only (point per source facility ID). 2016–2024 layers have no geometry.</dd>
        <dt>Geocoding of remaining addresses</dt><dd>Not performed. No authoritative address-point layer was discoverable in the directory.</dd>
      </dl></section></div>
      <section class="card"><h2>Kernel density estimation</h2><dl class="kv">
        <dt>Projection</dt><dd>${esc(D.meta.grid.crs)} (UTM zone 18N, metres)</dd>
        <dt>Kernel</dt><dd>Gaussian; σ = bandwidth (100–2000 m, default 500 m); separable convolution</dd>
        <dt>Grid</dt><dd>${fmt(D.meta.grid.nx)} × ${fmt(D.meta.grid.ny)} cells of ${D.meta.grid.cell_m} m, padded 1.5 km around establishments</dd>
        <dt>Units</dt><dd>events per km², mass-conserving (a single event integrates to 1)</dd>
        <dt>Scale</dt><dd>square-root colour scale, 99th percentile of positive cells as the maximum; shared across comparison maps</dd>
        <dt>Exposure-normalised</dt><dd>kernel(violations) ÷ kernel(inspections), shown where inspection density ≥ 0.25 per km²; valid for 2017–2022 only</dd>
        <dt>Projection caveat</dt><dd>The grid is drawn on the map with four corner coordinates; alignment error is small across the county but not zero.</dd>
      </dl></section>
      <section class="card"><h2>Analytical limitations</h2><ul>
        <li>Only one layer (2025) carries coordinates, so spatial results for 2017–2024 describe establishments still present in 2025 (survivorship).</li>
        <li>Zero-violation inspections are recorded only for 2014–2022, so violation rates across 2022→2023 are not comparable.</li>
        <li>The 2016 layer is a permit snapshot with inspection dates 2011–2016, mostly 2014–2015, and 72% of its rows are exact duplicates; treat its years separately.</li>
        <li>Establishment identity relies on source facility IDs, which are reused for different names in 1,446 cases; name+address linking covers 2018 and the 2016 snapshot.</li>
        <li>No severity or follow-up outcome fields exist in the source; severity weighting and outcome analysis are not offered.</li>
        <li>Recurrence counts are conditioned on the establishment, so repeat citations partly reflect persistent operating conditions and inspection frequency.</li>
        <li>Coverage ends 31 Oct 2023 (2023 layer) and 23 Dec 2024 (2024 layer); 2026 layer not found.</li></ul></section>
      <section class="card"><h2>Downloads and reproducibility</h2><p>Filtered violations and establishments download from the Map tab. Pipeline: <code>pipeline/ingest.py</code> → <code>transform.py</code> → <code>classify.py</code> → <code>build_analysis.py</code> → <code>analysis/*.py</code> → <code>export_dashboard.py</code>. Tests: <code>pytest tests/</code>.</p></section>`;
  }

  /* ---------- downloads ---------- */
  function download(name, text, type) {
    const blob = new Blob([text], { type: type || "text/csv;charset=utf-8" });
    const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = name; a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 2000);
  }
  const csvCell = (s) => '"' + String(s == null ? "" : s).replace(/"/g, '""') + '"';
  function downloadViolations() {
    const idx = selectViolations({});
    const rows = ["year,inspection_date,establishment_id,name,address,city,zip,section,category,pest_subtype,recurring,layer_year"];
    for (const i of idx) {
      const e = D.V.e[i], r = D.E[e];
      rows.push([D.V.y[i], dayToISO(D.V.d[i]), r.id, r.name, r.address, r.city, r.zip, D.V.secs[D.V.s[i]], D.meta.categories[D.V.c[i]],
        D.V.p[i] >= 0 ? PEST_LABEL[D.V.p[i]] : "", D.V.r[i], ""].map(csvCell).join(","));
    }
    download("suffolk_violations_filtered.csv", rows.join("\n"));
  }
  function downloadEstablishments() {
    const idx = selectViolations({});
    const counts = new Map(); for (const i of idx) { const e = D.V.e[i]; counts.set(e, (counts.get(e) || 0) + 1); }
    const rows = ["establishment_id,name,address,city,zip,first_year,last_year,violations_in_view,lat,lon"];
    for (const [e, n] of counts) { const r = D.E[e]; rows.push([r.id, r.name, r.address, r.city, r.zip, r.first, r.last, n, r.lat, r.lon].map(csvCell).join(",")); }
    download("suffolk_establishments_in_view.csv", rows.join("\n"));
  }
  function downloadPNG() {
    const m = MAPS.a && MAPS.a.map; if (!m) return;
    m.once("render", () => { const a = document.createElement("a"); a.href = m.getCanvas().toDataURL("image/png"); a.download = "suffolk_kde_map.png"; a.click(); });
    m.triggerRepaint();
  }

  /* ---------- boot ---------- */
  function wireTabs() {
    document.querySelectorAll(".tab").forEach((t) => t.addEventListener("click", () => setTab(t.dataset.tab)));
    $("ex-search").addEventListener("input", renderExplorer);
    $("ex-city").addEventListener("change", renderExplorer);
    $("ex-sort").addEventListener("change", renderExplorer);
    $("ex-more").addEventListener("click", () => { S.explorerLimit += 120; renderExplorer(); });
  }
  async function boot() {
    try {
      await loadAll();
      buildControls();
      wireTabs();
      makeMap("a", "map-a", "kde-canvas-a");
      makeMap("b", "map-b", "kde-canvas-b");
      $("loading").hidden = true;
      $("date-from").min = "2011-01-01"; $("date-to").max = "2025-12-31";
      refresh();
    } catch (err) {
      $("loading").textContent = "Could not load data: " + err.message + ". Serve this folder over HTTP (for example: python3 -m http.server 8000 inside dashboard/).";
      console.error(err);
    }
  }
  window.SuffolkDashboard = { S, D, selectViolations, computeDensity, setTab, applyView, state: () => S };
  document.addEventListener("DOMContentLoaded", boot);
})();
