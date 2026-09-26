# Slide: Logic of Extraction

Architecture Idea:
- Treat each command as a small intent-bearing unit.
- First understand the command type, then extract fields.
- Keep the flow modular so new command types can be added later.

Extraction Stages:
- Stage 1: Text classification identifies the command type or bucket.
- Stage 2: Finds constraints and JSON structure for the command type.
- Stage 3: Extracts JSON from the command and saves the result to the database.

Future Improvements:
- Add more data in the command classification dataset.
- Add a validation layer to validate generated JSON.
