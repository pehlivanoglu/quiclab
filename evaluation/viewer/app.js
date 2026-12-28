// The page of `python -m evaluation.viewer`: campaign results, one run, runs beside each other.
// Sidebar, topology, charts, zoom and time window come from the experiment inspector of Sextant (moqlab/dashboard/app.js),
// Copyright (c) 2026 Kerem Bekmez, MIT: LICENSE-sextant.
"use strict";

const SVG = "http://www.w3.org/2000/svg";
const PALETTE = ["#2a78d6", "#1baf7a", "#eda100", "#008300", "#4a3aa7", "#e34948", "#e87ba4", "#eb6834"];
const DASHES = ["", "7 4", "2 3", "10 3 2 3"];        // after 8 series the colours come again, with another line
const ROLE_FILL = { publisher: "#2f7dd1", router: "#b0447a", client: "#d08b2f", switch: "#6b4fc4", traffic: "#5f7f3f" };
const CAUSE = { "network": "#2a78d6", "recovering": "#eda100", "slow sender": "#4a3aa7", "other": "#898781", "not checked": "#898781" };
const AMBIGUOUS = "#d3d1c8", ALONE_FILL = "#dcdad2";
const METHOD = { "dcw-oracle": "DCW", "rmcat_sbd-oracle": "RMCAT SBD", "dc_sbd-oracle": "dcSBD", "rfc8382": "RFC 8382 (corrected)",
  "hayes": "Hayes", "flowmate": "FlowMate" };
const DEFAULT_CHARTS = ["latency", "queue", "rate", "rtt"];
const MARGIN = { left: 58, right: 14 };              // the same for the timeline and every chart, so that times line up
const SPLITS = { all: "All runs", cc: "Congestion controller", queue: "Queue type" };

const el = (id) => document.getElementById(id);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const tooltip = el("tooltip");

let campaigns = [], runsFolder = "";
let route = { view: "results", campaign: null, run: null };
let generation = 0;                                  // an older answer must not overwrite a newer page
let shown = null;                                    // the open run: {info, window, series, off, method, focus}
let pair = null;                                     // the two runs side by side
let lastRun = null, lastCampaign = null;
const selected = new Set();                          // "campaign/run" ticked for comparison
const opened = new Set();                            // open folders in the sidebar
const resultsCache = new Map();
const enabledCharts = new Set(DEFAULT_CHARTS);
const hiddenIn = new Map();                          // chart -> series switched off in its legend; kept from run to run
const hidden = (key) => { if (!hiddenIn.has(key)) hiddenIn.set(key, new Set()); return hiddenIn.get(key); };
const flip = (set, x) => { if (set.has(x)) set.delete(x); else set.add(x); };

async function api(path, params = {}, kind = "json") {
  const r = await fetch(`${path}?${new URLSearchParams(params)}`);
  if (!r.ok) { let m = r.statusText; try { m = (await r.json()).error; } catch { /* not JSON */ } throw new Error(m); }
  return kind === "json" ? r.json() : r.text();
}
const node = (html) => { const t = document.createElement("template"); t.innerHTML = html.trim(); return t.content.firstElementChild; };
const svgAdd = (parent, tag, attrs = {}, cls) => {
  const e = document.createElementNS(SVG, tag);
  for (const k in attrs) e.setAttribute(k, attrs[k]);
  if (cls) e.setAttribute("class", cls);
  parent.append(e);
  return e;
};
const has = (v) => v !== "" && v !== null && v !== undefined;
const pct = (v) => (has(v) ? `${Math.round(v * 100)} %` : "–");
const num = (v, digits = 2) => (has(v) ? String(+(+v).toFixed(digits)) : "–");
const methodName = (m) => METHOD[m] || m.replace(/^\(|\)$/g, "");
const showError = (host, e) => { host.replaceChildren(node(`<div class="error" role="alert">${esc(e.message || e)}</div>`)); };

// ── address: every view, run and time window has its own link ──
function parseHash() {
  const [path, query] = location.hash.slice(1).split("?");
  const [view, campaign, run] = path.split("/").map(decodeURIComponent);
  return { view: ["results", "run", "compare"].includes(view) ? view : "results", campaign: campaign || null, run: run || null,
    q: Object.fromEntries(new URLSearchParams(query || "")) };
}
function link(view, campaign, run, q = {}) {
  const query = new URLSearchParams(Object.entries(q).filter(([, v]) => has(v))).toString();
  return "#" + [view, campaign, run].filter(Boolean).map(encodeURIComponent).join("/") + (query ? `?${query}` : "");
}
const go = (...a) => { const h = link(...a); if (location.hash === h) openRoute(); else location.hash = h; };
const runKey = (campaign, run) => `${campaign}/${run}`;

// ── sidebar ─────────────────────────────────────────────────
async function loadCampaigns() {
  el("status").textContent = "Loading…";
  try {
    const d = await api("/api/campaigns");
    campaigns = d.campaigns; runsFolder = d.folder;
    resultsCache.clear();
    const all = campaigns.flatMap((c) => c.runs);
    for (const [id, values] of [["f-cc", all.map((r) => r.cc)], ["f-queue", all.map((r) => r.queue)], ["f-status", all.map((r) => r.status)]]) {
      const keep = el(id).value;
      el(id).innerHTML = `<option value="">All</option>` + [...new Set(values.filter(Boolean))].sort().map((v) => `<option>${esc(v)}</option>`).join("");
      if ([...el(id).options].some((o) => o.value === keep)) el(id).value = keep;
    }
    for (const k of [...selected]) if (!findRun(...splitKey(k))) selected.delete(k);
    const now = campaigns.find((c) => c.running);
    el("status").textContent = `${campaigns.length} campaigns, ${all.length} runs in ${runsFolder}` +
      (now ? ` · running now: ${now.campaign} (${now.status.done ?? "?"}/${now.status.total ?? "?"})` : "");
    renderRuns();
    return true;
  } catch (e) { el("status").textContent = `The runs could not be loaded: ${e.message}`; return false; }
}
const splitKey = (k) => [k.slice(0, k.indexOf("/")), k.slice(k.indexOf("/") + 1)];
const findRun = (campaign, run) => campaigns.find((c) => c.campaign === campaign)?.runs.find((r) => r.run === run);

function healthBadge(run) {
  return `<span class="health-badge health-${esc(run.status.replaceAll(" ", ""))}">${esc(run.status)}${run.warnings ? ` · ${run.warnings} note${run.warnings > 1 ? "s" : ""}` : ""}</span>`;
}
function renderRuns() {
  const find = el("f-search").value.trim().toLowerCase(), cc = el("f-cc").value, queue = el("f-queue").value, status = el("f-status").value;
  const filtered = Boolean(find || cc || queue || status);
  const root = el("runs"), scrolled = root.scrollTop;
  root.replaceChildren();
  let count = 0, total = 0;
  for (const c of campaigns) {
    total += c.runs.length;
    const runs = c.runs.filter((r) => (!find || `${c.campaign}/${r.run}`.toLowerCase().includes(find)) && (!cc || r.cc === cc) &&
      (!queue || r.queue === queue) && (!status || r.status === status));
    if (!runs.length) continue;
    count += runs.length;
    const panel = node(`<details class="scenario-group"><summary>${esc(c.campaign)} <span class="group-count">${runs.length}</span></summary>
      <div class="campaign-row"><input type="checkbox" aria-label="select every run of ${esc(c.campaign)}"><span class="muted">${
        c.evaluated ? `evaluated ${esc(c.evaluated)}` : "not evaluated"}${c.running ? " · running" : ""}</span><button class="btn tiny" type="button">Results</button></div></details>`);
    panel.querySelector("summary").classList.toggle("current", route.campaign === c.campaign);
    panel.open = filtered || opened.has(c.campaign);
    panel.querySelector("summary").addEventListener("click", () => { if (panel.open) opened.delete(c.campaign); else opened.add(c.campaign); });
    panel.querySelector("button").addEventListener("click", () => go("results", c.campaign));
    const every = panel.querySelector("input"), on = runs.filter((r) => selected.has(runKey(c.campaign, r.run))).length;
    every.checked = on === runs.length; every.indeterminate = on > 0 && on < runs.length;
    every.addEventListener("change", () => select(runs.map((r) => runKey(c.campaign, r.run)), every.checked));
    for (const r of runs) {
      const key = runKey(c.campaign, r.run);
      const row = node(`<div class="run"><input type="checkbox" class="run-cb" aria-label="compare ${esc(r.run)}">
        <button type="button" class="run-main"><div class="rid">${esc(r.run)}</div><div class="rmeta">${esc(r.cc)} · ${esc(r.queue)} · ${r.clients} clients · ${
          r.duration_s ?? "?"} s<br>${healthBadge(r)}${r.remade ? ' <span class="warn">made again since the evaluation</span>' : ""}</div></button></div>`);
      row.classList.toggle("active", route.view === "run" && route.campaign === c.campaign && route.run === r.run);
      const box = row.querySelector("input");
      box.checked = selected.has(key);
      box.addEventListener("change", () => select([key], box.checked));
      row.querySelector("button").addEventListener("click", () => go("run", c.campaign, r.run));
      panel.append(row);
    }
    root.append(panel);
  }
  if (!count) root.append(node(`<p class="empty-state">${total ? "No runs match these filters." : `No runs in ${esc(runsFolder)}.`}</p>`));
  el("run-count").textContent = `${count} of ${total} runs`;
  root.scrollTop = scrolled;
}
function select(keys, on) {
  for (const k of keys) if (on) selected.add(k); else selected.delete(k);
  renderRuns(); updateNav();
  if (route.view === "compare") openRoute();
}
function updateNav() {
  for (const v of ["results", "run", "compare"]) {
    el(`view-${v}`).classList.toggle("on", route.view === v);
    el(`view-${v}`).setAttribute("aria-pressed", String(route.view === v));
  }
  el("compare-count").textContent = selected.size;
  el("view-run").disabled = !lastRun && route.view !== "run";
  el("clear-selection").hidden = !selected.size;
}

// ── which view ──────────────────────────────────────────────
async function openRoute() {
  const r = parseHash(), before = route;
  hideTip();
  if (!r.campaign && r.view === "results") {
    const first = lastCampaign || (campaigns.find((c) => c.evaluated) || campaigns[0])?.campaign;
    if (first) { history.replaceState(null, "", link("results", first)); r.campaign = first; }
  }
  route = r;
  const g = ++generation, host = el("view");
  if (r.campaign) { lastCampaign = r.campaign; if (!opened.size) opened.add(r.campaign); }
  if (r.view === "run" && r.run) { lastRun = [r.campaign, r.run]; opened.add(r.campaign); }
  renderRuns(); updateNav();
  try {
    if (r.view === "run" && r.run) {
      if (shown && before.view === "run" && shown.info.campaign === r.campaign && shown.info.run === r.run && document.contains(shown.host)) applyRunQuery(r.q);
      else await openRun(r, g, host);
    } else if (r.view === "compare") await openCompare(g, host);
    else if (r.campaign) await openResults(r, g, host);
    else host.replaceChildren(node(`<div class="panel"><h3>No campaign yet</h3><p>Start one with</p><code class="command">.venv/bin/python experiments/run.py list</code></div>`));
  } catch (e) { if (g === generation) { showError(host, e); console.error(e); } }
}

// ── campaign results ────────────────────────────────────────
async function getResults(campaign) {
  if (!resultsCache.has(campaign)) resultsCache.set(campaign, await api("/api/results", { campaign }));
  return resultsCache.get(campaign);
}
function notEvaluated(campaign) {
  const c = campaigns.find((x) => x.campaign === campaign);
  const p = node(`<div class="panel"><h3>${esc(campaign)}</h3><p>${c ? `${c.runs.length} runs. ` : ""}This campaign has not been scored yet. Scoring makes the ground truth, the alarms, the groups and the scores; about 3 s per run.</p>
    <p class="muted">The same in the terminal:</p><code class="command">.venv/bin/python -m evaluation.campaign ${esc(runsFolder)}/${esc(campaign)}</code><p class="muted">Single runs can be opened from the left already.</p></div>`);
  p.querySelector("p").after(scoreBox(campaign));
  return p;
}

// The scoring button. One scoring at a time; it goes on when another page is opened
let scoring = { state: "none", campaign: "" }, scoreTimer = 0, scoreError = "";
function scoreBox(campaign, label = "Score this campaign") {
  const box = node(`<div class="score-box" data-campaign="${esc(campaign)}"><button class="btn primary" type="button">${esc(label)}</button> <span class="score-text" role="status"></span></div>`);
  box.querySelector("button").onclick = async () => {
    scoreError = "";
    try {
      const a = await fetch(`/api/score?${new URLSearchParams({ campaign })}`, { method: "POST", headers: { "X-Quiclab": "score" } }), d = await a.json();
      if (!a.ok) throw new Error(d.error);
      scoring = d; watchScoring();
    } catch (e) { scoreError = e.message; }
    drawScoring();
  };
  drawScoring(box);
  return box;
}
function drawScoring(only) {
  for (const box of only ? [only] : document.querySelectorAll(".score-box")) {
    const mine = scoring.campaign === box.dataset.campaign, on = scoring.state === "running";
    box.querySelector("button").disabled = on;
    box.querySelector(".score-text").textContent = scoreError || (on ? (mine ? `Scoring: ${scoring.total ? `${scoring.done} of ${scoring.total} runs` : "starting"}…` : `${scoring.campaign} is being scored`)
      : mine && scoring.state === "failed" ? `Scoring failed: ${scoring.text}` : "");
  }
}
function watchScoring() {
  clearTimeout(scoreTimer);
  scoreTimer = setTimeout(async () => {
    try { scoring = await api("/api/score"); } catch (e) { scoreError = `The viewer does not answer: ${e.message}`; drawScoring(); return; }
    drawScoring();
    if (scoring.state === "running") return watchScoring();
    if (scoring.state === "done") { const about = scoring.campaign; if (await loadCampaigns() && (route.campaign === about || route.view === "compare")) { shown = null; openRoute(); } }
  }, 700);
}

async function openResults(r, g, host) {
  const c = campaigns.find((x) => x.campaign === r.campaign);
  if (!c) throw new Error(`There is no campaign ${r.campaign}`);
  if (!c.evaluated) { host.replaceChildren(notEvaluated(r.campaign)); return; }
  const d = seenBy(await getResults(r.campaign), r.q.det);
  const vsName = campaigns.some((x) => x.campaign === r.q.vs && x.evaluated) ? r.q.vs : "";
  const vs = vsName ? seenBy(await getResults(vsName), d.det) : null;
  if (g !== generation) return;
  const split = SPLITS[r.q.split] ? r.q.split : "all", several = d.grouping.some((x) => x.links === "several");
  const links = ["one", "several"].includes(r.q.links) ? r.q.links : several ? "several" : "one";
  const change = (q) => { const y = scrollY; go("results", r.campaign, null, { split, links, vs: vsName, det: d.det, ...q }); keepScroll = y; };
  const sound = d.runs.filter((x) => x.status === "sound").length;
  const root = node(`<div><div id="run-heading"><h2>${esc(d.campaign)}</h2><p class="muted">Evaluated ${esc(d.made)} · code ${esc((d.commit || "").slice(0, 10))} · ${sound} of ${d.runs.length} runs used</p></div></div>`);
  if (c.runs.some((x) => x.remade || x.status === "not evaluated")) root.append(node(`<div class="error">Some runs were made after this scoring. Score the campaign again.</div>`));
  root.firstElementChild.append(scoreBox(d.campaign, "Score again"));
  if (d.cautions.length) root.append(node(`<ul class="cautions" aria-label="Read this first">${d.cautions.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>`));
  root.append(tiles(d, sound));

  const controls = node(`<div class="panel controls"><label>Split by<select id="r-split">${Object.entries(SPLITS).map(([k, v]) => `<option value="${k}">${v}</option>`).join("")}</select></label>
    <label>Beside another campaign<select id="r-vs"><option value="">None</option>${campaigns.filter((x) => x.evaluated && x.campaign !== r.campaign).map((x) => `<option>${esc(x.campaign)}</option>`).join("")}</select></label></div>`);
  if (d.detector_names.length > 1) controls.append(detectorChoice(d, (det) => change({ det })));
  controls.querySelector("#r-split").value = split;
  controls.querySelector("#r-vs").value = vsName;
  controls.querySelector("#r-split").onchange = (e) => change({ split: e.target.value });
  controls.querySelector("#r-vs").onchange = (e) => change({ vs: e.target.value });
  root.append(controls, congestionPanel(d, vs, split), detectorPanel(d, vs, split), harmPanel(d, vs, split), falseAlarmPanel(d, split), groupingPanel(d, vs, split, links, change), planPanel(d), healthPanel(d));
  root.append(node(`<div class="panel"><h3>Tables as CSV</h3><div class="files">${d.files.map((f) =>
    `<a href="/api/csv?${new URLSearchParams({ campaign: d.campaign, file: f })}" download="${esc(d.campaign)}-${esc(f)}">${esc(f)}</a>`).join("")}</div></div>`));
  host.replaceChildren(root);
  drawCdf(d, split);
  if (keepScroll !== null) { scrollTo(0, keepScroll); keepScroll = null; }
}
let keepScroll = null;

const DETECTOR = { gcc: "GCC", gcc_30ms: "GCC + 30 ms" };
const detectorName = (x) => DETECTOR[x] || x;
// The results or a run as one detector sees them. `det`: its name in the address, empty for the main one
function seenBy(d, det) {
  const main = d.detector_name, names = [main, ...Object.keys(d.other_detectors || {})];
  return { ...d, ...(d.other_detectors?.[det] || {}), det: d.other_detectors?.[det] ? det : "", detector_name: d.other_detectors?.[det] ? det : main, detector_names: names, seen: (n) => (n === main ? d : d.other_detectors[n]) };
}
function detectorChoice(d, change) {
  const box = node(`<label>Detector<select class="det">${d.detector_names.map((n) => `<option value="${esc(n === d.detector_names[0] ? "" : n)}">${esc(detectorName(n))}</option>`).join("")}</select></label>`);
  const s = box.querySelector("select");
  s.value = d.det; s.onchange = () => change(s.value);
  return box;
}
function detectorsSideBySide(d, split) {
  if (d.detector_names.length < 2) return "";
  const harmful = (n, x) => same(d.seen(n).harm?.filter((h) => h.player_ms === 600 && h.level === "harmful"), x, "group", "value", "start");
  return `<h3>Side by side: network congestions</h3>${table(`<th>${split === "all" ? "" : SPLITS[split]}</th><th class="l">Detector</th><th>Found</th><th>By chance</th><th>Too late</th><th>Median delay s</th><th>False alarms / clear hour</th><th>Harmful ones found</th><th>Their warning, median s</th>`,
    d.seen(d.detector_names[0]).detector.filter((x) => x.group === split && x.start === "network").flatMap((row) => d.detector_names.map((n) => {
      const x = same(d.seen(n).detector, row, "group", "value", "start"), h = x && harmful(n, x);
      return x ? `<tr><td>${esc(splitName(x))}</td><td class="l">${esc(detectorName(n))}</td>${["found", "chance", "late"].map((k) => valueCell(x, k, pct)).join("")}${valueCell(x, "delay_median_s", (v) => num(v, 3))}${
        valueCell(x, "false_per_clear_hour", (v) => num(v, 0))}${h ? valueCell(h, "found", pct) + valueCell(h, "warning_median_s", (v) => num(v, 2)) : "<td>–</td><td>–</td>"}</tr>` : "";
    })).join(""))}<p class="muted">GCC + 30 ms: an alarm of GCC counts only when, within 1 s, the delay has been 30 ms or more above the lowest of the last 10 s for 100 ms.</p>`;
}

function tiles(d, sound) {
  const net = d.congestion.find((x) => x.group === "all" && x.start === "network");
  const det = d.detector.find((x) => x.group === "all" && x.start === "network");
  const kind = d.grouping.some((x) => x.links === "several") ? "several" : "one";
  const best = d.grouping.filter((x) => x.group === "all" && x.links === kind && !x.method.startsWith("(") && has(x.exact)).sort((a, b) => b.exact - a.exact)[0];
  const tile = (k, v, n) => `<div class="tile"><div class="k">${k}</div><div class="v">${v}</div><div class="n">${n}</div></div>`;
  return node(`<div class="tiles">${tile("Sound runs", `${sound} / ${d.runs.length}`, `${new Set(d.runs.map((x) => x.config)).size} configurations`)}${
    tile("Network congestions", net ? net.congestions : 0, net ? `in ${net.runs} runs, ${pct(net.share_of_time)} of the time` : "none")}${
    tile(`Found by ${esc(detectorName(d.detector_name))}`, det ? pct(det.found) : "–", det ? `by chance ${pct(det.chance)} · median ${num(det.delay_median_s, 3)} s` : "")}${
    tile("False alarms", det ? num(det.false_per_clear_hour, 0) : "–", "per hour of clear time and client")}${
    tile("Best grouping method", best ? pct(best.exact) : "–", best ? `${esc(methodName(best.method))}, exactly right · ${kind === "one" ? "one link at a time only" : "several links"}` : "no answer")}</div>`);
}

const valueCell = (row, key, format, other) => {
  const i = row.interval?.[key];
  return `<td>${has(row[key]) ? format(row[key]) : '<span class="none">–</span>'}${i ? `<span class="iv">${format(i[0])} to ${format(i[1])}</span>` : ""}${
    other === undefined ? "" : `<span class="other">other: ${other && has(other[key]) ? format(other[key]) : "–"}</span>`}</td>`;
};
const table = (head, body, cls = "") => `<div class="table-scroll"><table class="compare-table ${cls}"><thead><tr>${head}</tr></thead><tbody>${body || `<tr><td colspan="20" class="l none">Nothing to show</td></tr>`}</tbody></table></div>`;
const same = (rows, row, ...keys) => rows?.find((x) => keys.every((k) => x[k] === row[k]));
const splitName = (row) => (row.group === "all" ? "all" : row.value);

function congestionPanel(d, vs, split) {
  const rows = d.congestion.filter((x) => x.group === split);
  return node(`<section class="panel" id="p-congestion"><h3>How much congestion there was</h3>
    <p class="muted">By what started it. Sums over the runs, without the control client.</p>${
    table(`<th>${split === "all" ? "" : SPLITS[split]}</th><th class="l">Start</th><th>Congestions</th><th>Runs with one</th><th>Total s</th><th>Median s</th><th>90 % s</th><th>Share of time</th>`,
      rows.map((x) => {
        const o = vs ? same(vs.congestion, x, "group", "value", "start") || null : undefined;
        return `<tr><td>${esc(splitName(x))}</td><td class="l"><span class="swatch" style="background:${CAUSE[x.start]}"></span> ${esc(x.start)}</td>${
          valueCell(x, "congestions", String, o)}${valueCell(x, "runs", String, o)}${valueCell(x, "congested_s", (v) => num(v, 0), o)}${
          valueCell(x, "median_s", (v) => num(v, 1), o)}${valueCell(x, "p90_s", (v) => num(v, 1), o)}${valueCell(x, "share_of_time", (v) => `${num(v * 100, 1)} %`, o)}</tr>`;
      }).join(""))}</section>`);
}

function jump(body, targets) {
  body.querySelectorAll("tr.jump").forEach((tr) => {
    const open = () => go(...targets[+tr.dataset.i]);
    tr.tabIndex = 0;
    tr.addEventListener("click", open);
    tr.addEventListener("keydown", (e) => { if (e.key === "Enter") open(); });
  });
}
// A list whose rows open the run at that time; long lists open in steps
function jumpList(title, head, items, cells, target, open = false) {
  const box = node(`<details${open ? " open" : ""}><summary>${esc(title)} (${items.length})</summary><div></div></details>`);
  let n = 25;
  const draw = () => {
    const host = box.querySelector("div");
    host.innerHTML = table(head, items.slice(0, n).map((x, i) => `<tr class="jump" data-i="${i}">${cells(x)}</tr>`).join(""));
    jump(host, items.slice(0, n).map(target));
    if (items.length > n) { const b = node(`<button class="btn tiny" type="button">Show ${Math.min(100, items.length - n)} more</button>`); b.onclick = () => { n += 100; draw(); }; host.append(b); }
  };
  draw();
  return box;
}
const around = (from, to) => ({ from: Math.max(0, from - 3).toFixed(1), to: (to + 3).toFixed(1) });

function detectorPanel(d, vs, split) {
  const rows = d.detector.filter((x) => x.group === split);
  const p = node(`<section class="panel" id="p-detector">${detectorsSideBySide(d, split)}<h3>Detector: ${esc(detectorName(d.detector_name))}</h3>
    <p class="muted">Found: a new alarm at most 1 s after the latency started to rise. By chance: the same alarms at shifted times. Mean over configurations${
      rows.some((x) => x.interval?.found) ? ", with the 95 % interval" : ""}. False alarms count per client, whatever starts the congestions. Congestions of the control client count here too. Congestions that start within 3 s after their client went up a quality are left out; the last two columns are with them.</p>${
    table(`<th>${split === "all" ? "" : SPLITS[split]}</th><th class="l">Start</th><th>Configs</th><th>Congestions</th><th>Found</th><th>By chance</th><th>Too late</th><th>Median delay s</th><th>90 % delay s</th><th>Time covered</th><th>False alarms / clear hour</th><th>Control client</th><th>All congestions</th><th>Found of all</th>`,
      rows.map((x) => {
        const o = vs ? same(vs.detector, x, "group", "value", "start") || null : undefined;
        return `<tr><td>${esc(splitName(x))}</td><td class="l">${esc(x.start)}</td>${valueCell(x, "configs", String, o)}${valueCell(x, "congestions", String, o)}${
          ["found", "chance", "late"].map((k) => valueCell(x, k, pct, o)).join("")}${["delay_median_s", "delay_p90_s"].map((k) => valueCell(x, k, (v) => num(v, 3), o)).join("")}${
          valueCell(x, "covered", pct, o)}${["false_per_clear_hour", "ctrl_false_per_clear_hour"].map((k) => valueCell(x, k, (v) => num(v, 0), o)).join("")}${valueCell(x, "congestions_all", String, o)}${valueCell(x, "found_all", pct, o)}</tr>`;
      }).join(""))}<div class="cdf"></div></section>`);
  const head = `<th>Run</th><th class="l">Client</th><th class="l">Start</th><th>Rise at s</th><th>Lasted s</th><th class="l">First alarm</th>`;
  p.append(jumpList("Congestions not found", head, d.episodes.filter((x) => !x.found && !x.after_up).sort((a, b) => b.congested_s - a.congested_s),
    (x) => `<td>${esc(x.run_id)}</td><td class="l">${esc(x.client_id)}</td><td class="l">${esc(x.start)}</td><td>${num(x.t_rise, 1)}</td><td>${num(x.congested_s, 1)}</td><td class="l">${
      x.late ? "later than 1 s" : "none"}</td>`,
    (x) => ["run", d.campaign, x.run_id, { ...around(x.t_rise, x.t_end), client: x.client_id, det: d.det }]));
  return p;
}
const LEVEL = { mild: "mild: less than half of the buffer used", serious: "serious: half or more, no frame missed", harmful: "harmful: a frame was not there in time" };
function harmPanel(d, vs, split) {
  if (!d.harm) return node(`<section class="panel"><h3>By harm to the viewer</h3><p class="muted">Score the campaign again to see the levels of harm.</p></section>`);
  const players = [...new Set(d.harm.map((x) => x.player_ms))].sort((a, b) => b - a);
  const part = (ms) => table(`<th>${split === "all" ? "" : SPLITS[split]}</th><th class="l">Start</th><th class="l">Level</th><th>Congestions</th><th>Share</th><th>Found</th><th>By chance</th><th>Too late</th><th>Found before the first missed frame</th><th>Warning, median s</th><th>Warning, shortest 10 % s</th>`,
    d.harm.filter((x) => x.group === split && x.player_ms === ms && x.congestions).map((x) => {
      const o = vs ? same(vs.harm, x, "group", "value", "start", "player_ms", "level") || null : undefined;
      return `<tr><td>${esc(splitName(x))}</td><td class="l">${esc(x.start)}</td><td class="l">${esc(LEVEL[x.level])}</td>${valueCell(x, "congestions", String, o)}${
        ["share", "found", "chance", "late", "in_time"].map((k) => valueCell(x, k, pct, o)).join("")}${["warning_median_s", "warning_p10_s"].map((k) => valueCell(x, k, (v) => num(v, 2), o)).join("")}</tr>`;
    }).join(""));
  return node(`<section class="panel" id="p-harm"><h3>By harm to the viewer</h3>
    <p class="muted">For a player that shows every frame ${players[0]} ms after it was made. The buffer is what is left of that time after the client's normal latency. Warning: from the alarm to the moment the first missed frame should have been shown. Without the congestions after a quality UP.</p>${part(players[0])}${
    players.slice(1).map((ms) => `<details><summary>With a player delay of ${ms} ms (approximate: the server gives a frame up only after 500 ms)</summary>${part(ms)}</details>`).join("")}</section>`);
}
const ALARM_KIND = { "early": "early: the latency rose less than 1 s later", "short delay": "short delay: a frame 50 ms or more late, but no congestion", "router queue": "router queue: it grew, the frames were hardly late",
  "other delay": "other delay: not from a router queue (jitter)", "nothing": "nothing to see", "not checked": "not checked: no router records" };
const FALSE_ALARM = "#e34948";
const perHour = (x) => (x.clear_s ? num(x.false_alarms / x.clear_s * 3600, 0) : "–");
const range = (x) => (has(x.to_ms) ? `${x.from_ms}–${x.to_ms} ms` : `${x.from_ms} ms and more`);
// Two bars per class: at the false alarms, and at random moments of the same clients
function growthBars(rows) {
  const top = Math.max(0.01, ...rows.flatMap((x) => [x.share, x.random_share]));
  const bar = (v, cls) => `<div class="track"><div class="fill ${cls}" style="width:${100 * v / top}%"></div></div><span class="num">${pct(v)}</span>`;
  return `<div class="bars" role="img" aria-label="growth of the router queue at false alarms and at random moments">${rows.map((x) =>
    `<span>${range(x)}</span>${bar(x.share, "false-alarm")}<span class="none">at random</span>${bar(x.random_share, "trivial")}`).join("")}</div>`;
}
function falseAlarmPanel(d, split) {
  if (!d.false_alarms) return node(`<section class="panel"><h3>False alarms</h3><p class="muted">Score the campaign again to see what was there at the false alarms.</p></section>`);
  const rows = d.false_alarms.filter((x) => x.group === split);
  const p = node(`<section class="panel" id="p-false"><h3>What was there at the false alarms</h3>
    <p class="muted">From the client's packets in the 0.5 s before the alarm. "At random" is the same at random clear moments of the same clients: only what is more frequent at the alarms explains them. It changes no score. Shares are means over configurations.</p>${
    table(`<th>${split === "all" ? "" : SPLITS[split]}</th><th class="l">What was there</th><th>False alarms</th><th>Share</th><th>At random</th><th>Per clear hour</th>`,
      rows.filter((x) => x.false_alarms || x.random_share).map((x) => `<tr><td>${esc(splitName(x))}</td><td class="l">${esc(ALARM_KIND[x.kind] || x.kind)}</td><td>${x.false_alarms}</td><td>${pct(x.share)}</td><td>${pct(x.random_share)}</td><td>${num(x.per_clear_hour, 1)}</td></tr>`).join(""))}
    <h3 class="next">How much the router queue grew before the alarm (all runs)</h3><p class="muted">Red: false alarms. Grey: random moments.</p>${growthBars(d.false_alarm_growth)}</section>`);
  const ms = (x, k) => `<td>${num(x[`${k}_median`], 0)}<span class="iv">at random ${num(x[`random_${k}_median`], 0)}</span></td>`;
  const share = (x, a, b) => `<td>${x.false_alarms ? pct(x[a] / x.false_alarms) : "–"}<span class="iv">at random ${x.false_alarms ? pct(x[b] / x.false_alarms) : "–"}</span></td>`;
  p.append(jumpList("Per run", `<th>Run</th><th>False alarms</th><th>Per clear hour</th><th>Short delay</th><th>Queue grew, median ms</th><th>90 %</th><th>Longest frame delay, median ms</th><th>Buffer used, median</th><th>Less than 0.5 s after a keyframe</th>`,
    [...d.false_alarm_runs].sort((a, b) => b.false_alarms / (b.clear_s || 1) - a.false_alarms / (a.clear_s || 1)),
    (x) => `<td>${esc(x.run_id)}</td><td>${x.false_alarms}</td><td>${perHour(x)}</td>${share(x, "n_short delay", "random_short delay")}${ms(x, "queue_grew_ms")}<td>${num(x.queue_grew_ms_p90, 0)}</td>${ms(x, "frame_ms")}<td>${pct(x.buffer_used_median)}<span class="iv">at random ${pct(x.random_buffer_used_median)}</span></td>${share(x, "keyframe", "random_keyframe")}`,
    (x) => ["run", d.campaign, x.run_id, { det: d.det }], true));
  return p;
}
function drawCdf(d, split) {
  const host = document.querySelector("#p-detector .cdf");
  const of = Object.fromEntries(d.runs.map((r) => [r.run_id, split === "all" ? "all" : r[split]]));
  const mine = d.episodes.filter((x) => x.start === "network" && !x.after_up);
  if (!mine.length) return;
  const series = [...new Set(mine.map((x) => of[x.run_id]))].sort().map((name) => {
    const all = mine.filter((x) => of[x.run_id] === name), t = all.filter((x) => x.found).map((x) => x.delay_s).sort((a, b) => a - b);
    const points = [[0, 0]];
    t.forEach((v, i) => points.push([v, 100 * i / all.length], [v, 100 * (i + 1) / all.length]));
    points.push([1, 100 * t.length / all.length]);
    return { name, points };
  });
  const off = new Set();
  const draw = () => host.replaceChildren(chartCard({ title: "How soon network congestions were found", unit: "% of the congestions", kind: "line",
    note: "each congestion counts once, so the end can differ from the mean over configurations", per: "split" }, series,
    { width: host.clientWidth, window: { min: 0, max: 1 }, range: [0, 100], fixed: true, off, toggle: (name) => { flip(off, name); draw(); }, xName: "s after the rise", names: series.map((s) => s.name) }));
  draw();
  onResize = draw;
}
let onResize = null;

const MEASURE = [["exact", "Exactly right", pct], ["ari", "ARI", (v) => num(v)], ["fb_p", "FlowBot P", (v) => num(v)], ["fb_r", "FlowBot R", (v) => num(v)], ["fb_f1", "FlowBot F1", (v) => num(v)],
  ["fbx_p", "Without lone P", (v) => num(v)], ["fbx_r", "Without lone R", (v) => num(v)], ["fbx_f1", "Without lone F1", (v) => num(v)], ["bc_p", "B-cubed P", (v) => num(v)], ["bc_r", "B-cubed R", (v) => num(v)], ["bc_f1", "B-cubed F1", (v) => num(v)], ["groups_ratio", "Groups / true", (v) => num(v)], ["no_answer", "No answer yet", pct],
  ["found", "Groups found", pct], ["right_share", "Right share of a group's time", pct], ["delay_median_s", "Median delay s", (v) => num(v, 1)], ["answers_median", "Answers until right", (v) => num(v, 1)]];
function groupingPanel(d, vs, split, links, change) {
  const rows = d.grouping.filter((x) => x.group === split && x.links === links);
  const p = node(`<section class="panel" id="p-grouping"><div class="panel-head"><h3>Grouping</h3><div class="controls"><label>Moments with<select id="r-links">
    <option value="one">one congested link</option><option value="several">several congested links</option></select></label></div></div>
    <p class="muted">At moments with at least two clients in network congestion: how much of the time the method's groups are exactly the true ones. Grey: answers that know nothing.
    Every method gets the recorded one-way delays. "Without lone": FlowBot's measures without the clients that the method left alone. Mean over configurations${rows.some((x) => x.interval?.exact) ? ", with the 95 % interval" : ""}.</p><div id="g-bars"></div></section>`);
  p.querySelector("#r-links").value = links;
  p.querySelector("#r-links").onchange = (e) => change({ links: e.target.value });
  const host = p.querySelector("#g-bars");
  if (!rows.length) host.innerHTML = `<p>No moment with ${links === "one" ? "one congested link" : "several congested links at once"} in this campaign.</p>`;
  for (const name of [...new Set(rows.map(splitName))]) {
    const mine = rows.filter((x) => splitName(x) === name);
    const real = mine.filter((x) => !x.method.startsWith("(")).sort((a, b) => (b.exact || 0) - (a.exact || 0)), order = [...real, ...mine.filter((x) => x.method.startsWith("("))];
    host.append(node(`<div>${split === "all" ? "" : `<h3>${esc(name)}</h3>`}<div class="bars" role="img" aria-label="share of time exactly right per method">${order.map((x) => {
      const i = x.interval?.exact, t = x.method.startsWith("(") ? " trivial" : "";
      return `<span>${esc(methodName(x.method))}</span><div class="track"><div class="fill${t}" style="width:${100 * (x.exact || 0)}%"></div>${
        i ? `<div class="whisker" style="left:${100 * i[0]}%;width:${100 * (i[1] - i[0])}%"></div>` : ""}</div><span class="num">${pct(x.exact)}</span>`;
    }).join("")}</div>${table(`<th>Method</th><th>Configs</th><th>Scored s</th>${MEASURE.map((m) => `<th>${m[1]}</th>`).join("")}`, order.map((x) => {
      const o = vs ? same(vs.grouping, x, "group", "value", "links", "method") || null : undefined;
      return `<tr class="${x.method.startsWith("(") ? "trivial" : ""}"><td>${esc(methodName(x.method))}</td>${valueCell(x, "configs", String, o)}${valueCell(x, "scored_s", (v) => num(v, 0), o)}${
        MEASURE.map(([k, , f]) => valueCell(x, k, f, o)).join("")}</tr>`;
    }).join(""))}</div>`));
  }
  const sizes = (d.grouping_sizes || []).filter((x) => x.links === links);
  if (sizes.length) p.append(node(`<details><summary>True groups by number of clients</summary>${table(`<th>Clients</th><th class="l">Method</th><th>Configs</th><th>Groups</th><th>Found</th><th>Right share of a group's time</th><th>Median delay s</th>`,
    sizes.map((x) => `<tr><td>${esc(x.size)}</td><td class="l">${esc(methodName(x.method))}</td><td>${x.configs}</td><td>${x.groups}</td><td>${pct(x.found)}</td><td>${pct(x.right_share)}</td><td>${num(x.delay_median_s, 1)}</td></tr>`).join(""))}</details>`));
  const wrong = d.groups.filter((x) => !x.found && x.links === links).sort((a, b) => (b.t_end - b.t_start) - (a.t_end - a.t_start));
  p.append(jumpList("True groups that a method did not find", `<th>Run</th><th class="l">Method</th><th class="l">Link</th><th class="l">Clients</th><th>From s</th><th>Lasted s</th><th>Right share</th>`, wrong,
    (x) => `<td>${esc(x.run_id)}</td><td class="l">${esc(methodName(x.method))}</td><td class="l">${esc(x.link)}</td><td class="l wrap">${esc(x.clients.replaceAll(";", ", "))}</td><td>${num(x.t_start, 1)}</td><td>${
      num(x.t_end - x.t_start, 1)}</td><td>${pct(x.right_share)}</td>`,
    (x) => ["run", d.campaign, x.run_id, { ...around(x.t_start, x.t_end), method: x.method }]));
  return p;
}
const listText = (v) => esc((v || "").replaceAll(";", ", ")) || "–";
function planPanel(d) {
  const off = d.events.filter((x) => x.missing || x.unexpected);
  const p = node(`<section class="panel" id="p-plan"><h3>Planned events against the labels</h3><p class="muted">${d.events.length ? `${d.events.length - off.length} of ${d.events.length} events congested exactly the planned clients. In ${d.events.filter((x) => x.unexpected).length} others were congested too, in ${d.events.filter((x) => x.missing).length} a planned client was not.
    The labels are the truth, not the plan: a difference shows that the event did something else than intended.` : "These runs have no recorded plan."}</p></section>`);
  if (d.events.length) p.append(jumpList("Events with a difference", `<th>Run</th><th class="l">Event</th><th>At s</th><th class="l">Expected but not congested</th><th class="l">Congested but not expected</th>`, off,
    (x) => `<td>${esc(x.run_id)}</td><td class="l wrap">${esc(x.what || x.event)}</td><td>${num(x.start_s, 1)}</td><td class="l wrap">${listText(x.missing)}</td><td class="l wrap">${listText(x.unexpected)}</td>`,
    (x) => ["run", d.campaign, x.run_id, around(x.start_s, x.end_s)], off.length < 15));
  return p;
}
function healthPanel(d) {
  const p = node(`<section class="panel" id="p-health"><h3>Recordings</h3></section>`);
  const bad = d.health.filter((h) => h.status === "faulty"), noted = d.health.filter((h) => h.status !== "faulty" && h.warnings.length);
  p.append(jumpList("Left out", `<th>Run</th><th class="l">Reason</th>`, bad, (h) => `<td>${esc(h.run_id)}</td><td class="l wrap">${esc(h.fault)}</td>`, (h) => ["run", d.campaign, h.run_id], bad.length > 0));
  p.append(jumpList("Used, with notes", `<th>Run</th><th class="l">Notes</th>`, noted, (h) => `<td>${esc(h.run_id)}</td><td class="l wrap">${h.warnings.map(esc).join("<br>")}</td>`, (h) => ["run", d.campaign, h.run_id]));
  return p;
}

// ── one run ─────────────────────────────────────────────────
const colorOf = (names, name) => PALETTE[Math.max(0, names.indexOf(name)) % PALETTE.length];
// A dashed line has a dashed sample in the legend
const swatch = (names, name) => (dashOf(names, name) ? `<svg class="line-sample" width="22" height="10"><line x1="0" x2="22" y1="5" y2="5" stroke="${colorOf(names, name)}" stroke-width="3" stroke-dasharray="${dashOf(names, name)}"/></svg>`
  : `<span class="swatch" style="background:${colorOf(names, name)}"></span>`);
const dashOf = (names, name) => DASHES[Math.floor(Math.max(0, names.indexOf(name)) / PALETTE.length) % DASHES.length];

async function openRun(r, g, host) {
  host.classList.add("updating");
  let info;
  try { info = seenBy(await api("/api/run", { campaign: r.campaign, run: r.run }), r.q.det); } finally { host.classList.remove("updating"); }
  if (g !== generation) return;
  const h = info.health;
  const root = node(`<div>
    <div id="run-heading"><h2>${esc(info.run)}</h2><div class="run-identity"><span><b>Campaign</b>${esc(info.campaign)}</span><span><b>Controller</b>${esc(info.cc)}</span><span><b>Queue</b>${esc(info.queue)}</span>
      <span><b>Clients</b>${info.clients}</span><span><b>Length</b>${info.duration_s ?? "?"} s</span><span>${healthBadge({ status: h ? h.status : info.finished ? "not evaluated" : "not finished", warnings: h ? h.warnings.length : 0 })}</span></div>
      <p class="muted">${esc(info.folder)}</p></div>
    <div id="run-notes"></div>
    <details id="topology-panel" open><summary>Topology</summary><div id="topology-wrap"><svg id="topology" role="img" aria-label="topology"></svg></div><p class="muted">Rates and delays at the start of the run; ↓ from the server to the clients. Scroll to zoom, drag to move, double-click to reset.${info.links?.length ? " Blue: links on which clients were congested." : ""}</p></details>
    <div id="run-body"></div></div>`);
  const notes = root.querySelector("#run-notes");
  if (h?.fault) notes.append(node(`<div class="error">Left out of the results: ${esc(h.fault)}</div>`));
  if (h?.warnings.length) notes.append(node(`<ul class="cautions">${h.warnings.map((w) => `<li>${esc(w)}</li>`).join("")}</ul>`));
  if (!info.evaluated && info.finished && !h?.fault) notes.append(node(`<div class="panel">No ground truth yet, so the charts have no labels.</div>`), scoreBox(info.campaign));
  host.replaceChildren(root);
  renderTopology(el("topology"), info.topology, new Set((info.links || []).map((x) => x.link)));
  shown = { info, host: root, window: { min: 0, max: Math.max(info.end, 1) }, full: null, series: {}, off: new Set(), offKinds: new Set(), method: "", groups: {}, focus: null, serial: 0 };
  onResize = null;
  if (!info.charts.length) { el("run-body").append(node(`<p class="empty-state">Nothing was recorded.</p>`)); return; }
  el("run-body").append(runBody(info));
  onResize = drawRun;
  applyRunQuery(r.q);
}
const runNames = (info, per) => (per === "client" ? info.clients_list : null);

function runBody(info) {
  const body = node(`<div><div id="run-tables"></div>
    <details id="metrics-panel"><summary>Choose charts</summary><div id="metric-toggles"></div></details>
    <div id="controls"><div id="timefilter"><span class="tf-label">Time window (s):</span><input aria-label="Visible start in seconds" id="tf-from" type="number" step="0.5" min="0"><span>–</span>
      <input aria-label="Visible end in seconds" id="tf-to" type="number" step="0.5"><button id="tf-reset" class="btn" type="button">Full recording</button>
      <span class="tf-hint muted">scroll on a chart to zoom · drag to move · double-click to reset</span></div></div>
    <section class="panel" id="timeline-panel"><div class="panel-head"><h3>What happened</h3><div class="controls"><label>Groups of<select id="t-method"><option value="">no method</option>${
      info.methods.map((m) => `<option value="${esc(m)}">${esc(methodName(m))}</option>`).join("")}</select></label></div></div>
      <div id="client-chips" class="client-chips"></div><div id="timeline"></div><div id="timeline-legend" class="legend"></div></section>
    <div id="charts"></div>
    <details id="logs-panel"><summary>Events and logs</summary><div id="logs-controls"><label>Show<select id="logs-source"><option value="">events of the run</option>${
      (info.logs || []).map((f) => `<option>${esc(f)}</option>`).join("")}</select></label><label>Contains<input id="logs-search" type="search" placeholder="filter lines"></label></div><div id="logs-body"></div></details></div>`);
  const q = (s) => body.querySelector(s);
  q("#timeline-panel .controls").hidden = !info.methods.length;
  const apply = () => { const a = parseFloat(q("#tf-from").value), b = parseFloat(q("#tf-to").value); setWindow(Number.isFinite(a) ? a : 0, Number.isFinite(b) ? b : info.end); };
  q("#tf-from").onchange = apply; q("#tf-to").onchange = apply;
  q("#tf-reset").onclick = () => setWindow(0, info.end);
  q("#t-method").onchange = (e) => setMethod(e.target.value);
  renderToggles(q("#metric-toggles"), info.charts, changedRun);
  if (info.evaluated) runTables(info, q("#run-tables"));
  let logText = "", logSerial = 0;
  const drawLog = () => {
    const find = q("#logs-search").value.trim().toLowerCase(), file = q("#logs-source").value;
    if (!file) {
      const ev = info.events.filter((e) => !find || JSON.stringify(e).toLowerCase().includes(find));
      q("#logs-body").innerHTML = table(`<th>At s</th><th class="l">Event</th><th class="l">Target</th><th class="l">Detail</th><th class="l">Status</th>`, ev.map((e) =>
        `<tr><td>${num(e.applied_s || e.at_s, 3)}</td><td class="l">${esc(e.label || e.event)}</td><td class="l">${esc(e.target)}</td><td class="l wrap">${esc(e.detail)}</td><td class="l">${esc(e.status)} ${esc(e.error)}</td></tr>`).join(""));
    } else q("#logs-body").replaceChildren(node(`<pre class="log-text">${esc(find ? logText.split("\n").filter((x) => x.toLowerCase().includes(find)).join("\n") : logText) || "(empty)"}</pre>`));
  };
  q("#logs-search").oninput = drawLog;
  q("#logs-source").onchange = async (e) => {
    const n = ++logSerial;
    try { const t = e.target.value ? await api("/api/log", { campaign: info.campaign, run: info.run, file: e.target.value }, "text") : ""; if (n === logSerial) { logText = t; drawLog(); } }
    catch (err) { showError(q("#logs-body"), err); }
  };
  drawLog();
  return body;
}

const EDGES = (x) => Object.keys(x).filter((k) => /^grew_\d+$/.test(k)).map((k) => +k.slice(5)).sort((a, b) => a - b);
function runTables(info, host) {
  const links = (e) => [...new Set(info.links.filter((x) => x.client_id === e.client_id && x.t_start < e.t_end && x.t_end > e.t_onset).map((x) => x.link))].join(", ");
  host.append(jumpList("Congestions of this run", `<th>Client</th><th class="l">Start</th><th class="l">Harm</th><th class="l">Link</th><th>Rise at s</th><th>Lasted s</th><th class="l">${esc(detectorName(info.detector_name) || "Detector")}</th>`, [...info.episodes].sort((a, b) => a.t_rise - b.t_rise),
    (x) => `<td>${esc(x.client_id)}</td><td class="l">${esc(x.start)}</td><td class="l">${esc(x.level_600 || "–")}</td><td class="l">${esc(links(x)) || "–"}</td><td>${num(x.t_rise, 2)}</td><td>${num(x.congested_s, 2)}</td><td class="l">${
      x.found ? `found after ${num(x.delay_s, 3)} s` : x.late ? "alarm later than 1 s" : "no alarm"}</td>`,
    (x) => ["run", info.campaign, info.run, { ...around(x.t_rise, x.t_end), client: x.client_id, method: shown?.method, det: info.det }]));
  if (info.false_alarms.length) {
    const x = info.false_alarm_run, total = (k) => EDGES(x).reduce((n, a) => n + x[`${k}${a}`], 0) || 1;
    host.append(jumpList("False alarms of this run", `<th>Client</th><th class="l">Controller</th><th>At s</th><th class="l">What was there</th><th>Queue grew ms</th><th>Highest queue ms</th><th>Delay grew ms</th><th>Longest frame delay ms</th><th>Buffer used</th><th>s after a keyframe</th>`,
      [...info.false_alarms].sort((a, b) => a.t_on - b.t_on),
      (a) => `<td>${esc(a.client_id)}</td><td class="l">${esc(a.cc)}</td><td>${num(a.t_on, 2)}</td><td class="l">${esc(a.kind)}</td>${["queue_grew_ms", "queue_ms", "delay_grew_ms", "frame_ms"].map((k) => `<td>${num(a[k], 0)}</td>`).join("")}<td>${pct(a.buffer_used)}</td><td>${num(a.since_keyframe_s, 2)}</td>`,
      (a) => ["run", info.campaign, info.run, { ...around(a.t_on, a.t_on), client: a.client_id, method: shown?.method, det: info.det }]));
    host.append(node(`<details><summary>What was there at the false alarms</summary>${table(`<th class="l">What was there</th><th>False alarms</th><th>Share</th><th>At random</th>`,
      Object.keys(ALARM_KIND).filter((k) => x[`n_${k}`] || x[`random_${k}`]).map((k) => `<tr><td class="l">${esc(ALARM_KIND[k])}</td><td>${x[`n_${k}`]}</td><td>${pct(x[`n_${k}`] / x.false_alarms)}</td><td>${pct(x[`random_${k}`] / x.false_alarms)}</td></tr>`).join(""))}
      <p class="muted">How much the router queue grew in the 0.5 s before the alarm</p>${growthBars(EDGES(x).map((a, i, all) => ({ from_ms: a, to_ms: all[i + 1] ?? "", share: x[`grew_${a}`] / total("grew_"), random_share: x[`random_grew_${a}`] / total("random_grew_") })))}</details>`));
  }
  if (info.detector_names.length > 1) host.prepend(node(`<div class="panel controls"></div>`));
  host.querySelector(":scope > .controls")?.append(detectorChoice(info, (det) => go("run", info.campaign, info.run, { ...route.q, det })));
  const det = info.detector.find((x) => x.start === "network"), chips = [];
  if (det) chips.push(["Network congestions found", `${det.found} of ${det.congestions}`], ["False alarms per clear hour", det.clear_s ? num(det.false_alarms / det.clear_s * 3600, 0) : "–"]);
  const harmful = info.episodes.filter((x) => x.start === "network" && x.level_600 === "harmful" && !x.after_up);
  if (harmful.length) chips.push(["Harmful ones found", `${harmful.filter((x) => x.found).length} of ${harmful.length}`]);
  for (const x of info.grouping) if (!x.method.startsWith("(") && has(x.exact)) chips.push([`${methodName(x.method)} exactly right${x.links === "several" ? " (several links)" : ""}`, pct(x.exact)]);
  for (const [m, why] of Object.entries(info.method_faults)) if (why) chips.push([`${methodName(m)} has no answer`, why]);
  host.prepend(node(`<div id="summary">${chips.map(([k, v]) => `<div class="chip"><span class="k">${esc(k)}</span><b>${esc(v)}</b></div>`).join("")}</div>`));
}
function renderToggles(host, charts, redraw) {
  host.replaceChildren();
  const groups = Map.groupBy(charts, (c) => c.group);
  for (const [name, items] of groups) {
    const g = node(`<div class="group"><span class="glabel">${esc(name)}</span><div class="opts"></div></div>`);
    for (const c of items) {
      const b = node(`<button type="button" class="toggle${enabledCharts.has(c.key) ? " on" : ""}" aria-pressed="${enabledCharts.has(c.key)}">${esc(c.title)}</button>`);
      b.onclick = () => {
        if (enabledCharts.has(c.key)) enabledCharts.delete(c.key); else enabledCharts.add(c.key);
        b.classList.toggle("on"); b.setAttribute("aria-pressed", String(enabledCharts.has(c.key)));
        redraw();
      };
      g.lastElementChild.append(b);
    }
    host.append(g);
  }
}

function applyRunQuery(q) {
  const s = shown, end = Math.max(s.info.end, 1);
  if (!s.info.charts.length) return;
  s.focus = s.info.clients_list.includes(q.client) ? q.client : null;
  if (s.focus) s.off.delete(s.focus);
  const a = parseFloat(q.from), b = parseFloat(q.to);
  s.window = clampWindow(Number.isFinite(a) ? a : 0, Number.isFinite(b) ? b : end, end);
  setMethod(s.info.methods.includes(q.method) ? q.method : "", false);
  drawRun(); fetchSeries();
  if (has(q.from)) el("controls").scrollIntoView({ block: "start" });
}
function clampWindow(min, max, end) {
  if (max < min) [min, max] = [max, min];
  min = Math.max(0, min); max = Math.min(end, max);
  if (max - min < 0.2) { const c = Math.min(end - 0.1, Math.max(0.1, (min + max) / 2)); min = c - 0.1; max = c + 0.1; }
  return { min, max };
}
let frame = 0, fetchTimer = 0, addressTimer = 0;
function setWindow(min, max) {
  shown.window = clampWindow(min, max, Math.max(shown.info.end, 1));
  changedRun();
}
function changedRun() {
  if (!frame) frame = requestAnimationFrame(() => { frame = 0; if (shown && route.view === "run") drawRun(); });
  clearTimeout(fetchTimer); fetchTimer = setTimeout(fetchSeries, 120);
  clearTimeout(addressTimer); addressTimer = setTimeout(rememberWindow, 300);
}
// The address follows the window without a new entry for every step, so a copied link opens the same picture
function rememberWindow() {
  if (route.view !== "run" || !shown) return;
  const { window: w, info, focus, method } = shown, whole = w.min <= 0 && w.max >= info.end;
  const h = link("run", info.campaign, info.run, { from: whole ? "" : w.min.toFixed(2), to: whole ? "" : w.max.toFixed(2), client: focus, method, det: info.det });
  if (h !== location.hash) history.replaceState(null, "", h);
}
async function setMethod(method, redraw = true) {
  const s = shown;
  s.method = method; el("t-method").value = method;
  if (method && !s.groups[method]) {
    try { s.groups[method] = await api("/api/groups", { campaign: s.info.campaign, run: s.info.run, method }); }
    catch (e) { el("status").textContent = e.message; s.groups[method] = []; }
    if (s !== shown || s.method !== method) return;
    redraw = true;
  }
  if (redraw) changedRun();
}
async function fetchSeries() {
  const s = shown;
  if (!s || route.view !== "run" || !s.info.charts.length) return;
  const keys = s.info.charts.map((c) => c.key).filter((k) => enabledCharts.has(k));
  if (!keys.length) return;
  const n = ++s.serial, w = { ...s.window };
  try {
    const got = await api("/api/charts", { campaign: s.info.campaign, run: s.info.run, keys: keys.join(","), from: w.min, to: w.max });
    if (n !== s.serial || s !== shown) return;
    for (const k in got) s.series[k] = got[k];
    drawRun();
  } catch (e) { if (n === s.serial && s === shown) showError(el("charts"), e); }
}

function drawRun() {
  const s = shown;
  if (!s || !document.contains(s.host) || !el("charts")) return;
  hideTip();
  const f = el("tf-from"), t = el("tf-to");
  if (document.activeElement !== f) f.value = Math.round(s.window.min * 100) / 100;
  if (document.activeElement !== t) t.value = Math.round(s.window.max * 100) / 100;
  renderChips(); renderTimeline();
  const host = el("charts"), marks = s.info.plan.map((p) => ({ t: p.start_s, label: p.event }));
  const bands = s.focus ? (s.info.parts || []).filter((x) => x.client_id === s.focus) : [];
  const cards = s.info.charts.filter((c) => enabledCharts.has(c.key)).map((c) => {
    const all = s.series[c.key]?.filter((x) => c.per !== "client" || !s.off.has(x.name)), off = hidden(c.key);
    if (!all) return node(`<div class="card"><h3>${esc(c.title)}</h3><p class="unit">loading…</p></div>`);
    return chartCard(c, all, { width: host.clientWidth - 34, window: s.window, marks, bands, off, focus: c.per === "client" && !off.has(s.focus) ? s.focus : null, names: runNames(s.info, c.per) || all.map((x) => x.name),
      toggle: (name) => { flip(off, name); drawRun(); }, setWindow, reset: () => setWindow(0, s.info.end) });
  });
  host.replaceChildren(...(cards.length ? cards : [node(`<div class="muted">No chart chosen.</div>`)]));
}
function renderChips() {
  const s = shown, host = el("client-chips"), names = s.info.clients_list;
  host.replaceChildren(...names.map((c) => {
    const b = node(`<button type="button" class="client-chip${s.off.has(c) ? " off" : ""}${s.focus === c ? " focus" : ""}" title="click: bring to the front · shift-click: hide or show" aria-pressed="${s.focus === c}">
      ${swatch(names, c)}${esc(c)}</button>`);
    b.onclick = (e) => { if (e.shiftKey) { if (s.off.has(c)) s.off.delete(c); else s.off.add(c); if (s.focus === c) s.focus = null; } else setFocus(c); changedRun(); };
    return b;
  }), node(`<span class="muted tf-hint">click a client to bring it to the front, shift-click to hide it</span>`));
}
function setFocus(c) { shown.focus = shown.focus === c ? null : c; if (shown.focus) shown.off.delete(c); changedRun(); }

const at = (spans, client, t, key = "client_id") => spans?.find((x) => x[key] === client && x.t_start <= t && t < x.t_end);
function renderTimeline() {
  const s = shown, { info, window: w } = s, host = el("timeline"), names = info.clients_list.filter((c) => !s.off.has(c));
  const alarms = info.alarms?.[info.detector_name] || [], wrong = new Map((info.false_alarms || []).map((x) => [`${x.client_id}/${x.t_on.toFixed(6)}`, x]));
  const wrongOf = (x) => wrong.get(`${x.client}/${x.t_on.toFixed(6)}`), method = s.groups[s.method];
  const rowH = method ? 38 : 24, top = 22, W = Math.max(320, host.clientWidth), H = top + names.length * rowH + 22, x0 = MARGIN.left, x1 = W - MARGIN.right;
  const sx = (t) => x0 + (t - w.min) / (w.max - w.min) * (x1 - x0);
  const svg = document.createElementNS(SVG, "svg");
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`); svg.setAttribute("height", H); svg.setAttribute("role", "img"); svg.setAttribute("aria-label", "congestion, alarms and groups per client over time");
  svgAdd(svgAdd(svg, "clipPath", { id: "clip-timeline" }), "rect", { x: x0, y: 0, width: x1 - x0, height: H });
  const g = svgAdd(svg, "g", { "clip-path": "url(#clip-timeline)" });
  const bar = (a, b, y, h, attrs, cls) => { if (b > w.min && a < w.max) return svgAdd(g, "rect", { x: sx(a), y, width: Math.max(1, sx(b) - sx(a)), height: h, ...attrs }, cls); return null; };
  for (const p of info.plan) {
    if (!bar(p.start_s, p.end_s, 2, 14, { rx: 3 }, "plan-bar")) continue;
    svgAdd(g, "text", { x: Math.max(sx(p.start_s), x0) + 4, y: 13 }, "plan-text").textContent = p.event;
  }
  svgAdd(svg, "text", { x: 4, y: 13 }, "lane-sub").textContent = info.plan.length ? "plan" : "";
  names.forEach((c, i) => {
    const y = top + i * rowH;
    if (s.focus === c) svgAdd(svg, "rect", { x: 0, y: y - 2, width: W, height: rowH }, "focus-band");
    const label = svgAdd(svg, "text", { x: 4, y: y + 11 }, "lane-label");
    label.textContent = c.length > 7 ? `${c.slice(0, 6)}…` : c;
    label.addEventListener("click", () => setFocus(c));
    svgAdd(svg, "line", { x1: x0, x2: x1, y1: y + 6, y2: y + 6 }, "gridline");
    for (const x of info.labels || []) if (x.client_id === c && x.label === "ambiguous" && !s.offKinds.has("ambiguous")) bar(x.t_start, x.t_end, y + 1, 10, { fill: AMBIGUOUS });
    for (const x of info.parts || []) if (x.client_id === c && !s.offKinds.has(x.cause)) bar(x.t_start, x.t_end, y + 1, 10, { fill: CAUSE[x.cause] || CAUSE.other });
    for (const x of alarms) if (x.client === c && !s.offKinds.has(wrongOf(x) ? "false alarm" : "alarm starts")) bar(x.t_on, x.t_on, y + 12, 6, { fill: wrongOf(x) ? FALSE_ALARM : "#0b0b0b" });
    if (method) {
      for (const x of info.true_groups) if (x.clients.split(";").includes(c)) bar(x.t_start, x.t_end, y + 20, 6, groupFill(x.clients));
      for (const x of method) if (x.client === c) bar(x.t_start, x.t_end, y + 27, 6, groupFill(x.group));
    }
  });
  for (const t of ticks(w.min, w.max, 8)) if (t >= w.min && t <= w.max) svgAdd(svg, "text", { x: sx(t), y: H - 5, "text-anchor": "middle" }, "tick").textContent = `${fmt(t)}s`;
  const cross = svgAdd(svg, "line", { y1: 0, y2: H - 18 }, "crosshair"); cross.style.display = "none";
  svg.addEventListener("mousemove", (e) => {
    const p = point(svg, e), t = w.min + (p.x - x0) / (x1 - x0) * (w.max - w.min), c = names[Math.floor((p.y - top + 2) / rowH)];
    if (panning || p.x < x0 || p.x > x1) { cross.style.display = "none"; hideTip(); return; }
    cross.style.display = ""; cross.setAttribute("x1", p.x); cross.setAttribute("x2", p.x);
    const rows = [["", `${fmt(t)} s`]], plan = info.plan.find((x) => x.start_s <= t && t < x.end_s);
    if (plan) rows.push(["plan", plan.what || plan.event]);
    if (c && p.y >= top - 2) {
      const near = 4 * (w.max - w.min) / (x1 - x0), alarm = alarms.find((x) => x.client === c && Math.abs(x.t_on - t) < near), part = at(info.parts, c, t);
      rows[0][0] = c;
      if (info.evaluated) rows.push(["state", part ? `congested: ${part.cause}` : at(info.labels, c, t)?.label || "not labelled"]);
      if (part && at(info.links, c, t)) rows.push(["link", at(info.links, c, t).link]);
      if (alarm) rows.push([wrongOf(alarm) ? "false alarm at" : "alarm at", `${alarm.t_on.toFixed(2)} s`]);
      if (alarm && wrongOf(alarm)) rows.push(["there was", wrongOf(alarm).kind], ["queue grew", `${num(wrongOf(alarm).queue_grew_ms, 0)} ms`]);
      if (method) {
        rows.push(["true group", info.true_groups.find((x) => x.t_start <= t && t < x.t_end && x.clients.split(";").includes(c))?.clients.replaceAll(";", " ") || "–"]);
        rows.push([methodName(s.method), at(method, c, t, "client")?.group.replaceAll(";", " ") || "no answer"]);
      }
    }
    tip(e, rows.map(([k, v]) => ({ name: k, value: v })));
  });
  svg.addEventListener("mouseleave", () => { cross.style.display = "none"; hideTip(); });
  attachZoom(svg, x0, x1, () => shown.window, setWindow, () => setWindow(0, info.end));
  host.replaceChildren(svg);
  const box = el("timeline-legend"), item = (color, text) => {
    const b = node(`<button type="button" class="item${s.offKinds.has(text) ? " off" : ""}" aria-pressed="${!s.offKinds.has(text)}" title="click: hide or show"><span class="swatch" style="background:${color}"></span>${esc(text)}</button>`);
    b.onclick = () => { flip(s.offKinds, text); drawRun(); };
    return b;
  };
  if (!info.evaluated) { box.replaceChildren(); return; }
  const causes = [...new Set((info.parts || []).map((x) => x.cause))];
  box.replaceChildren(...(causes.length ? [node(`<span>congested, cause:</span>`)] : []), ...causes.map((x) => item(CAUSE[x] || CAUSE.other, x)), item(AMBIGUOUS, "ambiguous"), item("#0b0b0b", "alarm starts"), ...(info.false_alarms?.length ? [item(FALSE_ALARM, "false alarm")] : []));
  if (method) box.append(node(`<span>lower two lines: true group, then ${esc(methodName(s.method))}; the same colour at the same time is the same group <span class="swatch" style="background:${ALONE_FILL}"></span> alone</span>`));
}
// A group is coloured by its first client, so it keeps its colour while others join
function groupFill(members) {
  const m = members.split(";").sort(), names = shown.info.clients_list;
  return { fill: m.length < 2 ? ALONE_FILL : colorOf(names, m[0]) };
}

// ── topology ────────────────────────────────────────────────
function topoLayout(nodes, links) {
  const colW = 190, rowH = 58, near = new Map(nodes.map((n) => [n.id, []]));
  for (const l of links) if (near.has(l.source) && near.has(l.target)) { near.get(l.source).push(l.target); near.get(l.target).push(l.source); }
  const depth = new Map(), children = new Map(nodes.map((n) => [n.id, []])), y = new Map();
  let slot = 0;
  const place = (id) => {
    const kids = children.get(id);
    if (!kids.length) { y.set(id, slot++); return y.get(id); }
    const ys = kids.map(place); y.set(id, (ys[0] + ys[ys.length - 1]) / 2); return y.get(id);
  };
  for (const root of [...nodes.filter((n) => n.role === "publisher"), ...nodes]) {
    if (depth.has(root.id)) continue;
    depth.set(root.id, 0);
    for (const q = [root.id]; q.length;) { const u = q.shift(); for (const v of [...near.get(u)].sort()) if (!depth.has(v)) { depth.set(v, depth.get(u) + 1); children.get(u).push(v); q.push(v); } }
    place(root.id);
  }
  return { width: Math.max(560, (Math.max(0, ...depth.values()) + 1) * colW), height: Math.max(160, slot * rowH + 30), pos: new Map(nodes.map((n) => [n.id, { x: 50 + depth.get(n.id) * colW, y: 28 + y.get(n.id) * rowH }])) };
}
function shapeText(l) {
  const both = (key, unit) => {
    const down = l.forward[key], up = l.reverse[key];
    if (!down && !up) return null;
    return down === up ? `${down}${unit}` : [down && `${down}↓`, up && `${up}↑`].filter(Boolean).join("/") + unit;
  };
  return [both("bandwidth_mbps", " Mbps"), both("delay_ms", " ms"), both("jitter_ms", " ms jitter"), both("loss_pct", " % loss")].filter(Boolean).join(", ");
}
function renderTopology(svg, t, congested) {
  const { width, height, pos } = topoLayout(t.nodes, t.links), vp = svgAdd(svg, "g");
  svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
  for (const l of t.links) {
    const a = pos.get(l.source), b = pos.get(l.target);
    svgAdd(vp, "line", { x1: a.x, y1: a.y, x2: b.x, y2: b.y }, congested.has(`${l.source}->${l.target}`) || congested.has(`${l.target}->${l.source}`) ? "topo-edge congested" : "topo-edge");
  }
  for (const l of t.links) {
    const a = pos.get(l.source), b = pos.get(l.target), s = shapeText(l);
    if (s) svgAdd(vp, "text", { x: a.x * 0.4 + b.x * 0.6, y: a.y * 0.4 + b.y * 0.6 - 4 }, "topo-elabel").textContent = s;
  }
  for (const n of t.nodes) {
    const p = pos.get(n.id);
    svgAdd(svgAdd(vp, "circle", { cx: p.x, cy: p.y, r: 12, fill: ROLE_FILL[n.role] || "#888", stroke: "#fff", "stroke-width": 2 }), "title").textContent = n.role;
    svgAdd(vp, "text", { x: p.x, y: p.y + 26 }, "topo-nlabel").textContent = n.note ? `${n.id} (${n.note})` : n.id;
  }
  let view = { x: 0, y: 0, k: 1 }, last = null;
  const apply = () => vp.setAttribute("transform", `translate(${view.x} ${view.y}) scale(${view.k})`);
  svg.addEventListener("wheel", (e) => { e.preventDefault(); const m = point(svg, e), k = Math.min(8, Math.max(0.3, view.k * (e.deltaY < 0 ? 1.15 : 1 / 1.15)));
    view = { x: m.x - (m.x - view.x) / view.k * k, y: m.y - (m.y - view.y) / view.k * k, k }; apply(); }, { passive: false });
  svg.addEventListener("pointerdown", (e) => { last = point(svg, e); svg.setPointerCapture(e.pointerId); });
  svg.addEventListener("pointermove", (e) => { if (!last) return; const p = point(svg, e); view.x += p.x - last.x; view.y += p.y - last.y; last = p; apply(); });
  for (const n of ["pointerup", "pointercancel"]) svg.addEventListener(n, () => { last = null; });
  svg.addEventListener("dblclick", () => { view = { x: 0, y: 0, k: 1 }; apply(); });
}
function point(svg, e) { const p = svg.createSVGPoint(); p.x = e.clientX; p.y = e.clientY; return p.matrixTransform(svg.getScreenCTM().inverse()); }

// ── charts ──────────────────────────────────────────────────
function niceNum(range) { const e = Math.floor(Math.log10(range || 1)), f = (range || 1) / 10 ** e; return (f < 1.5 ? 1 : f < 3 ? 2 : f < 7 ? 5 : 10) * 10 ** e; }
function ticks(lo, hi, n = 5) {
  if (lo === hi) hi = lo + 1;
  const step = niceNum((hi - lo) / (n - 1)), out = [];
  for (let i = Math.floor(lo / step); i <= Math.ceil(hi / step); i++) out.push(+(i * step).toFixed(6));
  return out;
}
function fmt(v) {
  const a = Math.abs(v);
  if (a >= 1e6) return `${+(v / 1e6).toFixed(a >= 1e7 ? 0 : 1)}M`;
  if (a >= 1e4) return `${+(v / 1e3).toFixed(a >= 1e5 ? 0 : 1)}k`;
  return String(Math.round(v * 100) / 100);
}
function clip(points, a, b) {
  let first = 0, last = points.length;
  while (first < last) { const m = (first + last) >> 1; if (points[m][0] < a) first = m + 1; else last = m; }
  let end = first;
  while (end < points.length && points[end][0] <= b) end++;
  return points.slice(Math.max(0, first - 1), end + 1);
}
let chartSerial = 0;
function yRange(series, off, w) {
  let lo = Infinity, hi = -Infinity;
  for (const s of series) if (!off?.has(s.name)) for (const [t, v] of clip(s.points, w.min, w.max)) if (v !== null && t >= w.min && t <= w.max) { if (v < lo) lo = v; if (v > hi) hi = v; }
  if (!Number.isFinite(lo)) return [0, 1];
  if (lo > 0 && lo < hi - lo) lo = 0;
  if (lo === hi) hi = lo + 1;
  return [lo, hi];
}
function chartCard(c, series, o) {
  const card = node(`<div class="card"><h3>${esc(c.title)}${c.note ? ` <span class="chart-note">${esc(c.note)}</span>` : ""}</h3><p class="unit">${esc(c.unit)}</p></div>`);
  card.dataset.key = c.key || "";
  const W = Math.max(280, Math.round(o.width)), H = 220, x0 = MARGIN.left, x1 = W - MARGIN.right, y0 = 10, y1 = H - 26, off = o.off || new Set();
  const w0 = o.window.min, w1 = o.window.max, [lo, hi] = o.range || yRange(series, off, o.window), pad = o.range ? 0 : (hi - lo) * 0.06, yLo = lo === 0 ? 0 : lo - pad, yHi = hi + pad;
  const sx = (t) => x0 + (t - w0) / (w1 - w0) * (x1 - x0), sy = (v) => y1 - (v - yLo) / (yHi - yLo) * (y1 - y0);
  const active = series.filter((s) => !off.has(s.name)).map((s) => ({ name: s.name, points: clip(s.points, w0, w1) }));
  if (o.focus) active.sort((a, b) => (a.name === o.focus) - (b.name === o.focus));
  const svg = document.createElementNS(SVG, "svg"), id = `clip-${++chartSerial}`;
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`); svg.setAttribute("role", "img"); svg.setAttribute("aria-label", c.title);
  svg.dataset.xMin = w0; svg.dataset.xMax = w1; svg.dataset.yHi = yHi;
  svgAdd(svgAdd(svg, "clipPath", { id }), "rect", { x: x0, y: y0, width: x1 - x0, height: y1 - y0 });
  const plot = document.createElementNS(SVG, "g");
  plot.setAttribute("clip-path", `url(#${id})`);
  for (const b of o.bands || []) if (b.t_end > w0 && b.t_start < w1) svgAdd(plot, "rect", { x: sx(b.t_start), y: y0, width: Math.max(1, sx(b.t_end) - sx(b.t_start)), height: y1 - y0, fill: CAUSE[b.cause] || CAUSE.other, opacity: 0.12 });
  for (const v of ticks(yLo, yHi)) if (v >= yLo - 1e-9 && v <= yHi + 1e-9) {
    svgAdd(svg, "line", { x1: x0, x2: x1, y1: sy(v), y2: sy(v) }, "gridline");
    svgAdd(svg, "text", { x: x0 - 6, y: sy(v) + 4, "text-anchor": "end" }, "tick").textContent = fmt(v);
  }
  for (const t of ticks(w0, w1, 8)) if (t >= w0 - 1e-9 && t <= w1 + 1e-9) svgAdd(svg, "text", { x: Math.min(sx(t), x1 - 8), y: H - 8, "text-anchor": "middle" }, "tick").textContent = `${fmt(t)}${o.xName ? "" : "s"}`;
  if (o.xName) card.querySelector(".unit").textContent += ` · across: ${o.xName}`;
  svgAdd(svg, "line", { x1: x0, x2: x1, y1, y2: y1 }, "baseline");
  svg.append(plot);
  for (const m of o.marks || []) if (m.t >= w0 && m.t <= w1) {
    const g = svgAdd(plot, "g", {}, "traffic-mark");
    svgAdd(g, "line", { x1: sx(m.t), x2: sx(m.t), y1: y0, y2: y1 }); svgAdd(g, "text", { x: sx(m.t) + 3, y: y0 + 9 }).textContent = m.label;
  }
  for (const s of active) {
    let d = "", pen = false, dots = [];
    s.points.forEach(([t, v], i) => {
      if (v === null) { pen = false; return; }
      d += `${pen ? "L" : "M"}${sx(t).toFixed(1)},${sy(v).toFixed(1)}`;
      if (!pen && (i + 1 === s.points.length || s.points[i + 1][1] === null)) dots.push([t, v]);      // alone between gaps: no line would show
      pen = true;
    });
    const stroke = colorOf(o.names, s.name), opacity = o.focus && s.name !== o.focus ? 0.22 : 1;
    if (d) svgAdd(plot, "path", { d, stroke, opacity, "stroke-dasharray": dashOf(o.names, s.name) }, "serie-line");
    for (const [t, v] of dots) svgAdd(plot, "circle", { cx: sx(t), cy: sy(v), r: 1.6, fill: stroke, opacity });
  }
  if (!active.some((s) => s.points.length)) svgAdd(svg, "text", { x: (x0 + x1) / 2, y: (y0 + y1) / 2, "text-anchor": "middle" }, "tick").textContent = series.length ? "nothing in this window" : "not recorded in this run";
  const cross = svgAdd(svg, "line", { y1: y0, y2: y1 }, "crosshair"); cross.style.display = "none";
  svg.addEventListener("mousemove", (e) => {
    const p = point(svg, e);
    if (panning || p.x < x0 || p.x > x1) { cross.style.display = "none"; hideTip(); return; }
    cross.style.display = ""; cross.setAttribute("x1", p.x); cross.setAttribute("x2", p.x);
    const t = w0 + (p.x - x0) / (x1 - x0) * (w1 - w0);
    const rows = active.map((s) => ({ s, p: nearest(s.points, t, (w1 - w0) / 40) })).filter((x) => x.p).sort((a, b) => b.p[1] - a.p[1]);
    tip(e, [{ name: "", value: `${fmt(t)} s` }, ...rows.slice(0, 16).map((x) => ({ name: x.s.name, value: `${fmt(x.p[1])} ${o.xName ? "%" : c.unit}`, color: colorOf(o.names, x.s.name) })), ...(rows.length > 16 ? [{ name: `and ${rows.length - 16} more`, value: "" }] : [])]);
  });
  svg.addEventListener("mouseleave", () => { cross.style.display = "none"; hideTip(); });
  if (!o.fixed) attachZoom(svg, x0, x1, () => o.window, o.setWindow, o.reset); else svg.style.cursor = "default";
  card.append(svg);
  if (series.length > 1) {
    const box = node(`<div class="legend${o.toggle ? "" : " plain"}"></div>`);
    for (const s of series) {
      const i = node(`<${o.toggle ? "button type=button" : "span"} class="item${off.has(s.name) ? " off" : ""}"${o.toggle ? ` aria-pressed="${!off.has(s.name)}" title="click: ${off.has(s.name) ? "show" : "hide"} in this chart"` : ""}>${swatch(o.names, s.name)}${esc(s.name)}</${o.toggle ? "button" : "span"}>`);
      if (o.toggle) i.onclick = () => o.toggle(s.name);
      box.append(i);
    }
    card.append(box);
  }
  return card;
}
function nearest(points, t, far) {
  let best = null, bd = far;
  for (const p of points) { const d = Math.abs(p[0] - t); if (d <= bd && p[1] !== null) { bd = d; best = p; } }
  return best;
}
function tip(e, rows) {
  tooltip.hidden = false;
  tooltip.innerHTML = rows.map((r) => `<div class="tt-row"><span class="tt-name">${r.color ? `<span class="tt-swatch" style="background:${r.color}"></span>` : ""}${esc(r.name)}</span><span class="tt-val">${esc(r.value)}</span></div>`).join("");
  let x = e.clientX + 14, y = e.clientY + 14;
  if (x + tooltip.offsetWidth > innerWidth) x = e.clientX - tooltip.offsetWidth - 14;
  if (y + tooltip.offsetHeight > innerHeight) y = e.clientY - tooltip.offsetHeight - 14;
  tooltip.style.left = `${Math.max(0, x)}px`; tooltip.style.top = `${Math.max(0, y)}px`;
}
function hideTip() { tooltip.hidden = true; }

let panning = false;
function attachZoom(svg, x0, x1, getWindow, update, reset) {
  const area = () => { const r = svg.getBoundingClientRect(), k = r.width / svg.viewBox.baseVal.width; return { left: r.left + x0 * k, width: (x1 - x0) * k }; };
  svg.addEventListener("wheel", (e) => {
    if (e.ctrlKey || Math.abs(e.deltaX) > Math.abs(e.deltaY)) return;
    e.preventDefault();
    const a = area(), w = getWindow(), t = w.min + Math.max(0, Math.min(1, (e.clientX - a.left) / a.width)) * (w.max - w.min), f = e.deltaY < 0 ? 1 / 1.2 : 1.2;
    update(t - (t - w.min) * f, t + (w.max - t) * f);
  }, { passive: false });
  svg.addEventListener("pointerdown", (e) => {
    if (e.button || e.target.classList.contains("lane-label")) return;
    const start = e.clientX, w = { ...getWindow() }, width = area().width, end = w.max - w.min;
    const move = (m) => {
      if (Math.abs(m.clientX - start) > 2) panning = true;
      if (!panning) return;
      const from = Math.max(0, w.min - (m.clientX - start) / width * end);
      update(from, from + end, true);
    };
    const up = () => { removeEventListener("pointermove", move); removeEventListener("pointerup", up); removeEventListener("pointercancel", up); setTimeout(() => { panning = false; }, 0); };
    addEventListener("pointermove", move); addEventListener("pointerup", up); addEventListener("pointercancel", up);
  });
  svg.addEventListener("dblclick", (e) => { e.preventDefault(); reset(); });
}

// ── runs beside each other ──────────────────────────────────
async function openCompare(g, host) {
  const keys = [...selected];
  if (!keys.length) { host.replaceChildren(node(`<div class="panel"><h3>Compare runs</h3><p>Tick runs on the left.</p></div>`)); return; }
  const wanted = [...new Set(keys.map((k) => splitKey(k)[0]))], of = {};
  for (const c of wanted) if (campaigns.find((x) => x.campaign === c)?.evaluated) of[c] = await getResults(c);
  if (g !== generation) return;
  const methods = [...new Set(Object.values(of).flatMap((d) => d.methods))];
  const rows = keys.map((k) => {
    const [c, run] = splitKey(k), r = findRun(c, run), d = of[c];
    const det = d?.detector_runs.find((x) => x.run_id === run && x.start === "network");
    const exact = (m, links) => d?.grouping_runs.find((x) => x.run_id === run && x.method === m && x.links === links)?.exact;
    const show = (m) => ["one", "several"].filter((l) => has(exact(m, l))).map((l) => (l === "one" ? pct(exact(m, l)) : `<span class="iv">${pct(exact(m, l))} several links</span>`)).join("") || "–";
    return `<tr class="jump" data-i="${keys.indexOf(k)}"><td class="rid-cell">${esc(run)}<span class="iv">${esc(c)}</span></td><td class="l">${healthBadge(r)}</td><td class="l">${esc(r.cc)}</td><td class="l">${esc(r.queue)}</td><td>${det ? det.congestions : "–"}</td><td>${
      det ? num(det.congested_s, 0) : "–"}</td><td>${det?.congestions ? pct(det.found / det.congestions) : "–"}</td><td>${det?.congestions ? pct(det.chance / det.congestions) : "–"}</td><td>${det?.clear_s ? num(det.false_alarms / det.clear_s * 3600, 0) : "–"}</td>${methods.map((m) => `<td>${show(m)}</td>`).join("")}</tr>`;
  });
  const root = node(`<div><section class="panel"><h3>Compare runs</h3><p class="muted">Network congestions, the detector and the share of time each method's groups are exactly right. Single runs: a difference between two of them can be chance.</p>${
    table(`<th>Run</th><th class="l">Status</th><th class="l">Controller</th><th class="l">Queue</th><th>Congestions</th><th>Congested s</th><th>Found</th><th>By chance</th><th>False / clear hour</th>${methods.map((m) => `<th>${esc(methodName(m))}</th>`).join("")}`, rows.join(""))}</section></div>`);
  jump(root, keys.map((k) => ["run", ...splitKey(k)]));
  host.replaceChildren(root);
  onResize = null; pair = null;
  if (keys.length < 2) { root.append(node(`<p class="empty-state">Tick a second run to put their charts beside each other.</p>`)); return; }
  await openPair(root, keys, g);
}
async function openPair(root, keys, g) {
  const box = node(`<section class="panel"><h3>Charts beside each other</h3><p class="muted">The same time window and the same scale on both sides.</p><div class="controls">${[0, 1].map((i) =>
    `<label>${i ? "Right" : "Left"}<select id="pair-${i}">${keys.map((k) => `<option>${esc(k)}</option>`).join("")}</select></label>`).join("")}<button class="btn" type="button" id="pair-reset">Full recording</button></div>
    <details><summary>Choose charts</summary><div id="metric-toggles"></div></details><div class="pair" id="pair-charts"></div></section>`);
  root.append(box);
  const p = pair = { keys: [keys[0], keys[1]], infos: [], series: [{}, {}], window: null, end: 1, serial: 0 };
  let timer = 0, waiting = 0;
  const fetchPair = async () => {
    const n = ++p.serial, wanted = p.infos[0].charts.map((c) => c.key).filter((k) => enabledCharts.has(k));
    if (!wanted.length) return draw();
    try {
      const got = await Promise.all(p.infos.map((i) => api("/api/charts", { campaign: i.campaign, run: i.run, keys: wanted.join(","), from: p.window.min, to: p.window.max })));
      if (n !== p.serial || p !== pair) return;
      got.forEach((x, i) => Object.assign(p.series[i], x));
      draw();
    } catch (e) { if (p === pair) showError(el("pair-charts"), e); }
  };
  const setPair = (a, b) => { p.window = clampWindow(a, b, p.end); if (!waiting) waiting = requestAnimationFrame(() => { waiting = 0; draw(); }); clearTimeout(timer); timer = setTimeout(fetchPair, 120); };
  const draw = () => {
    const host = el("pair-charts");
    if (p !== pair || !host) return;
    hideTip();
    const width = Math.max(280, (innerWidth <= 760 ? host.clientWidth : (host.clientWidth - 16) / 2) - 34), cells = p.infos.map((i) => node(`<h4>${esc(i.run)} <span class="muted">${esc(i.campaign)}</span></h4>`));
    for (const c of p.infos[0].charts) if (enabledCharts.has(c.key) && p.series.every((s) => s[c.key])) {
      const [a, b] = p.series.map((s) => yRange(s[c.key], hidden(c.key), p.window)), range = [Math.min(a[0], b[0]), Math.max(a[1], b[1]) * 1.04];
      const names = [...new Set(p.infos.flatMap((i, n) => runNames(i, c.per) || p.series[n][c.key].map((s) => s.name)))];
      p.infos.forEach((i, n) => cells.push(chartCard(c, p.series[n][c.key], { width, window: p.window, range, names, off: hidden(c.key), marks: i.plan.map((e) => ({ t: e.start_s, label: e.event })),
        toggle: (s) => { flip(hidden(c.key), s); draw(); }, setWindow: setPair, reset: () => setPair(0, p.end) })));
    }
    host.replaceChildren(...cells);
  };
  const load = async () => {
    const n = ++p.serial;
    try {
      const infos = await Promise.all(p.keys.map((k) => { const [campaign, run] = splitKey(k); return api("/api/run", { campaign, run }); }));
      if (n !== p.serial || p !== pair || g !== generation) return;
      const empty = infos.find((i) => !i.charts.length);
      if (empty) throw new Error(`${empty.run} has no recording`);
      p.infos = infos; p.series = [{}, {}]; p.end = Math.max(...infos.map((i) => i.end)); p.window = { min: 0, max: p.end };
      renderToggles(box.querySelector("#metric-toggles"), infos[0].charts, fetchPair);
      onResize = draw;
      await fetchPair();
    } catch (e) { if (p === pair) showError(el("pair-charts"), e); }
  };
  [0, 1].forEach((i) => { const s = box.querySelector(`#pair-${i}`); s.selectedIndex = i; s.onchange = () => { p.keys[i] = s.value; load(); }; });
  box.querySelector("#pair-reset").onclick = () => setPair(0, p.end);
  await load();
}

// ── start ───────────────────────────────────────────────────
for (const id of ["f-search", "f-cc", "f-queue", "f-status"]) el(id).addEventListener("input", renderRuns);
el("run-filters").addEventListener("submit", (e) => e.preventDefault());
el("filter-reset").onclick = () => { el("run-filters").reset(); renderRuns(); };
el("refresh").onclick = async () => { shown = null; if (await loadCampaigns()) openRoute(); };
el("view-results").onclick = () => go("results", route.campaign || lastCampaign);
el("view-run").onclick = () => { if (lastRun && route.view !== "run") go("run", ...lastRun); };
el("view-compare").onclick = () => go("compare");
el("clear-selection").onclick = () => select([...selected], false);
addEventListener("hashchange", openRoute);
let resizeTimer = 0;
addEventListener("resize", () => { clearTimeout(resizeTimer); resizeTimer = setTimeout(() => onResize?.(), 100); });
loadCampaigns().then((ok) => { if (ok) openRoute(); });
api("/api/score").then((x) => { scoring = x; drawScoring(); if (x.state === "running") watchScoring(); }).catch(() => {});
