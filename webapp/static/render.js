// HTML builders for the test console (plain ES module, no build step).

export const $ = (sel, root = document) => root.querySelector(sel);
export const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

export function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}

const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
const trunc = (s, n) => (s && s.length > n ? `${s.slice(0, n)}…` : s || "");
export const badge = (text, kind = "") => `<span class="badge ${kind}">${esc(text)}</span>`;
const validBadge = (ok) => (ok ? badge("✓ valid", "ok") : badge("✗ invalid", "bad"));

export function highlightJson(value) {
  const json = JSON.stringify(value, null, 2) ?? "null";
  const re = /("(?:\\u[a-fA-F0-9]{4}|\\[^u]|[^\\"])*")(\s*:)?|\b(?:true|false)\b|\bnull\b|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?/g;
  let out = "";
  let last = 0;
  for (const m of json.matchAll(re)) {
    out += esc(json.slice(last, m.index));
    const cls = m[1] ? (m[2] ? "j-key" : "j-str") : m[0] === "null" ? "j-null" : /^[tf]/.test(m[0]) ? "j-bool" : "j-num";
    out += m[2] ? `<span class="${cls}">${esc(m[1])}</span>${esc(m[2])}` : `<span class="${cls}">${esc(m[0])}</span>`;
    last = m.index + m[0].length;
  }
  return out + esc(json.slice(last));
}

function jsonBlock(title, value) {
  return `<div class="section-title"><span>${esc(title)}</span><button type="button" class="btn-ghost" data-copy>Copy JSON</button></div>
    <pre class="json">${highlightJson(value)}</pre>`;
}

function issues(title, items, kind = "") {
  if (!Array.isArray(items) || !items.length) return "";
  return `<div class="section-title"><span>${esc(title)} (${items.length})</span></div>
    <ul class="issues ${kind}">${items.map((i) => `<li>${esc(i)}</li>`).join("")}</ul>`;
}

// Field table for single-command output; fields named in validation errors are flagged.
function fieldTable(obj, errors) {
  if (!obj || typeof obj !== "object" || Array.isArray(obj)) return "";
  const flagged = new Set();
  const missing = [];
  for (const e of errors) {
    const path = e.match(/^\$\.([\w-]+)/);
    if (path) flagged.add(path[1]);
    const req = e.match(/'([\w-]+)' is a required property/);
    if (req) missing.push(req[1]);
    const extra = e.match(/\((.*) (?:was|were) unexpected\)/);
    if (extra) extra[1].split(",").forEach((k) => flagged.add(k.trim().replace(/^'|'$/g, "")));
  }
  const show = (v) => {
    if (v === null) return `<span class="null">null</span>`;
    if (Array.isArray(v)) return v.length ? v.map((x) => esc(typeof x === "object" ? JSON.stringify(x) : x)).join("<br>") : `<span class="null">[ ]</span>`;
    return typeof v === "object" ? `<code>${esc(JSON.stringify(v))}</code>` : esc(v);
  };
  const rows = Object.entries(obj).map(([k, v]) => `<tr class="${flagged.has(k) ? "is-bad" : ""}"><th>${esc(k)}</th><td>${show(v)}</td></tr>`);
  missing.forEach((k) => rows.push(`<tr class="is-bad"><th>${esc(k)}</th><td><span class="null">missing (required)</span></td></tr>`));
  return `<div class="section-title"><span>Extracted fields</span></div><table class="kv">${rows.join("")}</table>`;
}

export function renderSingle(r, expectedType) {
  const errs = r.validation_errors || [];
  const head = [badge(r.bucket, "bucket"), r.is_valid ? badge("✓ Valid against schema", "ok") : badge(`✗ ${plural(errs.length, "issue")}`, "bad")];
  if (expectedType) head.push(expectedType === r.bucket ? badge(`Matches dataset label ${expectedType}`, "ok") : badge(`Dataset label is ${expectedType}`, "warn"));
  if (r.used_fallback_schema) head.push(badge("No schema for this bucket, fallback used", "warn"));
  const saved = r.row_id ? `saved as single_commands #${r.row_id}` : "not saved";
  return `<div class="result-head">${head.join("")}<div class="meta">${esc(r.model)} · ${r.elapsed_s}s · ${saved}</div></div>
    ${r.db_error ? `<div class="callout warn">DB save failed: ${esc(r.db_error)}</div>` : ""}
    ${issues("Validation errors", errs)}
    ${fieldTable(r.extracted, errs)}
    ${jsonBlock("JSON", r.extracted)}`;
}

function goldMetrics(m) {
  if (!m) return "";
  if (m.error) return `<div class="callout warn">${esc(m.error)}</div>`;
  const o = m.overall || {};
  const pct = (v) => (v === null || v === undefined ? "—" : `${v.toFixed(1)}%`);
  const cell = (label, v) => `<div class="metric"><div class="metric-label">${label}</div>
    <div class="metric-value">${pct(v)}</div><div class="bar"><span style="width:${Math.round(v || 0)}%"></span></div></div>`;
  const rows = Object.entries(m.tables || {})
    .filter(([, s]) => s.n_gold || s.n_pred)
    .map(([name, s]) => {
      const cls = s.f1 >= 95 ? "ok" : s.f1 >= 60 ? "" : "bad";
      return `<tr><td class="mono">${esc(name)}</td>
        <td>${s.n_gold}</td><td>${s.n_pred}</td>
        <td class="${cls}">${pct(s.precision)}</td>
        <td class="${cls}">${pct(s.recall)}</td>
        <td class="${cls}">${pct(s.f1)}</td>
        <td>${s.fields === null ? "—" : pct(s.fields)}</td></tr>`;
    }).join("");
  return `<div class="section-title"><span>Scored against gold, table by table</span></div>
    <div class="metrics">${cell("Precision", o.precision)}${cell("Recall", o.recall)}${cell("F1", o.f1)}${cell("Field match", o.fields)}</div>
    <table class="tbl"><thead><tr><th>Table</th><th>Gold</th><th>Pred</th><th>P</th><th>R</th><th>F1</th><th>Fields</th></tr></thead>
    <tbody>${rows}</tbody></table>`;
}

const TABLE_ORDER = ["MetaData", "PrelimOpsInfo", "PhaseInfo", "Tasking", "Grouping",
                     "AreaDefining", "UnitData", "SitInfo", "OwnSitInfo", "ComdElectr"];

// ── The mapping: which paragraph of the order each cell was read from ───────
//
// The record answers "what does the order say". This answers "where does it say it", which is
// the question a reader checking the record actually has. Each paragraph carries the cells it
// produced and each cell carries its paragraph, so either side can be read from the other.

const ORIGIN_LABEL = {
  rule: "read from the paragraph by rule",
  derived: "computed from the paragraph",
  heading: "taken from the heading above it",
  model: "read by the model, then checked against the paragraph",
};

function cellKey(c) { return `${c.table}.${c.row}.${c.field}`; }

function mappingSummary(m, goldProv) {
  const s = m.summary || {};
  const o = s.by_origin || {};
  const pill = (n, label, kind) => `<span class="badge ${kind}">${n} ${label}</span>`;
  const origins = Object.entries(o).sort((a, b) => b[1] - a[1])
    .map(([k, n]) => `<span class="origin-chip" title="${esc(ORIGIN_LABEL[k] || k)}">
      <i class="dot o-${esc(k)}"></i>${n} ${esc(k)}</span>`).join("");
  const cites = goldProv ? `<span class="badge info">checked against hand-marked citations</span>` : "";
  return `<div class="map-summary">
      <div class="map-stats">
        ${pill(s.mapped ?? 0, "paragraphs mapped", "ok")}
        ${pill(s.unmapped ?? 0, "not mapped", s.unmapped ? "warn" : "")}
        ${pill(s.cells ?? 0, "cells filled", "info")}
        ${pill(s.rejected ?? 0, "values rejected", s.rejected ? "warn" : "")}
        ${cites}
      </div>
      <div class="origins">${origins}</div>
    </div>`;
}

function paragraphPane(m) {
  let lastPath = null;
  const items = m.blocks.map((b) => {
    const head = b.path !== lastPath && b.path ? `<div class="map-path">${esc(b.path)}</div>` : "";
    lastPath = b.path;
    if (b.status === "heading") {
      return `${head}<div class="para is-heading" data-block="${esc(b.id)}">
        <span class="pid">${esc(b.id)}</span><span class="ptext">${esc(b.text)}</span></div>`;
    }
    const chips = [...new Set(b.cells.map((c) => c.table))]
      .map((t) => `<span class="chip">${esc(t)}</span>`).join("");
    const cls = b.cells.length ? "is-mapped" : "is-unmapped";
    const note = b.cells.length
      ? `<div class="pfields">${b.cells.map((c) => `<span class="pfield" data-cell="${esc(cellKey(c))}">
            <i class="dot o-${esc(c.how)}"></i>${esc(c.table)}.${esc(c.field)}</span>`).join("")}</div>`
      : `<div class="pwhy">${esc(b.why || "Not mapped.")}</div>`;
    return `${head}<div class="para ${cls}" data-block="${esc(b.id)}" tabindex="0">
        <div class="phead"><span class="pid">${esc(b.id)}</span><span class="pchips">${chips}</span></div>
        <div class="ptext">${esc(b.text)}</div>${note}</div>`;
  }).join("");
  return `<div class="pane pane-doc"><div class="pane-head">The order, paragraph by paragraph</div>
    <div class="pane-body" id="map-doc">${items}</div></div>`;
}

function tablePane(j, m) {
  const byCell = new Map();
  for (const c of m.cells) byCell.set(cellKey(c), c);
  const blocks = TABLE_ORDER.map((name) => {
    const v = j[name];
    const rows = Array.isArray(v) ? v : (v && typeof v === "object" ? [v] : []);
    const filled = rows.map((r, i) => [r, i])
      .filter(([r]) => r && Object.values(r).some((x) => x !== "" && x !== null));
    if (!filled.length) {
      const why = name === "ComdElectr" || name === "PrelimOpsInfo"
        ? "No paragraph of this order states a value for it."
        : "Empty — no paragraph of this order states a value for it.";
      return `<div class="tbl-block"><div class="tbl-head">${esc(name)}
        <span class="badge">empty</span></div><p class="tbl-empty">${esc(why)}</p></div>`;
    }
    const cols = Object.keys(filled[0][0]);
    const head = cols.map((c) => `<th>${esc(c)}</th>`).join("");
    const body = filled.map(([r, i]) => `<tr>${cols.map((c) => {
      const val = r[c];
      const txt = val === null || val === undefined ? "" : String(val);
      const cell = byCell.get(`${name}.${i}.${c}`);
      if (!cell || txt === "") return `<td class="is-empty"></td>`;
      return `<td class="is-cell" data-cell="${esc(`${name}.${i}.${c}`)}" data-block="${esc(cell.block)}"
        tabindex="0" title="${esc(txt)} — ${esc(ORIGIN_LABEL[cell.how] || cell.how)}, ${esc(cell.block)}">
        <span class="cval">${esc(trunc(txt, 44))}</span><i class="dot o-${esc(cell.how)}"></i>
        <span class="src">${esc(cell.block)}</span></td>`;
    }).join("")}</tr>`).join("");
    return `<div class="tbl-block"><div class="tbl-head">${esc(name)}
      <span class="badge info">${plural(filled.length, "row")}</span></div>
      <div class="scroll-x"><table class="tbl maptbl"><thead><tr>${head}</tr></thead>
      <tbody>${body}</tbody></table></div></div>`;
  }).join("");
  return `<div class="pane pane-tables"><div class="pane-head">The ten tables, cell by cell</div>
    <div class="pane-body" id="map-tables">${blocks}</div></div>`;
}

function rejectedList(m) {
  if (!m.rejected || !m.rejected.length) return "";
  return `<div class="section-title"><span>Values the span check refused (${m.rejected.length})</span></div>
    <p class="note-inline">The model proposed each of these and no paragraph supports it, so the
      attribute was left empty instead. This is the mechanism that keeps a plausible value the
      order does not contain out of the record.</p>
    <table class="tbl"><thead><tr><th>Table</th><th>Attribute</th><th>Proposed</th>
      <th>Paragraph</th><th>Why refused</th></tr></thead><tbody>
    ${m.rejected.map((r) => `<tr><td class="mono">${esc(r.table)}</td><td class="mono">${esc(r.field)}</td>
      <td class="wrap">${esc(r.value)}</td><td class="mono">${esc(r.block)}</td>
      <td class="wrap">${esc(r.why)}</td></tr>`).join("")}</tbody></table>`;
}

export function renderMapping(r) {
  const m = r.mapping;
  if (!m || !Array.isArray(m.blocks)) return "";
  const j = r.json && typeof r.json === "object" ? r.json : {};
  return `<div class="section-title"><span>Paragraph → table mapping</span>
      <span class="muted">click a paragraph or a cell to link the two</span></div>
    ${mappingSummary(m, r.gold_provenance)}
    <div class="map-legend">
      ${Object.entries(ORIGIN_LABEL).map(([k, v]) =>
        `<span class="origin-chip"><i class="dot o-${k}"></i>${esc(v)}</span>`).join("")}
    </div>
    <div class="map-grid">${paragraphPane(m)}${tablePane(j, m)}</div>
    ${rejectedList(m)}`;
}

// One block per table of the DB-from-Op-Order schema. An empty table is shown as present and
// empty rather than hidden: a missing table and an empty one mean different things here.
function tableBlocks(j) {
  return TABLE_ORDER.map((name) => {
    const v = j[name];
    const rows = Array.isArray(v) ? v : (v && typeof v === "object" ? [v] : []);
    const filled = rows.filter((r) => r && Object.values(r).some((x) => x !== "" && x !== null));
    if (!filled.length) {
      return `<div class="section-title"><span>${esc(name)}</span>${badge("empty", "")}</div>`;
    }
    const cols = Object.keys(filled[0]);
    const head = cols.map((c) => `<th>${esc(c)}</th>`).join("");
    const body = filled.map((r) => `<tr>${cols.map((c) => {
      const val = r[c];
      const txt = val === null || val === undefined ? "" : String(val);
      return `<td title="${esc(txt)}">${esc(trunc(txt, 60))}</td>`;
    }).join("")}</tr>`).join("");
    return `<div class="section-title"><span>${esc(name)}</span>${badge(plural(filled.length, "row"), "info")}</div>
      <div class="scroll-x"><table class="tbl"><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table></div>`;
  }).join("");
}

export function renderOpord(r) {
  const j = r.json && typeof r.json === "object" ? r.json : {};
  const nrows = (v) => (Array.isArray(v) ? v.filter((x) => x && Object.values(x).some((y) => y !== "" && y !== null)).length
                                         : (v && typeof v === "object" ? 1 : 0));
  const head = [
    r.is_valid ? badge("✓ Valid", "ok") : badge("✗ Invalid", "bad"),
    badge(plural(r.errors.length, "error"), r.errors.length ? "bad" : ""),
    badge(plural(r.warnings.length, "warning"), r.warnings.length ? "warn" : ""),
  ].join("");
  const populated = TABLE_ORDER.filter((t) => nrows(j[t])).length;
  const counts = [
    badge(`${populated} of 10 tables populated`, "info"),
    badge(plural(nrows(j.Tasking), "tasking row"), "info"),
    badge(plural(nrows(j.UnitData), "unit"), "info"),
    badge(plural(nrows(j.PhaseInfo), "phase"), "info"),
  ].join("");
  // Each strategy describes itself; the previous version called everything that was not
  // "grounded" a ten-call pass, which mislabelled the hybrid and the per-unit runs.
  const HOW = {
    grounded: "paragraph by paragraph, every value checked against its paragraph",
    hybrid: "staged, then one agent per unit it missed",
    per_unit: "a roster pass, then one agent per unit",
    tables: "ten tables, one call each",
    whole: "ten tables, one call each",
  };
  const how = HOW[r.mode] || r.mode;
  const mapped = r.mapping ? renderMapping(r) : "";
  return `<div class="result-head">${head}<div class="meta">${esc(r.doc_id)} · ${esc(r.model)} · ${esc(how)} · ${r.elapsed_s}s</div></div>
    <div class="section-title"><span>Contents</span></div><div class="counts">${counts}</div>
    ${goldMetrics(r.gold_metrics)}
    ${issues("Errors", r.errors)}
    ${issues("Warnings", r.warnings, "warn")}
    ${mapped || tableBlocks(j)}
    ${jsonBlock("Full record — JSON", r.json)}`;
}

const TIPS = [
  [/API_KEY missing/, "Paste the key into <code>.env</code>, save, then reload this page (no server restart needed)."],
  [/Connection refused|urlopen error|timed out/, "The LLM server isn't reachable. Start Ollama (<code>ollama serve</code>) or pick another backend."],
  [/LLM_BACKEND='gold'/, "The gold backend only replays full-OPORD examples. Pick ollama, groq or openrouter for single commands."],
  [/Gold JSON not found/, "Gold mode needs an OPORD whose name matches an example in <code>assets/examples</code>."],
  [/HTTP 40[13]/, "The provider rejected the API key or model."],
  [/HTTP 429/, "Rate limited by the provider. Wait and retry, or switch model."],
  [/Failed to fetch|NetworkError/, "The console server stopped. Restart <code>webapp/server.py</code>."],
];

export function renderError(message) {
  const tip = TIPS.find(([re]) => re.test(message));
  return `<div class="result-head">${badge("Run failed", "bad")}</div><div class="callout">${esc(message)}</div>
    ${tip ? `<p class="hint">${tip[1]}</p>` : ""}`;
}

export function renderLoading(label) {
  return `<div class="empty"><div><span class="spinner"></span><p>${esc(label)}</p></div></div>`;
}

export function historyTable(kind, rows) {
  const cols = kind === "single" ? ["#", "Bucket", "Result", "Command", "When (UTC)"] : ["#", "Doc", "Model", "Result", "Errors", "When (UTC)"];
  const head = `<thead><tr>${cols.map((c) => `<th>${c}</th>`).join("")}</tr></thead>`;
  if (!rows.length) return `${head}<tbody><tr class="empty-row"><td colspan="${cols.length}">No runs yet</td></tr></tbody>`;
  const body = rows.map((r, i) => (kind === "single"
    ? `<tr data-kind="single" data-i="${i}"><td>${r.id}</td><td>${badge(r.bucket_type || "?", "bucket")}</td><td>${validBadge(r.is_valid)}</td>
        <td class="wrap">${esc(trunc(r.raw_command, 160))}</td><td>${esc(r.created_at)}</td></tr>`
    : `<tr data-kind="opord" data-i="${i}"><td>${r.id}</td><td>${esc(r.doc_id)}</td><td>${esc(r.model_name)}</td><td>${validBadge(r.is_valid)}</td>
        <td>${(r.validation_errors || []).length}</td><td>${esc(r.created_at)}</td></tr>`)).join("");
  return `${head}<tbody>${body}</tbody>`;
}

export function renderDetail(kind, r) {
  if (kind === "single") {
    return {
      title: `Single command #${r.id}`,
      body: `<p>${esc(r.raw_command)}</p>
        <div class="result-head">${badge(r.bucket_type || "?", "bucket")}${validBadge(r.is_valid)}<div class="meta">${esc(r.created_at)} UTC</div></div>
        ${issues("Validation errors", r.validation_errors)}${jsonBlock("Extracted JSON", r.extracted_json)}`,
    };
  }
  return {
    title: `OPORD run #${r.id} · ${r.doc_id}`,
    body: `<div class="result-head">${validBadge(r.is_valid)}<div class="meta">${esc(r.model_name)} · ${esc(r.created_at)} UTC</div></div>
      ${issues("Errors", r.validation_errors)}${issues("Warnings", r.validation_warnings, "warn")}${jsonBlock("JSON output", r.json_output)}`,
  };
}

// ── Evaluation ─────────────────────────────────────────────
const table = (headers, rows, wrapLast = false) => `<div class="table-wrap"><table class="table">
  <thead><tr>${headers.map((h) => `<th>${esc(h)}</th>`).join("")}</tr></thead>
  <tbody>${rows.map((r) => `<tr>${r.map((c, i) =>
    `<td${wrapLast && i === r.length - 1 ? ' class="wrap"' : ""}>${c}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;

const metric = (label, value, unit = "%", headline = false) =>
  `<div class="metric${headline ? " headline" : ""}"><div class="metric-label">${esc(label)}</div>
    <div class="metric-value">${value === null || value === undefined ? "—" : esc(value) + unit}</div></div>`;

const show = (v) => (v === null || v === undefined ? `<span class="null">empty</span>` : esc(Array.isArray(v) ? v.join(", ") : v));

export function renderEval(d) {
  const s = d.summary;
  if (!s || !s.n) return `<div class="empty">This run has no recorded commands yet.</div>`;

  const tiles = [
    metric("Field accuracy · fields with a value", s.field_accuracy, "%", true),
    metric("Fields correctly left empty", s.empty_field_discipline),
    metric("Classification", s.classification_accuracy),
    metric("Schema-valid", s.schema_valid_rate),
    metric("Fully correct", s.fully_correct_synthetic),
    metric("Mean time", s.latency_s.mean, " s"),
  ].join("");

  const buckets = Object.entries(s.per_label)
    .map(([b, v]) => [badge(b, "bucket"), v.n, `${v.recall}%`, `${v.precision}%`]);
  const cols = [...new Set(Object.keys(s.confusion).concat(...Object.values(s.confusion).map((c) => Object.keys(c))))].sort();
  const confusion = Object.entries(s.confusion)
    .map(([gold, row]) => [badge(gold, "bucket"), ...cols.map((c) => (row[c] ? `<b>${row[c]}</b>` : "0"))]);
  const fields = Object.entries(s.field_accuracy_by_field).sort((a, b) => a[1] - b[1]);
  const worst = fields.slice(0, 10).map(([f, v]) => [`<code>${esc(f)}</code>`, `${v}%`]);

  return `<div class="metrics">${tiles}</div>
    <p class="note-inline">Accuracy counts only the ${s.fields_scored} fields that have a value in the gold.
      The ${s.empty_fields_checked} fields the gold leaves empty are scored separately, so leaving them empty cannot inflate accuracy.</p>
    <div class="section-title"><span>Per bucket</span></div>
    ${table(["Bucket", "Commands", "Recall", "Precision"], buckets)}
    <div class="section-title"><span>Confusion · rows are the label, columns the prediction</span></div>
    ${table(["Label \\ predicted", ...cols], confusion)}
    <div class="section-title"><span>Lowest-scoring fields${fields.length > 10 ? ` (10 of ${fields.length})` : ""}</span></div>
    ${table(["Field", "Accuracy"], worst)}
    ${issues("Misclassified", d.misclassified.map((m) => `${m.id} ${m.label} → ${m.pred}: ${m.command}`))}
    ${issues("Schema-invalid output", d.invalid.map((v) => `${v.id} (${v.pred}): ${v.errors.join("; ")}`))}
    ${d.mismatches.length ? `<div class="section-title"><span>Field mismatches (${d.mismatches.length})</span></div>
      ${table(["Field", "Expected", "Model returned", "Command"], d.mismatches.map((m) => [
        `<code>${esc(m.field)}</code>`, show(m.expected), show(m.got), esc(m.command)]), true)}` : ""}`;
}

export function renderImprove(d) {
  const h = d.hints || {};
  const st = d.state || {};
  const sum = (o) => Object.values(o || {}).reduce((a, b) => a + b, 0);
  const head = [
    badge(`working memory v${h.version || 0}`, "bucket"),
    h.enabled ? badge("used in prompts", "ok") : badge("disabled (LEARNED_HINTS=0)", "warn"),
  ].join("");
  const counts = `${h.classifier_examples || 0} classifier examples · ${sum(h.examples)} corrected examples · ${sum(h.rules)} rules`;
  const scores = st.dev_score === undefined || st.dev_score === null
    ? "no baseline measured yet"
    : `champion: dev ${st.dev_score}% · held-out ${st.test_score}% (${st.dev_size} dev / ${st.test_size} held-out commands)`;
  const rows = (d.history || []).map((r) => [
    r.round, esc(r.when), r.dev_score == null ? "—" : `${r.dev_score}%`, r.test_score == null ? "—" : `${r.test_score}%`,
    /accepted/.test(r.decision) ? `<b>${esc(r.decision)}</b>` : esc(r.decision),
  ]);
  return `<div class="result-head">${head}<div class="meta">${esc(counts)} · ${esc(scores)}</div></div>
    ${rows.length ? table(["Round", "When", "Dev accuracy", "Held-out accuracy", "Decision"], rows)
      : `<p class="note-inline">No rounds recorded yet — run <code>scripts/auto_improve.py</code>.</p>`}
    <p class="note-inline">A round is kept only when it scores better on the held-out split, which it never tunes against; a tie is a rejection.</p>`;
}
