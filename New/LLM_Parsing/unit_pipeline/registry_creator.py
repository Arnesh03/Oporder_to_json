"""
LLM_Parsing.unit_pipeline.registry_creator
------------------------------------------
Defines the Master Central Agent Registry and canonical schemas:
1. 13-field Tasking Specification (TaskingRecord)
2. Schema 2: PrelimOpsInfo (PrelimOpsRecord)
3. Schema 3: Phase Info (PhaseInfoRecord)
4. Sibling Change & Orchestrator Re-Check Audit Trail (SiblingAuditRecord)
5. Fixed-Row Dynamic-Entry Master Agent Registry (AgentRegistryEntry & MasterAgentRegistry)
6. Communication Topology Matrix defining allowed inter-agent message passing rules.

Every agent has:
- Prompt 1: Extraction Prompt (Turns own sliced text into structured JSON)
- Prompt 2: Peer Collaboration Prompt (Sends/Receives text and data with authorized sibling/supervisor agents)
"""

from __future__ import annotations
from dataclasses import dataclass, field, asdict
import json
import logging
from typing import List, Dict, Any, Optional
from .unit_slicer import SlicedUnitText
from .unit_finder import DiscoveredUnit

logger = logging.getLogger("RegistryCreator")


# -----------------------------------------------------------------------------
# COMMUNICATION TOPOLOGY MATRIX (GOVERNED BY MASTER ORCHESTRATOR)
# -----------------------------------------------------------------------------
COMMUNICATION_TOPOLOGY = {
    "PrelimOpsAgent": {
        "allowed_outbound_types": ["GeneralSupervisor", "Orchestrator"],
        "allowed_inbound_types": ["GeneralSupervisor", "Orchestrator"],
        "prompt_1": "PRELIM_OPS_EXTRACTION",
        "prompt_2": "PRELIM_OPS_COLLABORATION",
    },
    "PhasingAgent": {
        "allowed_outbound_types": ["GeneralSupervisor", "Orchestrator"],
        "allowed_inbound_types": ["GeneralSupervisor", "Orchestrator"],
        "prompt_1": "PHASING_EXTRACTION",
        "prompt_2": "PHASING_COLLABORATION",
    },
    "GeneralSupervisor": {
        "allowed_outbound_types": ["Orchestrator"],
        "allowed_inbound_types": ["PrelimOpsAgent", "PhasingAgent", "Orchestrator"],
        "prompt_1": "GENERAL_SUPERVISOR_CHECKER",
        "prompt_2": "GENERAL_COLLABORATIVE_DISPATCH",
    },
    "UnitTaskingAgent": {
        "allowed_outbound_types": ["UnitTaskingAgent", "Orchestrator"],
        "allowed_inbound_types": ["UnitTaskingAgent", "Orchestrator"],
        "prompt_1": "UNIT_TASKING_EXTRACTION",
        "prompt_2": "UNIT_PEER_COLLABORATION_JUDGE",
    },
}


@dataclass
class TaskingRecord:
    """
    Tasking Record corresponding to the 13 canonical attributes in 4. Tasking specification:
    1. Phaseno (Int)
    2. UnitName (String)
    3. Task (String / Tactical Task Verb)
    4. RelatedTo (String / Target Unit Name)
    5. RelatedToPurpose (String / Purpose of the related task)
    6. RelatedFrom (String / Source Unit triggering or referencing this task)
    7. Objective (String / Geographic or Tactical Target)
    8. TimingType (String / e.g., DTG, NLT, NB, H-Hour)
    9. DTG (String / Date Time Group)
    10. SuccessSignal (String)
    11. Formation (String / Tactical Formation e.g. 1 Up 2 Back)
    12. StartLoc (String / Forming Up Place, LD, Start Grid)
    13. Remarks (String / Notes & Contingencies)
    """
    Phaseno: Optional[int] = None
    UnitName: str = ""
    Task: str = ""
    RelatedTo: Optional[str] = None
    RelatedToPurpose: Optional[str] = None
    RelatedFrom: Optional[str] = None
    Objective: Optional[str] = None
    TimingType: Optional[str] = None
    DTG: Optional[str] = None
    SuccessSignal: Optional[str] = None
    Formation: Optional[str] = None
    StartLoc: Optional[str] = None
    Remarks: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class PrelimOpsRecord:
    """
    Corresponds to Schema 2: PrelimOpsInfo
    - UnitName: String (Issuing unit, e.g. 12 Inf Bn)
    - PrelimOps: String (e.g. "Preliminary Operations")
    - Task: String (Tactical task verb / action e.g. "Establish Roadblock", "Demolish")
    - TaskedUnit: String (e.g. "Commando Platoon")
    - DTG: String (e.g. "2330 hrs 10 Feb 25")
    - Remarks: String (e.g. "at Area Flat", "at Berm")
    """
    UnitName: str = ""
    PrelimOps: str = "Preliminary Operations"
    Task: str = ""
    TaskedUnit: str = ""
    DTG: Optional[str] = None
    Remarks: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class PhaseInfoRecord:
    """
    Corresponds to Schema 3: Phase Info
    - UnitName: String (Issuing unit, e.g. 12 Inf Bn)
    - PhNumer: Int (Phase Number, e.g. 1, 2)
    - Task: String (Phase summary / tasks, e.g. "A and B companies capture North and East")
    """
    UnitName: str = ""
    PhNumer: Optional[int] = None
    Task: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class SiblingAuditRecord:
    """
    Tracks every change proposed by a sibling unit agent (e.g. B Coy for C Coy)
    sent to Orchestrator with changed=True and re-checked by Orchestrator.
    """
    requesting_unit: str
    sibling_unit: str
    field_name: str
    old_value: Any
    new_value: Any
    changed: bool = True
    orchestrator_verified: bool = False
    verification_status: str = "PENDING"
    reason: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class AgentRegistryEntry:
    """
    Represents a Fixed Row in the Master Orchestrator Registry.
    While the rows are fixed once registered, all entry fields
    (status, extracted JSON, dynamic edits, routing targets) evolve dynamically.
    """
    row_id: int
    agent_id: str
    agent_name: str
    agent_type: str  # 'PrelimOpsAgent' | 'PhasingAgent' | 'GeneralSupervisor' | 'UnitTaskingAgent'
    assigned_unit: str
    echelon: str
    assigned_text: str = ""
    allowed_outbound_types: List[str] = field(default_factory=list)
    allowed_inbound_types: List[str] = field(default_factory=list)
    can_pass_info_to: List[str] = field(default_factory=list)
    can_receive_info_from: List[str] = field(default_factory=list)
    prompt_1_type: str = "EXTRACTION"
    prompt_2_type: str = "PEER_COLLABORATION"
    status: str = "INITIALIZED"  # INITIALIZED, READY, RUNNING, EXTRACTION_DONE, COMMITTED, SKIPPED
    extracted_json: List[Dict[str, Any]] = field(default_factory=list)
    peer_interactions: List[Dict[str, Any]] = field(default_factory=list)
    dynamic_edits: List[Dict[str, Any]] = field(default_factory=list)
    chat_history: List[Dict[str, str]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "row_id": self.row_id,
            "agent_id": self.agent_id,
            "agent_name": self.agent_name,
            "agent_type": self.agent_type,
            "assigned_unit": self.assigned_unit,
            "echelon": self.echelon,
            "status": self.status,
            "prompt_1_type": self.prompt_1_type,
            "prompt_2_type": self.prompt_2_type,
            "allowed_outbound_types": self.allowed_outbound_types,
            "can_pass_info_to": self.can_pass_info_to,
            "can_receive_info_from": self.can_receive_info_from,
            "assigned_text_preview": (self.assigned_text[:120] + "...") if len(self.assigned_text) > 120 else self.assigned_text,
            "extracted_json_count": len(self.extracted_json),
            "extracted_json": self.extracted_json,
            "peer_interactions_count": len(self.peer_interactions),
            "peer_interactions": self.peer_interactions,
            "dynamic_edits_count": len(self.dynamic_edits),
            "dynamic_edits": self.dynamic_edits,
            "chat_turns_count": len(self.chat_history),
        }


@dataclass
class UnitEntry:
    """Represents a single registered unit agent environment in the Orchestrator (Backward Compatibility)."""
    unit_id: str
    unit_name: str
    echelon: str
    raw_text: str
    grouping_text: str = ""
    tasks_text: str = ""
    subsequent_text: str = ""
    has_executable_tasks: bool = True
    status: str = "READY"
    chat_history: List[Dict[str, str]] = field(default_factory=list)
    tasking_records: List[TaskingRecord] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "unit_id": self.unit_id,
            "unit_name": self.unit_name,
            "echelon": self.echelon,
            "has_executable_tasks": self.has_executable_tasks,
            "status": self.status,
            "raw_text": self.raw_text,
            "grouping_text": self.grouping_text,
            "tasks_text": self.tasks_text,
            "subsequent_text": self.subsequent_text,
            "chat_turns_count": len(self.chat_history),
            "tasking_records": [t.to_dict() for t in self.tasking_records],
        }


class MasterAgentRegistry:
    """
    Central Master Agent Registry maintained exclusively by the Orchestrator.
    Manages fixed rows for all agents with dynamic entries, text chunks,
    communication topology permissions, extracted JSON, and dynamic audit edits.
    """

    def __init__(self):
        self._agents: Dict[str, AgentRegistryEntry] = {}
        self._units: Dict[str, UnitEntry] = {}
        self.issuing_unit_name: str = ""
        self.general_concept_text: str = ""
        self.coordination_text: str = ""
        self.prelim_ops: List[PrelimOpsRecord] = []
        self.phase_info: List[PhaseInfoRecord] = []
        self.audit_trail: List[SiblingAuditRecord] = []

    # -------------------------------------------------------------
    # AGENT ROW MANAGEMENT (FIXED ROWS, DYNAMIC ENTRIES)
    # -------------------------------------------------------------
    def register_agent(self, entry: AgentRegistryEntry) -> None:
        self._agents[entry.agent_id] = entry

    def get_agent(self, agent_id: str) -> Optional[AgentRegistryEntry]:
        return self._agents.get(agent_id)

    def all_agents(self) -> List[AgentRegistryEntry]:
        return list(self._agents.values())

    def update_agent_status(self, agent_id: str, status: str) -> None:
        if agent_id in self._agents:
            self._agents[agent_id].status = status

    def update_agent_json(self, agent_id: str, json_records: List[Dict[str, Any]]) -> None:
        if agent_id in self._agents:
            self._agents[agent_id].extracted_json = json_records

    def log_peer_interaction(
        self,
        from_agent_id: str,
        to_agent_id: str,
        message_type: str,
        payload: Dict[str, Any],
        response: Dict[str, Any],
    ) -> None:
        """Logs a Prompt Type 2 peer communication event between agents."""
        interaction = {
            "from_agent": from_agent_id,
            "to_agent": to_agent_id,
            "type": message_type,
            "payload": payload,
            "response": response,
        }
        if from_agent_id in self._agents:
            self._agents[from_agent_id].peer_interactions.append(interaction)
        if to_agent_id in self._agents:
            self._agents[to_agent_id].peer_interactions.append(interaction)

    def apply_dynamic_edit_to_agent(
        self,
        agent_id: str,
        editor_agent_id: str,
        field_name: str,
        old_val: Any,
        new_val: Any,
        reason: str,
    ) -> None:
        """Applies a dynamic edit directly into an agent's registry row."""
        if agent_id in self._agents:
            edit_event = {
                "edited_by": editor_agent_id,
                "field": field_name,
                "old_value": old_val,
                "new_value": new_val,
                "reason": reason,
            }
            self._agents[agent_id].dynamic_edits.append(edit_event)

    # -------------------------------------------------------------
    # UNIT COMPATIBILITY INTERFACE
    # -------------------------------------------------------------
    def register_unit(self, entry: UnitEntry) -> None:
        self._units[entry.unit_id] = entry

    def get(self, unit_id: str) -> Optional[UnitEntry]:
        return self._units.get(unit_id)

    def find_by_name(self, name: str) -> Optional[UnitEntry]:
        if not name:
            return None
        n_low = name.strip().lower()
        for u in self._units.values():
            if u.unit_name.lower() == n_low or u.unit_id.lower() == n_low:
                return u
        for u in self._units.values():
            if n_low in u.unit_name.lower() or u.unit_name.lower() in n_low:
                return u
        return None

    def all_units(self) -> List[UnitEntry]:
        return list(self._units.values())

    def all_tasks(self) -> List[TaskingRecord]:
        tasks = []
        for u in self._units.values():
            tasks.extend(u.tasking_records)
        return tasks

    def log_sibling_change(
        self,
        requesting_unit: str,
        sibling_unit: str,
        field_name: str,
        old_val: Any,
        new_val: Any,
        verified: bool,
        status: str,
        reason: str,
    ) -> SiblingAuditRecord:
        record = SiblingAuditRecord(
            requesting_unit=requesting_unit,
            sibling_unit=sibling_unit,
            field_name=field_name,
            old_value=old_val,
            new_value=new_val,
            changed=True,
            orchestrator_verified=verified,
            verification_status=status,
            reason=reason,
        )
        self.audit_trail.append(record)

        # Mirror into dynamic edits of requesting agent's row
        for a in self._agents.values():
            if a.assigned_unit.lower() == requesting_unit.lower():
                self.apply_dynamic_edit_to_agent(
                    agent_id=a.agent_id,
                    editor_agent_id=f"UnitAgent({sibling_unit})",
                    field_name=field_name,
                    old_val=old_val,
                    new_val=new_val,
                    reason=reason,
                )
        return record

    # -------------------------------------------------------------
    # REGISTRY VISUALIZATION & INSPECTION
    # -------------------------------------------------------------
    def print_master_registry_table(self, title: str = "CENTRAL MASTER AGENT REGISTRY") -> None:
        """
        Renders the comprehensive Master Agent Registry Table:
        Fixed Rows: All Registered Pipeline Agents
        Dynamic Entries: Agent Type, Target Unit, Routing Permissions, Status, JSON Items, Dynamic Edits.
        """
        print("\n" + "=" * 130)
        print(f"  {title}")
        print("=" * 130)
        print(f"Master Authority: {self.issuing_unit_name or 'N/A'} | Total Registered Fixed Rows: {len(self._agents)}\n")

        hdr_fmt = "{:<4} | {:<24} | {:<18} | {:<16} | {:<24} | {:<14} | {:<14}"
        print(hdr_fmt.format("#", "Agent Name", "Agent Type", "Target Unit", "Can Pass Info To", "Status", "Dynamic State"))
        print("-" * 130)

        for agent in self._agents.values():
            pass_to_str = ", ".join(agent.can_pass_info_to) if agent.can_pass_info_to else "None"
            if len(pass_to_str) > 24:
                pass_to_str = pass_to_str[:21] + "..."
            
            dynamic_summary = f"{len(agent.extracted_json)} items"
            if agent.dynamic_edits:
                dynamic_summary += f" ({len(agent.dynamic_edits)} edits)"

            print(hdr_fmt.format(
                agent.row_id,
                agent.agent_name[:24],
                agent.agent_type[:18],
                agent.assigned_unit[:16],
                pass_to_str,
                agent.status[:14],
                dynamic_summary[:14],
            ))
        print("-" * 130 + "\n")

    def print_pre_spawn_summary(self) -> None:
        """Prints the pre-spawn state of the Master Registry with Prompt 1 & Prompt 2 specifications."""
        self.print_master_registry_table(title="CENTRAL MASTER AGENT REGISTRY (INITIALIZED - BEFORE AGENT EXECUTION)")

        print("  PER-AGENT DUAL-PROMPT & TOPOLOGY BREAKDOWN IN REGISTRY:")
        for agent in self._agents.values():
            print(f"\n[Row {agent.row_id}] Agent: '{agent.agent_name}' (Type: {agent.agent_type} | Unit: {agent.assigned_unit} | Status: {agent.status})")
            print(f"    ├─ Prompt 1 (Extraction): {agent.prompt_1_type}")
            print(f"    ├─ Prompt 2 (Peer Collaboration): {agent.prompt_2_type}")
            print(f"    ├─ Allowed Outbound Targets: {', '.join(agent.allowed_outbound_types)}")
            print(f"    ├─ Active Routing Permissions (Can Pass Info To): {', '.join(agent.can_pass_info_to) if agent.can_pass_info_to else 'None'}")
            if agent.assigned_text:
                preview = "\n".join("       " + line for line in agent.assigned_text.splitlines()[:5])
                print(f"    ├─ Assigned Sliced Text:\n{preview}")
            else:
                print(f"    ├─ Assigned Sliced Text: (None / Deferred)")
            print(f"    ├─ Extracted JSON Records: {len(agent.extracted_json)} (Pending LLM Extraction)")
            print(f"    └─ Dynamic Peer Edits Log: {len(agent.dynamic_edits)}")
        print("=" * 130 + "\n")

    def print_post_collaboration_summary(self) -> None:
        """Prints the final state of the Master Registry after all agents & peer judge passes have run."""
        self.print_master_registry_table(title="CENTRAL MASTER AGENT REGISTRY (FINAL - POST COLLABORATION & VERIFICATION)")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "issuing_unit_name": self.issuing_unit_name,
            "general_concept_text": self.general_concept_text,
            "coordination_text": self.coordination_text,
            "communication_topology": COMMUNICATION_TOPOLOGY,
            "prelim_ops_info": [p.to_dict() for p in self.prelim_ops],
            "phase_info": [p.to_dict() for p in self.phase_info],
            "total_agents": len(self._agents),
            "master_agent_rows": {aid: a.to_dict() for aid, a in self._agents.items()},
            "total_units": len(self._units),
            "units": {uid: u.to_dict() for uid, u in self._units.items()},
            "flat_tasks": [t.to_dict() for t in self.all_tasks()],
            "sibling_audit_trail": [a.to_dict() for a in self.audit_trail],
        }


# Alias for backward compatibility
UnitRegistry = MasterAgentRegistry


def create_registry(
    sliced_units: Dict[str, SlicedUnitText],
    issuing_unit_name: str = "",
    general_concept_text: str = "",
    coordination_text: str = "",
) -> MasterAgentRegistry:
    """
    Initializes the Master Central Agent Registry with FIXED ROWS:
    - Row 1: PrelimOpsAgent (Extracts Schema 2)
    - Row 2: PhasingAgent (Extracts Schema 3)
    - Row 3: GeneralAgent Supervisor (Level-1 Checker & Verifier)
    - Row 4..N: UnitTaskingAgents for each discovered subordinate unit
    """
    registry = MasterAgentRegistry()
    registry.issuing_unit_name = issuing_unit_name
    registry.general_concept_text = general_concept_text
    registry.coordination_text = coordination_text

    current_row = 1

    # Row 1: PrelimOpsAgent
    registry.register_agent(
        AgentRegistryEntry(
            row_id=current_row,
            agent_id="AGENT_PRELIM_OPS",
            agent_name="PrelimOpsAgent",
            agent_type="PrelimOpsAgent",
            assigned_unit=issuing_unit_name or "HQ",
            echelon="Issuing Authority",
            assigned_text=general_concept_text,
            allowed_outbound_types=COMMUNICATION_TOPOLOGY["PrelimOpsAgent"]["allowed_outbound_types"],
            allowed_inbound_types=COMMUNICATION_TOPOLOGY["PrelimOpsAgent"]["allowed_inbound_types"],
            can_pass_info_to=["GeneralAgent", "Orchestrator"],
            can_receive_info_from=["Orchestrator"],
            prompt_1_type="PRELIM_OPS_EXTRACTION",
            prompt_2_type="PRELIM_OPS_COLLABORATION",
            status="READY",
            extracted_json=[],
            dynamic_edits=[],
        )
    )
    current_row += 1

    # Row 2: PhasingAgent
    registry.register_agent(
        AgentRegistryEntry(
            row_id=current_row,
            agent_id="AGENT_PHASING",
            agent_name="PhasingAgent",
            agent_type="PhasingAgent",
            assigned_unit=issuing_unit_name or "HQ",
            echelon="Issuing Authority",
            assigned_text=general_concept_text,
            allowed_outbound_types=COMMUNICATION_TOPOLOGY["PhasingAgent"]["allowed_outbound_types"],
            allowed_inbound_types=COMMUNICATION_TOPOLOGY["PhasingAgent"]["allowed_inbound_types"],
            can_pass_info_to=["GeneralAgent", "Orchestrator"],
            can_receive_info_from=["Orchestrator"],
            prompt_1_type="PHASING_EXTRACTION",
            prompt_2_type="PHASING_COLLABORATION",
            status="READY",
            extracted_json=[],
            dynamic_edits=[],
        )
    )
    current_row += 1

    # Row 3: GeneralAgent Supervisor
    registry.register_agent(
        AgentRegistryEntry(
            row_id=current_row,
            agent_id="AGENT_GENERAL_SUPERVISOR",
            agent_name="GeneralAgent (Supervisor)",
            agent_type="GeneralSupervisor",
            assigned_unit=issuing_unit_name or "HQ",
            echelon="Issuing Authority",
            assigned_text=general_concept_text,
            allowed_outbound_types=COMMUNICATION_TOPOLOGY["GeneralSupervisor"]["allowed_outbound_types"],
            allowed_inbound_types=COMMUNICATION_TOPOLOGY["GeneralSupervisor"]["allowed_inbound_types"],
            can_pass_info_to=["Orchestrator"],
            can_receive_info_from=["PrelimOpsAgent", "PhasingAgent"],
            prompt_1_type="GENERAL_SUPERVISOR_CHECKER",
            prompt_2_type="GENERAL_COLLABORATIVE_DISPATCH",
            status="READY",
            extracted_json=[],
            dynamic_edits=[],
        )
    )
    current_row += 1

    # Discover referenced sibling units from text for dynamic communication routing topology
    all_subordinate_names = [s.unit_name for s in sliced_units.values()]

    # Row 4..N: UnitTaskingAgents
    for uid, sliced in sliced_units.items():
        referenced_siblings = []
        for other_name in all_subordinate_names:
            if other_name.lower() != sliced.unit_name.lower() and other_name.lower() in sliced.full_text.lower():
                referenced_siblings.append(f"UnitAgent({other_name})")

        can_pass_to = ["Orchestrator"] + referenced_siblings

        registry.register_agent(
            AgentRegistryEntry(
                row_id=current_row,
                agent_id=f"AGENT_UNIT_{uid}",
                agent_name=f"UnitAgent({sliced.unit_name})",
                agent_type="UnitTaskingAgent",
                assigned_unit=sliced.unit_name,
                echelon=sliced.echelon,
                assigned_text=sliced.tasks_text or sliced.full_text,
                allowed_outbound_types=COMMUNICATION_TOPOLOGY["UnitTaskingAgent"]["allowed_outbound_types"],
                allowed_inbound_types=COMMUNICATION_TOPOLOGY["UnitTaskingAgent"]["allowed_inbound_types"],
                can_pass_info_to=can_pass_to,
                can_receive_info_from=["Orchestrator", "SiblingAgents"],
                prompt_1_type="UNIT_TASKING_EXTRACTION",
                prompt_2_type="UNIT_PEER_COLLABORATION_JUDGE",
                status="READY",
                extracted_json=[],
                dynamic_edits=[],
            )
        )
        current_row += 1

        # Also populate UnitEntry for backward compatibility
        unit_entry = UnitEntry(
            unit_id=uid,
            unit_name=sliced.unit_name,
            echelon=sliced.echelon,
            raw_text=sliced.full_text,
            grouping_text=sliced.grouping_text,
            tasks_text=sliced.tasks_text,
            subsequent_text=sliced.subsequent_text,
            has_executable_tasks=True,
            status="READY",
            chat_history=[],
            tasking_records=[],
        )
        registry.register_unit(unit_entry)

    return registry
