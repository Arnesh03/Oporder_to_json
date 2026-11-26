# v1 — the nested battalion-OPORD path (retired)

This is the pipeline that targeted `battalion_opord_schema_v1.json`: a single nested record of
19 sections. The project now targets the ten-table DB-from-Op-Order schema, so nothing here is
reachable from the console or `app.pipeline`.

It is kept rather than deleted for two reasons: the measurements reported in the Semester I
evaluation were produced by it, and the v1 gold files (`assets/examples/*/*.v1.json`) are the
source the v2 gold was migrated from. `scripts/migrate_schema_v2.py` is the mapping between them.

Retired: 21 November 2026.
