import { $, $$, esc, renderSingle, renderOpord, renderError, renderLoading, historyTable, renderDetail, renderEval, renderImprove } from "./render.js";

const BACKEND_LABELS = { gold: "gold (replay gold JSON)", ollama: "ollama (local)", groq: "groq", openrouter: "openrouter" };
const state = { status: null, samples: [], expected: null, opordSource: "example", opordMode: "grounded", file: null, history: null };

const store = {
  get(key, fallback) { try { return JSON.parse(localStorage.getItem(key)) ?? fallback; } catch { return fallback; } },
  set(key, value) { try { localStorage.setItem(key, JSON.stringify(value)); } catch { /* storage unavailable */ } },
};

const SEL_PARA = (id) => '.para[data-block="' + CSS.escape(id) + '"]';
const SEL_CELLS = (id) => 'td.is-cell[data-block="' + CSS.escape(id) + '"]';
const SEL_FIELD = (key) => '.pfield[data-cell="' + CSS.escape(key) + '"]';

async function api(path, body) {
  const init = body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
  const res = await fetch(path, init);
  let data;
  try { data = await res.json(); } catch { throw new Error(`Server returned ${res.status} ${res.statusText}`); }
  if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
  return data;
}

function toast(message) {
  const el = $("#toast");
  el.textContent = message;
  el.classList.add("show");
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => el.classList.remove("show"), 2200);
}

// ── Backend / model picker ─────────────────────────────────
const llm = () => ({ backend: $("#backend").value, model: $("#model").disabled ? "" : $("#model").value.trim() });

function fillBackend() {
  const { backends, backend } = state.status;
  const saved = store.get("settings", {});
  $("#backend").innerHTML = backends.map((b) => `<option value="${b}">${BACKEND_LABELS[b] || b}</option>`).join("");
  $("#backend").value = backends.includes(saved.backend) ? saved.backend : backend;
  syncModel();
}

function syncModel() {
  const b = $("#backend").value;
  const models = store.get("settings", {}).models || {};
  const input = $("#model");
  input.disabled = b === "gold";
  input.value = b === "gold" ? "" : models[b] || state.status.models[b] || "";
  input.placeholder = b === "gold" ? "not used" : state.status.models[b] || "";
  updateNotes();
}

function saveSettings() {
  const s = store.get("settings", {});
  s.backend = $("#backend").value;
  s.models = { ...(s.models || {}), ...(llm().model ? { [s.backend]: llm().model } : {}) };
  store.set("settings", s);
}

function readiness(backend) {
  const st = state.status;
  if ((backend === "openrouter" || backend === "groq") && !st.keys[backend]) return `${backend.toUpperCase()}_API_KEY is not set. Paste it into .env, save, then reload this page.`;
  if (backend === "ollama" && !st.ollama_up) return `Ollama isn't running at ${st.ollama_host}. Start it with "ollama serve", or pick another backend.`;
  return "";
}

function updateNotes() {
  const b = $("#backend").value;
  const single = b === "gold" ? "gold can't run single commands. Pick an LLM backend." : readiness(b);
  const opord = b === "gold" ? "" : readiness(b);
  for (const [id, msg] of [["#single-note", single], ["#opord-note", opord]]) {
    $(id).textContent = msg;
    $(id).classList.toggle("is-warn", Boolean(msg));
  }
}

function renderChips() {
  const st = state.status;
  const chip = (text, kind) => `<span class="chip ${kind}">${esc(text)}</span>`;
  $("#status-chips").innerHTML = [
    chip(`OpenRouter key ${st.keys.openrouter ? "set" : "missing"}`, st.keys.openrouter ? "ok" : "bad"),
    chip(`Groq key ${st.keys.groq ? "set" : "missing"}`, st.keys.groq ? "ok" : "bad"),
    chip(`Ollama ${st.ollama_up ? "up" : "down"}`, st.ollama_up ? "ok" : "bad"),
    chip(`Single-cmd DB: ${st.single_db === "postgres" ? "PostgreSQL" : "SQLite"}`, "info"),
  ].join("");
}

// ── Inputs ─────────────────────────────────────────────────
function fillSamples() {
  const groups = {};
  state.samples.forEach((s, i) => (groups[s.type] ||= []).push(`<option value="${i}">${esc(s.command.slice(0, 110))}</option>`));
  $("#sample-select").innerHTML = `<option value="">Pick one of ${state.samples.length} labelled commands…</option>` +
    Object.entries(groups).map(([type, opts]) => `<optgroup label="${esc(type)} (${opts.length})">${opts.join("")}</optgroup>`).join("");
}

function fillExamples() {
  $("#example-select").innerHTML = state.status.examples
    .map((e) => `<option value="${esc(e.id)}">${esc(e.id)}${e.has_gold ? "  · has gold JSON" : ""}</option>`).join("");
}

function setFile(file) {
  if (!file) return;
  if (!/\.(docx|txt)$/i.test(file.name)) return toast("Choose a .docx or .txt file");
  state.file = file;
  $("#file-label").innerHTML = `<b>${esc(file.name)}</b> · ${(file.size / 1024).toFixed(1)} KB<br><span class="muted">click to change</span>`;
}

const toBase64 = (file) => new Promise((resolve, reject) => {
  const reader = new FileReader();
  reader.onload = () => resolve(String(reader.result).split(",")[1] || "");
  reader.onerror = () => reject(new Error("Could not read the file"));
  reader.readAsDataURL(file);
});

// ── Runs ───────────────────────────────────────────────────
async function withBusy(button, out, label, fn) {
  if (button.disabled) return;
  const original = button.innerHTML;
  const t0 = performance.now();
  const tick = () => { button.innerHTML = `<span class="spinner"></span> ${Math.round((performance.now() - t0) / 1000)}s`; };
  button.disabled = true;
  tick();
  const timer = setInterval(tick, 500);
  out.innerHTML = renderLoading(label);
  try {
    await fn();
  } catch (e) {
    out.innerHTML = renderError(e.message);
  } finally {
    clearInterval(timer);
    button.disabled = false;
    button.innerHTML = original;
    state.history = null;
  }
}

async function runSingle() {
  const text = $("#single-text").value.trim();
  if (!text) return toast("Enter a command first");
  saveSettings();
  const out = $("#single-result");
  await withBusy($("#single-run"), out, "Classifying and extracting…", async () => {
    out.innerHTML = renderSingle(await api("/api/single", { text, ...llm() }), state.expected);
  });
}

async function runOpord() {
  const body = { source: state.opordSource, mode: state.opordMode, ...llm() };
  if (body.source === "example") body.example_id = $("#example-select").value;
  if (body.source === "text") {
    body.text = $("#opord-text").value.trim();
    body.doc_id = $("#opord-docid").value.trim();
    if (!body.text) return toast("Paste OPORD text first");
  }
  if (body.source === "file") {
    if (!state.file) return toast("Choose a .docx or .txt file first");
    body.filename = state.file.name;
    body.content_b64 = await toBase64(state.file);
  }
  saveSettings();
  const out = $("#opord-result");
  await withBusy($("#opord-run"), out, "Retrieving RAG context and converting…", async () => {
    // The conversion runs server-side on its own thread and we poll for it. A local model can
    // take many minutes on a long order, and a single request held open that long gets cut by
    // the browser long before the server is done — the work completed, the answer never arrived.
    const { job_id } = await api("/api/opord", body);
    for (;;) {
      await new Promise((r) => setTimeout(r, 2000));
      const s = await api(`/api/job?id=${encodeURIComponent(job_id)}`);
      if (s.state === "done") { out.innerHTML = renderOpord(s.result); return; }
      if (s.state === "error") throw new Error(s.error || "The conversion failed.");
    }
  });
}

async function loadHistory() {
  try {
    state.history = await api("/api/history?limit=50");
  } catch (e) {
    return toast(`History failed: ${e.message}`);
  }
  const h = state.history;
  $("#history-single").innerHTML = historyTable("single", h.single_commands);
  $("#history-opord").innerHTML = historyTable("opord", h.opord_runs);
  $("#history-db").textContent = h.single_db === "postgres" ? "· single commands are saved to PostgreSQL; this table shows local SQLite rows only" : "· opord2json.db";
}

async function loadEvals() {
  try {
    const { runs } = await api("/api/evals");
    state.evalLoaded = true;
    $("#eval-run").innerHTML = runs
      .map((r) => `<option value="${esc(r.run)}">${esc(r.run)} · ${r.n} commands · ${r.field_accuracy}%</option>`).join("");
    if (!runs.length) {
      $("#eval-body").innerHTML = `<div class="empty">No evaluation runs yet. Run <code>scripts/eval_single_commands.py</code>.</div>`;
    } else {
      $("#eval-body").innerHTML = renderLoading("Scoring the run…");
      await loadEval(runs[0].run);
    }
    loadImprove();
  } catch (e) {
    $("#eval-body").innerHTML = renderError(e.message);
  }
}

async function loadEval(run) {
  try {
    const data = await api(`/api/eval?run=${encodeURIComponent(run)}`);
    $("#eval-meta").textContent = `· ${data.summary.n} commands`;
    $("#eval-body").innerHTML = renderEval(data);
  } catch (e) {
    $("#eval-body").innerHTML = renderError(e.message);
  }
}

async function loadImprove() {
  try {
    const data = await api("/api/improve");
    $("#improve-meta").textContent = data.hints.version ? `· champion v${data.hints.version}` : "· nothing accepted yet";
    $("#improve-body").innerHTML = renderImprove(data);
  } catch (e) {
    $("#improve-body").innerHTML = renderError(e.message);
  }
}

// ── Wiring ─────────────────────────────────────────────────
function showTab(name) {
  $$(".tab").forEach((t) => {
    t.classList.toggle("is-active", t.dataset.tab === name);
    t.setAttribute("aria-selected", t.dataset.tab === name);
  });
  $$(".panel").forEach((p) => { p.hidden = p.id !== `panel-${name}`; });
  store.set("tab", name);
  if (name === "history" && !state.history) loadHistory();
  if (name === "eval" && !state.evalLoaded) loadEvals();
}

function wire() {
  $$(".shortcut").forEach((k) => { k.textContent = /Mac|iPhone|iPad/.test(navigator.platform) ? "⌘↵" : "Ctrl ↵"; });
  $$(".tab").forEach((t) => t.addEventListener("click", () => showTab(t.dataset.tab)));
  $("#backend").addEventListener("change", () => { syncModel(); saveSettings(); });
  $("#model").addEventListener("change", saveSettings);
  $("#single-run").addEventListener("click", runSingle);
  $("#opord-run").addEventListener("click", runOpord);
  $("#history-refresh").addEventListener("click", loadHistory);
  $("#eval-refresh").addEventListener("click", loadEvals);
  $("#eval-run").addEventListener("change", (e) => loadEval(e.target.value));
  $("#detail-close").addEventListener("click", () => $("#detail").close());

  $("#sample-select").addEventListener("change", (e) => {
    const s = state.samples[e.target.value];
    state.expected = s ? s.type : null;
    if (s) $("#single-text").value = s.command;
  });
  $("#single-text").addEventListener("input", () => { state.expected = null; $("#sample-select").value = ""; });

  // Measured over the gold-scored orders on the local 4B model, with the content-aligned scorer
  // in scripts/eval_aligned.py; see results/strategy_comparison/report.md. Staged still wins
  // outright on the small orders, so it stays the default.
  const MODE_HINTS = {
    single: "One request for the whole document. Measured: tasks 70%, units 58%. Slowest in the sweep and weakest on structure — kept for comparison.",
    staged: "A deterministic sectioner, then three model passes — situation/mission, execution, support — merged onto the full schema. Measured: tasks 99%, units 100% on all three orders, ~366s. The recommended strategy.",
    units: "A roster pass, then one agent per unit. Fastest at ~152s and strong on units (89%), but weaker on tasks (72%) and extracts no mission. A quick structural pass, not a replacement for staged.",
    hybrid: "Staged first, then per-unit agents only if the roster names units staged missed. Built for large orders, where staged finds 4 of 10 units and the per-unit pass finds all 10. On a small order it returns staged untouched, so it costs ~556s to equal it — use it when the order has a big order of battle.",
    tables: "The v2 DB-from-Op-Order schema: ten flat tables, one model call each, every pass given the whole order and one table definition. Validated against the v2 attribute types and the codes the specification lists \u2014 not against the v1 battalion schema. Measured on five gold orders: mean F1 80.7%, field accuracy 48.0%.",
    per_unit: "A roster pass lists the units from the order's headings, then one agent reads each unit's own paragraphs and nothing else \u2014 the per-unit strategy of the v1 comparison, over the ten tables. It scales with the order of battle rather than the length of the order, and it cannot see what a single unit's paragraphs do not say: MetaData, SitInfo, PhaseInfo and OwnSitInfo stay empty. Measured on OO33: F1 44.0%, 57s.",
    hybrid: "Runs grounded in full, takes an independent roster, and compares. If grounded produced no row for a unit the roster names, one agent is sent for that unit alone and merged in \u2014 grounded's record is authoritative and never overwritten. The gate is the cost control: on an order grounded already covers, the agents are never paid for. Measured on OO33: F1 100%, 97s, roster 9 units, supplement did not run.",
    grounded: "Segments the order into paragraphs with their heading path, routes each to the tables its position can feed, asks the model only for the free text over that paragraph alone, then keeps a value only if the paragraph it cites actually supports it. Returns the paragraph\u2192cell mapping as well as the record. Measured on OO33: F1 100%, field accuracy 100% on all ten tables, 0 errors, ~86s.",
  };
  $$("#opord-mode button").forEach((b) => b.addEventListener("click", () => {
    state.opordMode = b.dataset.mode;
    $$("#opord-mode button").forEach((x) => x.classList.toggle("is-active", x === b));
    $("#opord-mode-hint").textContent = MODE_HINTS[state.opordMode] || "";
    saveSettings();
  }));

  $$("#opord-source button").forEach((b) => b.addEventListener("click", () => {
    state.opordSource = b.dataset.source;
    $$("#opord-source button").forEach((x) => x.classList.toggle("is-active", x === b));
    $$(".source-pane").forEach((p) => { p.hidden = p.dataset.pane !== state.opordSource; });
  }));

  const zone = $("#dropzone");
  $("#opord-file").addEventListener("change", (e) => setFile(e.target.files[0]));
  zone.addEventListener("dragover", (e) => { e.preventDefault(); zone.classList.add("is-over"); });
  zone.addEventListener("dragleave", () => zone.classList.remove("is-over"));
  zone.addEventListener("drop", (e) => { e.preventDefault(); zone.classList.remove("is-over"); setFile(e.dataTransfer.files[0]); });

  // The mapping has two sides and either can be read from the other: selecting a paragraph marks
  // the cells it produced, selecting a cell marks the paragraph it was read from, and the other
  // pane scrolls to what it marked.
  function clearMapSelection() {
    $$(".para.is-sel, .para.is-link, td.is-sel, td.is-link, .pfield.is-sel").forEach((n) =>
      n.classList.remove("is-sel", "is-link"));
  }

  function showInPane(node) {
    if (!node) return;
    const pane = node.closest(".pane-body");
    if (!pane) return node.scrollIntoView({ block: "center", behavior: "smooth" });
    const top = node.getBoundingClientRect().top - pane.getBoundingClientRect().top;
    pane.scrollTo({ top: pane.scrollTop + top - pane.clientHeight / 3, behavior: "smooth" });
  }

  function selectBlock(id) {
    clearMapSelection();
    const para = $(SEL_PARA(id));
    if (para) { para.classList.add("is-sel"); showInPane(para); }
    const cells = $$(SEL_CELLS(id));
    cells.forEach((c) => c.classList.add("is-link"));
    if (cells.length) showInPane(cells[0]);
  }

  function selectCell(td) {
    clearMapSelection();
    td.classList.add("is-sel");
    const id = td.dataset.block;
    const para = id && $(SEL_PARA(id));
    if (para) { para.classList.add("is-link"); showInPane(para); }
    const tag = td.dataset.cell && $(SEL_FIELD(td.dataset.cell));
    if (tag) tag.classList.add("is-sel");
  }

  document.addEventListener("click", async (e) => {
    const cell = e.target.closest("td.is-cell");
    if (cell) return selectCell(cell);
    const para = e.target.closest(".para");
    if (para) return selectBlock(para.dataset.block);
    const copy = e.target.closest("[data-copy]");
    if (copy) {
      const pre = copy.closest(".section-title").nextElementSibling;
      try { await navigator.clipboard.writeText(pre.textContent); toast("JSON copied"); } catch { toast("Copy failed"); }
      return;
    }
    const row = e.target.closest("tr[data-kind]");
    if (row && state.history) {
      const list = row.dataset.kind === "single" ? state.history.single_commands : state.history.opord_runs;
      const { title, body } = renderDetail(row.dataset.kind, list[Number(row.dataset.i)]);
      $("#detail-title").textContent = title;
      $("#detail-body").innerHTML = body;
      $("#detail").showModal();
    }
  });

  document.addEventListener("keydown", (e) => {
    const enter = e.key === "Enter" || e.code === "Enter" || e.code === "NumpadEnter" || e.keyCode === 13;
    if (!enter || !(e.metaKey || e.ctrlKey) || $("#detail").open) return;
    const tab = store.get("tab", "single");
    if (tab === "single") runSingle();
    if (tab === "opord") runOpord();
  });
}

async function init() {
  wire();
  showTab(store.get("tab", "single"));
  try {
    const [status, samples] = await Promise.all([api("/api/status"), api("/api/samples")]);
    state.status = status;
    state.samples = samples.samples;
  } catch (e) {
    $("#single-result").innerHTML = renderError(`Can't reach the console API: ${e.message}`);
    return;
  }
  $("#bucket-list").textContent = state.status.buckets.join(", ");
  fillBackend();
  fillSamples();
  fillExamples();
  renderChips();
}

init();
