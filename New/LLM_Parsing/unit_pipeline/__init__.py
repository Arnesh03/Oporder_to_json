"""
LLM_Parsing.unit_pipeline
-------------------------
Modular, Multi-Agent Collaborative Tasking Pipeline:
- unit_finder: Discovers all participating subordinate units under EXECUTION.
- unit_slicer: Deterministic text block slicer for units, General Concept, and Coordination.
- registry_creator: Central Master Agent Registry with fixed rows, dynamic entries, 13-field Tasking, PrelimOps, PhaseInfo, and Sibling Audit models.
- prelimOpsAgent: Dedicated agent for Schema 2 (PrelimOpsInfo).
- phasingAgent: Dedicated agent for Schema 3 (Phase Info).
- generalAgent: General Node supervisor & checker coordinating PrelimOps & Phasing agents.
- unitTaskingAgent: Multi-turn unit agents with 13-field task extraction & sibling judge pass.
- orchestrator: Master orchestrator with pre-flight sieve and two-tier verification authority.
"""

from .unit_finder import UnitFinder, DiscoveredUnit, normalize_unit_name
from .unit_slicer import UnitSlicer, SlicedUnitText
from .registry_creator import (
    MasterAgentRegistry,
    AgentRegistryEntry,
    UnitRegistry,
    UnitEntry,
    TaskingRecord,
    PrelimOpsRecord,
    PhaseInfoRecord,
    SiblingAuditRecord,
    create_registry,
)
from .prelimOpsAgent import PrelimOpsAgent
from .phasingAgent import PhasingAgent
from .generalAgent import GeneralAgent
from .unitTaskingAgent import (
    UnitTaskingAgent,
    UnitAgent,
)
from .orchestrator import UnitOrchestrator

__all__ = [
    "UnitFinder",
    "DiscoveredUnit",
    "normalize_unit_name",
    "UnitSlicer",
    "SlicedUnitText",
    "MasterAgentRegistry",
    "AgentRegistryEntry",
    "UnitRegistry",
    "UnitEntry",
    "TaskingRecord",
    "PrelimOpsRecord",
    "PhaseInfoRecord",
    "SiblingAuditRecord",
    "create_registry",
    "PrelimOpsAgent",
    "PhasingAgent",
    "GeneralAgent",
    "UnitTaskingAgent",
    "UnitAgent",
    "UnitOrchestrator",
]
