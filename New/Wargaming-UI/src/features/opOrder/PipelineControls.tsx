/**
 * PipelineControls.tsx
 *
 * Two small pieces of pipeline chrome the UI previously had no way to show.
 *
 * `PipelineStatusBadge` asks the serving layer what it can actually run, so an
 * operator learns that the model server is down *before* starting an
 * extraction, rather than inferring it from a result that quietly came from
 * somewhere else.
 *
 * `PasswordPrompt` exists because a protected order used to produce an empty
 * form: the browser cannot open an encrypted .docx, and the password was never
 * sent to the pipeline that can decrypt it.
 */

import React, { useEffect, useRef, useState } from 'react';
import { PipelineStatus } from './pipeline.types';
import { fetchPipelineStatus } from './pipelineApi';
import styles from './PipelineControls.module.css';

// ---------------------------------------------------------------------------
// Status badge
// ---------------------------------------------------------------------------
type BadgeState = 'checking' | 'ready' | 'degraded' | 'down';

export function usePipelineStatus(pollMs = 0) {
  const [status, setStatus] = useState<PipelineStatus | null>(null);
  const [checked, setChecked] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    let timer: ReturnType<typeof setInterval> | undefined;

    const check = async () => {
      const result = await fetchPipelineStatus(controller.signal);
      setStatus(result);
      setChecked(true);
    };

    void check();
    if (pollMs > 0) timer = setInterval(() => void check(), pollMs);

    return () => {
      controller.abort();
      if (timer) clearInterval(timer);
    };
  }, [pollMs]);

  return { status, checked };
}

interface PipelineStatusBadgeProps {
  /** Shows a busy state while a run is in flight. */
  busy?: boolean;
  pollMs?: number;
}

export function PipelineStatusBadge({ busy = false, pollMs = 0 }: PipelineStatusBadgeProps) {
  const { status, checked } = usePipelineStatus(pollMs);

  let state: BadgeState = 'checking';
  let label = 'Checking pipeline…';
  let detail = '';

  if (busy) {
    state = 'ready';
    label = 'Running';
    detail = 'multi-agent extraction in progress';
  } else if (checked && !status) {
    state = 'down';
    label = 'Pipeline offline';
    detail = 'start LLM_SERVING.multiagent_server';
  } else if (status?.ready) {
    state = 'ready';
    label = 'Multi-agent ready';
    detail = `${status.ollama.model} · temp ${status.model_settings.temperature}`;
  } else if (status) {
    state = 'degraded';
    label = 'Pipeline not ready';
    detail = status.ollama.reachable
      ? 'model server reachable, pipeline unavailable'
      : `no model server at ${status.ollama.host}`;
  }

  const dotClass = busy
    ? styles.dotBusy
    : state === 'ready'
      ? styles.dotReady
      : state === 'degraded'
        ? styles.dotDegraded
        : styles.dotDown;

  const title = status
    ? [
        `Pipeline: ${status.default_pipeline}`,
        `Model: ${status.ollama.model} @ ${status.ollama.host}`,
        `Available: ${status.ollama.models.join(', ') || 'none reported'}`,
        ...status.notes,
      ].join('\n')
    : 'The pipeline service did not answer on /api/v1/opord.';

  return (
    <span className={styles.badge} title={title}>
      <span className={`${styles.dot} ${dotClass}`} />
      <span className={styles.badgeLabel}>{label}</span>
      {detail && <span className={styles.badgeDetail}>· {detail}</span>}
    </span>
  );
}

// ---------------------------------------------------------------------------
// Password prompt
// ---------------------------------------------------------------------------
interface PasswordPromptProps {
  fileName: string;
  /** Set when a previous attempt was rejected. */
  error?: string;
  busy?: boolean;
  onSubmit: (password: string) => void;
  onCancel: () => void;
}

export function PasswordPrompt({
  fileName,
  error,
  busy = false,
  onSubmit,
  onCancel,
}: PasswordPromptProps) {
  const [value, setValue] = useState('');
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    inputRef.current?.focus();
  }, []);

  const submit = (event: React.FormEvent) => {
    event.preventDefault();
    if (value && !busy) onSubmit(value);
  };

  return (
    <div
      className={styles.backdrop}
      role="dialog"
      aria-modal="true"
      aria-labelledby="pwd-title"
      onKeyDown={(e) => {
        if (e.key === 'Escape' && !busy) onCancel();
      }}
    >
      <form className={styles.dialog} onSubmit={submit}>
        <h2 className={styles.dialogTitle} id="pwd-title">
          This order is password-protected
        </h2>
        <p className={styles.dialogText}>
          <span className={styles.fileName}>{fileName}</span> is encrypted, so it
          cannot be read in the browser. The pipeline decrypts it on the serving
          host and nothing is written to disk.
        </p>

        <label className={styles.label} htmlFor="opord-password">
          Document password
        </label>
        <input
          ref={inputRef}
          id="opord-password"
          className={styles.input}
          type="password"
          value={value}
          autoComplete="off"
          disabled={busy}
          onChange={(e) => setValue(e.target.value)}
        />

        {error && <p className={styles.error}>{error}</p>}

        <div className={styles.actions}>
          <button type="button" className={styles.btn} onClick={onCancel} disabled={busy}>
            Cancel
          </button>
          <button
            type="submit"
            className={`${styles.btn} ${styles.btnPrimary}`}
            disabled={!value || busy}
          >
            {busy ? 'Opening…' : 'Open order'}
          </button>
        </div>
      </form>
    </div>
  );
}
