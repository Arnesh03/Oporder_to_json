/**
 * pipelineApi.ts
 *
 * The one client for the OPORD multi-agent pipeline.
 *
 * What this replaces: the previous code tried five candidate URLs in a loop and
 * swallowed every failure, so an unreachable pipeline, a wrong password and a
 * crashed agent were indistinguishable - all three produced a client-side
 * guess presented as a pipeline result.  Here there is one base URL, and each
 * failure keeps its identity: `PasswordRequiredError` when the order is
 * protected, `PipelineError` when the run itself failed. The caller decides what
 * to do about it, and the UI says on screen which engine produced what it shows.
 */

import {
  ExtractTextResult,
  PasswordRequiredError,
  PipelineError,
  PipelineRunResult,
  PipelineStatus,
} from './pipeline.types';

/**
 * Base URL for the pipeline.
 *
 * Empty by default: calls go to `/api/v1/opord/...` on this origin, which the
 * Vite dev proxy forwards to the serving host (see vite.config.js).  Set
 * `VITE_PIPELINE_BASE` to call a pipeline box directly - it then needs CORS,
 * which the serving layer already allows.
 */
const BASE = (import.meta.env?.VITE_PIPELINE_BASE ?? '').replace(/\/+$/, '');

const url = (path: string) => `${BASE}/api/v1/opord${path}`;

/** A protected document reports this before any model is called. */
const PASSWORD_HINTS = ['password-protected', 'decryption failed', 'check the password'];

async function readError(response: Response): Promise<string> {
  try {
    const body = await response.json();
    if (typeof body?.detail === 'string') return body.detail;
    if (typeof body?.error === 'string') return body.error;
    return JSON.stringify(body);
  } catch {
    return `${response.status} ${response.statusText}`;
  }
}

function raise(detail: string, status: number): never {
  const lower = detail.toLowerCase();
  if (PASSWORD_HINTS.some((hint) => lower.includes(hint))) {
    throw new PasswordRequiredError(detail);
  }
  throw new PipelineError(detail, status);
}

/**
 * Is the pipeline actually able to run?
 *
 * Returns null when the service cannot be reached at all, so the caller can
 * distinguish "no pipeline here" from "pipeline present but not ready".
 */
export async function fetchPipelineStatus(signal?: AbortSignal): Promise<PipelineStatus | null> {
  try {
    const response = await fetch(url('/pipeline-status'), { signal });
    if (!response.ok) return null;
    return (await response.json()) as PipelineStatus;
  } catch {
    return null;
  }
}

/**
 * Decrypt and read an order without running any agent.
 *
 * Cheap and offline: it reports the issuing unit, the units found and which of
 * them the pre-flight sieve would gate, so the operator can confirm the document
 * was understood before paying for a full run.
 */
export async function extractOrderText(
  file: File,
  password?: string,
  signal?: AbortSignal
): Promise<ExtractTextResult> {
  const form = new FormData();
  form.append('file', file);
  if (password) form.append('password', password);

  const response = await fetch(url('/extract-text'), { method: 'POST', body: form, signal });
  if (!response.ok) raise(await readError(response), response.status);
  return (await response.json()) as ExtractTextResult;
}

/**
 * Run the multi-agent pipeline on an uploaded order.
 *
 * Tens of model calls, so there is no client-side timeout: the serving layer
 * owns the deadline (240s per call) and an abort signal is the way to stop it.
 */
export async function runUnitPipelineOnFile(
  file: File,
  options: {
    password?: string;
    planName?: string;
    docId?: string;
    model?: string;
    maxWorkers?: number;
    signal?: AbortSignal;
  } = {}
): Promise<PipelineRunResult> {
  const form = new FormData();
  form.append('file', file);
  if (options.password) form.append('password', options.password);
  if (options.planName) form.append('plan_name', options.planName);
  if (options.docId) form.append('doc_id', options.docId);
  if (options.model) form.append('model', options.model);
  form.append('max_workers', String(options.maxWorkers ?? 4));

  const response = await fetch(url('/unit-pipeline'), {
    method: 'POST',
    body: form,
    signal: options.signal,
  });
  if (!response.ok) raise(await readError(response), response.status);
  return (await response.json()) as PipelineRunResult;
}

/**
 * Run the multi-agent pipeline on order text - the path used when the operator
 * has typed or dictated the order into the form rather than uploaded a file.
 */
export async function runUnitPipelineOnText(
  text: string,
  options: {
    planName?: string;
    docId?: string;
    model?: string;
    maxWorkers?: number;
    signal?: AbortSignal;
  } = {}
): Promise<PipelineRunResult> {
  const response = await fetch(url('/multiagent-parse'), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      text,
      plan_name: options.planName,
      doc_id: options.docId ?? 'opord_doc',
      model: options.model,
      max_workers: options.maxWorkers ?? 4,
      include_registry: false,
    }),
    signal: options.signal,
  });
  if (!response.ok) raise(await readError(response), response.status);
  return (await response.json()) as PipelineRunResult;
}

/** A human reading of how long a run took. */
export function formatElapsed(ms?: number): string {
  if (!ms || ms < 0) return '';
  if (ms < 1000) return `${ms} ms`;
  const seconds = ms / 1000;
  if (seconds < 90) return `${seconds.toFixed(1)} s`;
  const mins = Math.floor(seconds / 60);
  return `${mins}m ${Math.round(seconds - mins * 60)}s`;
}
