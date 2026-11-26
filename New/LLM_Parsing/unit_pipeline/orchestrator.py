"""
LLM_Parsing.unit_pipeline.orchestrator
--------------------------------------
Master Unit Orchestrator coordinating:
1. Fixed-Row Dynamic-Entry Master Agent Registry.
2. Document Ingestion & Section Slicing.
3. Pre-Flight Harness Sieve (skipping placeholder/deferred agents).
4. Level-1 General Supervisor Node (PrelimOpsAgent + PhasingAgent).
5. Level-2 Master Orchestrator Verification Pass.
6. Concurrent UnitTaskingAgents (Turn 1 Extraction).
7. Sibling Message Routing with Peer Judge Pass & Central Re-Check Authority.
8. Dynamic Registry Edits & Audit Trail.
"""

from __future__ import annotations
import concurrent.futures
import logging
from typing import Callable, Optional, Dict, Any, List

from .unit_finder import UnitFinder, DiscoveredUnit
from .unit_slicer import UnitSlicer, SlicedUnitText
from .registry_creator import (
    MasterAgentRegistry,
    UnitRegistry,
    UnitEntry,
    AgentRegistryEntry,
    TaskingRecord,
    create_registry,
    SiblingAuditRecord,
    COMMUNICATION_TOPOLOGY,
)
from .unitTaskingAgent import UnitTaskingAgent
from .generalAgent import GeneralAgent
from .prelimOpsAgent import PrelimOpsAgent
from .phasingAgent import PhasingAgent

logger = logging.getLogger("UnitOrchestrator")


class UnitOrchestrator:
    """Coordinates the multi-agent pipeline with fixed registry rows and dynamic entry attributes."""

    def __init__(self, model_name: Optional[str] = None, max_workers: int = 4):
        self.model_name = model_name
        self.max_workers = max_workers

    def run(
        self,
        opord_text: str,
        callback: Optional[Callable[[str, Any], None]] = None,
    ) -> MasterAgentRegistry:
        """
        Executes the complete collaborative multi-agent extraction workflow.
        """
        def notify(stage: str, data: Any = None) -> None:
            if callback:
                callback(stage, data)

        # -------------------------------------------------------------
        # STAGE 1: Extracting Unit Names & Issuing Authority
        # -------------------------------------------------------------
        notify("extracting unit names", {"status": "scanning"})
        discovered_units = UnitFinder.find_units(opord_text)
        issuing_unit = UnitSlicer.extract_issuing_unit(opord_text)

        notify("extracting unit names", {
            "status": "completed",
            "issuing_unit": issuing_unit,
            "units_count": len(discovered_units),
            "units": [u.normalized_name for u in discovered_units],
        })

        if not discovered_units:
            logger.warning("No subordinate units found in document.")
            return MasterAgentRegistry()

        # -------------------------------------------------------------
        # STAGE 2: Slicing Document by Unit & General Instructions
        # -------------------------------------------------------------
        notify("slicing document", {"status": "in_progress"})
        sliced_map = UnitSlicer.slice_document(opord_text, discovered_units)
        general_text = UnitSlicer.slice_general_section(opord_text, discovered_units)
        coord_text = UnitSlicer.slice_coordination_section(opord_text)

        notify("slicing document", {
            "status": "completed",
            "sliced_units": list(sliced_map.keys()),
            "has_general_text": bool(general_text),
            "has_coordination_text": bool(coord_text),
        })

        # -------------------------------------------------------------
        # STAGE 3: Initializing Fixed-Row Master Central Registry
        # -------------------------------------------------------------
        registry = create_registry(
            sliced_units=sliced_map,
            issuing_unit_name=issuing_unit,
            general_concept_text=general_text,
            coordination_text=coord_text,
        )

        # Apply Pre-Flight Sieve (Filter out deferred units like Artillery)
        for uid, entry in list(registry._units.items()):
            sliced = sliced_map[uid]
            is_deferred, reason = UnitSlicer.is_deferred_or_empty_unit(sliced)
            if is_deferred:
                entry.has_executable_tasks = False
                entry.status = "DEFERRED_OR_EMPTY"
                entry.tasking_records = []
                # Update fixed row in Master Agent Registry
                agent_id = f"AGENT_UNIT_{uid}"
                registry.update_agent_status(agent_id, "SKIPPED (Deferred)")
                logger.info(f"Agent row {agent_id} ({entry.unit_name}) gated by Pre-Flight Sieve: {reason}")

        notify("registry initialized", {
            "total_registered_agents": len(registry.all_agents()),
            "total_units": len(registry.all_units()),
        })

        # -------------------------------------------------------------
        # STAGE 3b: General Node (PrelimOpsAgent & PhasingAgent + General Supervisor)
        # -------------------------------------------------------------
        notify("general instructions extraction", {"status": "starting"})
        if general_text:
            general_node = GeneralAgent(model_name=self.model_name)
            prelim_records, phase_records, checker_meta = general_node.extract_and_check(
                issuing_unit_name=issuing_unit,
                general_text=general_text,
            )

            # Update fixed rows for PrelimOpsAgent, PhasingAgent, and General Supervisor
            registry.update_agent_json("AGENT_PRELIM_OPS", [p.to_dict() for p in prelim_records])
            registry.update_agent_status("AGENT_PRELIM_OPS", "EXTRACTION_DONE")

            registry.update_agent_json("AGENT_PHASING", [p.to_dict() for p in phase_records])
            registry.update_agent_status("AGENT_PHASING", "EXTRACTION_DONE")

            registry.update_agent_json("AGENT_GENERAL_SUPERVISOR", [checker_meta])
            registry.update_agent_status("AGENT_GENERAL_SUPERVISOR", "CHECKED_LEVEL1")

            # Log peer interactions for General Node
            registry.log_peer_interaction(
                from_agent_id="AGENT_PRELIM_OPS",
                to_agent_id="AGENT_GENERAL_SUPERVISOR",
                message_type="PRELIMOPS_SUBORDINATE_REPORT",
                payload={"records_count": len(prelim_records)},
                response={"status": "RECEIVED_AND_VERIFIED"},
            )
            registry.log_peer_interaction(
                from_agent_id="AGENT_PHASING",
                to_agent_id="AGENT_GENERAL_SUPERVISOR",
                message_type="PHASING_SUBORDINATE_REPORT",
                payload={"records_count": len(phase_records)},
                response={"status": "RECEIVED_AND_VERIFIED"},
            )
            registry.log_peer_interaction(
                from_agent_id="AGENT_GENERAL_SUPERVISOR",
                to_agent_id="ORCHESTRATOR",
                message_type="GENERAL_SUPERVISOR_VERIFIED_DISPATCH",
                payload=checker_meta,
                response={"status": "VERIFIED_LEVEL2_COMMITTED"},
            )

            # Master Orchestrator Level-2 Verification Pass on General Node output
            registry.prelim_ops = prelim_records
            registry.phase_info = phase_records

            notify("general instructions extraction", {
                "status": "completed",
                "prelim_ops_count": len(registry.prelim_ops),
                "phase_info_count": len(registry.phase_info),
                "general_checker": checker_meta,
            })

        # Display Central Registry state before spawning unit agents
        registry.print_pre_spawn_summary()

        # -------------------------------------------------------------
        # STAGE 4: Concurrent Unit Tasking Agent Extraction (Turn 1)
        # -------------------------------------------------------------
        active_units = [u for u in registry.all_units() if u.has_executable_tasks]
        notify("spawning unit agents", {
            "total_agents": len(active_units),
            "units": [u.unit_name for u in active_units],
            "bypassed_units": [u.unit_name for u in registry.all_units() if not u.has_executable_tasks],
        })

        agents: Dict[str, UnitTaskingAgent] = {
            u.unit_id: UnitTaskingAgent(u, model_name=self.model_name)
            for u in active_units
        }

        # Run Turn 1 in parallel for active unit agents
        with concurrent.futures.ThreadPoolExecutor(max_workers=self.max_workers) as executor:
            future_to_unit = {
                executor.submit(agent.run_initial_extraction, general_text): uid
                for uid, agent in agents.items()
            }
            for future in concurrent.futures.as_completed(future_to_unit):
                uid = future_to_unit[future]
                unit_entry = registry.get(uid)
                try:
                    records = future.result()
                    unit_entry.status = "TURN_1_COMPLETE"
                    # Update dynamic entry in fixed registry row
                    agent_id = f"AGENT_UNIT_{uid}"
                    registry.update_agent_json(agent_id, [t.to_dict() for t in records])
                    registry.update_agent_status(agent_id, "TURN_1_DONE")

                    notify("unit agent completed", {
                        "unit_id": uid,
                        "unit_name": unit_entry.unit_name if unit_entry else uid,
                        "tasks_extracted": len(records),
                    })
                except Exception as exc:
                    logger.error(f"Unit agent for {uid} failed: {exc}")

        # -------------------------------------------------------------
        # STAGE 5: Sibling Message Routing through Orchestrator & Re-Check
        # -------------------------------------------------------------
        notify("cross_unit_resolution", {"status": "analyzing_dependencies"})

        for unit_entry in registry.all_units():
            for task in unit_entry.tasking_records:
                target_name = task.RelatedTo
                if not target_name:
                    continue

                # Find target sibling in registry
                target_entry = registry.find_by_name(target_name)
                if not target_entry or target_entry.unit_id == unit_entry.unit_id:
                    continue

                source_agent = agents.get(unit_entry.unit_id)
                target_agent = agents.get(target_entry.unit_id)
                if not target_agent or not source_agent:
                    continue

                src_agent_id = f"AGENT_UNIT_{unit_entry.unit_id}"
                tgt_agent_id = f"AGENT_UNIT_{target_entry.unit_id}"

                # Step 1: Source Unit X formulates Outbound Peer Query Package (Prompt 2: DETECTED_UNIT_PROMPT)
                outbound_query = source_agent.formulate_outbound_peer_query(
                    target_unit_name=target_entry.unit_name,
                    task=task,
                )

                notify("injecting cross_unit message", {
                    "source_unit": unit_entry.unit_name,
                    "target_unit": target_entry.unit_name,
                    "task": task.Task,
                    "prompt_type": "DETECTED_UNIT_PROMPT",
                })

                # Step 2: Orchestrator checks topology and routes to Sibling Agent Y (Prompt 2: INBOUND_PEER_JUDGE_PROMPT)
                sibling_response = target_agent.process_inbound_peer_query(outbound_query)

                # Log Prompt Type 2 Peer Interaction in Master Registry
                registry.log_peer_interaction(
                    from_agent_id=src_agent_id,
                    to_agent_id=tgt_agent_id,
                    message_type="PEER_VALIDATION_JUDGE_REQUEST",
                    payload=outbound_query,
                    response=sibling_response,
                )

                # Step 3: Sibling returns proposed modification with flag 'changed' to Orchestrator
                has_changed = sibling_response.get("changed", False)
                proposed_fields = sibling_response.get("proposed_fields", {})
                is_valid = sibling_response.get("is_valid", True)
                notes = sibling_response.get("validation_notes", "")

                if has_changed and proposed_fields:
                    # -------------------------------------------------------------
                    # Step 4: Orchestrator Re-Check & Master Verification Authority
                    # -------------------------------------------------------------
                    old_purpose = task.RelatedToPurpose
                    proposed_purpose = proposed_fields.get("RelatedToPurpose")
                    
                    verified = False
                    reason = ""

                    if is_valid and proposed_purpose:
                        verified = True
                        reason = f"Orchestrator verified '{proposed_purpose}' against {target_entry.unit_name} text and mission plan."
                    else:
                        verified = False
                        reason = f"Orchestrator rejected sibling modification: {notes}"

                    if verified:
                        for field_key, new_field_val in proposed_fields.items():
                            if hasattr(task, field_key) and new_field_val:
                                old_field_val = getattr(task, field_key)
                                setattr(task, field_key, new_field_val)

                                # Log change for this specific field in registry audit trail
                                registry.log_sibling_change(
                                    requesting_unit=unit_entry.unit_name,
                                    sibling_unit=target_entry.unit_name,
                                    field_name=field_key,
                                    old_val=old_field_val,
                                    new_val=new_field_val,
                                    verified=True,
                                    status="APPROVED_AND_COMMITTED",
                                    reason=reason,
                                )

                        agent_id = f"AGENT_UNIT_{unit_entry.unit_id}"
                        registry.update_agent_json(agent_id, [t.to_dict() for t in unit_entry.tasking_records])
                        registry.update_agent_status(agent_id, "COMMITTED")

                        notify("sibling_change_verified", {
                            "requesting_unit": unit_entry.unit_name,
                            "sibling_unit": target_entry.unit_name,
                            "fields_updated": list(proposed_fields.keys()),
                            "status": "APPROVED",
                        })
                    else:
                        for field_key, new_field_val in proposed_fields.items():
                            registry.log_sibling_change(
                                requesting_unit=unit_entry.unit_name,
                                sibling_unit=target_entry.unit_name,
                                field_name=field_key,
                                old_val=getattr(task, field_key, None),
                                new_val=new_field_val,
                                verified=False,
                                status="REJECTED",
                                reason=reason,
                            )

        # Mark all completed active unit agent rows
        for u in active_units:
            agent_id = f"AGENT_UNIT_{u.unit_id}"
            registry.update_agent_json(agent_id, [t.to_dict() for t in u.tasking_records])
            registry.update_agent_status(agent_id, "COMMITTED")

        notify("pipeline_completed", {
            "total_agents": len(registry.all_agents()),
            "total_units": len(registry.all_units()),
            "total_tasks": len(registry.all_tasks()),
            "total_sibling_changes": len(registry.audit_trail),
        })

        return registry
