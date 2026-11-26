"""
LLM_Parsing.unit_pipeline.unit_finder
-------------------------------------
Discovers all participating military units in an OPORD document and normalizes their names.
Works across Division (Brigades), Brigade (Battalions), and Battalion (Companies/Platoons) levels.
"""

from __future__ import annotations
import re
from dataclasses import dataclass
from typing import List, Dict, Optional

# Normalization mapping for standard military unit abbreviations and naming
UNIT_NORMALIZATION_RULES = [
    # Companies (A-D Company -> A-D Coy)
    (r"\b([A-D])\s+Company\b", r"\1 Coy"),
    (r"\b([A-D])\s+Coy\b", r"\1 Coy"),
    (r"\bHQ\s+Company\b", "HQ Coy"),
    
    # Platoons & Detachments (Preserving Commando Platoon as requested)
    (r"\bAntitank\s+Platoon\b", "ATGM Pl"),
    (r"\bSurveillance\s+Platoon\b", "Surv Pl"),
    (r"\bMortar\s+Platoon\b", "Mor Pl"),
    (r"\bAssault\s+Bridging\s+Troop\b", "Assault Bridging Tp"),
    
    # Battalions
    (r"\b(\d+)\s+Infantry\s+Battalion\b", r"\1 Inf Bn"),
    (r"\b(\d+)\s+Inf\s+Battalion\b", r"\1 Inf Bn"),
    (r"\b(\d+)\s+Mechanised\s+Battalion\b", r"\1 Mech Bn"),
    (r"\b(\d+)\s+Armoured\s+Regiment\b", r"\1 Armd Regt"),
    (r"\bDivisional\s+Integral\s+Armoured\s+Regiment\b", "Div Armd Regt"),
    (r"\bB\s+Squadron\s+ex\s+Divisional\s+Integral\s+Armoured\s+Regiment\b", "B Sqn Div Armd Regt"),
    
    # Brigades
    (r"\b(\d+)\s+Infantry\s+Brigade\b", r"\1 Inf Bde"),
    (r"\b(\d+)\s+Inf\s+Brigade\b", r"\1 Inf Bde"),
    (r"\b(\d+)\s+Armoured\s+Brigade\b", r"\1 Armd Bde"),
]


@dataclass
class DiscoveredUnit:
    raw_name: str
    normalized_name: str
    unit_id: str
    echelon: str
    header_line_index: int = -1
    start_pos: int = -1


def normalize_unit_name(raw_name: str) -> str:
    """Normalizes informal/expanded unit names to standard military terminology."""
    cleaned = raw_name.strip()
    # Remove trailing punctuation or qualifiers
    cleaned = re.sub(r"[\:\-\–\—\.]+$", "", cleaned).strip()
    cleaned = re.sub(r"\(ex\s+[^\)]+\)", "", cleaned).strip()
    
    for pattern, replacement in UNIT_NORMALIZATION_RULES:
        if re.search(pattern, cleaned, re.IGNORECASE):
            cleaned = re.sub(pattern, replacement, cleaned, flags=re.IGNORECASE)
            break
            
    # Clean up whitespace
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def derive_unit_id(normalized_name: str) -> str:
    """Derives a clean alphanumeric uppercase ID for the unit."""
    uid = re.sub(r"[^A-Za-z0-9]+", "_", normalized_name).strip("_").upper()
    return uid or "UNKNOWN_UNIT"


def infer_echelon(normalized_name: str) -> str:
    """Infers the tactical echelon from unit name."""
    n = normalized_name.lower()
    if "bde" in n or "brigade" in n:
        return "Brigade"
    if "bn" in n or "battalion" in n or "regt" in n or "regiment" in n:
        return "Battalion"
    if "coy" in n or "company" in n or "sqn" in n or "squadron" in n or "battery" in n:
        return "Company"
    if "pl" in n or "platoon" in n or "tp" in n or "troop" in n:
        return "Platoon"
    if "sec" in n or "section" in n or "det" in n or "detachment" in n:
        return "Section"
    return "Unit"


class UnitFinder:
    """
    Scans the document to discover distinct subordinate unit sections under EXECUTION.
    """

    # Patterns matching unit section headers (e.g., "A Company", "11 Infantry Battalion", "41 Infantry Brigade")
    UNIT_HEADER_PATTERNS = [
        # Companies & Platoons (Battalion level)
        r"^[A-D]\s+Company(?:\s*\([^\)]*\))?[\s\:\-\–]*$",
        r"^[A-D]\s+Coy(?:\s*\([^\)]*\))?[\s\:\-\–]*$",
        r"^Commando\s+Platoon(?:\s*\([^\)]*\))?[\s\:\-\–]*$",
        r"^Support\s+Company(?:\s*\([^\)]*\))?[\s\:\-\–]*$",
        r"^(?:Antitank|Surveillance|Mortar)\s+Platoon(?:\s*\([^\)]*\))?[\s\:\-\–]*$",
        
        # Battalions (Brigade level)
        r"^\d+\s+(?:Infantry|Mechanised|Armoured)\s+(?:Battalion|Regiment)(?:\s*\([^\)]*\))?[\s\:\-\–]*$",
        r"^[A-D]\s+Squadron\s+ex\s+[^\n\:\-]+[\s\:\-\–]*$",
        r"^Assault\s+Bridging\s+Troop(?:\s*\([^\)]*\))?[\s\:\-\–]*$",
        
        # Brigades (Division level)
        r"^\d+\s+(?:Infantry|Armoured|Mechanized)\s+Brigade(?:\s*\([^\)]*\))?[\s\:\-\–]*$",
        r"^Divisional\s+(?:Artillery\s+Brigade|Integral\s+Armoured\s+Regiment|Engineer\s+Regiment)[\s\:\-\–]*$",
        r"^\d+\s+Mechanised\s+Battalion(?:\s*\([^\)]*\))?[\s\:\-\–]*$",
        r"^Artillery(?:\s+Company)?[\s\:\-\–]*$",
    ]

    # Non-unit section headers that should be excluded
    EXCLUDED_HEADERS = {
        "TERRAIN", "SITUATION", "ENEMY", "OWN", "MISSION", "EXECUTION",
        "GENERAL", "COORDINATION INSTRUCTIONS", "ADMINISTRATION AND LOGISTICS",
        "COMMAND AND ELECTRONICS", "TASKING", "TASKS", "GROUPING",
        "PHASE 1", "PHASE 2", "PHASE 3", "PRELIMINARY OPERATIONS",
        "SUBSEQUENT OPERATIONS", "OTHERS"
    }

    @classmethod
    def find_units(cls, text: str) -> List[DiscoveredUnit]:
        """
        Extracts all subordinate units appearing in the OPORD text.
        Returns a list of DiscoveredUnit objects with order preserved.
        """
        lines = [line.strip() for line in text.splitlines()]
        discovered: List[DiscoveredUnit] = []
        seen_ids = set()

        # Locate where EXECUTION starts
        execution_start_idx = 0
        for i, line in enumerate(lines):
            if re.match(r"^EXECUTION\b", line, re.IGNORECASE):
                execution_start_idx = i
                break

        # Scan lines starting from EXECUTION
        scan_lines = lines[execution_start_idx:]
        
        for idx, line in enumerate(scan_lines):
            if not line:
                continue
            
            clean_line = re.sub(r"[\:\-\–\—\.]+$", "", line).strip()
            if clean_line.upper() in cls.EXCLUDED_HEADERS:
                continue

            # Check if line matches any unit header pattern
            matched = False
            for pat in cls.UNIT_HEADER_PATTERNS:
                if re.match(pat, clean_line, re.IGNORECASE):
                    matched = True
                    break

            if matched:
                norm_name = normalize_unit_name(clean_line)
                uid = derive_unit_id(norm_name)
                
                # Deduplicate while preserving first appearance order
                if uid not in seen_ids:
                    seen_ids.add(uid)
                    discovered.append(
                        DiscoveredUnit(
                            raw_name=clean_line,
                            normalized_name=norm_name,
                            unit_id=uid,
                            echelon=infer_echelon(norm_name),
                            header_line_index=execution_start_idx + idx,
                        )
                    )

        return discovered
