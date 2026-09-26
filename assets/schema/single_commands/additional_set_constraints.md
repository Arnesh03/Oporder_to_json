# Doctrinal Constraints for ADDITIONAL-SET Commands

When extracting an `ADDITIONAL-SET` command into JSON, the following constraints must be strictly adhered to:

1. **Required Fields**:
   - `unit`: The name of the military unit executing the command (e.g., "Bravo Unit", "Charlie Squad").
   - `action`: The stationary, defensive, or non-movement action verb (e.g., "hold position", "remain stationed", "defend", "monitor").
  
   - `location`: The specific location, sector, checkpoint, or grid coordinates where the unit is stationed or holding. Must not be `null`.

2. **Extraction Rules**:
   - Do not invent locations or units.
   - Ensure the stationary action is clearly captured.
   - If specific instructions (e.g., "maintain radio silence") are present, capture them in the `instructions` field.
