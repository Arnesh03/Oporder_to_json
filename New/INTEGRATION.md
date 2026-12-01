# Wargaming UI ↔ multi-agent OPORD pipeline

The UI now runs on the multi-agent unit pipeline instead of guessing locally.

> **What this repository tracks.** The whole stack: the parsing engine
> (`LLM_Parsing`, with the multi-agent `unit_pipeline`), the serving layer
> (`LLM_SERVING`), and the Wargaming UI. The run instructions below work from a
> fresh clone; `node_modules` is not tracked, so `npm install` comes first.

## Run it

Two processes. The pipeline first:

```bash
cd "New" && ../.venv/bin/python -m LLM_SERVING.multiagent_server
```

Then the UI:

```bash
cd "New/Wargaming-UI" && npm install && npm run dev
```

Open the UI, upload an order (`New/OO33.docx`, password `OO33`), and it will ask
for the password, decrypt it on the serving host, run the agents, and open the
workspace with the task table and its provenance.

Requires a local Ollama with the model named by `OLLAMA_MODEL` (default
`llama3.2`). The badge in the UI's title bar says whether the pipeline can
actually run before you start.

Point the UI at another pipeline host with `VITE_PIPELINE_TARGET`:

```bash
VITE_PIPELINE_TARGET=http://192.168.1.50:8002 npm run dev
```

## What was wrong

The UI already looked integrated, and was not. `opOrderApi.ts` tried five
candidate URLs in a loop, swallowed every failure, and fell through to a
1,596-line client-side extractor. None of the five endpoints existed in this
snapshot, there was no Vite proxy, so `/api/v1/...` hit the dev server and
404'd — every extraction was local, and nothing on screen said so. A protected
order produced an empty form, because the browser cannot decrypt a `.docx` and
the password was never sent to the pipeline that can. Even had a call
succeeded, the response was discarded and the table re-derived from the same
text, throwing away the per-agent provenance that is the point of the engine.

## What was built

**Serving layer** (`LLM_SERVING/`)

| File | Purpose |
|---|---|
| `task_sync.py` | Converts `registry.to_dict()` into the UI's `TaskSyncData`: phases, windows, objectives, colours, and per-row provenance. |
| `timing.py` | Stage 6. Propagates a supported unit's window onto the units supporting it, then falls back to the phase window. |
| `tables.py` | The other nine UI tables, read deterministically from the slicer's grouping blocks and the SITUATION and command sections. |
| `ingest.py` | Opens an order — `.docx`, protected `.docx` with a password, or legacy `.doc` via `soffice`/`textutil` — and surveys units without calling a model. |
| `routes/routes_multiagent.py` | `pipeline-status`, `extract-text`, `multiagent-parse`, `unit-pipeline`. |
| `multiagent_server.py` | A serving process that needs only FastAPI, uvicorn and python-docx. |

`LLM_SERVING/__init__.py` and `routes/__init__.py` now import the older lanes
tolerantly: they need Redis, Celery, LangChain and Chroma, and previously an
absent Redis made the whole package unimportable. A lane that cannot load is
reported at `/`, not fatal.

**UI** (`Wargaming-UI/src/features/opOrder/`)

| File | Purpose |
|---|---|
| `pipeline.types.ts` | The server contract in TypeScript. |
| `pipelineApi.ts` | One client, one base URL. Distinguishes "needs a password" from "pipeline is down". |
| `opOrderApi.ts` | Uses the server's `task_sync` as-is; a fallback is labelled and carries its reason. |
| `PipelineProvenancePanel.tsx` | Agent registry, audit trail, run timeline, schemas. |
| `PipelineControls.tsx` | Status badge and the password prompt. |

`vite.config.js` proxies `/api/v1/opord` to the pipeline.

## Three rules the adapter keeps

1. **Nothing is invented.** `by 0130 hrs` and `NLT` are deadlines and never a
   start; when an order gives only a deadline, no start is fabricated to match
   it. OO33 states no start time anywhere, so the window opens empty and says
   `Not stated in order` rather than showing a plausible number.
2. **Every derived value is labelled.** Each row carries `syncedFrom`; the
   overall window names the paragraph it came from.
3. **Nothing disappears.** A task the order states without a phase goes into a
   visible `Unphased` group, not into Phase 1 and not into the bin.

## All ten tabs, not just Task Sync

Every tab the UI has is now filled from the order. Measured on
`OO33_unprotected.doc`:

| Tab | Rows | Source |
|---|---|---|
| MetaData | 1 | order header + phase count |
| PrelimOpsInfo | 2 | Schema 2, from the pipeline |
| UnitData | 16 | one row per tasked unit per phase |
| Phase Info | 3 | Schema 3, from the pipeline |
| Task Sync | 16 | Schema 4, from the pipeline |
| Grouping | 13 | each unit's grouping block |
| Area Defining | 12 | the places named, typed by what happens there |
| SitInfo | 1 | the Enemy and Own paragraphs |
| OwnSitInfo | 5 | the flanking and higher formations and their tasks |
| Comd&Electr | 4 | the command section |

Grouping and OwnSitInfo are worth noting: neither comes from the agents. The
agents only ever see tasking text, so flanking formations ("41 Infantry Brigade
will establish bridgehead on canal in the north") and attachments ("Antitank
Platoon. Detach two x ATGM detachments to Commando Platoon for entire duration
of operations") were nowhere in the output. They are read from the slices the
pipeline already separates.

## Verified

A full run against the protected `OO33.docx` through the UI, on `llama3.2`:

```
extract-text (no password)  → 400, "supply the password and try again"
extract-text (password)     → 200, decrypted, 7 units, Artillery gated
unit-pipeline               → 200 in 26.8 s
```

And against `OO33_unprotected.doc` (legacy Word 97, converted on the host):

```
unit-pipeline               → 200 in 35.6 s, all ten tables filled
```

10 agent rows, 7 units, 16 tasks, 11 committed peer changes, 1 row gated by the
sieve at zero model cost — matching the pipeline's own reported totals.

## Timing: why most rows used to be blank

A supporting unit rarely carries its own DTG. "Act as reserve to B Company
attack on Kigali East" states no time because its time is B Company's time.
Reading each task alone left 5 of 16 rows timed. `timing.py` now pushes a
supported unit's window onto the units supporting it — two passes, so chains
resolve but cannot loop — and 11 of 16 are timed, each labelled with where its
time came from:

```
A Coy  Capture          NLT 110100 FEB 25   Explicit DTG (deadline only)
D Coy  Act as reserve   ET  110100 FEB 25   Sibling (A Coy)
C Coy  Act as reserve   ET  110245 FEB 25   Sibling (D Coy)
```

An `ET` time is inherited, not stated. The five that stay blank are correct:
two are conditional ("Be prepared to…", which never takes a deadline) and one
is `NOT BEFORE last light`, which carries no clock time at all. (Two more were
the ungrounded Support Company rows; the sieve now gates that unit, so they no
longer exist.)

## Known gaps

- ~~**Three rows are not grounded in the order.**~~ **Fixed in the sieve.**
  `Support Company`'s slice holds grouping and *no task lines*, yet the agents
  produced three tasks for it, leaked from its grouping text. Two faults in
  `UnitSlicer.is_deferred_or_empty_unit`: with no tasks slice it scanned
  `full_text`, which *includes* the grouping block, so `Detach two x ATGM
  detachments to Commando Platoon` read as a task; and it scanned the unit's
  own header, where the name `Support Company` matches the tactical verb
  `Support`. It now scans the unit's text with the grouping block, the header
  line and the unit's own name removed. Support Company is gated with
  `No task lines: the unit's only tactical text is its grouping block`, at zero
  model cost. OO33 goes from 16 tasks to 13, from 1 gated row to 2, and from
  three `grounded: false` rows to none.
- **Phase recovery is limited by the source.** A missing phase is rebuilt by
  walking the unit's own task lines, but Commando Platoon and Support Company
  have no phase headings in `OO33` at all — so their tasks stay in the
  `Unphased` group. That is the order, not a parser failure.
- **No TimingAgent in the pipeline itself.** The propagation above is this
  integration's deterministic implementation of the deck's Stage 6, not the
  branch's. `pipeline-status` reports `timing_agent: false`, and no model is
  called for timing.
- **Comd&Electr is descriptive in OO33.** That section lists what it *will*
  contain rather than naming HQs and grids, so the rows carry the text as
  remarks and leave `HQName`/`Loc` empty rather than inventing a location.
- **The audit record names a unit, not a task.** When one unit holds two tasks
  whose field carries the same committed value, the edit attaches to both; those
  are flagged `ambiguousRow`. The audit trail's own count stays authoritative.
- **`@rolldown/binding-linux-x64-gnu`** was a hard dependency pinned to a Linux
  x64 binary, so `npm install` failed on every other platform. It is now an
  optional dependency: installed on Linux x64, skipped elsewhere.
- **The OODB lane's `ollama` import is lazy.** `LLM_Parsing/__init__.py` reaches
  `oodb_pipeline` eagerly, so the module-level `import ollama` in `generate.py`
  made the whole package unimportable wherever that package was absent. It was
  masked by an empty `New/ollama.py`, which `sys.path` resolved to ahead of the
  real package — so installing `ollama` would not have helped. The import now
  happens at the two `chat` call sites, and the stub is gone.
- **`oodb_pipeline` imports relatively now.** Its modules used to import each
  other absolutely (`from generate import ...`), which only resolved because
  `oodb_pipeline/__init__.py` inserted its own directory and `New/` into
  `sys.path` at import time — so importing `LLM_Parsing` mutated the path for
  the whole process, and any module next to it could shadow a real package.
  That path surgery is gone. The modules' CLIs are now run with `-m`, e.g.
  `python -m LLM_Parsing.oodb_pipeline.run_pipeline --help`, not as loose
  scripts.
- **One preliminary operation, one area row.** The order states a preliminary
  operation twice - in EXECUTION → General and again in the unit's own task
  lines - and may name the place differently each time: `roadblock at Area
  Flat` and `roadblock at Flats` are one roadblock. The place-based dedup could
  not see that, so the overlay carried both. An area row is now also a
  duplicate when the same unit's same task is already placed at the same
  moment, which needs the two DTG spellings (`2330 hrs 10 Feb 25` and
  `102330 FEB 25`) read as one time. The surviving row keeps the alternate
  name in its Remarks rather than losing it. Keyed on the moment, not the
  phase: two objectives can share a phase and must both survive.
- **Area Defining takes places, not formations.** An objective can be grounded
  in the order and still not be terrain: `Be prepared to engage oncoming enemy
  armour and any counterattack force` has a real objective, but it is a force.
  Including it drew an enemy formation on the overlay as a named area, beside
  Kigali West and Berm. `_names_a_force()` keeps such rows out, the same way an
  ungrounded row is already kept out. On OO33 that is 14 rows down to 13.
- **A null `Objective` is recovered from the source line.** The model returns
  the objective for a plainly-worded task but left it null in two shapes OO33
  contains: when it trails a timing clause (`Infiltrate NOT BEFORE last light
  10 Feb 2025 hrs to selected rendezvous (RV)`) and when it sits behind a
  contingency opener (`Be prepared to engage oncoming enemy armour and any
  counterattack force`). `recover_objective()` strips the phase prefix,
  contingency opener, trailing condition and timing clause, then reads the
  phrase after the last place-introducing preposition. It reproduces all
  eleven objectives the model already got right, so it is a recovery and not a
  second guess, and rows carry `objectiveRecovered`.
- **`timingType` is the UI's *start* qualifier.** It sits above `startTime` in
  the Time cell, with `endType` below. Both the adapter and `timing.py` used to
  fill it with the *end* qualifier, so every deadline row rendered `NLT` over a
  blank start and printed `NLT` twice down the column, and every inherited row
  did the same with `ET`. It now mirrors `startType` and stays empty when the
  order states no start. The UI's two selects no longer invent one either: they
  each carry a blank option, where they previously fell back to `ST` and `By`.
- **`LLM_Parsing/config.py` assigns `LLM_TEMPERATURE` twice** (lines 22-23). The
  second wins, so the effective temperature is 0.0; line 22 is dead.
