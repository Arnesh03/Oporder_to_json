/**
 * PipelineProvenancePanel.tsx
 *
 * Shows where the task table came from.
 *
 * The multi-agent pipeline's claim is not that it uses several agents; it is
 * that its output carries its own provenance - each cross-unit value names the
 * agent that supplied it, the orchestrator that verified it, and the reason.
 * None of that reached the screen before: the UI received the registry and
 * discarded it.  This panel is where it lands, so an extraction can be argued
 * with a planner instead of merely believed.
 *
 * Four views: the agent registry (one row per agent, fixed at spawn), the audit
 * trail (every committed or rejected cross-unit change), the run timeline, and
 * the schemas the run produced.
 */

import React, { useMemo, useState } from 'react';
import { ExtractionOutcome, AgentRow, AuditEntry } from './pipeline.types';
import { formatElapsed } from './pipelineApi';
import styles from './PipelineProvenancePanel.module.css';

type View = 'agents' | 'audit' | 'timeline' | 'schemas';

interface PipelineProvenancePanelProps {
  outcome: ExtractionOutcome | null;
  onClose?: () => void;
}

function statusPill(status: string): string {
  const s = (status || '').toUpperCase();
  if (s.includes('SKIP') || s.includes('DEFER')) return styles.pillSkipped;
  if (s.includes('COMMITTED')) return styles.pillCommitted;
  if (s.includes('CHECKED')) return styles.pillChecked;
  if (s.includes('DONE')) return styles.pillDone;
  return styles.pillSkipped;
}

function show(value: unknown): string {
  if (value === null || value === undefined || value === '') return '—';
  return String(value);
}

/** One cell describing a value transition, honest about no-op proposals. */
function ChangeCell({ entry }: { entry: AuditEntry }) {
  const from = show(entry.old_value);
  const to = show(entry.new_value);
  const isNoop = from === to;
  return (
    <div className={styles.change}>
      {isNoop ? (
        <span className={styles.muted}>{to}</span>
      ) : (
        <>
          <span className={styles.oldVal}>{from}</span>
          <span className={styles.arrow}>→</span>
          <span className={styles.newVal}>{to}</span>
        </>
      )}
    </div>
  );
}

export function PipelineProvenancePanel({ outcome, onClose }: PipelineProvenancePanelProps) {
  const [view, setView] = useState<View>('agents');

  const run = outcome?.run;
  const totals = run?.provenance?.totals;

  const agents: AgentRow[] = run?.provenance?.agents ?? [];
  const audit: AuditEntry[] = run?.audit_trail ?? [];
  const progress = run?.progress ?? [];

  // Rejections first: a planner reading this wants the disputed values at the
  // top, not buried under a run of approvals.
  const auditOrdered = useMemo(() => {
    const rejected = audit.filter((e) => e.verification_status !== 'APPROVED_AND_COMMITTED');
    const approved = audit.filter((e) => e.verification_status === 'APPROVED_AND_COMMITTED');
    return [...rejected, ...approved];
  }, [audit]);

  const isPipeline = outcome?.source === 'unit_pipeline';

  return (
    <div className={styles.windowCard}>
      <div className={styles.windowHeader}>
        <div className={styles.titleGroup}>
          <span className={styles.title}>Extraction provenance</span>
          {run && (
            <span className={styles.subtitle}>
              {run.provenance.issuingUnit || run.metadata?.issuing_unit} ·{' '}
              {formatElapsed(run.elapsed_ms)}
              {run.was_encrypted ? ' · decrypted' : ''}
            </span>
          )}
        </div>
        {onClose && (
          <button type="button" className={styles.closeBtn} onClick={onClose} aria-label="Close provenance panel">
            ✕
          </button>
        )}
      </div>

      {/* Which engine produced what is on screen - stated, never inferred. */}
      <div className={`${styles.sourceBanner} ${isPipeline ? styles.sourcePipeline : styles.sourceFallback}`}>
        <span className={`${styles.sourceDot} ${isPipeline ? styles.dotPipeline : styles.dotFallback}`} />
        <span className={styles.sourceText}>
          {isPipeline ? (
            <>
              <strong>Multi-agent unit pipeline.</strong> One agent per unit, each
              reading only its own slice of the order. Cross-unit values below were
              supplied by the supported unit and committed by the orchestrator.
            </>
          ) : (
            <>
              <strong>Local approximation — not a pipeline result.</strong>{' '}
              {outcome?.fallbackReason ||
                'The pipeline did not run, so the table was derived in the browser.'}{' '}
              There is no per-agent provenance for these rows.
            </>
          )}
        </span>
      </div>

      {!run ? (
        <div className={styles.body}>
          <p className={styles.empty}>
            Run the multi-agent pipeline to see the agent registry, the audit trail
            and the run timeline here.
          </p>
        </div>
      ) : (
        <>
          <div className={styles.tabs} role="tablist">
            {([
              ['agents', 'Agent registry', agents.length],
              ['audit', 'Audit trail', audit.length],
              ['timeline', 'Run timeline', progress.length],
              ['schemas', 'Schemas', null],
            ] as Array<[View, string, number | null]>).map(([id, label, count]) => (
              <button
                key={id}
                type="button"
                role="tab"
                aria-selected={view === id}
                className={`${styles.tab} ${view === id ? styles.tabActive : ''}`}
                onClick={() => setView(id)}
              >
                {label}
                {count !== null && <span className={styles.tabCount}>{count}</span>}
              </button>
            ))}
          </div>

          <div className={styles.body}>
            {totals && (
              <div className={styles.totals}>
                <div className={styles.totalCell}>
                  <div className={styles.totalValue}>{totals.units}</div>
                  <div className={styles.totalLabel}>units found</div>
                </div>
                <div className={styles.totalCell}>
                  <div className={styles.totalValue}>{totals.tasks}</div>
                  <div className={styles.totalLabel}>tasks</div>
                </div>
                <div className={styles.totalCell}>
                  <div className={styles.totalValue}>{totals.peerChangesCommitted}</div>
                  <div className={styles.totalLabel}>peer-verified</div>
                </div>
                <div className={styles.totalCell}>
                  <div className={styles.totalValue}>{totals.gatedRows}</div>
                  <div className={styles.totalLabel}>gated, no cost</div>
                </div>
              </div>
            )}

            {view === 'agents' && (
              <>
                <p className={styles.note}>
                  Rows are allocated once, when units are discovered, and the table's
                  shape is then fixed for the run. A unit the sieve gates keeps its
                  row and costs no model call — so a missing unit shows up as a row,
                  not as an absence.
                </p>
                <div className={styles.tableWrap}>
                  <table className={styles.table}>
                    <thead>
                      <tr>
                        <th className={styles.num}>#</th>
                        <th>Agent</th>
                        <th>Owns</th>
                        <th>Status</th>
                        <th className={styles.num}>Recs</th>
                        <th className={styles.num}>Peer msgs</th>
                        <th className={styles.num}>Edits</th>
                      </tr>
                    </thead>
                    <tbody>
                      {agents.map((a) => (
                        <tr key={a.agentId}>
                          <td className={styles.num}>{a.rowId}</td>
                          <td className={styles.unitCell}>{a.agentName}</td>
                          <td className={styles.muted}>
                            {a.assignedUnit}
                            {a.echelon ? ` · ${a.echelon}` : ''}
                          </td>
                          <td>
                            <span className={`${styles.pill} ${statusPill(a.status)}`}>{a.status}</span>
                          </td>
                          <td className={styles.num}>{a.jsonCount}</td>
                          <td className={styles.num}>{a.peerInteractions.length}</td>
                          <td className={styles.num}>{a.dynamicEdits.length}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </>
            )}

            {view === 'audit' && (
              <>
                <p className={styles.note}>
                  Every cross-unit change, with the unit that asked, the unit that
                  answered from its own orders, and the orchestrator's stated reason
                  for committing or rejecting it. A proposal that restated the value
                  already present is marked <em>no change</em>.
                </p>
                {auditOrdered.length === 0 ? (
                  <p className={styles.empty}>No cross-unit changes in this run.</p>
                ) : (
                  <div className={styles.tableWrap}>
                    <table className={styles.table}>
                      <thead>
                        <tr>
                          <th>Asked</th>
                          <th>Answered</th>
                          <th>Field</th>
                          <th>Value</th>
                          <th>Verdict</th>
                        </tr>
                      </thead>
                      <tbody>
                        {auditOrdered.map((e, i) => {
                          const committed = e.verification_status === 'APPROVED_AND_COMMITTED';
                          const noop = show(e.old_value) === show(e.new_value);
                          return (
                            <tr key={`${e.requesting_unit}-${e.field_name}-${i}`}>
                              <td className={styles.unitCell}>{e.requesting_unit}</td>
                              <td className={styles.unitCell}>{e.sibling_unit}</td>
                              <td className={styles.muted}>{e.field_name}</td>
                              <td className={styles.wrapCell}>
                                <ChangeCell entry={e} />
                                {e.reason && <div className={styles.reason}>{e.reason}</div>}
                              </td>
                              <td>
                                <span
                                  className={`${styles.pill} ${
                                    noop
                                      ? styles.pillNoop
                                      : committed
                                        ? styles.pillCommitted
                                        : styles.pillRejected
                                  }`}
                                >
                                  {noop ? 'no change' : committed ? 'committed' : 'rejected'}
                                </span>
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                )}
              </>
            )}

            {view === 'timeline' && (
              <>
                <p className={styles.note}>
                  What each stage did, in the order it happened, timed from the start
                  of the run.
                </p>
                <ul className={styles.stageList}>
                  {progress.map((p, i) => (
                    <li key={`${p.stage}-${i}`} className={styles.stageRow}>
                      <span className={styles.stageTime}>{formatElapsed(p.at_ms) || '0 ms'}</span>
                      <span>
                        <span className={styles.stageName}>{p.stage}</span>
                        {p.data ? (
                          <div className={styles.stageData}>
                            {Object.entries(p.data as Record<string, unknown>)
                              .filter(([, v]) => v !== null && v !== '' && !Array.isArray(v))
                              .slice(0, 4)
                              .map(([k, v]) => `${k}: ${String(v)}`)
                              .join(' · ')}
                          </div>
                        ) : null}
                      </span>
                    </li>
                  ))}
                </ul>
              </>
            )}

            {view === 'schemas' && (
              <>
                <p className={styles.note}>
                  The order's overall window is read from its MISSION paragraph where
                  it states one; the source of each bound is named, and no start time
                  is invented to match a deadline.
                </p>
                <div className={styles.tableWrap}>
                  <table className={styles.table}>
                    <tbody>
                      <tr>
                        <th>Mission</th>
                        <td className={styles.wrapCell}>{show(run.meta_data?.Mission)}</td>
                      </tr>
                      <tr>
                        <th>Window</th>
                        <td>
                          {show(run.task_sync.overallFrom)}{' '}
                          <span className={styles.muted}>
                            ({run.task_sync.overallFromSource})
                          </span>
                          <span className={styles.arrow}>→</span>
                          {show(run.task_sync.overallTo)}{' '}
                          <span className={styles.muted}>({run.task_sync.overallToSource})</span>
                        </td>
                      </tr>
                      <tr>
                        <th>Phases</th>
                        <td>
                          {run.phase_info.length} records ·{' '}
                          {run.task_sync.phases.filter((p) => !(p as { isUnphased?: boolean }).isUnphased).length}{' '}
                          numbered
                          {totals && totals.unphasedShown > 0 && (
                            <span className={styles.muted}>
                              {' '}
                              · {totals.unphasedShown} task
                              {totals.unphasedShown === 1 ? '' : 's'} stated without a phase
                            </span>
                          )}
                        </td>
                      </tr>
                      <tr>
                        <th>Prelim ops</th>
                        <td className={styles.wrapCell}>
                          {run.prelim_ops_info.length === 0
                            ? '—'
                            : run.prelim_ops_info
                                .map((p) => `${p.Task} · ${p.TaskedUnit}${p.DTG ? ` · ${p.DTG}` : ''}`)
                                .join(' / ')}
                        </td>
                      </tr>
                      <tr>
                        <th>Mandates</th>
                        <td className={styles.wrapCell}>
                          {(run.task_sync.mandates ?? []).join(' / ') || '—'}
                        </td>
                      </tr>
                    </tbody>
                  </table>
                </div>
              </>
            )}
          </div>
        </>
      )}
    </div>
  );
}
