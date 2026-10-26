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
  const cell = (label, v) => `<div class="metric"><div class="metric-label">${label}</div>
    <div class="metric-value">${(v * 100).toFixed(1)}%</div><div class="bar"><span style="width:${Math.round(v * 100)}%"></span></div></div>`;
  return `<div class="section-title"><span>Field match vs gold JSON</span></div>
    <div class="metrics">${cell("Mission", m.mission)}${cell("Tasks", m.task)}${cell("Units", m.unit)}</div>`;
}

// The stored record keeps units, relations and tasks in separate id-linked lists. This shows the
// same facts joined per unit and split by phase — the way a planner reads an order.
function hierarchy(h) {
  if (!h || !Array.isArray(h.units) || !h.units.length) return "";
  const labels = h.phase_labels || {};
  const phaseName = (pid) => labels[pid] || pid;

  const phaseRows = (buckets, kind) => Object.entries(buckets || {})
    .filter(([, items]) => items && items.length)
    .map(([pid, items]) => {
      const lis = items.map((it) => {
        if (kind === "grouping") {
          if (it.kind === "standing") {
            const bits = [
              it.parent_id ? `under ${it.parent_name || it.parent_id}` : "",
              it.command_relationship, it.support_relationship ? `support: ${it.support_relationship}` : "",
              it.is_attachment ? "attached" : "",
              (it.specialisations || []).join("/"),
            ].filter(Boolean);
            return `<li>${esc(bits.join(" · "))}</li>`;
          }
          const arrow = it.role === "from" ? "→" : "←";
          return `<li>${esc(it.relation_type || "?")} ${arrow} ${esc(it.counterpart_name || it.counterpart || "?")}</li>`;
        }
        const objs = (it.objectives || []).map((o) => o.name || o.loc_id).filter(Boolean).join(", ");
        const when = (it.time && (it.time.raw || it.time.kind)) || "";
        const tags = [it.on_order && "on order", it.be_prepared && "be prepared"].filter(Boolean);
        const bits = [objs, when].filter(Boolean).join(" · ");
        return `<li><strong>${esc(it.task_verb || "?")}</strong>${bits ? ` <span class="muted">${esc(bits)}</span>` : ""}`
          + `${tags.length ? ` ${tags.map((t) => badge(t, "warn")).join("")}` : ""}</li>`;
      }).join("");
      return `<div class="h-phase"><div class="h-phase-name">${esc(phaseName(pid))}</div><ul>${lis}</ul></div>`;
    }).join("");

  const units = h.units.map((u) => {
    const flags = [
      u.is_main_effort ? badge("main effort", "ok") : "",
      u.is_attachment ? badge("attached", "warn") : "",
      u.echelon ? badge(u.echelon, "info") : "",
    ].join("");
    const g = phaseRows(u.grouping, "grouping");
    const t = phaseRows(u.tasks, "tasks");
    if (!g && !t) return `<div class="h-unit"><div class="h-unit-head"><strong>${esc(u.name)}</strong>`
      + `<span class="mono muted">${esc(u.unit_id)}</span>${flags}</div>`
      + `<p class="muted small">No grouping or tasks recorded.</p></div>`;
    return `<div class="h-unit">
      <div class="h-unit-head"><strong>${esc(u.name)}</strong><span class="mono muted">${esc(u.unit_id)}</span>${flags}
        ${u.parent_id ? `<span class="muted small">under ${esc(u.parent_id)}</span>` : ""}</div>
      ${g ? `<div class="h-sec"><div class="h-sec-name">grouping</div>${g}</div>` : ""}
      ${t ? `<div class="h-sec"><div class="h-sec-name">tasks</div>${t}</div>` : ""}
    </div>`;
  }).join("");

  const un = h.unassigned || {};
  const orphan = (un.tasks || []).length + (un.relations || []).length;
  // The cards are for reading; this is the same structure as data, for anyone who wants to copy
  // it into a planning tool rather than look at it.
  return `<div class="section-title"><span>By unit</span>${orphan ? badge(plural(orphan, "unresolved reference"), "bad") : ""}</div>
    <div class="h-units">${units}</div>
    ${jsonBlock("By unit — JSON", h)}`;
}

export function renderOpord(r) {
  const j = r.json && typeof r.json === "object" ? r.json : {};
  const n = (v) => (Array.isArray(v) ? v.length : 0);
  const head = [
    r.is_valid ? badge("✓ Valid", "ok") : badge("✗ Invalid", "bad"),
    badge(plural(r.errors.length, "error"), r.errors.length ? "bad" : ""),
    badge(plural(r.warnings.length, "warning"), r.warnings.length ? "warn" : ""),
  ].join("");
  const counts = [["task", n(j.tasks)], ["unit", n(j.grouping?.units)], ["phase", n(j.phases)], ["location", n(j.locations)]]
    .map(([k, c]) => badge(plural(c, k), "info")).join("");
  return `<div class="result-head">${head}<div class="meta">${esc(r.doc_id)} · ${esc(r.model)} · ${r.mode === "staged" ? "staged, 4 calls" : "single call"} · ${r.elapsed_s}s</div></div>
    <div class="section-title"><span>Contents</span></div><div class="counts">${counts}</div>
    ${goldMetrics(r.gold_metrics)}
    ${issues("Errors", r.errors)}
    ${issues("Warnings", r.warnings, "warn")}
    ${hierarchy(r.hierarchy)}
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
