# OPORD → JSON (Battalion)

This repo converts **battalion-level OPORD text (`.docx`)** into **strict JSON**.

The target is the **ten-table DB-from-Op-Order schema**
(`assets/schema/opord_db_schema_v2.json`): MetaData, PrelimOpsInfo, PhaseInfo, Tasking,
Grouping, AreaDefining, UnitData, SitInfo, OwnSitInfo and ComdElectr. The v1 path, which
targeted a single nested 19-section record, is retired under `legacy/v1/` — kept because the
Semester I measurements were produced by it and the v2 gold was migrated from its gold files.

Three lanes read an order. They exist to be compared, not ranked:

| lane | entry point | how it reads the order |
|---|---|---|
| **Whole-order RAG** | `scripts/run_example.py` | retrieval over doctrine / schema / lexicon / examples, then one pass per table over the whole order |
| **Span-grounded** | `scripts/run_grounded.py` | paragraphs routed to the tables they can feed; a value survives only if the paragraph it cites supports it |
| **Multi-agent, per unit** | `New/LLM_SERVING` + the Wargaming UI | one agent per unit, peer judging, an audit trail, served to a browser UI |

`scripts/compare_strategies_v2.py` runs the first two (and two more) against the same order.

Shared machinery: LLM inference (OpenRouter / Groq / Ollama / gold replay), validation
(shape + semantic/lexicon), and run logging to SQLite.

---

## Project layout (important folders)

- `app/` — runtime engine (pipeline, RAG store, retriever, LLM client, validators glue)
- `assets/` — **truth sources**:
  - `assets/schema/` — schema JSON
  - `assets/lexicon/` — lexicon JSON
  - `assets/rag_docs/` — reference markdown docs
  - `assets/examples/<EX_ID>/` — example OPORD `.docx` + gold `.json`
  - `assets/validators/` — validator logic (shape + semantic)
- `scripts/` — runner scripts (example run, grounded run, router training, evaluation)
- `legacy/v1/` — the retired nested-record pipeline, kept for the Semester I measurements
  (`legacy/v1/README.md` says what moved and why)
- `New/` — the parsing engine (`LLM_Parsing/`, with the multi-agent `unit_pipeline/`) and the
  serving layer that feeds the Wargaming UI. The UI itself is not tracked here; see
  `New/INTEGRATION.md`
- `docs/` — write-ups and evaluation decks
- `results/` — run artifacts (pred JSON files, metrics)
- `opord2json.db` — SQLite run log (generated artifacts)

---

## Setup (uv)

Install dependencies:

```bash
uv sync
```

Create your local config (git-ignored, loaded automatically) and add the API key for the backend you use:

```bash
cp .env.example .env
```

Run any command through uv:

```bash
uv run python <script-or-command>
```

---

## Core run commands

### A) Run a single OPORD example (recommended dev command)

**Command:**

```bash
EXAMPLE_ID=BN_OPORD_EASY_3 \
LLM_BACKEND=openrouter \
OPENROUTER_MODEL=qwen/qwen-2.5-7b-instruct \
QUIET=1 \
PIPELINE_STRICT=0 \
SAVE_PRED_FILES=1 \
uv run python scripts/run_example.py
```

**What it does:**

- loads `assets/examples/<EXAMPLE_ID>/<EXAMPLE_ID>.docx`
- retrieves RAG context
- calls the chosen LLM backend
- validates output
- saves run to SQLite
- optionally saves JSON files under `results/preds/<doc_id>/`

---

### A2) Span-grounded extraction with a paragraph → table mapping

**Command:**

```bash
LLM_BACKEND=ollama OLLAMA_MODEL=qwen3:4b OLLAMA_THINK=0 \
uv run python scripts/run_grounded.py OO33_unprotected
```

**What it does:**

- segments the order into numbered paragraphs with their heading path (`app/doc_blocks.py`)
- routes each group of sibling paragraphs to the tables its position can feed
- asks the model only for the free-text attributes, over that group's paragraphs alone
- keeps a value only if the paragraph it cites actually supports it, and computes the coded,
  numeric and time attributes from that paragraph
- writes the record, **and the mapping from every cell back to its paragraph**
- scores both against gold, where the example has one

Add `--all` for every example with a gold record. The console (section G) serves the mapping as
a two-pane view — the order on the left, the ten tables on the right, either side clickable to
mark the other. Full description, measurements and limits: `docs/grounded_mapping.md`.

Two supporting commands:

```bash
uv run python scripts/build_oo33_gold.py
```

```bash
uv run python scripts/gold_groundedness.py
```

The first rebuilds OO33's hand-checked gold and refuses to write it unless every quoted value is
still in the paragraph it cites. The second reports how much of each gold record can be found in
the order it was made from — which is the ceiling for any extractor that refuses ungrounded
values, and necessary context for reading the scores.

---

### A3) Strategy comparison, and the pipeline hierarchy

**Command:**

```bash
uv run python scripts/compare_strategies_v2.py OO33_unprotected
```

The four strategies of the v1 comparison, rebuilt against the ten tables:

| strategy | v1 name | model calls | what it does |
|---|---|---|---|
| `whole` | single call | 10 | each table asked for separately, every pass given the whole order |
| `grounded` | staged four-pass | one per routed (group, table) | deterministic paragraph split, narrow calls, span-verified |
| `per_unit` | per-unit agents | 1 + N | a roster pass, then one agent per unit |
| `hybrid` | hybrid | grounded + 1 (+ N) | grounded, then agents only for units it missed |

The pipelines are declared as data in `app/pipeline_spec.py` and executed by `app/strategies.py`,
so the hierarchy can be serialised without drifting from what runs:

```bash
uv run python scripts/pipeline_json.py
```

prints each strategy as a tree and writes `assets/pipelines/opord_pipeline_v2.json`
(strategy → stages → steps, each step tagged model / deterministic / gate / artifact, plus the
ten-table target schema). It resolves every function the declaration names and refuses to write
the file if one is missing.

---

### A4) The neural router, and its training log

**Command:**

```bash
uv run python scripts/train_router.py --epochs 1000 --patience 200
```

Routing — paragraph → which of the ten tables it can fill — is the one decision in the pipeline
that is a hand-written table of section names (`app.grounded.route`). It is exact on the orders
it was written against and silent on anything worded differently, which makes it the natural
place to compare a learned model against.

The network: `sentence-transformers/all-MiniLM-L6-v2`, **frozen**, embedding the paragraph and
its heading path, plus seven structural scalars → 775-d → a trained 128-unit hidden layer →
sigmoid over the ten tables. Nothing fine-tunes a language model; 22 million parameters cannot be
fit on a few hundred paragraphs, so the ~100k parameters above the encoder are what is trained.

Build the training set first, from the verified mappings:

```bash
uv run python scripts/build_router_dataset.py --mappings results/grounded
```

OO33's labels come from its hand-marked `*.provenance.json`; the other orders' come from the
pipeline's own verified output, which is distillation, and each row records which it is.

Evaluation is **leave-one-document-out**: a random split of paragraphs leaks, because paragraphs
from one order resemble each other. The baseline is the hand-written router scored on the same
held-out paragraphs.

Outputs under `results/neural_router/`: `training_log.jsonl` (one object per epoch per fold —
train loss, held-out loss, precision, recall, F1), `train.log`, `report.md`, `router.pt`.

To use it in the pipeline instead of the rules:

```bash
OPORD_ROUTER=union uv run python scripts/run_grounded.py OO33_unprotected
```

`rules` (default) · `neural` (the model alone) · `union` (every table either proposes).

---

### B) Run batch evaluation (models × examples)

**Command:**

```bash
QUIET=1 PIPELINE_STRICT=0 uv run python legacy/v1/run_batch_eval.py
```

> This is the **v1** batch evaluation, and it scores against the retired nested record. It moved
> to `legacy/v1/` with the rest of that lane; `scripts/compare_strategies_v2.py` (A3) is the
> ten-table equivalent.

**Outputs:**

- `results_model_eval.csv`
- `results_model_eval.json`

> Note: examples come from `EXAMPLES` (comma-separated, default `BN_OPORD_EASY_3`); the model list is `runs` in `legacy/v1/run_batch_eval.py`.

---

### C) Test retriever (debug what RAG is returning)

**Command:**

```bash
RAG_DEBUG=1 uv run python scripts/test_retriever.py
```

Shows:

- what got indexed (manifest)
- which chunks are retrieved (schema/lexicon/docs/examples)

---

### D) Rebuild vector store (FAISS/Chroma)

**Command:**

```bash
uv run python scripts/rebuild_vectorstore.py
```

Replaces the existing index; run it after changing anything the RAG store ingests (`assets/rag_docs`, schema, lexicon, examples).

---

### E) Single-command lane (one sentence-level command → JSON)

```bash
uv run python main.py single --text "D Company will capture Kigali West BY 0245 hrs 11 Feb 25."
uv run python main.py single --interactive
uv run python main.py single --csv legacy/data/single_command.csv
```

Classifies the command into a bucket (one per `assets/schema/single_commands/<bucket>_schema.json`: `MOVE`, `CAPTURE`, `ADDITIONAL-SET`), extracts JSON using that bucket's schema + `<bucket>_constraints.md`, validates it against the schema, and saves it to the `single_commands` table. Needs an LLM backend (`ollama`, `groq` or `openrouter`). Details: `docs/single_command_pipeline.md`.

---

### F) Celery worker (async conversion over Redis)

```bash
uv run --extra worker celery -A oporder_worker worker --loglevel=info
```

Registers task `opord.convert_transcript(transcript, mode)` with `mode="dialogue"` (single command) or `mode="opord"` (full OPORD text). Needs a running Redis at `CELERY_BROKER_URL` / `CELERY_RESULT_BACKEND`.

---

### G) Test console (web UI)

```bash
uv run python webapp/server.py
```

Open the URL it prints: http://127.0.0.1:8000, or the next free port if 8000 is taken (`--port` picks another). Three tabs:

- **Single command**: type a command or pick one of the labelled `single_command.csv` samples. Shows the bucket, whether it matches the dataset label, schema-validation errors (offending fields highlighted), and the extracted fields/JSON.
- **Full OPORD**: run an example from `assets/examples`, upload a `.docx`/`.txt`, or paste text. Shows validation errors/warnings, field-match scores against the gold JSON when one exists, and the generated JSON.
- **History**: recent `opord_runs` and `single_commands` rows; click one to see its JSON.

Pick the backend and model in the header (defaults come from `.env`; keys are never sent to the browser). The `gold` backend replays the gold JSON of the OPORD examples, so the full-OPORD flow works without any API key. Runs are saved to the DB just like CLI runs.

---

### H) Single-command accuracy evaluation

```bash
uv run python scripts/generate_single_commands.py
uv run python scripts/eval_single_commands.py --limit 25
```

The first builds `assets/eval/single_command_eval.jsonl`: the 118 unique labelled CSV commands plus template-generated commands whose field values are known (500 in total, shuffled). The second runs the first N through the pipeline and scores bucket accuracy (per-bucket recall/precision and a confusion matrix), schema validity, and field accuracy on the generated commands.

Every command and each run summary are appended to `logs/evaluation.log`; the full tables and the list of failures are in `results/single_command_eval/<run>/report.md`. Each command costs 2 LLM calls. If the provider's daily limit is hit (OpenRouter's free tier allows only a small daily quota), the run stops cleanly; continue it later with `--run-name <run> --resume`.

**How accuracy is defined:** field accuracy counts only fields that have a value in the gold. Fields the gold leaves empty are reported separately as *empty-field discipline*, so correctly leaving a field empty can no longer inflate the score.

---

### I) Self-improvement loop

```bash
uv run python scripts/auto_improve.py --rounds 2 --dev 6 --test 6 --budget 40
```

Each round measures accuracy on a dev split, mines the failures into corrected examples and short rules, measures again with them in place, and keeps the new working memory only if it scores **better on a held-out test split that is never used for tuning**. A tie is a rejection, because a gain on dev alone is memorisation of the mined examples.

Accepted versions are written to `assets/eval/learned_hints.json`, which `app/learned_hints.py` feeds into the classification and extraction prompts on the next run — so an improvement applies without retraining. `LEARNED_HINTS=0` ignores the file, which is how you measure a baseline.

Every round is appended to `logs/evaluation.log`, with `history.json`, `report.md` and `state.json` under `results/auto_improve/`. `--budget` caps the number of LLM requests, and the splits and baselines persist, so a run cut short by the daily quota carries on where it stopped.

---

### J) Multi-agent lane, and the Wargaming UI it serves

Two processes. The pipeline first:

```bash
cd New && ../.venv/bin/python -m LLM_SERVING.multiagent_server
```

Then the UI:

```bash
cd New/Wargaming-UI && npm install && npm run dev
```

The pipeline serves `http://127.0.0.1:8002`, the UI `http://localhost:5174`, and Vite proxies
`/api/v1/opord` between them. The badge in the UI's title bar reads the pipeline's status before
you upload anything, so a missing model server is visible rather than silent.

**What it does differently.** The other two lanes read the order as a document. This one reads it
as a set of units: a deterministic sieve finds the subordinate units and slices the order into
their text, one agent is created per unit, each agent answers only from its own slice, and peers
judge each other's rows — every committed change is recorded in an audit trail with the unit that
proposed it. Rows a unit's slice cannot support are flagged `grounded: false` rather than kept.

Four endpoints under `/api/v1/opord`:

| endpoint | purpose |
|---|---|
| `GET pipeline-status` | whether the pipeline imports **and** the model server answers |
| `POST extract-text` | decrypt and read an order; survey its units without calling a model |
| `POST multiagent-parse` | run the agents over text |
| `POST unit-pipeline` | run the agents over an uploaded file, and return all ten tables |

Measured on `assets/examples/OO33_unprotected/OO33_unprotected.docx` with `llama3.2`:

```
7 units found, Artillery gated by the sieve at zero model cost
16 tasks, 11 committed peer changes, 1 row gated
11 of 16 tasks timed - 5 stated in the order, 6 inherited from the unit each supports
67 columns, 73 rows across the ten tables
~35 s end to end
```

A supporting unit rarely carries its own DTG, because its time is the supported unit's time.
Timing propagates along that relation for exactly two passes, so chains resolve but cannot loop,
and an inherited time is marked `ET` and names its source. No start is invented to match a
deadline: `by` and `NLT` are ends, and an order that states no start shows none.

Requires a local Ollama with the model named by `OLLAMA_MODEL` (default `llama3.2`). Point the UI
at another pipeline host with `VITE_PIPELINE_TARGET=http://host:8002 npm run dev`.

> **Scope.** The parsing engine is tracked here: `New/LLM_Parsing/`, whose `unit_pipeline/`
> holds the orchestrator, the unit finder and slicer, the registry and the four agent types.
> So is the integration layer — the `LLM_SERVING` adapter, its routes, and the four new
> `opOrder` components. The **Wargaming UI itself is not published here**: it is a teammate's
> codebase, so the second command above assumes a checkout that already has it. The engine is
> published whole because `LLM_Parsing/__init__.py` imports its sibling lanes eagerly, so a
> partial copy will not import. There is no TimingAgent in the pipeline: the
> propagation described above is deterministic, and `pipeline-status` reports `timing_agent:
> false`. Full description, measurements and known gaps: `New/INTEGRATION.md`.

---

## Environment flags (env vars)

### 1) Example selection

- `EXAMPLE_ID`

  - **Full form:** Example Identifier
  - **Meaning:** selects which folder under `assets/examples/<EXAMPLE_ID>/` to run

### 2) LLM selection

- `LLM_BACKEND`

  - **Full form:** Large Language Model Backend
  - **Meaning:** which LLM provider to call
  - **Allowed (current):** `openrouter`, `groq`, `ollama`, `gold`

- `OPENROUTER_MODEL`

  - **Full form:** OpenRouter Model
  - **Meaning:** model name used when `LLM_BACKEND=openrouter`

- `GROQ_MODEL`

  - **Full form:** Groq Model
  - **Meaning:** model name used when `LLM_BACKEND=groq`

- `OLLAMA_MODEL`

  - **Full form:** Ollama Model
  - **Meaning:** local model name used when `LLM_BACKEND=ollama`

- `OLLAMA_THINK`

  - **Meaning:** `0` (default) tells reasoning models to answer without a `<think>` block. On an M1, one extraction took 5m55s with thinking on and 17s with it off, and the thinking run returned empty fields. `1` re-enables it.

- `OLLAMA_NUM_CTX`

  - **Meaning:** context window for Ollama requests (default 4096). The single-command prompt is ~2,000 tokens, so raise this only if learned hints make prompts longer.

**Running fully offline.** `brew install ollama`, then `ollama serve` and `ollama pull qwen3:4b` (2.5 GB), and set `LLM_BACKEND=ollama` with `OLLAMA_MODEL=qwen3:4b` in `.env`. The single-command lane sends the bucket's JSON schema with every request, so Ollama constrains the reply to that shape. On 8 GB RAM stay at 3–4B: 12–14B models do not fit. `llama3.2` was tried and rejected — it copies the example values out of the constraints file into its answer.

- `LLM_FULL_SCHEMA`

  - **Full form:** Large Language Model Full Schema
  - **Meaning:** `1` = pass full schema JSON into prompt; `0` = reduced schema prompt (if implemented)

### 3) Output control

- `QUIET`

  - **Full form:** Quiet Mode
  - **Meaning:** `1` = suppress large JSON printing to terminal; `0` = print JSON

- `PIPELINE_STRICT`

  - **Full form:** Pipeline Strict Mode
  - **Meaning:** `1` = raise error if validation fails; `0` = save-and-mark (still saves output)

- `SAVE_PRED_FILES`

  - **Full form:** Save Prediction Files
  - **Meaning:** `1` = save `pred.json` + `report.json` under `results/preds/<doc_id>/`; `0` = do not

### 4) RAG / Vector store

- `VECTOR_BACKEND`

  - **Full form:** Vector Store Backend
  - **Meaning:** which vector DB to use (e.g., `faiss` or `chroma`)

- `EMBED_MODEL_NAME`

  - **Full form:** Embedding Model Name
  - **Meaning:** embedding model used for indexing and retrieval

- `CHUNK_SIZE`

  - **Full form:** Chunk Size
  - **Meaning:** max characters/tokens per chunk (depends on implementation)

- `CHUNK_OVERLAP`

  - **Full form:** Chunk Overlap
  - **Meaning:** overlap between chunks to reduce boundary loss

- `RAG_DEBUG`

  - **Full form:** Retrieval-Augmented Generation Debug
  - **Meaning:** `1` = print manifest + retrieved chunks; `0` = normal

- `RAG_EXAMPLE_MAX`

  - **Full form:** Retrieval-Augmented Generation Example Maximum
  - **Meaning:** number of examples ingested into the RAG index (default stays unchanged unless set)

### 5) Single-command results DB

- `PG_HOST`, `PG_PORT`, `PG_DB`, `PG_USER`, `PG_PASSWORD`

  - **Full form:** PostgreSQL connection settings
  - **Meaning:** where the `single_commands` table lives (`extracted_json` stored as JSONB). Leave `PG_HOST` empty to use the local SQLite file `opord2json.db`.

### 6) Celery worker

- `CELERY_BROKER_URL`, `CELERY_RESULT_BACKEND`

  - **Meaning:** Redis URLs used by `oporder_worker.py` (defaults `redis://127.0.0.1:6379/0` and `/1`)

All flags and their defaults are listed in `.env.example`.

---

## Where outputs are stored

### A) SQLite DB (run history)

- File: `opord2json.db`
- Table: `opord_runs`
- Stores: `doc_id`, `model_name`, `json_output`, `is_valid`, `validation_errors`, `validation_warnings`, `created_at`
- Table: `single_commands` (single-command lane; moves to PostgreSQL when `PG_HOST` is set)
- Stores: `raw_command`, `bucket_type`, `extracted_json`, `is_valid`, `validation_errors`, `created_at`

### B) Prediction JSON files (optional)

If `SAVE_PRED_FILES=1`, files are saved under:

- `results/preds/<doc_id>/000123__<model>__pred.json`
- `results/preds/<doc_id>/000123__<model>__report.json`

### C) Batch metrics

- `results_model_eval.csv`
- `results_model_eval.json`

---

## Useful SQLite queries

### 1) Latest runs

```bash
sqlite3 opord2json.db "SELECT id, doc_id, model_name, is_valid, created_at FROM opord_runs ORDER BY id DESC LIMIT 10;"
```

### 2) Latest JSON for a specific OPORD + model

```bash
sqlite3 opord2json.db "
SELECT json_output
FROM opord_runs
WHERE doc_id='BN_OPORD_EASY_3' AND model_name='qwen/qwen-2.5-7b-instruct'
ORDER BY id DESC
LIMIT 1;
" | python -m json.tool
```

---

## Troubleshooting

### “ModuleNotFoundError: No module named 'app'”

Run scripts from the repo root with:

```bash
uv run python scripts/<script>.py
```

and ensure `scripts/<script>.py` contains the `sys.path` bootstrap block at the top.

---
