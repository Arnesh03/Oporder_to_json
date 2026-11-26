// opOrderApi.ts
//
// The boundary between the form the operator fills in and the OPORD pipeline.
//
// Two things changed here.  First, a result from the pipeline is now *used*:
// the server already groups tasks by phase, windows them, colours them and
// records where every value came from, so the old behaviour - discard that and
// re-derive it client-side from the same text - threw away the provenance that
// is the whole point of the multi-agent engine.  Second, the fallback is no
// longer silent: it is labelled, and the reason is carried with it, so the UI
// can say which engine produced what is on screen.

import { OpOrderData } from './opOrder.types';
import { extractTaskSyncFromOpOrder, TaskSyncData } from './taskSyncExtractor';
import {
  ExtractionOutcome,
  PasswordRequiredError,
  PipelineError,
  PipelineRunResult,
} from './pipeline.types';
import {
  extractOrderText,
  runUnitPipelineOnFile,
  runUnitPipelineOnText,
} from './pipelineApi';

export interface OpOrderParseApiResponse {
  status: string;
  extracted?: unknown;
  elapsed_ms?: number;
  error?: string;
}

/**
 * Builds the complete military OPORD text representation from form fields.
 *
 * The headings matter: the pipeline's unit finder anchors its scan at EXECUTION
 * and the slicer looks for MISSION and Own, so this layout is what makes a
 * typed-in order parseable by the same code that reads a real .docx.
 */
export function buildOpOrderFullText(data: Partial<OpOrderData>): string {
  const parts: string[] = [];

  const headers: string[] = [];
  if (data.reportNumber) headers.push(`REPORT NUMBER: ${data.reportNumber}`);
  if (data.classification) headers.push(`CLASSIFICATION: ${data.classification}`);
  if (data.dtg) headers.push(`DTG: ${data.dtg}`);
  if (data.references) headers.push(`REFERENCES: ${data.references}`);
  if (data.from) headers.push(`FROM: ${data.from}`);
  if (data.to) headers.push(`TO: ${data.to}`);
  if (headers.length > 0) {
    parts.push(headers.join('\n'));
  }

  if (data.enemy || data.own) {
    let sit = 'SITUATION\n';
    if (data.enemy) sit += `Enemy\n${data.enemy.trim()}\n`;
    if (data.own) sit += `Own\n${data.own.trim()}\n`;
    parts.push(sit.trim());
  }

  if (data.mission) {
    parts.push(`MISSION\n${data.mission.trim()}`);
  }

  if (data.execution) {
    parts.push(`EXECUTION\n${data.execution.trim()}`);
  }

  if (data.adminLogistics) {
    parts.push(`ADMINISTRATION AND LOGISTICS\n${data.adminLogistics.trim()}`);
  }

  if (data.commandSignal) {
    parts.push(`COMMAND AND SIGNAL\n${data.commandSignal.trim()}`);
  }

  return parts.join('\n\n');
}

/** The task table as the pipeline built it - used as-is, not re-derived. */
function outcomeFromRun(run: PipelineRunResult): ExtractionOutcome {
  return {
    source: 'unit_pipeline',
    taskSync: run.task_sync,
    // The run fills all ten tabs, not just Task Sync.
    dbTables: run.db_tables,
    metaData: run.meta_data,
    run,
    elapsedMs: run.elapsed_ms,
  };
}

function outcomeFromClient(
  opOrder: Partial<OpOrderData>,
  reason: string,
  structured?: unknown
): ExtractionOutcome {
  return {
    source: 'client_fallback',
    taskSync: extractTaskSyncFromOpOrder(opOrder, structured),
    fallbackReason: reason,
  };
}

function describe(err: unknown): string {
  if (err instanceof PipelineError) return err.message;
  if (err instanceof PasswordRequiredError) return err.message;
  if (err instanceof Error) {
    // A fetch that never reached the service - the usual cause is that
    // `python -m LLM_SERVING.multiagent_server` is not running.
    if (err.name === 'TypeError') {
      return 'The pipeline service could not be reached on /api/v1/opord. Start it with: python -m LLM_SERVING.multiagent_server';
    }
    return err.message;
  }
  return String(err);
}

/**
 * Run the multi-agent pipeline over the order currently in the form.
 *
 * On failure this returns a *labelled* client-side extraction rather than
 * throwing, because the operator should still get a workspace - but the UI is
 * told it is looking at a local approximation, and why.
 */
export async function parseOpOrderWithPipeline(
  opOrder: Partial<OpOrderData>,
  options: { planName?: string; signal?: AbortSignal } = {}
): Promise<ExtractionOutcome> {
  const fullText = buildOpOrderFullText(opOrder);

  if (!fullText.trim()) {
    return outcomeFromClient(opOrder, 'The order form is empty.');
  }

  try {
    const run = await runUnitPipelineOnText(fullText, {
      planName: options.planName || opOrder.reportNumber || undefined,
      signal: options.signal,
    });
    return outcomeFromRun(run);
  } catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError') throw err;
    return outcomeFromClient(opOrder, describe(err));
  }
}

/**
 * Run the multi-agent pipeline over an uploaded order file.
 *
 * `PasswordRequiredError` is deliberately allowed to propagate: the caller must
 * prompt for a password, because guessing - or falling back to an empty
 * client-side parse of an encrypted file - is not a useful answer.
 */
export async function parseOpOrderFileWithPipeline(
  file: File,
  options: { password?: string; planName?: string; signal?: AbortSignal } = {}
): Promise<PipelineRunResult> {
  return runUnitPipelineOnFile(file, {
    password: options.password,
    planName: options.planName || file.name.replace(/\.[^.]+$/, ''),
    docId: file.name,
    signal: options.signal,
  });
}

/**
 * Uploads a document to the pipeline to decrypt (if protected) and read its
 * text, along with the issuing unit and the units discovered in it.
 *
 * Returns null only when the service is unreachable.  A protected document
 * raises `PasswordRequiredError` so the caller can ask for the password.
 */
export async function extractTextWithBackend(
  file: File,
  password?: string
): Promise<{
  rawText: string;
  issuingUnit?: string;
  units?: string[];
  wasEncrypted?: boolean;
  extracted?: unknown;
} | null> {
  try {
    const result = await extractOrderText(file, password);
    return {
      rawText: result.raw_text,
      issuingUnit: result.issuing_unit,
      units: result.units,
      wasEncrypted: result.was_encrypted,
      extracted: result.unit_detail,
    };
  } catch (err) {
    if (err instanceof PasswordRequiredError) throw err;
    return null;
  }
}

// ---------------------------------------------------------------------------
// Back-compatible aliases
// ---------------------------------------------------------------------------

/**
 * @deprecated Use {@link parseOpOrderWithPipeline}, which reports which engine
 * produced the result.  Kept so existing call sites keep compiling.
 */
export async function parseOpOrderWithBackend(
  opOrder: Partial<OpOrderData>
): Promise<TaskSyncData> {
  const outcome = await parseOpOrderWithPipeline(opOrder);
  return outcome.taskSync;
}

/**
 * @deprecated Use {@link parseOpOrderFileWithPipeline}.
 */
export async function uploadAndParseOpOrderDocument(
  file: File,
  password?: string
): Promise<OpOrderParseApiResponse | null> {
  try {
    const run = await parseOpOrderFileWithPipeline(file, { password });
    return { status: run.status, extracted: run.extracted ?? run.flat_tasks, elapsed_ms: run.elapsed_ms };
  } catch (err) {
    if (err instanceof PasswordRequiredError) throw err;
    return { status: 'ERROR', error: describe(err) };
  }
}
