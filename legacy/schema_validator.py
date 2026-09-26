import json
from typing import Tuple, Optional, Any

from jsonschema import Draft7Validator
from .config import SCHEMA_DIR
from .utils import read_text

# Load schema once at import time
_SCHEMA_PATH = SCHEMA_DIR / "doctrinal_schema.json"
_SCHEMA = json.loads(read_text(_SCHEMA_PATH))
_VALIDATOR = Draft7Validator(_SCHEMA)

def validate_opord_json(data: Any) -> Tuple[bool, Optional[str]]:
    errors = sorted(_VALIDATOR.iter_errors(data), key=lambda e: e.path)
    if errors:
        # Return first error as string for now
        msg = errors[0].message
        return False, msg
    return True, None
