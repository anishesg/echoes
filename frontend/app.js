// =============================================================
// ECHOES — scientific futures cartography
// =============================================================

const API = (window.ECHOES_API || "/api").replace(/\/$/, "");

// ---------- state ----------
const state = {
  question: "",
  nodes: [],
  links: [],
  simulation: null,
  nextId: 0,
  loading: false,
  selectedId: null,
};

// ---------- elements ----------
const el = (id) => document.getElementById(id);
const form = el("query-form");
const input = el("query");
const submitBtn = el("submit");
const btnSpin = submitBtn.querySelector(".btn-spin");
const btnLabel = submitBtn.querySelector(".btn-label");
const btnArrow = submitBtn.querySelector(".btn-arrow");

const intro = el("intro");
const vizWrap = el("viz-wrap");
const statusCell = el("status-cell");
const statusText = el("status-text");
const resetBtn = el("reset-btn");

const inspectorEmpty = el("inspector-empty");
const inspectorCard = el("inspector-card");
const closeDetail = el("close-detail");
const branchBtn = el("branch-btn");
const tooltip = el("tooltip");
const toast = el("toast");

const coordN = el("c-n");
const coordE = el("c-e");
const coordD = el("c-d");

// ---------- events ----------
form.addEventListener("submit", (e) => { e.preventDefault(); ask(input.value.trim()); });
document.querySelectorAll(".sample").forEach((b) => {
  b.addEventListener("click", () => { input.value = b.textContent; ask(b.textContent); });
});
resetBtn.addEventListener("click", resetAll);
closeDetail.addEventListener("click", () => { showInspectorEmpty(); clearSelection(); });
branchBtn.addEventListener("click", () => {
  const n = state._selected; if (!n) return;
  branchFrom(n);
});

function resetAll() {
  state.nodes = []; state.links = []; state.nextId = 0; state.selectedId = null; state._selected = null;
  if (state.simulation) { state.simulation.stop(); state.simulation = null; }
  const svg = d3.select("#graph"); svg.selectAll("*").remove();
  vizWrap.hidden = true;
  intro.hidden = false;
  showInspectorEmpty();
  setStatus("idle", "");
  input.value = "";
  input.focus();
  window.scrollTo({ top: 0, behavior: "smooth" });
}

// ---------- network ----------
async function callAPI(payload) {
  const res = await fetch(API, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    const t = await res.text();
    throw new Error(`API ${res.status}: ${t.slice(0, 300)}`);
  }
  return res.json();
}

// ---------- ask / branch ----------
async function ask(q) {
  if (!q || state.loading) return;
  intro.hidden = true;
  vizWrap.hidden = false;
  resetBtn.hidden = true;

  state.question = q;
  state.nodes = []; state.links = []; state.nextId = 0;
  state.selectedId = null; state._selected = null;
  if (state.simulation) { state.simulation.stop(); state.simulation = null; }
  d3.select("#graph").selectAll("*").remove();
  updateCoords();
  showInspectorEmpty();
  el("vh-question").textContent = q;

  startLoadingSequence();
  try {
    const data = await callAPI({ question: q, n: 30 });
    ingest(data, null);
    setStatus("ok", `${state.nodes.length} echoes mapped`);
    resetBtn.hidden = false;
  } catch (e) {
    setStatus("err", "error: " + e.message);
    showToast(e.message);
  } finally {
    stopLoading();
  }
}

async function branchFrom(parentNode) {
  if (state.loading) return;
  showInspectorEmpty();
  startLoadingSequence(`branching from "${parentNode.title}"`);
  try {
    const data = await callAPI({
      question: state.question,
      parent: {
        title: parentNode.title,
        description: parentNode.description,
        horizon_years: parentNode.horizon_years,
      },
      n: 6,
    });
    ingest(data, parentNode);
    setStatus("ok", `branched · ${state.nodes.length} echoes total`);
  } catch (e) {
    setStatus("err", e.message);
    showToast(e.message);
  } finally {
    stopLoading();
  }
}

// ---------- loading UX ----------
let loadingInterval = null;
function startLoadingSequence(override) {
  state.loading = true;
  submitBtn.disabled = true;
  btnSpin.hidden = false;
  btnArrow.style.opacity = "0";
  btnLabel.textContent = "…";

  const phases = override ? [override] : [
    "querying Command R+ · generating 30 scenarios",
    "querying Embed v4 · computing 256-d vectors",
    "querying Rerank · scoring relevance",
    "projecting semantic plane",
  ];
  let i = 0;
  setStatus("loading", phases[0]);
  clearInterval(loadingInterval);
  loadingInterval = setInterval(() => {
    i = Math.min(i + 1, phases.length - 1);
    setStatus("loading", phases[i]);
  }, 6500);
}
function stopLoading() {
  state.loading = false;
  submitBtn.disabled = false;
  btnSpin.hidden = true;
  btnArrow.style.opacity = "1";
  btnLabel.textContent = "run";
  clearInterval(loadingInterval);
}
function setStatus(kind, msg) {
  statusCell.classList.remove("loading", "ok", "err");
  if (kind) statusCell.classList.add(kind);
  statusText.textContent = msg || (kind === "idle" ? "idle" : "");
}
function showToast(msg) {
  toast.textContent = msg;
  toast.hidden = false;
  clearTimeout(showToast._t);
  showToast._t = setTimeout(() => { toast.hidden = true; }, 4500);
}

// ---------- ingest ----------
function ingest(data, parentNode) {
  const { scenarios, embeddings, edges } = data;
  const startId = state.nextId;
  const depth = parentNode ? parentNode.depth + 1 : 0;

  scenarios.forEach((s, i) => {
    const n = {
      id: state.nextId++,
      ...s,
      embedding: embeddings && embeddings[i] || null,
      parentId: parentNode ? parentNode.id : null,
      depth,
    };
    state.nodes.push(n);
  });

  (edges || []).forEach((e) => {
    state.links.push({
      source: startId + e.source,
      target: startId + e.target,
      weight: e.weight,
      kind: "sim",
    });
  });

  if (parentNode) {
    scenarios.forEach((_, i) => {
      state.links.push({
        source: parentNode.id,
        target: startId + i,
        weight: 0.9,
        kind: "branch",
      });
    });
  }

  updateCoords();
  render();
}

function updateCoords() {
  coordN.textContent = state.nodes.length;
  coordE.textContent = state.links.length;
  coordD.textContent = state.nodes.reduce((m, n) => Math.max(m, n.depth), 0);
}

// =============================================================
// D3 rendering
// =============================================================
const svg = d3.select("#graph");
let gRoot = null, gLinks = null, gNodes = null, gLabels = null, zoom = null;

function initSvg() {
  svg.selectAll("*").remove();
  const defs = svg.append("defs");

  // subtle node glow filter
  const f = defs.append("filter").attr("id", "soft").attr("x", "-60%").attr("y", "-60%").attr("width", "220%").attr("height", "220%");
  f.append("feGaussianBlur").attr("stdDeviation", 2.2).attr("result", "b");
  const m = f.append("feMerge");
  m.append("feMergeNode").attr("in", "b");
  m.append("feMergeNode").attr("in", "SourceGraphic");

  gRoot = svg.append("g");
  gLinks = gRoot.append("g").attr("class", "links");
  gNodes = gRoot.append("g").attr("class", "nodes");
  gLabels = gRoot.append("g").attr("class", "labels");

  zoom = d3.zoom()
    .scaleExtent([0.4, 4])
    .on("zoom", (e) => gRoot.attr("transform", e.transform));
  svg.call(zoom).on("dblclick.zoom", null);
  svg.on("click", () => { showInspectorEmpty(); clearSelection(); });
}

// optimism 1..10 → muted red → amber → mint green
function optimismColor(o) {
  const t = Math.max(0, Math.min(1, (o - 1) / 9));
  return d3.scaleLinear()
    .domain([0, 0.5, 1])
    .range(["#d0593e", "#bfa36b", "#7ec895"])
    .interpolate(d3.interpolateLab)(t);
}

function nodeRadius(d) {
  const base = 4;
  return base + (Math.max(1, Math.min(10, d.likelihood)) / 10) * 18;
}

function render() {
  if (!gRoot) initSvg();
  const w = svg.node().clientWidth;
  const h = svg.node().clientHeight;

  // ----- LINKS -----
  const linkSel = gLinks.selectAll("line.link").data(state.links, (d) => {
    const s = typeof d.source === "object" ? d.source.id : d.source;
    const t = typeof d.target === "object" ? d.target.id : d.target;
    return `${s}-${t}-${d.kind}`;
  });
  linkSel.exit().remove();
  const linkEnter = linkSel.enter().append("line")
    .attr("class", "link")
    .attr("stroke", (d) => d.kind === "branch" ? "#ff6a1f" : "#2f2f38")
    .attr("stroke-opacity", (d) => d.kind === "branch" ? 0.55 : Math.max(0.08, Math.pow(d.weight, 2) * 0.5))
    .attr("stroke-width", (d) => d.kind === "branch" ? 1 : Math.max(0.3, d.weight * 0.9))
    .attr("stroke-dasharray", (d) => d.kind === "branch" ? "2 3" : null);
  const allLinks = linkEnter.merge(linkSel);

  // ----- NODES -----
  const nodeSel = gNodes.selectAll("g.node").data(state.nodes, (d) => d.id);
  nodeSel.exit().remove();
  const nodeEnter = nodeSel.enter().append("g")
    .attr("class", "node")
    .call(drag())
    .on("mouseenter", (ev, d) => showTooltip(ev, d))
    .on("mousemove", moveTooltip)
    .on("mouseleave", hideTooltip)
    .on("click", (ev, d) => { ev.stopPropagation(); selectNode(d); });

  // outer relevance halo (only if relevant)
  nodeEnter.append("circle")
    .attr("class", "halo")
    .attr("r", (d) => nodeRadius(d) + 5)
    .attr("fill", "none")
    .attr("stroke", "#e8e7e0")
    .attr("stroke-opacity", (d) => Math.pow(d.relevance || 0, 1.2) * 0.6)
    .attr("stroke-width", 0.6)
    .attr("filter", (d) => (d.relevance || 0) > 0.25 ? "url(#soft)" : null);

  // core fill (optimism color)
  nodeEnter.append("circle")
    .attr("class", "core-fill")
    .attr("r", (d) => nodeRadius(d))
    .attr("fill", (d) => optimismColor(d.optimism))
    .attr("fill-opacity", 0.85)
    .attr("stroke", "none");

  // crisp outline ring — the "instrument" look
  nodeEnter.append("circle")
    .attr("class", "core-ring")
    .attr("r", (d) => nodeRadius(d))
    .attr("fill", "none")
    .attr("stroke", "#0b0b0d")
    .attr("stroke-width", 1)
    .attr("stroke-opacity", 0.9);

  // depth indicator: dashed outer ring for branched nodes
  nodeEnter.filter((d) => d.depth > 0).append("circle")
    .attr("class", "branch-ring")
    .attr("r", (d) => nodeRadius(d) + 3)
    .attr("fill", "none")
    .attr("stroke", "#ff6a1f")
    .attr("stroke-width", 0.7)
    .attr("stroke-dasharray", "1.5 2.5")
    .attr("stroke-opacity", 0.7);

  const allNodes = nodeEnter.merge(nodeSel);

  // ----- LABELS (only for high-relevance or depth>0) -----
  const labelData = state.nodes.filter((n) => (n.relevance || 0) > 0.35 || n.depth > 0);
  const labSel = gLabels.selectAll("text.lab").data(labelData, (d) => d.id);
  labSel.exit().remove();
  const labEnter = labSel.enter().append("text")
    .attr("class", "lab")
    .attr("font-family", "IBM Plex Mono, monospace")
    .attr("font-size", 10)
    .attr("fill", "#cfcdc3")
    .attr("stroke", "#0b0b0d")
    .attr("stroke-width", 3)
    .attr("paint-order", "stroke")
    .attr("text-anchor", "start")
    .attr("dx", 10)
    .attr("dy", 4)
    .style("pointer-events", "none")
    .text((d) => truncate(d.title, 38));
  const allLabels = labEnter.merge(labSel);
  allLabels.text((d) => truncate(d.title, 38));

  // ----- simulation -----
  if (!state.simulation) {
    state.simulation = d3.forceSimulation()
      .alphaDecay(0.015)
      .velocityDecay(0.38)
      .force("charge", d3.forceManyBody().strength(-200))
      .force("center", d3.forceCenter(w / 2, h / 2))
      .force("collide", d3.forceCollide((d) => nodeRadius(d) + 10))
      .force("link", d3.forceLink().id((d) => d.id)
        .distance((l) => 70 + (1 - l.weight) * 220)
        .strength((l) => l.kind === "branch" ? 0.9 : Math.pow(l.weight, 2) * 0.55))
      .on("tick", () => {
        allLinks
          .attr("x1", (d) => d.source.x).attr("y1", (d) => d.source.y)
          .attr("x2", (d) => d.target.x).attr("y2", (d) => d.target.y);
        allNodes.attr("transform", (d) => `translate(${d.x},${d.y})`);
        allLabels.attr("x", (d) => d.x).attr("y", (d) => d.y);
      });
  }
  state.simulation.nodes(state.nodes);
  state.simulation.force("link").links(state.links);
  state.simulation.force("center", d3.forceCenter(w / 2, h / 2));
  state.simulation.alpha(0.85).restart();
}

function drag() {
  return d3.drag()
    .on("start", (e, d) => { if (!e.active) state.simulation.alphaTarget(0.25).restart(); d.fx = d.x; d.fy = d.y; })
    .on("drag", (e, d) => { d.fx = e.x; d.fy = e.y; })
    .on("end", (e, d) => { if (!e.active) state.simulation.alphaTarget(0); d.fx = null; d.fy = null; });
}

// =============================================================
// Interaction
// =============================================================
function showTooltip(ev, d) {
  tooltip.hidden = false;
  tooltip.innerHTML = `
    <div class="t-title">${escape(d.title)}</div>
    <div class="t-meta">
      <b>${escape(d.tag || "scenario")}</b> &nbsp; opt ${d.optimism.toFixed(0)}/10 &nbsp; lik ${d.likelihood.toFixed(0)}/10 &nbsp; ${d.horizon_years}y
    </div>
  `;
  moveTooltip(ev);
}
function moveTooltip(ev) {
  tooltip.style.left = ev.clientX + "px";
  tooltip.style.top = ev.clientY + "px";
}
function hideTooltip() { tooltip.hidden = true; }

function showInspectorEmpty() {
  inspectorEmpty.hidden = false;
  inspectorCard.hidden = true;
}
function showInspectorCard() {
  inspectorEmpty.hidden = true;
  inspectorCard.hidden = false;
}

function selectNode(d) {
  state._selected = d;
  state.selectedId = d.id;
  el("d-tag").textContent = d.tag || "scenario";
  el("d-title").textContent = d.title;
  el("d-desc").textContent = d.description;

  el("d-opt").style.width = `${(d.optimism / 10) * 100}%`;
  el("d-opt-n").textContent = `${d.optimism.toFixed(0)} / 10`;

  el("d-lik").style.width = `${(d.likelihood / 10) * 100}%`;
  el("d-lik-n").textContent = `${d.likelihood.toFixed(0)} / 10`;

  const rel = Math.max(0.02, (d.relevance || 0));
  el("d-rel").style.width = `${rel * 100}%`;
  el("d-rel-n").textContent = rel.toFixed(2);

  el("d-horizon").textContent = `${d.horizon_years} year${d.horizon_years == 1 ? "" : "s"}`;
  el("d-actors").textContent = (d.key_actors || []).length ? d.key_actors.join(" · ") : "—";
  el("d-depth").textContent = d.depth === 0 ? "primary" : `branch · depth ${d.depth}`;

  showInspectorCard();

  // highlight selected
  gNodes.selectAll("circle.core-ring")
    .attr("stroke", (n) => n.id === d.id ? "#ff6a1f" : "#0b0b0d")
    .attr("stroke-width", (n) => n.id === d.id ? 1.8 : 1);
}
function clearSelection() {
  state.selectedId = null; state._selected = null;
  if (gNodes) gNodes.selectAll("circle.core-ring").attr("stroke", "#0b0b0d").attr("stroke-width", 1);
}

function escape(s) {
  return String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", "\"": "&quot;" }[c]));
}
function truncate(s, n) {
  if (!s) return "";
  return s.length > n ? s.slice(0, n - 1) + "…" : s;
}

// ---------- resize ----------
window.addEventListener("resize", () => {
  if (!state.simulation) return;
  const w = svg.node().clientWidth;
  const h = svg.node().clientHeight;
  state.simulation.force("center", d3.forceCenter(w / 2, h / 2)).alpha(0.25).restart();
});
