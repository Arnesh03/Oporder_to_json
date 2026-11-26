# OODB Annotation Guideline

**Status:** v2.0 — rewritten against [`oodb_schema_v2.0.json`](oodb_schema_v2.0.json), which matches the actual OO11 doctrine reference (`Json_1_OODB.pdf`, "DB from Op Order") verbatim. Supersedes v1.0, which was written against `oodb_schema_v1.1.json`, a first-pass guess made before that reference was available and structurally incompatible with it (nested per-order object vs. this schema's flat UnitName/Phaseno-keyed row tables).

Companion document to [`oodb_schema_v2.0.json`](oodb_schema_v2.0.json). Where the schema says *what shape* a record is, this guideline says *what a human annotator (or the pipeline) should write into that shape* given a real Opord — so two annotators (or a rerun of the pipeline) produce the same gold record from the same source text.

---

## 1. Purpose and scope

- "The Opord text" = the main numbered-paragraph body plus any tables embedded in it. Annexes/appendices are out of scope for v2 — flag any fact that only appears in an annex rather than extracting it from there.
- Applies uniformly to the 3 real orders (once available) and to synthetic orders generated per `training/synth_generator.py`; the synthetic generator is written to respect these same rules so gold labels it emits are annotation-guideline-compliant by construction.
- Feeds the Phase 1 gold set: each real order is annotated independently by two annotators; disagreements are adjudicated by a third pass before the record enters `data/gold_store/`.

## 2. Granularity rules

- **One row per real-world unit/phase/HQ entry.** Every table except `MetaData` is an array of flat rows (per `oodb_schema_v2.0.json`): `PrelimOpsInfo`, `Phase Info`, `Tasking`, `Grouping`, `Area Defining`, `UnitData`, `SitInfo`, `OwnSitInfo`, `Comd&Electr`. A row corresponds to one unit's involvement in one phase/HQ/area, not one sentence — if a task is described across two sentences, it is still one `Tasking` row.
- **Referential integrity across tables:** every `Phaseno` (or `PhNumer`/`PhNum` — see the naming note below) written into `Tasking`, `Grouping`, `Area Defining`, `UnitData`, or `Comd&Electr` must correspond to a phase actually present in `Phase Info`, and must not exceed `MetaData.'No of Phases'`. This is checked mechanically by `pipeline/validity_gates.py` gate 5 — annotators should still get it right by construction rather than relying on the gate to catch it.
- **Naming is preserved verbatim from the doctrine PDF, including its inconsistencies** — do not "fix" them when annotating: `PhNumer` (`Phase Info`), `Phaseno` (`Tasking`/`Grouping`/`Area Defining`/`UnitData`), and `PhNum` (`Comd&Electr`) are three different spellings of the same concept in three different tables. `RelatedToPuropse` (`Tasking`) keeps the PDF's typo. Fields with spaces or slashes in their names (`"Own/En"`, `"No of Phases"`, `"Location/Polygon"`, `"Own Sit"`, `"Related from"`, `"Success Signal"`, `"Grouped Unit"`) are literal JSON keys, not formatting.
- **Out-of-schema information:** log it in a `data/gold_store/*.notes.md` sidecar per order (fact + which table row it relates to), don't invent a field to hold it and don't silently drop it.
- **Free-text fields** (`Remarks`, `OpOrdInfo`, `Mission`, `Ensit`, `Own Sit`, `OwnSit`): stay close to verbatim source wording — light trimming of connective words is fine, creative paraphrase is not. Required for the pipeline's evidence-span traceability check (validity gate 2) to be checkable at all.

## 3. Null-handling rules (drives the Phase 2 "exclude empty fields" metric directly)

Unchanged in principle from v1.0, restated for the row-table shape:

- **Explicit JSON `null`** = the field was actively checked against the source and the source does not specify a value.
- **A row either exists or doesn't** — there's no "omitted field within a present row": once a row is emitted into one of the arrays, every attribute defined for that table must be present as a real value or explicit `null` (enforced by each row schema's `required` list in `oodb_schema_v2.0.json`).
- **Empty array `[]`** for a whole table (e.g. no `Grouping` rows at all for an order with no attachments) is a real, meaningful, non-null state and is *not* excluded from scoring as "empty".
- **`Grouping.ToDTG`:** the PDF's own note says "Nil means full duration" — annotate this as explicit `null`, not as the literal string `"Nil"`, per the convention above.
- **Scoring implication:** unchanged — `eval/scorer.py`'s primary accuracy metric excludes gold fields that are explicit `null`; those are scored separately as "correctly predicted empty".

## 4. DTG (Date-Time Group) format spec

Unchanged from v1.0: canonical `DDHHMMZ` + 3-letter month + 2-digit year (e.g. `151400ZSEP26`, pattern `^[0-9]{6}Z[A-Z]{3}[0-9]{2}$`, `schema/codebooks/timing_codes.json`). Note `Grouping.DTG` is explicitly typed `String`, not `DTG`, in the doctrine PDF — do not force it through DTG normalization; leave it as free text.

## 5. Unit / entity naming rules

- Raw unit mentions map to canonical names via `stores/orbat_registry.json`, written into whichever `UnitName`/`TaskedUnit`/`GroupedTo`/`Grouped Unit` field applies. A unit not in the registry is annotated `"UNRESOLVED: <raw text>"` and logged in the gold-store notes sidecar; `validity_gates.py` gate 4 rejects any `UNRESOLVED:` value that reaches export without a human-review flag.

## 6. Int-coded enum fields (new in v2.0 — the doctrine PDF's `Task`, `RelatedToPuropse`, `Duration` are integer codes, not free text)

- `PrelimOpsInfo.Task`, `'Phase Info'.Task`, `Tasking.Task` → `schema/codebooks/task_codes.json`.
- `Tasking.RelatedToPuropse` → `schema/codebooks/related_to_purpose_codes.json`.
- `Grouping.Duration` → `schema/codebooks/duration_codes.json`.
- `MetaData.'Own/En'` → `schema/codebooks/own_en_codes.json` — **no numeric codes are confirmed by doctrine at all** for this one (the PDF just says "Blue, Red"); do not annotate a real order with this field until the real codes are confirmed, leave it `null` and note it instead.
- `Tasking.TimingType` → `schema/codebooks/timing_type_codes.json` — likewise no confirmed codes yet ("DTG, NB, …."); leave `null` and note.
- `Tasking.Formation` is **not** a categorical code — read it as a literal count ("1 front" → `1`, "2 front" → `2`) per the PDF's own example, unless a real order's usage contradicts that reading.
- Each codebook file lists `known_codes` (confirmed by a PDF example, safe to annotate with) separately from `tbd_codes` (named by the PDF but never assigned a number, or not confirmed at all — **never invent a number for these**). `validity_gates.py` gate 6 only enforces membership in `known_codes`; it cannot yet validate values outside that set, which is a real, acknowledged gap until the full doctrine dictionary is available.

## 7. Risk / review-priority notes (informs Phase 2 severity weighting and Phase 4 review sorting)

- **High severity:** any `UnitName`/`TaskedUnit`/`GroupedTo`/`HQName`-type field, any `DTG`-typed field, and the int-coded enum fields (`Task`, `RelatedToPuropse`, `Duration`) since a wrong code silently changes meaning.
- **Medium severity:** location fields (`Location/Polygon`, `StartLoc`, `Loc`), `AreaType`, `Phaseno`/`PhNumer`/`PhNum`.
- **Low severity:** free-text fields (`Remarks`, `OpOrdInfo`, `Mission`, `Ensit`, `Own Sit`, `OwnSit`).
- These map directly to `severity_of()` in `eval/scorer.py` and the sort key in `review_ui/streamlit_app.py`'s review queue.

## 8. Worked examples

See `stores/exemplar_store/*.json` for source-text → extracted-row pairs covering the trigger-path tables (`Tasking`, `Grouping`, `PrelimOpsInfo`) and the section-path tables (`SitInfo`). A full worked example from a real order, with adjudication notes, will be added here once the first real order is double-annotated.

---

## Change log

| Version | Date | Change |
|---|---|---|
| 0.1 (stub) | 2026-09-15 | Placeholder sections created alongside `oodb_schema_v1.1.json`. No rules decided yet. |
| 1.0 | 2026-09-15 | Granularity, null-handling, DTG format, unit-naming, and severity rules locked against `oodb_schema_v1.1.json` — a first-pass guess, not yet checked against real doctrine. |
| 2.0 | 2026-09-16 | Rewritten against `oodb_schema_v2.0.json` after the actual OO11 doctrine reference (`Json_1_OODB.pdf`) was provided and found structurally incompatible with v1.1's nested design. Adds section 6 (int-coded enum fields) and the cross-table `Phaseno` referential-integrity rule; field names now preserved verbatim from the PDF, typos included, per explicit decision. |
