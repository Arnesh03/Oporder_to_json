/**
 * pipeline.types.ts
 *
 * The contract the OPORD multi-agent pipeline actually serves, mirrored in
 * TypeScript.  These types track `LLM_SERVING/task_sync.py` and
 * `LLM_SERVING/routes/routes_multiagent.py`; when the server changes, change
 * them here rather than reaching into `any`.
 */

import { TaskSyncData } from './taskSyncExtractor';

/** Which engine produced the task table currently on screen. */
export type ExtractionSource = 'unit_pipeline' | 'client_fallback';

// ---------------------------------------------------------------------------
// GET /api/v1/opord/pipeline-status
// ---------------------------------------------------------------------------
export interface PipelineDescriptor {
  available: boolean;
  label: string;
  detail: string;
}

export interface OllamaStatus {
  host: string;
  model: string;
  reachable: boolean;
  models: string[];
  model_present?: boolean;
  error: string;
}

export interface PipelineStatus {
  status: string;
  /** True only when the pipeline imports AND the model server answers. */
  ready: boolean;
  default_pipeline: string;
  pipelines: Record<string, PipelineDescriptor>;
  ollama: OllamaStatus;
  model_settings: {
    temperature: number;
    num_predict: number;
    num_ctx: number;
    timeout_s: number;
  };
  capabilities: {
    decrypt_protected_docx: boolean;
    task_sync_payload: boolean;
    audit_trail: boolean;
    agent_registry: boolean;
    timing_agent: boolean;
  };
  notes: string[];
  endpoints: string[];
}

// ---------------------------------------------------------------------------
// POST /api/v1/opord/extract-text
// ---------------------------------------------------------------------------
export interface DiscoveredUnitDetail {
  unitId: string;
  unitName: string;
  echelon: string;
  /** Gated by the pre-flight sieve: the row survives, no model call is made. */
  gated: boolean;
  gateReason: string;
}

export interface ExtractTextResult {
  status: string;
  filename: string;
  was_encrypted: boolean;
  raw_text: string;
  issuing_unit: string;
  units: string[];
  unit_detail: DiscoveredUnitDetail[];
  general_text_present?: boolean;
  coordination_text_present?: boolean;
  line_count?: number;
  char_count?: number;
}

// ---------------------------------------------------------------------------
// Provenance - what makes a multi-agent result arguable rather than plausible
// ---------------------------------------------------------------------------
export interface PeerInteraction {
  from_agent_id?: string;
  to_agent_id?: string;
  message_type?: string;
  payload?: unknown;
  response?: unknown;
  [key: string]: unknown;
}

export interface DynamicEdit {
  field_name?: string;
  old_value?: unknown;
  new_value?: unknown;
  editor_agent_id?: string;
  reason?: string;
  [key: string]: unknown;
}

export interface AgentRow {
  rowId: number;
  agentId: string;
  agentName: string;
  agentType: string;
  assignedUnit: string;
  echelon: string;
  status: string;
  jsonCount: number;
  peerInteractions: PeerInteraction[];
  dynamicEdits: DynamicEdit[];
  canPassInfoTo: string[];
  canReceiveInfoFrom: string[];
}

export interface AuditEntry {
  requesting_unit: string;
  sibling_unit: string;
  field_name: string;
  old_value: unknown;
  new_value: unknown;
  changed: boolean;
  orchestrator_verified: boolean;
  verification_status: string;
  reason: string;
}

export interface ProvenanceTotals {
  agents: number;
  units: number;
  tasks: number;
  phases: number;
  peerChangesCommitted: number;
  peerChangesRejected: number;
  /** Tasks the order stated without a phase: shown in their own group, not dropped. */
  unphasedShown: number;
  /** Tasks whose phase was rebuilt deterministically from the source lines. */
  phasesRecovered: number;
  /** Rows the pre-flight sieve skipped - they cost no model call. */
  gatedRows: number;
}

export interface Provenance {
  issuingUnit: string;
  agents: AgentRow[];
  topology: Record<string, unknown>;
  units: Record<string, unknown>;
  totals: ProvenanceTotals;
}

export interface ProgressEvent {
  stage: string;
  at_ms: number;
  data?: unknown;
}

// ---------------------------------------------------------------------------
// POST /multiagent-parse  &  POST /unit-pipeline
// ---------------------------------------------------------------------------
export interface MetaDataSchema1 {
  UnitName: string;
  PlayerName: string;
  'Own/En': string;
  OpOrdNumber: string;
  OpOrdInfo: string;
  Mission: string;
  'No of Phases': number;
  PrelimOps: string;
  /** Schema 1 is a flat record; the named fields above are the ones it always has. */
  [key: string]: string | number;
}

export interface PrelimOpsRecord {
  UnitName: string;
  PrelimOps: string;
  Task: string;
  TaskedUnit: string;
  DTG: string | null;
  Remarks: string | null;
}

export interface PhaseInfoRecord {
  UnitName: string;
  PhNumer: number | null;
  Task: string;
}

/** The 13 canonical tasking attributes, exactly as the pipeline emits them. */
export interface CanonicalTask {
  Phaseno: number | null;
  UnitName: string;
  Task: string;
  RelatedTo: string | null;
  RelatedToPurpose: string | null;
  RelatedFrom: string | null;
  Objective: string | null;
  TimingType: string | null;
  DTG: string | null;
  SuccessSignal: string | null;
  Formation: string | null;
  StartLoc: string | null;
  Remarks: string | null;
}

/** A row of one of the UI's database tables, in the shape the table renders. */
export interface DbTableRowPayload {
  id: string;
  values: Record<string, string>;
}

/** Keyed by the TaskSyncTable's own tab ids. */
export interface DbTables {
  prelimOps: DbTableRowPayload[];
  phaseInfo: DbTableRowPayload[];
  grouping: DbTableRowPayload[];
  areaDefining: DbTableRowPayload[];
  unitData: DbTableRowPayload[];
  sitInfo: DbTableRowPayload[];
  ownSitInfo: DbTableRowPayload[];
  comdElectr: DbTableRowPayload[];
}

export interface PipelineRunResult {
  status: string;
  pipeline: string;
  elapsed_ms: number;
  doc_id?: string;
  filename?: string;
  was_encrypted?: boolean;
  raw_text?: string;

  /** The UI's primary contract: already grouped, coloured and windowed. */
  task_sync: TaskSyncData;

  /** The same canonical list under the names older consumers read. */
  tasks: CanonicalTask[];
  commands: CanonicalTask[];
  records: CanonicalTask[];
  orders: CanonicalTask[];
  flat_tasks: CanonicalTask[];

  meta_data: MetaDataSchema1;
  prelim_ops_info: PrelimOpsRecord[];
  phase_info: PhaseInfoRecord[];
  audit_trail: AuditEntry[];

  /** The UI's other nine tabs, already in its row shape. */
  db_tables: DbTables;
  table_counts: Record<string, number>;

  provenance: Provenance;
  progress?: ProgressEvent[];

  timing_summary: {
    overall_from: string;
    overall_to: string;
    anchor_mon_yr: string;
  };
  metadata: { operation_name: string; issuing_unit: string };

  /** The untouched registry dump, when the caller asked for it. */
  extracted?: Record<string, unknown>;
}

/**
 * What the app holds after an extraction, whichever engine produced it.
 * `source` is never inferred from the shape of the data - the client sets it
 * from the call it actually made, so the UI can state it on screen.
 */
export interface ExtractionOutcome {
  source: ExtractionSource;
  taskSync: TaskSyncData;
  /** The other nine tables, when a pipeline run produced them. */
  dbTables?: DbTables;
  metaData?: MetaDataSchema1;
  /** Present only for a real pipeline run. */
  run?: PipelineRunResult;
  /** Why the fallback was used, when it was. */
  fallbackReason?: string;
  elapsedMs?: number;
}

/** Thrown when the pipeline reports a password is needed, or the wrong one. */
export class PasswordRequiredError extends Error {
  constructor(message: string) {
    super(message);
    this.name = 'PasswordRequiredError';
  }
}

/** Thrown when the pipeline itself failed - never swallowed into a fallback. */
export class PipelineError extends Error {
  readonly httpStatus: number;
  constructor(message: string, httpStatus: number) {
    super(message);
    this.name = 'PipelineError';
    this.httpStatus = httpStatus;
  }
}
