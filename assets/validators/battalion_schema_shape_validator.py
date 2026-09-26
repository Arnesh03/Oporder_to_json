#!/usr/bin/env python3
"""
battalion_schema_shape_validator.py

Strict shape validator for battalion OPORD JSON.

- Uses `assets/schema/battalion_opord_schema_v1.json` as a SHAPE TEMPLATE.
- Checks that a candidate OPORD JSON has:
  * exactly the same key structure (no missing, no extra keys)
  * the same container types (object/list/primitive)
- Ignores actual values (content can be anything of the right type).

Usage:
    python3 battalion_schema_shape_validator.py path/to/opord.json
"""

import json
import os
import sys
from typing import Any, List, Tuple

# Canonical schema file: assets/schema/battalion_opord_schema_v1.json
SCHEMA_PATH = os.path.abspath(
    os.path.join(
        os.path.dirname(__file__),
        "..",
        "schema",
        "battalion_opord_schema_v1.json",
    )
)


def load_json(path: str) -> Any:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def type_name(x: Any) -> str:
    if isinstance(x, dict):
        return "object"
    if isinstance(x, list):
        return "array"
    if isinstance(x, str):
        return "string"
    if isinstance(x, bool):
        return "boolean"
    if isinstance(x, int):
        return "integer"
    if isinstance(x, float):
        return "number"
    if x is None:
        return "null"
    return type(x).__name__


def validate_shape(
    schema_node: Any,
    data_node: Any,
    path: str,
    errors: List[Tuple[str, str, str]],
) -> None:
    """
    Recursively validate that `data_node` matches the "shape" of `schema_node`.

    Rules:
    - If schema_node is an object (dict):
        * data_node must be an object
        * for every key in schema_node:
            - data_node must have that key
            - validate recursively
        * any extra keys in data_node (not in schema_node) -> error
    - If schema_node is an array (list):
        * data_node must be an array
        * if schema_node has a single element template:
            - validate each item in data_node against that template
        * if schema_node is empty list:
            - just check data_node is a list, no further shape constraints
    - If schema_node is a primitive:
        * data_node must be of the same primitive type family (string/int/bool/etc.)
    """
    # Determine schema type
    if isinstance(schema_node, dict):
        if not isinstance(data_node, dict):
            errors.append(
                (
                    "TYPE_MISMATCH",
                    path or "root",
                    f"Expected object, got {type_name(data_node)}",
                )
            )
            return

        # Required keys: all keys present in the schema template
        schema_keys = set(schema_node.keys())
        data_keys = set(data_node.keys())

        missing = schema_keys - data_keys
        extra = data_keys - schema_keys

        for k in sorted(missing):
            errors.append(
                (
                    "MISSING_KEY",
                    f"{path}.{k}" if path else k,
                    "Key is required by schema but missing in data",
                )
            )

        for k in sorted(extra):
            errors.append(
                (
                    "EXTRA_KEY",
                    f"{path}.{k}" if path else k,
                    "Key is not defined in schema",
                )
            )

        # For keys that exist in both, recurse
        for k in sorted(schema_keys & data_keys):
            next_path = f"{path}.{k}" if path else k
            validate_shape(schema_node[k], data_node[k], next_path, errors)

    elif isinstance(schema_node, list):
        # Arrays
        if not isinstance(data_node, list):
            errors.append(
                (
                    "TYPE_MISMATCH",
                    path or "root",
                    f"Expected array, got {type_name(data_node)}",
                )
            )
            return

        if len(schema_node) == 0:
            # Schema doesn't constrain element shape, only that it's a list
            return

        # Use the first element as the template for all array items
        template = schema_node[0]
        for idx, item in enumerate(data_node):
            next_path = f"{path}[{idx}]" if path else f"[{idx}]"
            validate_shape(template, item, next_path, errors)

    else:
        # Primitive: enforce type family match
        expected_type = type_name(schema_node)
        actual_type = type_name(data_node)

        # Treat integer/number as compatible for simplicity, if needed
        if expected_type == "integer" and actual_type == "number":
            return
        if expected_type == "number" and actual_type == "integer":
            return

        if expected_type != actual_type:
            errors.append(
                (
                    "TYPE_MISMATCH",
                    path or "root",
                    f"Expected {expected_type}, got {actual_type}",
                )
            )


def main() -> None:
    if len(sys.argv) != 2:
        print("Usage: python3 battalion_schema_shape_validator.py path/to/opord.json")
        sys.exit(1)

    json_path = sys.argv[1]

    if not os.path.exists(SCHEMA_PATH):
        print(f"[FATAL] Schema file not found at: {SCHEMA_PATH}")
        sys.exit(1)

    try:
        schema = load_json(SCHEMA_PATH)
    except Exception as e:
        print(f"[FATAL] Failed to load schema: {e}")
        sys.exit(1)

    try:
        data = load_json(json_path)
    except Exception as e:
        print(f"[FATAL] Failed to load data JSON: {e}")
        sys.exit(1)

    errors: List[Tuple[str, str, str]] = []
    validate_shape(schema, data, path="", errors=errors)

    print(f"\nShape validation results for {json_path}:")
    print(f"  Errors: {len(errors)}\n")

    for kind, loc, msg in errors:
        print(f"[{kind}] at {loc}: {msg}")


if __name__ == "__main__":
    main()
