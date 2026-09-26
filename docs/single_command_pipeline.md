# Single Command Pipeline Flow

This document explains the single-command pipeline built for converting one sentence-level military command into structured JSON. It also records what has already been achieved in the project.

## Goal

The single-command flow handles short commands such as:

```text
Alpha Squad advance from Point Bravo to Grid 23X-Delta. ETA: 14:30 IST.
```

Instead of processing a full OPORD document, this path classifies one command into a command bucket, loads the matching schema and constraints, asks the LLM to extract structured data, and saves the result.

## Entry Points

Main CLI file:

```text
main.py
```

Supported single-command modes:

```bash
python main.py single --interactive
python main.py single --text "Alpha Squad advance from Point Bravo to Grid 23X-Delta. ETA: 14:30 IST."
python main.py single --csv legacy/data/single_command.csv
python main.py single
```

If no `--csv` path is supplied, the default CSV is:

```text
legacy/data/single_command.csv
```

## End-to-End Flow

### 1. User Starts Single-Command Mode

File:

```text
main.py
```

What happens:

- `main.py` creates the `single` command.
- It supports three modes: interactive input, direct text input, and CSV batch input.
- For CSV mode, it calls `process_csv(...)`.
- For direct or interactive mode, it calls `run_single_command_pipeline(...)`.

### 2. CSV Commands Are Read

File:

```text
scripts/process_csv_commands.py
```

Input file:

```text
legacy/data/single_command.csv
```

What happens:

- The CSV is opened with `csv.DictReader`.
- The command text is read from the `Command` column.
- Each command is passed to:

```text
app/single_command_pipeline.py
```

Function:

```text
run_single_command_pipeline(command_text)
```

### 3. Few-Shot Examples Are Loaded for Classification

File:

```text
app/llm_client.py
```

Function:

```text
_get_few_shot_examples()
```

Source file:

```text
legacy/data/single_command.csv
```

What happens:

- The same CSV is reused as training context for the classifier prompt.
- The code reads the `Command` and `Type` columns.
- It collects up to two examples for every bucket that has a schema file (labels are normalized, so `Capture` counts as `CAPTURE`).
- These examples are inserted into the classifier prompt so the LLM can understand how commands should be bucketed.

### 4. Available Buckets Are Detected Dynamically

File:

```text
app/llm_client.py
```

Function:

```text
_get_available_buckets()
```

Schema folder:

```text
assets/schema/single_commands/
```

Current bucket schema files:

```text
assets/schema/single_commands/move_schema.json
assets/schema/single_commands/capture_schema.json
assets/schema/single_commands/additional_set_schema.json
```

What happens:

- The code scans for files ending in `_schema.json`.
- File names are converted into bucket names.
- For example, `move_schema.json` becomes `MOVE`.
- `additional_set_schema.json` becomes `ADDITIONAL-SET`.
- This means new command types can be added without changing Python code.

### 5. The LLM Classifies the Command

File:

```text
app/llm_client.py
```

Function:

```text
llm_classify_command(command_text)
```

What happens:

- The LLM receives the raw command.
- It also receives the dynamically detected bucket list.
- It receives few-shot examples from the CSV.
- It returns JSON like:

```json
{"bucket": "MOVE"}
```

Supported backends:

```text
ollama
groq
openrouter
```

Configured through:

```text
.env
.env.example
```

### 6. Bucket-Specific Schema Is Loaded

File:

```text
app/single_command_pipeline.py
```

Function:

```text
_get_schema_text(bucket_type)
```

Schema folder:

```text
assets/schema/single_commands/
```

Examples:

```text
MOVE           -> assets/schema/single_commands/move_schema.json
CAPTURE        -> assets/schema/single_commands/capture_schema.json
ADDITIONAL-SET -> assets/schema/single_commands/additional_set_schema.json
```

What happens:

- The bucket name is normalized to lowercase.
- Hyphens are converted to underscores.
- The matching schema file is read.
- If no matching schema exists, a small fallback schema is used.

### 7. Bucket-Specific Markdown Constraints Are Loaded

File:

```text
app/single_command_pipeline.py
```

Function:

```text
_get_constraints_text(bucket_type)
```

Constraints folder:

```text
assets/schema/single_commands/
```

Current markdown constraints:

```text
assets/schema/single_commands/move_constraints.md
assets/schema/single_commands/capture_constraints.md
assets/schema/single_commands/additional_set_constraints.md
```

What happens:

- The pipeline looks for a file named `<bucket>_constraints.md`.
- For `MOVE`, it reads `move_constraints.md`.
- For `ADDITIONAL-SET`, it reads `additional_set_constraints.md`.
- If no constraints file exists, it continues with an empty constraints string.

### 8. The LLM Extracts JSON

File:

```text
app/llm_client.py
```

Function:

```text
generate_single_command_json(command_text, schema_text, constraints_text)
```

What happens:

- The LLM receives the selected JSON schema.
- If available, it also receives the bucket-specific markdown constraints.
- It receives the original command text.
- It is instructed to return only valid JSON.

### 9. JSON Is Parsed and Validated

File:

```text
app/single_command_pipeline.py
```

Function:

```text
run_single_command_pipeline(command_text)
```

What happens:

- Markdown fences or extra text around the JSON are ignored (`extract_json` in `app/utils.py`).
- The parsed JSON is validated against the bucket schema with `jsonschema` (Draft-07): required keys, types, enums, no extra keys.
- `is_valid = True` only if the JSON parses and matches the schema. Otherwise each problem is logged and saved in `validation_errors`, e.g. `$.location: None is not of type 'string'`.
- If parsing fails, the raw model output is stored under:

```json
{"raw_output": "..."}
```

and `is_valid = False`.

### 10. Result Is Saved to PostgreSQL (or SQLite)

File:

```text
app/single_command_pipeline.py
```

Functions:

```text
get_pg_conn()
_save_single_command_to_db(...)
```

Database configuration:

```text
.env
.env.example
```

Environment variables:

```text
PG_HOST
PG_PORT
PG_DB
PG_USER
PG_PASSWORD
```

Table:

```text
single_commands
```

Columns:

```text
id
raw_command
bucket_type
extracted_json
is_valid
validation_errors
created_at
```

What happens:

- If `PG_HOST` is set, results go to PostgreSQL; if it is empty, they go to the local SQLite file `opord2json.db` (same table and columns, JSON stored as text).
- The table is created if it does not exist (older tables get the `validation_errors` column added).
- The raw command is saved.
- The classified bucket is saved.
- The extracted JSON is saved as `JSONB`.
- The validity flag (parsed and schema-valid) and the list of validation errors are saved.
- If DB save fails, the pipeline logs a warning but still returns the result.

## Files Involved

Core pipeline:

```text
main.py
scripts/process_csv_commands.py
app/single_command_pipeline.py
app/llm_client.py
app/config.py
```

Input data:

```text
legacy/data/single_command.csv
```

Single-command schemas:

```text
assets/schema/single_commands/move_schema.json
assets/schema/single_commands/capture_schema.json
assets/schema/single_commands/additional_set_schema.json
```

Single-command markdown constraints:

```text
assets/schema/single_commands/move_constraints.md
assets/schema/single_commands/capture_constraints.md
assets/schema/single_commands/additional_set_constraints.md
```

Environment files:

```text
.env
.env.example
```

Project dependencies:

```text
requirements.txt
pyproject.toml
uv.lock
```

## What Has Been Achieved

- A separate single-command lane has been added alongside the full OPORD pipeline.
- The CLI supports direct text input, interactive input, and CSV batch input.
- CSV commands are read from `legacy/data/single_command.csv`.
- The classifier uses few-shot examples from the same CSV.
- Buckets are discovered dynamically from `assets/schema/single_commands/*_schema.json`.
- Bucket-specific JSON schemas are loaded automatically.
- Bucket-specific markdown constraints are supported.
- The extraction prompt changes depending on the classified bucket.
- The generated output is cleaned, parsed as JSON, and validated against the bucket schema.
- Results are saved to PostgreSQL in the `single_commands` table, or to the local SQLite DB when `PG_HOST` is not set.
- The DB table uses `JSONB`, so different command types can store different JSON shapes in one table.
- The pipeline is extensible: adding a new bucket mainly requires adding a new schema file, optional constraints file, and examples in the CSV.

## How to Add a New Command Type

Example: adding `DEFEND`.

1. Add a schema:

```text
assets/schema/single_commands/defend_schema.json
```

2. Optionally add constraints:

```text
assets/schema/single_commands/defend_constraints.md
```

3. Add examples to:

```text
legacy/data/single_command.csv
```

Use `DEFEND` in the `Type` column.

4. Run:

```bash
python main.py single --text "Bravo Company defend Hill 402 until relieved."
```

No Python code changes should be required for a new bucket if the schema naming convention is followed.
