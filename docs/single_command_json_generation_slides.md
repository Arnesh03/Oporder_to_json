# Slide 1: Single Command JSON Generation

Core idea:
- Convert one short military command into clean, structured JSON.
- Also supports command datasets for repeatable evaluation.

What it enables:
- A user can type one command and immediately see the classified intent and JSON output.
- The system handles sentence-level commands without needing a full OPORD document.
- The flow is lightweight, modular, and easy to extend.
- Output should support structured extraction, querying, validation, storage, and eventual use in operational planning.

---

# Slide 2: Data Generation and Text Classification

Architecture Idea:
- Single-command examples are collected in a CSV dataset.
- Each row stores command text and its expected type.

Extraction Pipeline:
- Raw command is classified into a bucket.
- Bucket decides the expected JSON structure.
- Constraints guide consistent extraction.

Further Improvements:
- Add more command categories over time.
- Expand the CSV with edge cases and variants.
- Improve validation and confidence scoring.

---

# Slide 3: Constraints, Dynamic Buckets, and JSON Output

Constraint-guided extraction:
- Each command type can have extraction rules and field expectations.
- These constraints guide the model toward consistent JSON.
- The goal is not just valid JSON, but useful military-command structure.

Dynamic buckets:
- Buckets are not fixed forever.
- New command categories can be added later as the dataset grows.
- The same flow can support future types like defend, attack, support, resupply, or communicate.

Final output:
- Classified command type.
- Structured JSON for downstream storage, search, validation, or UI display.
