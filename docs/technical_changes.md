# Technical Change Documentation: Original vs Current Code

This document compares the code **as received** (the `OpOrd_to_JSON-Nikhil_dev` folder, snapshotted on 2026-09-11 before any edits) with the **current** code. For every area it records what the original code did, what changed, why, and how it works now.

Scope: backend and pipeline code, schemas, configuration, scripts and evaluation tooling. The browser test console (`webapp/`, `.claude/launch.json`) is out of scope.

---

## 1. System overview

The architecture is unchanged. The project has two conversion lanes that share one LLM client:

```text
FULL-OPORD LANE (app/pipeline.py)
  .docx / .txt OPORD
    -> RAG retrieval (Chroma / FAISS over schema, lexicon, guides, examples)
    -> LLM (ollama | groq | openrouter | gold)
    -> JSON extraction -> shape validator + semantic/lexicon validator
    -> SQLite table opord_runs  (+ optional results/preds/<doc_id>/*.json)

SINGLE-COMMAND LANE (app/single_command_pipeline.py)
  one sentence-level command
    -> LLM classification into a bucket (MOVE | CAPTURE | ADDITIONAL-SET)
    -> bucket schema + bucket constraints (assets/schema/single_commands/)
    -> LLM extraction -> JSON extraction -> schema validation      [validation is new]
    -> single_commands table (PostgreSQL or SQLite)                 [PostgreSQL is new]
```

Entry points (unchanged): `main.py opord ...`, `main.py single --text | --interactive | --csv`, `scripts/*.py`, and the Celery task in `oporder_worker.py`.

---

## 2. Summary of changes

| # | Area | Original | Current |
|---|---|---|---|
| 1 | Configuration | No `.env` / `.env.example`, although the docs referenced both | `.env.example` lists every setting; `.env` is created from it |
| 2 | Full-schema prompt | `LLM_FULL_SCHEMA` defaulted to 0, so API models never saw the exact JSON structure | `.env.example` sets 1 for API models (the code default stays 0 for small local models) |
| 3 | OpenRouter default model | `openai/gpt-oss-20b:free` (no longer listed by OpenRouter) | `nvidia/nemotron-3-super-120b-a12b:free` |
| 4 | LLM client | Backend dispatch copied into 3 functions; silent fallbacks; provider errors hidden | One dispatcher, clear errors, provider messages surfaced |
| 5 | Few-shot classification | Hardcoded to `MOVE` / `NON-MOVE`, so only 2 MOVE examples were ever sent | Up to 2 examples for **every** bucket that has a schema |
| 6 | JSON parsing | Failed when the model added text after the JSON | `extract_json()` tolerates fences and surrounding text; shared by both lanes |
| 7 | Single-command storage | SQLite only (docs claimed PostgreSQL) | PostgreSQL (JSONB) when `PG_HOST` is set, SQLite otherwise |
| 8 | Single-command validation | `is_valid` only meant "the reply parsed" | JSON Schema (Draft-07) validation; errors stored in `validation_errors` |
| 9 | Single-command schemas | Contradicted their constraint files | Reconciled: nullable fields and constraint-defined fields added |
| 10 | Recorded model name | First non-empty env var, so often wrong | Model of the active backend (`active_model_name()`) |
| 11 | Vector-store rebuild | Every rebuild duplicated all chunks (122 → 244) | Old collection dropped first (stays 122) |
| 12 | Paths | `data/opords` and `Store in RAG/` did not exist | `legacy/data/opords`, `assets/schema`, `assets/lexicon` |
| 13 | Celery worker | `celery` / `redis` not declared; broker URLs hardcoded | `worker` optional extra; URLs configurable |
| 14 | Evaluation | Only the full-OPORD batch evaluation | New labelled 500-command set and a single-command evaluator with logs |

---

## 3. Detailed changes

### 3.1 Configuration and environment

**`.env.example` (new file).** The original folder had no `.env` or `.env.example`, even though `docs/single_command_pipeline.md` told users to configure both. Without keys every API run failed; the old `results_model_eval.csv` shows three runs failing with `OPENROUTER_API_KEY missing`. The new template lists every setting the code reads, grouped as:

| Group | Variables |
|---|---|
| LLM backend | `LLM_BACKEND`, `LLM_TEMPERATURE`, `OPENROUTER_API_KEY`, `OPENROUTER_MODEL`, `GROQ_API_KEY`, `GROQ_MODEL`, `OLLAMA_HOST`, `OLLAMA_MODEL`, `LLM_FULL_SCHEMA` |
| Full-OPORD output | `QUIET`, `PIPELINE_STRICT`, `SAVE_PRED_FILES` |
| RAG | `VECTOR_BACKEND`, `EMBED_MODEL_NAME`, `CHUNK_SIZE`, `CHUNK_OVERLAP`, `RAG_DEBUG`, `RAG_EXAMPLE_IDS`, `RAG_EXAMPLE_MAX`, `RAG_K_FOR_LLM` |
| Single-command DB | `PG_HOST`, `PG_PORT`, `PG_DB`, `PG_USER`, `PG_PASSWORD` |
| Celery worker | `CELERY_BROKER_URL`, `CELERY_RESULT_BACKEND` |

`.env` is git-ignored and loaded automatically by `app/config.py`; variables already set in the shell take precedence.

**`LLM_FULL_SCHEMA=1` for API models.** With `0`, `_build_prompt()` sends `schema_reference.md` plus a list of required keys instead of the schema JSON. The shape validator demands the exact key structure, so API models invented their own layout. Measured on `BN_OPORD_EASYMED_1` with the same model (see §4.2): 182 errors with `0`, a valid document with `1`. The code default in `llm_client.py` is still `0`, which suits small local models; `.env.example` now sets `1`.

**OpenRouter default model.** `openai/gpt-oss-20b:free` no longer appears in OpenRouter's model list (checked on 2026-09-11), so the old default would fail even with a key. The new default, `nvidia/nemotron-3-super-120b-a12b:free`, is a free model with JSON-mode support and a 262k-token context. It is set in both `DEFAULT_MODELS` and `.env.example`.

**`pyproject.toml`.**

| Field | Original | Current |
|---|---|---|
| `description` | `"Add your description here"` | Project description |
| Optional dependencies | none | `worker = ["celery[redis]>=5.4"]` |

`uv.lock` was regenerated. The comparison shows **no existing version pin changed**; only the 13 worker packages were added (celery 5.6.3, kombu, billiard, vine, amqp, redis 6.4.0, click plugins, prompt-toolkit, wcwidth, tzdata, tzlocal). The default `uv sync` environment is unchanged.

**`requirements.txt`.** The file was UTF-16 encoded (the output of `pip freeze >` in Windows PowerShell), which grep, diff and GitHub treat as binary. It was re-encoded to UTF-8 with identical content (141 pins).

### 3.2 LLM client (`app/llm_client.py`)

| Behaviour | Original | Current |
|---|---|---|
| Backend dispatch | Copied into `generate_opord_json`, `llm_classify_command` and `generate_single_command_json` | One `_chat(messages)` dispatcher; `DEFAULT_MODELS` and `OPENAI_COMPAT_BACKENDS` tables |
| Missing API key during classification | Not checked: the HTTP 401 was swallowed and the command was classified as `MOVE` | `RuntimeError: OPENROUTER_API_KEY missing (set it in .env)` |
| Unsupported backend in the single-command lane (e.g. `gold`) | Classification silently returned `MOVE`, extraction returned `"{}"` | `ValueError: Unknown LLM_BACKEND='gold' for LLM calls (use ollama, groq or openrouter)` |
| HTTP errors | Only the status code | Status plus the provider's message (bad key, unknown model, rate limit) |
| Errors sent inside HTTP 200 bodies (OpenRouter free tier) | Crashed with `KeyError: 'choices'` | Raised as `HTTP <code> from <url>: <message>`, so callers can retry or stop |
| `content: null` replies | `TypeError` | Treated as an empty reply |
| Model name for logs and DB | Not available | `active_model_name()`: e.g. `OPENROUTER_MODEL` when `LLM_BACKEND=openrouter`, `"gold"` for gold |

**Few-shot examples (a bug).** The original `_get_few_shot_examples()` kept counters only for `MOVE` and `NON-MOVE`. The CSV has no `NON-MOVE` rows, so the classifier prompt always contained exactly **two MOVE examples and nothing else**; ADDITIONAL-SET and CAPTURE were never demonstrated. Now `_get_few_shot_examples(buckets)` collects up to `FEW_SHOT_PER_BUCKET = 2` examples for every bucket that has a schema file, normalizing CSV labels (`Capture` → `CAPTURE`). The prompt now carries `MOVE, ADDITIONAL-SET, MOVE, ADDITIONAL-SET, CAPTURE, CAPTURE`.

**Bucket handling.**
- `_get_available_buckets()` is now sorted, so the prompt order no longer depends on filesystem glob order.
- `_normalize_bucket()` maps model replies such as `Capture`, `additional set` or `additional_set` to the canonical names.
- An unknown bucket logs a warning and uses the documented fallback schema.

**Classification fallback.** The signature is now `llm_classify_command(command_text, fallback=True)`:
- *LLM call fails:* returns `MOVE` by default. With `fallback=False` the error is raised instead, so the evaluation script does not count a rate-limit error as a MOVE prediction.
- *Reply has no usable bucket:* still falls back to `MOVE`, since that is model behaviour.

### 3.3 JSON extraction (`app/utils.py`)

| | Original | Current |
|---|---|---|
| Full-OPORD lane | `_extract_json_text()` sliced from the first `{` or `[`, but `json.loads` failed with "Extra data" when the model added text after the JSON | `extract_json(raw)`: `json.JSONDecoder().raw_decode` from the first `{` or `[` |
| Single-command lane | Stripped only leading and trailing ```` ``` ```` fences | Same `extract_json()` |

Handled inputs: plain JSON, fenced JSON, text before and/or after the JSON. Invalid or truncated JSON still raises `json.JSONDecodeError`. Only the first candidate is decoded, so a truncated reply is never silently replaced by a nested fragment.

### 3.4 Full-OPORD pipeline (`app/pipeline.py`)

| Issue | Original | Current |
|---|---|---|
| Bare filenames | Looked in `data/opords/`, which no longer exists, so `main.py opord example_battalion_opord.txt` failed with "OPORD file not found" | Looks in `legacy/data/opords/` |
| Recorded `model_name` | First non-empty of `OPENROUTER_MODEL`, `GROQ_MODEL`, `OLLAMA_MODEL`, `LLM_BACKEND`, so a gold run was recorded under the OpenRouter model name whenever that variable was set | `active_model_name()` of the backend actually used |
| Text mode with gold | `run_pipeline_for_text()` did not pass `doc_id`, so gold mode always failed | `doc_id` is passed, so gold works when `doc_id` names an example |
| JSON parsing | `_extract_json_text()` + `json.loads` | `extract_json()` (§3.3) |

### 3.5 Single-command pipeline (`app/single_command_pipeline.py`)

**Persistence.** The docs described PostgreSQL storage through `get_pg_conn()` and `PG_*` variables, but the code only wrote to SQLite. It now does both:

```text
_save_single_command_to_db(...)
  -> get_pg_conn()        PG_HOST set?  -> psycopg2.connect(host, port, dbname, user, password, connect_timeout=5)
       |                                   -> _save_to_pg()      (JSONB, transaction via `with conn`)
       +-> None           PG_HOST empty -> _save_to_sqlite()  (opord2json.db)
```

| Column | Original (SQLite) | Current SQLite | Current PostgreSQL |
|---|---|---|---|
| `id` | INTEGER PK AUTOINCREMENT | same | SERIAL PRIMARY KEY |
| `raw_command` | TEXT | TEXT | TEXT |
| `bucket_type` | TEXT | TEXT | TEXT |
| `extracted_json` | TEXT | TEXT | **JSONB** |
| `is_valid` | INTEGER, meaning "parsed" | INTEGER, meaning "parsed **and** schema-valid" | BOOLEAN |
| `validation_errors` | — | **TEXT (JSON list), new** | **JSONB, new** |
| `created_at` | TEXT `datetime('now')` | same | TIMESTAMPTZ `now()` |

Existing tables are migrated in place: SQLite through a `PRAGMA table_info` check plus `ALTER TABLE`, PostgreSQL through `ADD COLUMN IF NOT EXISTS`. As before, a database failure only logs a warning; the result is still returned.

**Schema validation.** `_schema_errors()` validates the extracted object against the bucket schema with `jsonschema.validators.validator_for`, which selects Draft-07 from each schema's `$schema`. It checks required keys, types, enums and `additionalProperties: false`, and produces readable messages:

```text
$: Additional properties are not allowed ('heading' was unexpected)
$.location: None is not of type 'string'
```

A reply that is not JSON is stored as `{"raw_output": "..."}` with the error `Model output is not valid JSON: ...`.

**API.**

| Function | Returns | Used by |
|---|---|---|
| `run_single_command_pipeline(text)` (unchanged signature) | `(bucket, extracted_json)` | `main.py`, CSV processing, Celery worker |
| `run_single_command_detailed(text, classify_fallback=True)` (new) | `{bucket, extracted, is_valid, validation_errors, used_fallback_schema, row_id, db_error}` | evaluation script |

`print()` warnings were replaced with the shared application logger.

### 3.6 Single-command schemas (`assets/schema/single_commands/`)

Both the schema and its constraints file are sent to the model. In the original they contradicted each other. For example, the constraints said "if absent, set `route` to null" while the schema allowed only strings, and they defined `start_time`, `end_time` and `purpose` while the schema's `additionalProperties: false` rejected them. A model that followed the constraints therefore always failed validation. The changes only add fields or relax types; no field was removed:

| Schema | Change |
|---|---|
| `move_schema.json` | `to`, `route`, `eta`, `conditions` → `["string","null"]`; **added** `start_time`, `end_time`, `purpose` (nullable) |
| `capture_schema.json` | `action` enum `["Capture"]` → `["CAPTURE"]` (the constraints require `CAPTURE`); `objective` nullable; **added** `start_time`, `end_time` |
| `additional_set_schema.json` | `instructions`, `time_window`, `conditions` → nullable |

Evidence: the same constraint-following outputs checked against the old and new schemas.

| Output | Errors under the original schema | Errors under the current schema |
|---|---|---|
| CAPTURE with `"action": "CAPTURE"`, `end_time` | extra `start_time` / `end_time` not allowed; `'CAPTURE' is not one of ['Capture']` | none |
| MOVE with `to: null`, `eta: null`, `start_time` / `end_time` / `purpose` | extra keys not allowed; `$.eta` and `$.to` `None is not of type 'string'` | none |
| ADDITIONAL-SET with `location: null` and an invented key `heading` | 2 errors | the same 2 errors (still correctly rejected) |

### 3.7 Vector store (`app/rag_store.py`)

| | Original | Current |
|---|---|---|
| Rebuild (`rebuild=True`, `scripts/rebuild_vectorstore.py`) | `Chroma.from_documents()` on the existing persist directory **appended** to the collection: one rebuild took the store from 122 to 244 chunks, duplicating every retrieval candidate | The existing collection is deleted first (`delete_collection()`); after two rebuilds the store still holds 122 chunks |
| Chroma import fallback | `except Exception`: any runtime error with `langchain_chroma` silently re-ran the whole build with the community class | Falls back only on `ImportError` |

The FAISS path is unchanged; `save_local()` already overwrote the index.

### 3.8 Validators and evaluation scripts

| File | Original | Current |
|---|---|---|
| `assets/validators/battalion_schema_shape_validator.py` | Command-line `SCHEMA_PATH` pointed to `assets/Store in RAG/battalion_opord_schema_v1.json`, which does not exist | `assets/schema/battalion_opord_schema_v1.json` |
| `assets/validators/battalion_schema_validator.py` | `load_lexicon()` looked in `assets/Store in RAG/`, found nothing and returned `{}`, silently skipping the lexicon checks | `assets/lexicon/battalion_opord_lexicon_v1.json` |
| `scripts/battalion_opord_eval.py` | Running it directly failed with `ModuleNotFoundError: No module named 'assets'`; default template and lexicon paths pointed to `Store in RAG/` | Adds the project root to `sys.path`; defaults point to `assets/` |

The pipeline itself was unaffected, because it passes the schema and lexicon objects to the validators. Only command-line use was broken.

### 3.9 Celery worker (`oporder_worker.py`)

| | Original | Current |
|---|---|---|
| Dependencies | `celery` and `redis` missing from `pyproject.toml`, so importing the module failed with `ModuleNotFoundError: No module named 'celery'` | `worker` extra: `uv run --extra worker celery -A oporder_worker worker --loglevel=info` |
| Broker and result backend | Hardcoded `redis://127.0.0.1:6379/0` and `/1` | `CELERY_BROKER_URL` / `CELERY_RESULT_BACKEND`, with the same defaults |

The task `opord.convert_transcript(transcript, mode)` is unchanged: `mode="dialogue"` runs the single-command lane, `mode="opord"` the full-OPORD lane on raw text.

### 3.10 New: single-command evaluation toolkit

Originally the only accuracy tooling was the full-OPORD batch evaluation (examples vs gold JSON). The single-command lane had a labelled CSV, but nothing measured its accuracy.

**`scripts/generate_single_commands.py`** builds `assets/eval/single_command_eval.jsonl`: 500 rows, seed 42, shuffled so that a partial run is still a representative mix.

| Source | Rows | Ground truth |
|---|---|---|
| `dataset`: unique rows of `legacy/data/single_command.csv` | 118 (MOVE 48, ADDITIONAL-SET 58, CAPTURE 12) | bucket label only |
| `synthetic`: commands built from templates | 382 (MOVE 128, ADDITIONAL-SET 127, CAPTURE 127) | bucket label and expected field values |

In `gold`, a string or list is the expected value, `null` means the field must be empty, and `true` means a free-text field (`purpose`, `conditions`, `instructions`) must be filled. The templates vary:
- units (30) and locations
- routes
- times (`NLT`, `BY`, `EBNLT`, ETA)
- attached troops, sub-objectives, FUP grids and phases
- phrasing, e.g. "will move from the FUP … and capture", which is labelled CAPTURE as in the CSV

**`scripts/eval_single_commands.py`** runs each row through `run_single_command_detailed(..., classify_fallback=False)` and measures:

| Metric | Definition |
|---|---|
| Classification accuracy | Predicted bucket equals the label (all rows), with per-bucket recall and precision and a confusion matrix |
| Schema-valid rate | The pipeline's `is_valid` (parsed and schema-valid) |
| Field accuracy | Share of scored fields that match, on synthetic rows whose bucket was predicted correctly |
| Fully correct | Synthetic rows with the right bucket, a valid schema and every scored field matching |
| Latency | Mean, median and max seconds per command (2 LLM calls each) |

Scoring rules:
- Text is normalized (lowercase, punctuation removed, filler words such as *the, until, by, NLT, EBNLT, via, attached, grid* dropped), then matched exactly or by token F1 ≥ 0.8.
- `time_type` must match exactly (`BY` vs `EBNLT`); lists such as `sub_objectives` match as sets.
- Overlapping time fields count in either place: MOVE `eta` ↔ `end_time`, CAPTURE `time` ↔ `end_time`.
- For MOVE commands without an origin, `from = "current Location"` counts as empty, because `move_constraints.md` instructs exactly that.

Outputs per run:
- `results/single_command_eval/<run>/results.jsonl`: one line per command, written as soon as it finishes
- `summary.json` and `report.md`: tables, misclassified commands, schema-invalid outputs, field mismatches
- `logs/evaluation.log`: one line per command plus a summary line per run

Robustness:
- HTTP 429, 5xx and timeouts are retried with backoff (20 s, doubling, 4 retries).
- Daily-quota and configuration errors stop the run cleanly; unrecorded commands are retried with `--resume`.
- `--report-only` rebuilds the report without calling the LLM.
- An existing run is never overwritten unless `--resume` is given.

### 3.11 Documentation updates

| File | Change |
|---|---|
| `README.md` | `.env` setup step; sections E (single-command lane), F (Celery worker), H (evaluation); settings groups 5 (PostgreSQL) and 6 (Celery); `single_commands` table under outputs; accurate batch-evaluation note |
| `docs/single_command_pipeline.md` | Buckets are `MOVE`, `CAPTURE`, `ADDITIONAL-SET` (the documented `non_move_schema.json` never existed); few-shot examples per bucket; §9 parsing and schema validation; §10 PostgreSQL or SQLite, new column |
| `docs/single_command_generation_overall_flow.md` | Schema validation, SQLite fallback, `validation_errors`, CAPTURE files |

---

## 4. Verification and results

### 4.1 Checks without an LLM

These were run on a copy of the project, so the real database, logs and results were not touched. Each row was measured on both the original and the current code:

| Check | Original code | Current code |
|---|---|---|
| Gold full-OPORD run (`BN_OPORD_EASY_3`) | valid | valid; recorded as model `gold` even with `OPENROUTER_MODEL` set |
| `main.py opord example_battalion_opord.txt` | `OPORD file not found` | resolved from `legacy/data/opords/` |
| `scripts/battalion_opord_eval.py GOLD GOLD` | `ModuleNotFoundError: No module named 'assets'` | all 6 metrics 1.0 |
| Chroma rows after rebuilding | 244 after one rebuild (was 122) | 122 after two rebuilds; retrieval returns 6 chunks |
| Importing `oporder_worker` | `ModuleNotFoundError: No module named 'celery'` | imports with the extra; both task modes run |

Also verified on the current code:
- The validator command-line tools report 0 errors and 0 warnings on a gold JSON.
- The batch evaluation scores 1.0 everywhere with the gold baseline.
- The classifier prompt carries MOVE, ADDITIONAL-SET and CAPTURE examples.
- The `gold` backend in the single-command lane gives a clear error.
- An unreachable PostgreSQL host only logs a warning.
- `uv sync --dry-run` reports no changes to the default environment.

The single-command lane was also run end to end over HTTP against a local stub LLM:
- fenced replies with trailing text parsed
- invalid outputs produced specific validation errors
- non-JSON replies were stored as `raw_output`
- old tables gained the `validation_errors` column

### 4.2 Real LLM results (OpenRouter, `nvidia/nemotron-3-super-120b-a12b:free`)

**Full OPORD, `BN_OPORD_EASYMED_1`:**

| Setting | Valid | Errors | Mission fields vs gold | Task fields vs gold | Unit fields vs gold | Time |
|---|---|---|---|---|---|---|
| `LLM_FULL_SCHEMA=0` (original default) | no | 182 | 11% | 25% | 0% | — |
| `LLM_FULL_SCHEMA=1` | **yes** | **0** | **56%** | **55%** | 0% | 105 s |

Units score 0% because the scorer pairs units by `unit_id`. The model found all four units but named them `BN_12`, `COY_A`, `COY_B` and `COY_C`, where the gold file uses `12_Inf_Bn`, `A_Coy`, `B_Coy` and `C_Coy`. The same naming costs points on each task's `unit` field.

**Single-command evaluation, run `first25_nemotron`:** 25 commands were planned to fit the free-tier daily quota, and the run was stopped after **15** were recorded (12 synthetic, 3 from the CSV).

| Metric | Result |
|---|---|
| Classification accuracy | **100%** (ADDITIONAL-SET 6/6, CAPTURE 6/6, MOVE 3/3) |
| Schema-valid outputs | **100%** |
| Field accuracy (12 synthetic rows) | **98.5%**: every field 100% except CAPTURE `objective`, 83.3% (5/6) |
| Fully correct (bucket, schema and all fields) | **91.7%** (11 of 12) |
| Latency per command | mean 14.9 s, median 12.6 s, max 51.0 s |

The run also hit two errors reported inside the response body and one `502 Upstream error ... Service temporarily overloaded`. With the current client these are retried rather than crashing. The one field mismatch was command `c0008` ("Bravo Company and attached troops will capture Objective Phoenix, to include Phoenix North, …"). The model returned `objective: "Phoenix"` instead of `"Objective Phoenix"`, dropping the word "Objective" although the constraint examples keep it ("Objective Iron"). To evaluate the remaining 10 commands:

```bash
uv run python scripts/eval_single_commands.py --limit 25 --run-name first25_nemotron --resume
```

Fifteen commands is a small sample, and most were template commands, which are easier than the free-form CSV commands. Treat these numbers as a first indication, not a final accuracy figure.

---

## 5. Known limitations and open issues

- **PostgreSQL**: the code path has not run against a live server (there was no PostgreSQL or Docker daemon on the development machine). Connection-failure handling was tested; the SQL uses standard PostgreSQL ≥ 9.6 syntax.
- **Backends**: only OpenRouter was tested with a real model. The Groq default (`llama-3.1-8b-instant`) was not verified; the Ollama path was tested only with a stub.
- **Free-tier limits**: the OpenRouter key is on the free tier, which allows only a small number of free-model requests per day. A single command needs 2 requests and a full OPORD needs 1. Evaluating all 500 commands needs credits, another provider or a local model.
- **CAPTURE time fields**: the schema now carries both `time_type`/`time` (original) and `start_time`/`end_time` (from the constraints). One representation should be chosen.
- **`move_constraints.md` contradicts itself**: it says "do not infer current position" but also "if absent, set `from` to `current Location`". Its `action` rules also conflict ("MOVE action only" vs "moves, advances or relocates").
- **ID naming**: unit and task IDs are free-form, so matching against gold by ID under-reports correct extractions (§4.2). Options: match units by name in `scripts/battalion_opord_eval.py`, or give the model the ID convention in the prompt.
- **Legacy code**: `legacy/db.py` and `legacy/schema_validator.py` import modules that do not exist. They are unused and were left untouched.
- **Deprecations**: LangChain warns that the community `HuggingFaceEmbeddings` and `Chroma` classes are deprecated. Installing `langchain-huggingface` and `langchain-chroma` makes `rag_store.py` use the maintained classes automatically.
- **API key**: the OpenRouter key was shared in a chat session and should be rotated.

---

## 6. File inventory (frontend excluded)

**New files**

| File | Purpose |
|---|---|
| `.env.example` | Settings template |
| `scripts/generate_single_commands.py` | Builds the labelled 500-command evaluation set |
| `scripts/eval_single_commands.py` | Single-command evaluator (metrics, log, report, resume) |
| `assets/eval/single_command_eval.jsonl` | The evaluation set |
| `docs/technical_changes.md` | This document |

**Modified files** (lines added / removed vs the original)

| File | + | − |
|---|---|---|
| `app/llm_client.py` | 114 | 100 |
| `app/single_command_pipeline.py` | 142 | 42 |
| `app/pipeline.py` | 10 | 48 |
| `app/rag_store.py` | 12 | 13 |
| `app/utils.py` | 13 | 0 |
| `assets/schema/single_commands/move_schema.json` | 20 | 8 |
| `assets/schema/single_commands/capture_schema.json` | 12 | 6 |
| `assets/schema/single_commands/additional_set_schema.json` | 6 | 6 |
| `assets/validators/battalion_schema_shape_validator.py` | 3 | 3 |
| `assets/validators/battalion_schema_validator.py` | 3 | 4 |
| `scripts/battalion_opord_eval.py` | 7 | 7 |
| `oporder_worker.py` | 3 | 2 |
| `pyproject.toml` | 7 | 1 |
| `docs/single_command_pipeline.md` | 18 | 14 |
| `docs/single_command_generation_overall_flow.md` | 11 | 4 |
| `README.md` | 77 | 1 |
| `requirements.txt` | re-encoded UTF-16 → UTF-8, same content | |
| `uv.lock` | regenerated: 13 worker packages added, no pins changed | |

The `README.md` count includes section G, which documents the web console.

**Local files, not version-controlled** (git-ignored): `.env` (contains the API key), `logs/evaluation.log`, `results/single_command_eval/`, `opord2json.db`.

---

## 7. Command reference

```bash
uv sync
cp .env.example .env                  # then add an API key
uv run python main.py opord BN_OPORD_EASY_3
uv run python main.py single --text "D Company will capture Kigali West BY 0245 hrs 11 Feb 25."
uv run python scripts/rebuild_vectorstore.py
QUIET=1 uv run python scripts/run_batch_eval.py
uv run python scripts/generate_single_commands.py
uv run python scripts/eval_single_commands.py --limit 25
uv run --extra worker celery -A oporder_worker worker --loglevel=info
```
