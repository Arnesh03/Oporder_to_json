# Single Command JSON Generation Flow

## Objective

The single-command generation pipeline converts an individual natural-language military command into a structured JSON object. The system performs semantic classification, schema selection, constraint retrieval, language-model-based extraction, JSON parsing, and optional persistence.

The pipeline is designed for short command statements rather than complete OPORD documents.

Example input:

```text
Alpha Squad advance from Point Bravo to Grid 23X-Delta. ETA: 14:30 IST.
```

The generated JSON structure depends on the detected command category and the corresponding schema definition.

## System Flow

```text
Single Command Text
    |
    v
CLI Entry Point
    |
    v
Single Command Pipeline
    |
    v
Command Type Classification
    |
    v
Schema File Selection
    |
    v
Constraints File Selection
    |
    v
LLM-Based JSON Extraction
    |
    v
JSON Cleaning and Parsing
    |
    v
Database Save Attempt
    |
    v
Final JSON Output
```

## 1. Command Input Layer

The process begins when a user provides one command as plain text.

Entry file:

```text
main.py
```

Primary execution path:

```text
python main.py single --text "<single command text>"
```

Example:

```text
python main.py single --text "Alpha Squad advance from Point Bravo to Grid 23X-Delta. ETA: 14:30 IST."
```

At this stage, the command is treated as an atomic input unit. The system does not require surrounding OPORD context.

## 2. CLI Routing Layer

The command-line interface parses the user input and routes it to the single-command processing branch.

Relevant file:

```text
main.py
```

The direct text input is passed to:

```text
run_single_command_pipeline(command_text)
```

Implementation file:

```text
app/single_command_pipeline.py
```

This function acts as the central orchestration unit for classification, schema retrieval, constraint retrieval, extraction, parsing, and storage.

## 3. Command Type Classification

The first computational stage is command classification. The purpose of this step is to assign the raw command to a command bucket such as `MOVE` or `ADDITIONAL-SET`.

Classification function:

```text
llm_classify_command(command_text)
```

Implementation file:

```text
app/llm_client.py
```

The classifier receives the raw command text and returns a normalized command category.

Example classification result:

```json
{
  "bucket": "MOVE"
}
```

The resulting bucket determines which schema and constraints are used during extraction.

## 4. Schema File Discovery

After classification, the pipeline selects a JSON schema that corresponds to the detected command bucket.

Schema directory:

```text
assets/schema/single_commands/
```

Schema file naming pattern:

```text
<bucket_name>_schema.json
```

Examples:

```text
MOVE           -> assets/schema/single_commands/move_schema.json
ADDITIONAL-SET -> assets/schema/single_commands/additional_set_schema.json
```

The bucket name is normalized before file lookup:

```text
MOVE           -> move
ADDITIONAL-SET -> additional_set
```

The normalized name is then used to construct the schema file path.

Schema loading function:

```text
_get_schema_text(bucket_type)
```

Implementation file:

```text
app/single_command_pipeline.py
```

The schema provides the structural contract for the generated JSON. It defines expected fields, data types, nesting rules, and required properties.

If no schema file is found for the detected bucket, the system falls back to a minimal default schema.

## 5. Constraints File Retrieval

In addition to the JSON schema, the pipeline can load a bucket-specific markdown constraints file. The constraints file provides extraction rules that are more semantic and domain-specific than the schema alone.

Constraints directory:

```text
assets/schema/single_commands/
```

Constraints file naming pattern:

```text
<bucket_name>_constraints.md
```

Examples:

```text
MOVE           -> assets/schema/single_commands/move_constraints.md
ADDITIONAL-SET -> assets/schema/single_commands/additional_set_constraints.md
```

Constraints loading function:

```text
_get_constraints_text(bucket_type)
```

Implementation file:

```text
app/single_command_pipeline.py
```

The constraints file may define:

- Field interpretation rules
- Normalization requirements
- Valid value restrictions
- Domain-specific assumptions
- Output formatting requirements
- Ambiguity handling rules

For example, a `MOVE` constraints file can define how to interpret origin, destination, movement intent, time expressions, and unit identifiers. An `ADDITIONAL-SET` constraints file can define how supplemental parameters should be extracted and represented.

If no constraints file exists for the detected bucket, the pipeline continues with an empty constraints section. This means constraints are optional, but when present they improve consistency and reduce ambiguous extraction behavior.

## 6. Prompt Construction for JSON Extraction

The JSON extraction stage combines three inputs:

```text
1. Raw command text
2. Bucket-specific JSON schema
3. Bucket-specific markdown constraints
```

These inputs are passed to:

```text
generate_single_command_json(command_text, schema_text, constraints_text)
```

Implementation file:

```text
app/llm_client.py
```

The schema controls the formal output structure. The constraints file controls semantic interpretation. Together, they guide the LLM toward producing JSON that is both syntactically valid and operationally meaningful.

## 7. LLM-Based JSON Extraction

The language model receives the command, schema, and constraints. It then extracts relevant entities, actions, locations, timing details, and other command-specific attributes.

The expected model response is raw JSON only.

Example conceptual output:

```json
{
  "unit": "Alpha Squad",
  "action": "advance",
  "from": "Point Bravo",
  "to": "Grid 23X-Delta",
  "eta": "14:30 IST"
}
```

The exact keys depend on the selected schema file.

## 8. JSON Cleaning and Parsing

LLM responses may sometimes include markdown code fences. The pipeline removes common wrappers before parsing.

Examples of removed wrappers:

````text
```json
...
```
````

After cleanup, the response is parsed using:

```text
json.loads(raw_json_str)
```

The parsed JSON is then validated against the bucket schema with `jsonschema` (Draft-07).

If parsing and schema validation both succeed:

```text
is_valid = True
```

If either fails:

```text
is_valid = False
```

Each schema violation is logged and stored in `validation_errors`.

In the failure case, the raw model output is preserved in the following structure:

```json
{
  "raw_output": "<unparsed model response>"
}
```

This preserves observability and allows later debugging of malformed model responses.

## 9. Database Persistence

After parsing, the pipeline attempts to save the result to PostgreSQL. If `PG_HOST` is not set, the result is saved to the local SQLite database `opord2json.db` instead.

Persistence function:

```text
_save_single_command_to_db(raw_command, bucket_type, extracted_json, is_valid)
```

Implementation file:

```text
app/single_command_pipeline.py
```

Database connection function:

```text
get_pg_conn()
```

Environment variables:

```text
PG_HOST
PG_PORT
PG_DB
PG_USER
PG_PASSWORD
```

Target table:

```text
single_commands
```

Table fields:

```text
id
raw_command
bucket_type
extracted_json
is_valid
validation_errors
created_at
```

The extracted JSON is stored as `JSONB`, allowing different command categories to use different JSON structures while sharing one table.

If database persistence fails, the pipeline prints a warning and still returns the generated JSON to the user. Database failure therefore does not block command extraction.

## 10. Final Output

The final result is returned to the CLI and printed to the terminal.

The output includes:

```text
1. The detected command bucket
2. The generated JSON object
```

This output represents the system's structured interpretation of the original command.

## Core Files

```text
main.py
app/single_command_pipeline.py
app/llm_client.py
app/config.py
```

## Schema and Constraints Files

```text
assets/schema/single_commands/move_schema.json
assets/schema/single_commands/move_constraints.md
assets/schema/single_commands/capture_schema.json
assets/schema/single_commands/capture_constraints.md
assets/schema/single_commands/additional_set_schema.json
assets/schema/single_commands/additional_set_constraints.md
```

## Functional Summary

The single-command pipeline is a modular extraction system. It separates responsibilities into distinct stages:

- CLI input handling
- Command bucket classification
- Schema selection
- Constraints selection
- LLM-guided JSON generation
- JSON validation (parsing + bucket schema)
- Optional database persistence
- Terminal output generation

This architecture allows the extraction behavior to be extended by adding new schema and constraints files for additional command categories. The schema defines the structural format, while the constraints file defines domain-specific extraction behavior.
