import React, { useState, useEffect, useRef } from 'react';
import { useWizard } from '../../stores/WizardContext';
import { extractTaskSyncFromOpOrder, TaskSyncData, TaskSyncRow, TaskSyncPhase } from './taskSyncExtractor';
import { transcribeAudio } from '../recordAudio/transcribeApi';
import { postProcessAsrText } from '../recordAudio/asrPostProcessor';
import { parseSingleCommand, mapOrderRecordToTaskSyncRow } from './singleCommandApi';
import styles from './TaskSyncTable.module.css';

type DbMultiTableId =
  | 'prelimOps'
  | 'phaseInfo'
  | 'grouping'
  | 'areaDefining'
  | 'unitData'
  | 'sitInfo'
  | 'ownSitInfo'
  | 'comdElectr';

type ActiveWindowTab = 'taskSync' | 'metaData' | DbMultiTableId;

interface DbTableRow {
  id: string;
  values: Record<string, string>;
}

const META_DATA_FIELDS = [
  'UnitName',
  'PlayerName',
  'Own/En',
  'OpOrdNumber',
  'OpOrdInfo',
  'Mission',
  'No of Phases',
  'PrelimOps',
] as const;

const DB_TABLE_SCHEMAS: Record<DbMultiTableId, { label: string; fields: string[] }> = {
  prelimOps: {
    label: 'PrelimOpsInfo',
    fields: ['UnitName', 'PrelimOps', 'Task', 'TaskedUnit', 'DTG', 'Remarks'],
  },
  phaseInfo: {
    label: 'Phase Info',
    fields: ['UnitName', 'PhNumer', 'Task'],
  },
  grouping: {
    label: 'Grouping',
    fields: [
      'UnitName',
      'Qty',
      'GroupedTo',
      'Phaseno',
      'Duration',
      'FromDTG',
      'ToDTG',
      'DTG',
      'Grouped Unit',
      'Remarks',
    ],
  },
  areaDefining: {
    label: 'Area Defining',
    fields: ['AreaType', 'Phaseno', 'Location/Polygon', 'RelatedTask', 'DTG', 'Remarks'],
  },
  unitData: {
    label: 'UnitData',
    fields: ['UnitName', 'Phaseno', 'Location/Polygon', 'RelatedTask', 'DTG', 'Remarks'],
  },
  sitInfo: {
    label: 'SitInfo',
    fields: ['UnitName', 'Ensit', 'Own Sit'],
  },
  ownSitInfo: {
    label: 'OwnSitInfo',
    fields: ['UnitName', 'OwnSit', 'SubUnit', 'Task'],
  },
  comdElectr: {
    label: 'Comd&Electr',
    fields: ['HQName', 'PhNum', 'Loc', 'Remarks'],
  },
};

const DB_TAB_ORDER: Array<{ id: ActiveWindowTab; label: string }> = [
  { id: 'metaData', label: 'MetaData' },
  { id: 'prelimOps', label: 'PrelimOpsInfo' },
  { id: 'unitData', label: 'UnitData' },
  { id: 'phaseInfo', label: 'Phase Info' },
  { id: 'taskSync', label: 'Task Sync' },
  { id: 'grouping', label: 'Grouping' },
  { id: 'areaDefining', label: 'Area Defining' },
  { id: 'sitInfo', label: 'SitInfo' },
  { id: 'ownSitInfo', label: 'OwnSitInfo' },
  { id: 'comdElectr', label: 'Comd&Electr' },
];

function createBlankMetaData(): Record<string, string> {
  return META_DATA_FIELDS.reduce<Record<string, string>>((acc, field) => {
    acc[field] = '';
    return acc;
  }, {});
}

function createBlankRow(fields: string[], suffix: string): DbTableRow {
  const values = fields.reduce<Record<string, string>>((acc, field) => {
    acc[field] = '';
    return acc;
  }, {});
  return { id: `row-${suffix}`, values };
}

function createInitialDbTables(): Record<DbMultiTableId, DbTableRow[]> {
  return (Object.keys(DB_TABLE_SCHEMAS) as DbMultiTableId[]).reduce<
    Record<DbMultiTableId, DbTableRow[]>
  >((acc, tableId) => {
    acc[tableId] = [createBlankRow(DB_TABLE_SCHEMAS[tableId].fields, `${tableId}-1`)];
    return acc;
  }, {} as Record<DbMultiTableId, DbTableRow[]>);
}

interface TaskSyncTableProps {
  onClose?: () => void;
  initialData?: TaskSyncData | null;
  /** The other nine tables, as the pipeline built them. */
  initialDbTables?: Partial<Record<DbMultiTableId, DbTableRow[]>> | null;
  /** Schema 1, as the pipeline scraped it from the order header. */
  initialMetaData?: Record<string, string | number> | null;
}

/**
 * Merge pipeline rows into the blank table set.
 *
 * Every declared column is kept even when the pipeline left it empty, so the
 * table keeps its shape and an operator can type into the gaps; a table the
 * pipeline produced nothing for falls back to one blank row rather than
 * rendering as a headerless void.
 */
/** Schema 1 from the pipeline, over the blank MetaData form. */
function mergeMetaData(incoming?: Record<string, string | number> | null): Record<string, string> {
  const base = createBlankMetaData();
  if (!incoming) return base;
  META_DATA_FIELDS.forEach((field) => {
    const value = incoming[field];
    if (value !== undefined && value !== null && String(value) !== '') {
      base[field] = String(value);
    }
  });
  return base;
}

function mergeDbTables(
  incoming?: Partial<Record<DbMultiTableId, DbTableRow[]>> | null
): Record<DbMultiTableId, DbTableRow[]> {
  const base = createInitialDbTables();
  if (!incoming) return base;

  (Object.keys(DB_TABLE_SCHEMAS) as DbMultiTableId[]).forEach((tableId) => {
    const rows = incoming[tableId];
    if (!rows || rows.length === 0) return;
    const fields = DB_TABLE_SCHEMAS[tableId].fields;
    base[tableId] = rows.map((row, idx) => ({
      id: row.id || `row-${tableId}-${idx + 1}`,
      values: fields.reduce<Record<string, string>>((acc, field) => {
        const value = row.values?.[field];
        acc[field] = value === undefined || value === null ? '' : String(value);
        return acc;
      }, {}),
    }));
  });
  return base;
}

function sanitizeTaskSyncData(data: TaskSyncData): TaskSyncData {
  if (!data) return data;
  return {
    ...data,
    phases: (data.phases || []).map((p) => ({
      ...p,
      objectives: Array.isArray(p.objectives) && p.objectives.length > 0
        ? p.objectives
        : [{ id: 'obj-1', label: 'Obj 1', text: '' }],
      rows: (p.rows || []).map((r) => ({
        ...r,
        isCtgcy: Boolean(r.isCtgcy) || r.timingType === 'O/O',
        timingType: r.timingType === 'O/O' ? 'ST' : r.timingType,
        endType: r.endType === 'O/O' ? 'ET' : r.endType,
        asltUnit: (r.asltUnit || '').replace(/\b(?:commando|commondo|comdo)\b/gi, 'COMDO'),
      })),
    })),
  };
}

export function TaskSyncTable({
  onClose,
  initialData,
  initialDbTables = null,
  initialMetaData = null,
}: TaskSyncTableProps) {
  const { state } = useWizard();
  const opOrder = state.data.startPreparation;

  // Initialize extracted Task Sync data from props or active OPORD
  const [taskData, setTaskData] = useState<TaskSyncData>(() =>
    sanitizeTaskSyncData(initialData || extractTaskSyncFromOpOrder(opOrder))
  );
  const [activeTab, setActiveTab] = useState<ActiveWindowTab>('taskSync');
  const [metaDataValues, setMetaDataValues] = useState<Record<string, string>>(() =>
    mergeMetaData(initialMetaData)
  );
  const [dbTables, setDbTables] = useState<Record<DbMultiTableId, DbTableRow[]>>(() =>
    mergeDbTables(initialDbTables)
  );
  const [selectedPhaseIndex, setSelectedPhaseIndex] = useState(0);

  // Single Command Voice State
  const [isRecording, setIsRecording] = useState(false);
  const [recordingSeconds, setRecordingSeconds] = useState(0);
  const [isProcessingCommand, setIsProcessingCommand] = useState(false);
  const [commandFeedback, setCommandFeedback] = useState<{
    type: 'success' | 'error' | 'loading';
    message: string;
  } | null>(null);

  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const audioChunksRef = useRef<Blob[]>([]);
  const timerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const defaultTabRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    defaultTabRef.current?.scrollIntoView({ block: 'nearest', inline: 'center' });
  }, []);

  useEffect(() => {
    if (initialData) {
      setTaskData(sanitizeTaskSyncData(initialData));
      setSelectedPhaseIndex(0);
    }
  }, [initialData]);

  // A new run replaces the other nine tables too; without this they stayed
  // blank no matter what the pipeline extracted.
  useEffect(() => {
    if (initialDbTables) setDbTables(mergeDbTables(initialDbTables));
  }, [initialDbTables]);

  useEffect(() => {
    if (initialMetaData) setMetaDataValues(mergeMetaData(initialMetaData));
  }, [initialMetaData]);

  // Clean up recording timer on unmount
  useEffect(() => {
    return () => {
      if (timerRef.current) clearInterval(timerRef.current);
      if (mediaRecorderRef.current && mediaRecorderRef.current.state === 'recording') {
        mediaRecorderRef.current.stop();
      }
    };
  }, []);

  const handleStartRecording = async () => {
    try {
      setCommandFeedback(null);
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      audioChunksRef.current = [];

      let mimeType = 'audio/webm';
      if (typeof MediaRecorder !== 'undefined') {
        if (MediaRecorder.isTypeSupported('audio/webm;codecs=opus')) {
          mimeType = 'audio/webm;codecs=opus';
        } else if (MediaRecorder.isTypeSupported('audio/mp4')) {
          mimeType = 'audio/mp4';
        } else if (MediaRecorder.isTypeSupported('audio/wav')) {
          mimeType = 'audio/wav';
        }
      }

      const recorder = new MediaRecorder(stream, { mimeType });
      mediaRecorderRef.current = recorder;

      recorder.ondataavailable = (event) => {
        if (event.data && event.data.size > 0) {
          audioChunksRef.current.push(event.data);
        }
      };

      recorder.onstop = async () => {
        stream.getTracks().forEach((track) => track.stop());
        const audioBlob = new Blob(audioChunksRef.current, { type: mimeType });
        if (audioBlob.size > 0) {
          await processVoiceAudio(audioBlob);
        }
      };

      recorder.start(500);
      setIsRecording(true);
      setRecordingSeconds(0);

      timerRef.current = setInterval(() => {
        setRecordingSeconds((prev) => prev + 1);
      }, 1000);
    } catch (err: any) {
      console.error('Microphone access failed:', err);
      setCommandFeedback({
        type: 'error',
        message: `Microphone error: ${err.message || 'Permission denied. Ensure HTTPS or install certificate.'}`,
      });
    }
  };

  const handleStopRecording = () => {
    if (timerRef.current) {
      clearInterval(timerRef.current);
      timerRef.current = null;
    }
    if (mediaRecorderRef.current && mediaRecorderRef.current.state === 'recording') {
      mediaRecorderRef.current.stop();
    }
    setIsRecording(false);
  };

  const processVoiceAudio = async (audioBlob: Blob) => {
    setIsProcessingCommand(true);
    setCommandFeedback({
      type: 'loading',
      message: 'Transcribing speech with ASR engine...',
    });

    try {
      const res = await transcribeAudio(audioBlob);
      const rawText = res.text.trim();
      if (!rawText) {
        throw new Error('No speech detected in recording.');
      }
      const cleaned = postProcessAsrText(rawText);
      await executeSingleCommand(cleaned);
    } catch (err: any) {
      console.error('Voice command transcription failed:', err);
      setCommandFeedback({
        type: 'error',
        message: err.message || 'Speech transcription failed',
      });
      setIsProcessingCommand(false);
    }
  };

  const executeSingleCommand = async (text: string) => {
    const clean = text.trim();
    if (!clean) return;

    setIsProcessingCommand(true);
    setCommandFeedback({
      type: 'loading',
      message: 'Extracting tactical fields via LLM single command pipeline...',
    });

    try {
      const extracted = await parseSingleCommand(clean);
      const newRow = mapOrderRecordToTaskSyncRow(extracted);

      // Determine target phase (e.g. "Phase 2" -> 2nd phase)
      const rawPhase = String(extracted.Phaseno || extracted.phaseno || '').toLowerCase();
      let targetPhaseIdx = selectedPhaseIndex;

      const phaseMatch = rawPhase.match(/\b([1-9]|10)\b/);
      if (phaseMatch) {
        const pNum = parseInt(phaseMatch[1], 10);
        targetPhaseIdx = pNum - 1;
      }

      setTaskData((prev) => {
        const phases = [...prev.phases];

        // If target phase doesn't exist, create it
        while (phases.length <= targetPhaseIdx) {
          const idx = phases.length + 1;
          phases.push({
            id: `phase-${idx}`,
            name: `Phase ${idx}`,
            label: `Phase ${idx}`,
            taskType: 'Attack',
            taskDesc: 'Tactical Operation',
            fromTime: '',
            toTime: '',
            east: '',
            north: '',
            color: idx === 2 ? '#3b82f6' : idx === 3 ? '#10b981' : '#f59e0b',
            objectives: [{ id: 'obj-1', label: 'Obj 1', text: '' }],
            rows: [],
          });
        }

        // Add the new row to the target phase
        phases[targetPhaseIdx] = {
          ...phases[targetPhaseIdx],
          rows: [newRow, ...phases[targetPhaseIdx].rows],
        };

        return { ...prev, phases };
      });

      setSelectedPhaseIndex(targetPhaseIdx);
      setCommandFeedback({
        type: 'success',
        message: `Parsed: [${newRow.asltUnit}] ${newRow.task} ${newRow.objective || ''} -> Phase ${targetPhaseIdx + 1}`,
      });

      setTimeout(() => {
        setCommandFeedback((prev) => (prev?.type === 'success' ? null : prev));
      }, 5000);
    } catch (err: any) {
      console.error('Single command execution failed:', err);
      setCommandFeedback({
        type: 'error',
        message: err.message || 'LLM parsing failed',
      });
    } finally {
      setIsProcessingCommand(false);
    }
  };

  const activePhase = taskData.phases[selectedPhaseIndex] || taskData.phases[0] || {
    id: 'phase-1',
    name: 'Phase 1',
    label: 'Phase One',
    taskType: 'Capture',
    taskDesc: 'Phase 1 Execution',
    fromTime: '',
    toTime: '',
    east: '',
    north: '',
    color: '#d946ef',
    objectives: [{ id: 'obj-1', label: 'Obj 1', text: '' }],
    rows: [],
  };

  const handleUpdateRow = (rowId: string, field: keyof TaskSyncRow, value: any) => {
    setTaskData((prev) => {
      const newPhases = [...prev.phases];
      const p = newPhases[selectedPhaseIndex];
      if (!p) return prev;

      const newRows = p.rows.map((row) => {
        if (row.id === rowId) {
          return { ...row, [field]: value };
        }
        return row;
      });

      newPhases[selectedPhaseIndex] = { ...p, rows: newRows };
      return { ...prev, phases: newPhases };
    });
  };

  const handleDeleteRow = (rowId: string) => {
    setTaskData((prev) => {
      const newPhases = [...prev.phases];
      const p = newPhases[selectedPhaseIndex];
      if (!p) return prev;

      newPhases[selectedPhaseIndex] = {
        ...p,
        rows: p.rows.filter((r) => r.id !== rowId),
      };
      return { ...prev, phases: newPhases };
    });
  };

  const handleInsertRowAfter = (rowId: string) => {
    setTaskData((prev) => {
      const newPhases = [...prev.phases];
      const p = newPhases[selectedPhaseIndex];
      if (!p) return prev;

      const newRow: TaskSyncRow = {
        id: `row-${Date.now()}`,
        asltUnit: '',
        relatedFrom: '11 Infantry Division',
        formation: 'Two-front formation',
        task: 'Capture',
        objective: '',
        taskDesc: '',
        isCtgcy: false,
        resUnit: '-',
        relatedToPurpose: '',
        fireUnit: '-',
        startLoc: 'FUP Alpha',
        timingType: 'ST',
        startTime: '110300',
        endType: 'ET',
        endTime: '110700',
        east: '',
        north: '',
        successSignal: 'Green star flare',
        remarks: '',
        execCode: '',
      };

      const rowIndex = p.rows.findIndex((r) => r.id === rowId);
      const updatedRows = [...p.rows];
      if (rowIndex !== -1) {
        updatedRows.splice(rowIndex + 1, 0, newRow);
      } else {
        updatedRows.push(newRow);
      }

      newPhases[selectedPhaseIndex] = { ...p, rows: updatedRows };
      return { ...prev, phases: newPhases };
    });
  };

  const handleAddPhase = () => {
    const newIdx = taskData.phases.length + 1;
    const wordNum = newIdx === 2 ? 'Two' : newIdx === 3 ? 'Three' : newIdx === 4 ? 'Four' : `${newIdx}`;
    const newPhase: TaskSyncPhase = {
      id: `phase-${newIdx}`,
      name: `Phase ${newIdx}`,
      label: `Phase ${wordNum}`,
      taskType: 'Capture',
      taskDesc: `Phase ${newIdx} Execution`,
      fromTime: '',
      toTime: '',
      east: '',
      north: '',
      color: newIdx === 2 ? '#3b82f6' : newIdx === 3 ? '#10b981' : '#f59e0b',
      objectives: [{ id: 'obj-1', label: 'Obj 1', text: '' }],
      rows: [
        {
          id: `row-${newIdx}-1`,
          asltUnit: 'INF BN A',
          relatedFrom: '11 Infantry Division',
          formation: 'Two-front formation',
          task: 'Capture',
          objective: '',
          taskDesc: 'Capture designated objective',
          isCtgcy: false,
          resUnit: '-',
          relatedToPurpose: '',
          fireUnit: '-',
          startLoc: 'FUP Alpha',
          timingType: 'H Hr',
          startTime: '',
          endType: 'By',
          endTime: '',
          east: '',
          north: '',
          successSignal: 'Green star flare',
          remarks: '',
          execCode: '',
        },
      ],
    };

    setTaskData((prev) => ({
      ...prev,
      phases: [...prev.phases, newPhase],
    }));
    setSelectedPhaseIndex(newIdx - 1);
  };

  const handleAddPhaseObjective = () => {
    setTaskData((prev) => {
      const newPhases = [...prev.phases];
      const p = newPhases[selectedPhaseIndex];
      if (!p) return prev;
      const curObjs = p.objectives || [];
      newPhases[selectedPhaseIndex] = {
        ...p,
        objectives: [
          ...curObjs,
          {
            id: `obj-${curObjs.length + 1}`,
            label: `Obj ${curObjs.length + 1}`,
            text: '',
          },
        ],
      };
      return { ...prev, phases: newPhases };
    });
  };

  const handleUpdatePhaseObjective = (id: string, val: string) => {
    setTaskData((prev) => {
      const newPhases = [...prev.phases];
      const p = newPhases[selectedPhaseIndex];
      if (!p) return prev;
      newPhases[selectedPhaseIndex] = {
        ...p,
        objectives: (p.objectives || []).map((o) => (o.id === id ? { ...o, text: val } : o)),
      };
      return { ...prev, phases: newPhases };
    });
  };

  const handleDeletePhaseObjective = (id: string) => {
    setTaskData((prev) => {
      const newPhases = [...prev.phases];
      const p = newPhases[selectedPhaseIndex];
      if (!p) return prev;
      const filtered = (p.objectives || []).filter((o) => o.id !== id).map((o, idx) => ({
        ...o,
        label: `Obj ${idx + 1}`,
      }));
      newPhases[selectedPhaseIndex] = {
        ...p,
        objectives: filtered,
      };
      return { ...prev, phases: newPhases };
    });
  };

  const handleUpdateMetaDataField = (field: string, value: string) => {
    setMetaDataValues((prev) => ({ ...prev, [field]: value }));
  };

  const handleAddDbTableRow = (tableId: DbMultiTableId, afterRowId?: string) => {
    const newRow = createBlankRow(
      DB_TABLE_SCHEMAS[tableId].fields,
      `${tableId}-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`
    );
    setDbTables((prev) => {
      const rows = [...prev[tableId]];
      if (afterRowId) {
        const idx = rows.findIndex((r) => r.id === afterRowId);
        if (idx !== -1) {
          rows.splice(idx + 1, 0, newRow);
        } else {
          rows.push(newRow);
        }
      } else {
        rows.push(newRow);
      }
      return { ...prev, [tableId]: rows };
    });
  };

  const handleUpdateDbTableCell = (
    tableId: DbMultiTableId,
    rowId: string,
    field: string,
    value: string
  ) => {
    setDbTables((prev) => ({
      ...prev,
      [tableId]: prev[tableId].map((r) =>
        r.id === rowId ? { ...r, values: { ...r.values, [field]: value } } : r
      ),
    }));
  };

  const handleDeleteDbTableRow = (tableId: DbMultiTableId, rowId: string) => {
    setDbTables((prev) => ({
      ...prev,
      [tableId]: prev[tableId].filter((r) => r.id !== rowId),
    }));
  };

  const knownUnits = React.useMemo(() => {
    const set = new Set<string>();
    taskData.phases.forEach((p) => {
      p.rows.forEach((r) => {
        if (r.asltUnit && r.asltUnit.trim() && r.asltUnit !== '-') set.add(r.asltUnit.trim());
        if (r.resUnit && r.resUnit.trim() && r.resUnit !== '-') set.add(r.resUnit.trim());
        if (r.fireUnit && r.fireUnit.trim() && r.fireUnit !== '-') set.add(r.fireUnit.trim());
      });
    });
    return Array.from(set);
  }, [taskData.phases]);

  return (
    <div className={styles.windowCard}>
      {/* 1. Header / Tabs */}
      <div className={styles.windowHeader}>
        <div className={styles.tabsContainer}>
          {DB_TAB_ORDER.map((tabItem) => (
            <div
              key={tabItem.id}
              ref={tabItem.id === 'taskSync' ? defaultTabRef : undefined}
              className={`${styles.tab} ${activeTab === tabItem.id ? styles.activeTab : ''}`}
              onClick={(e) => {
                setActiveTab(tabItem.id);
                e.currentTarget.scrollIntoView({
                  behavior: 'smooth',
                  block: 'nearest',
                  inline: 'nearest',
                });
              }}
            >
              <span>{tabItem.label}</span>
              {tabItem.id === 'taskSync' && (
                <span
                  className={styles.tabClose}
                  onClick={(e) => {
                    e.stopPropagation();
                    onClose?.();
                  }}
                >
                  ✕
                </span>
              )}
            </div>
          ))}
          <div className={styles.tab}>
            <span>Messages</span>
            <span className={styles.tabClose}>✕</span>
          </div>
          <div className={styles.tab}>
            <span>Sp Plan Tables</span>
            <span className={styles.tabClose}>✕</span>
          </div>
        </div>

        <div className={styles.windowControls}>
          <span title="Minimize">—</span>
          <span title="Maximize">□</span>
          <span title="Close" onClick={onClose}>✕</span>
        </div>
      </div>

      {/* 2. Body Content */}
      <div className={styles.bodyContent}>
        {activeTab === 'taskSync' && (
          <>
            {/* Top Row: Tasks Header + Objectives + Timing */}
        <div className={styles.topRow}>
          <div className={styles.planSection}>
            <h2 className={styles.tasksTitle}>Tasks</h2>
            <div className={styles.planSelectorGroup}>
              <select
                className={styles.planSelect}
                value={taskData.planName}
                onChange={(e) => setTaskData((prev) => ({ ...prev, planName: e.target.value }))}
              >
                <option value="Op Plan 1">Op Plan 1</option>
                <option value="Op Plan 2">Op Plan 2</option>
                <option value="Op Plan 3">Op Plan 3</option>
              </select>
              <label className={styles.ctgcyLabel}>
                <input
                  type="checkbox"
                  checked={taskData.isCtgcy}
                  onChange={(e) => setTaskData((prev) => ({ ...prev, isCtgcy: e.target.checked }))}
                />
                <span>Ctgcy</span>
              </label>
            </div>
          </div>

          {/* Phase-wise Objectives (on upper side, bound to activePhase.objectives) + Speak Command */}
          <div className={styles.objectivesSection}>
            {(activePhase.objectives || []).map((obj) => (
              <div key={obj.id} className={styles.objectiveRow}>
                <span className={styles.objLabel}>{obj.label}</span>
                <input
                  type="text"
                  className={styles.objInput}
                  value={obj.text}
                  placeholder="Enter Objective"
                  onChange={(e) => handleUpdatePhaseObjective(obj.id, e.target.value)}
                />
                <button
                  type="button"
                  className={styles.objDeleteBtn}
                  title="Remove Objective"
                  onClick={() => handleDeletePhaseObjective(obj.id)}
                >
                  ✕
                </button>
              </div>
            ))}
            <div className={styles.objectiveActionRow}>
              <button type="button" className={styles.addObjBtn} onClick={handleAddPhaseObjective}>
                <span className={styles.actionIconCircle}>+</span>
                <span>Add Objective</span>
              </button>

              {isRecording ? (
                <button
                  type="button"
                  className={styles.micRecordingBtn}
                  onClick={handleStopRecording}
                  title="Click to Stop Recording & Send to LLM Single Command Pipeline"
                >
                  <span className={styles.recordingPulseDot} />
                  <span>Listening (0:{recordingSeconds < 10 ? `0${recordingSeconds}` : recordingSeconds}) — Click to Send</span>
                </button>
              ) : (
                <button
                  type="button"
                  className={styles.micActionBtn}
                  onClick={handleStartRecording}
                  disabled={isProcessingCommand}
                  title="Speak single tactical command (ASR -> LLM pipeline)"
                >
                  <span className={styles.actionIconCircle}>🎤</span>
                  <span>{isProcessingCommand ? 'Processing Voice...' : 'Speak Command'}</span>
                </button>
              )}

              {commandFeedback && (
                <span
                  className={styles.feedbackText}
                  style={{
                    color: commandFeedback.type === 'error' ? '#ef4444' : commandFeedback.type === 'success' ? '#16a34a' : '#0266cc',
                  }}
                >
                  {commandFeedback.message}
                </span>
              )}
            </div>
          </div>

          {/* Timing Section */}
          <div className={styles.timingSection}>
            <div className={styles.timingRow}>
              <span className={styles.timeLabel}>From:</span>
              <input
                type="text"
                className={styles.timeInput}
                value={taskData.overallFrom}
                onChange={(e) => setTaskData((prev) => ({ ...prev, overallFrom: e.target.value }))}
              />
            </div>
            <div className={styles.timingRow}>
              <span className={styles.timeLabel}>To:</span>
              <input
                type="text"
                className={styles.timeInput}
                value={taskData.overallTo}
                onChange={(e) => setTaskData((prev) => ({ ...prev, overallTo: e.target.value }))}
              />
            </div>
          </div>
        </div>

        {/* 3. Phase Header Controls Bar (2-Row Compact Grid matching Reference) */}
        <div className={styles.phaseSection}>
          <div className={styles.phaseGrid}>
            {/* Col 1: Phase Selector & Phase Label */}
            <div className={styles.phaseCol1}>
              <div className={styles.phaseDropdownWrapper}>
                <select
                  className={styles.phaseDropdown}
                  value={selectedPhaseIndex}
                  onChange={(e) => setSelectedPhaseIndex(Number(e.target.value))}
                >
                  {taskData.phases.map((p, idx) => (
                    // Use the name the phase carries. The pipeline emits an
                    // "Unphased" group for tasks the order states without a
                    // phase, and numbering by position would label it "Phase 1".
                    <option key={p.id} value={idx}>
                      {p.name || `Phase ${idx + 1}`}
                    </option>
                  ))}
                </select>
                <span className={styles.selectChevron}>⌵</span>
              </div>
              <input
                type="text"
                className={styles.phaseNameInput}
                value={activePhase.label}
                placeholder="Phase One"
                onChange={(e) => {
                  const val = e.target.value;
                  setTaskData((prev) => {
                    const newPhases = [...prev.phases];
                    newPhases[selectedPhaseIndex].label = val;
                    return { ...prev, phases: newPhases };
                  });
                }}
              />
            </div>

            {/* Col 2: Task Verb & Description */}
            <div className={styles.phaseCol2}>
              <div className={styles.taskVerbSelectWrapper}>
                <select
                  className={styles.phaseTaskSelect}
                  value={activePhase.taskType}
                  onChange={(e) => {
                    const val = e.target.value;
                    setTaskData((prev) => {
                      const newPhases = [...prev.phases];
                      newPhases[selectedPhaseIndex].taskType = val;
                      return { ...prev, phases: newPhases };
                    });
                  }}
                >
                  <option value="Capture">Capture</option>
                  <option value="Establish">Establish</option>
                  <option value="Isolate">Isolate</option>
                  <option value="Breach">Breach</option>
                  <option value="Support">Support</option>
                  <option value="Invest">Invest</option>
                  <option value="Attack">Attack</option>
                  <option value="Defend">Defend</option>
                  {activePhase.taskType &&
                    !['Capture', 'Establish', 'Isolate', 'Breach', 'Support', 'Invest', 'Attack', 'Defend'].includes(
                      activePhase.taskType
                    ) && <option value={activePhase.taskType}>{activePhase.taskType}</option>}
                </select>
                <span className={styles.selectChevron}>⌵</span>
              </div>
              <input
                type="text"
                className={styles.phaseTaskDescInput}
                value={activePhase.taskDesc}
                placeholder="Capture Adv. Pos."
                onChange={(e) => {
                  const val = e.target.value;
                  setTaskData((prev) => {
                    const newPhases = [...prev.phases];
                    newPhases[selectedPhaseIndex].taskDesc = val;
                    return { ...prev, phases: newPhases };
                  });
                }}
              />
            </div>

            {/* Col 3: Phase From/To */}
            <div className={styles.phaseCol3}>
              <div className={styles.coordLine}>
                <span className={styles.coordLabel}>From:</span>
                <input
                  type="text"
                  className={styles.coordInputTime}
                  value={activePhase.fromTime}
                  onChange={(e) => {
                    const val = e.target.value;
                    setTaskData((prev) => {
                      const newPhases = [...prev.phases];
                      newPhases[selectedPhaseIndex].fromTime = val;
                      return { ...prev, phases: newPhases };
                    });
                  }}
                />
              </div>
              <div className={styles.coordLine}>
                <span className={styles.coordLabel}>To:</span>
                <input
                  type="text"
                  className={styles.coordInputTime}
                  value={activePhase.toTime}
                  onChange={(e) => {
                    const val = e.target.value;
                    setTaskData((prev) => {
                      const newPhases = [...prev.phases];
                      newPhases[selectedPhaseIndex].toTime = val;
                      return { ...prev, phases: newPhases };
                    });
                  }}
                />
              </div>
            </div>

            {/* Col 4: Color Swatch with Chevron */}
            <div className={styles.phaseCol4}>
              <div className={styles.colorSwatchBox}>
                <div className={styles.colorSwatch} style={{ background: activePhase.color }} />
                <span className={styles.swatchChevron}>⌵</span>
              </div>
            </div>

            {/* Col 5: New Phase Solid Blue Button */}
            <div className={styles.phaseCol5}>
              <button type="button" className={styles.newPhaseBtn} onClick={handleAddPhase}>
                + New Phase
              </button>
            </div>
          </div>

          {/* Stepper Dashes under Phase Bar */}
          <div className={styles.phaseStepperLine}>
            {taskData.phases.map((_, pIdx) => (
              <div
                key={`dash-${pIdx}`}
                className={`${styles.stepperDash} ${pIdx === selectedPhaseIndex ? styles.stepperDashActive : ''}`}
                onClick={() => setSelectedPhaseIndex(pIdx)}
                title={`Switch to Phase ${pIdx + 1}`}
              />
            ))}
          </div>
        </div>

        {/* 4. Units / Tasks Table displaying exact 4 Columns + Actions */}
        <div className={styles.tableWrapper}>
          <table className={styles.table}>
            <thead>
              <tr className={styles.tableHeaderRow}>
                <th className={styles.colAsltUnit}>Aslt Unit</th>
                <th className={styles.colRelatedTo}>Related To</th>
                <th className={styles.colTasks}>Tasks</th>
                <th className={styles.colTime}>Time</th>
                <th className={styles.colActions}>
                  <div className={styles.tableToggleIcons}>
                    <span className={styles.iconTableActive} title="Table View">目</span>
                    <span className={styles.iconChart} title="Expand / Action">⇪</span>
                  </div>
                </th>
              </tr>
            </thead>
            <tbody>
              {activePhase.rows.map((row, rowIndex) => (
                <tr key={row.id} className={styles.tableRow}>
                  {/* Column 1: Aslt Unit */}
                  <td className={styles.colAsltUnit}>
                    <input
                      type="text"
                      className={styles.cellInput}
                      value={row.asltUnit}
                      placeholder="INF BN A"
                      onChange={(e) => handleUpdateRow(row.id, 'asltUnit', e.target.value)}
                    />
                  </td>

                  {/* Column 2: Related To (single column replacing Res Unit & Fire Unit) */}
                  <td className={styles.colRelatedTo}>
                    <div className={styles.cellSelectWrapper}>
                      <select
                        className={styles.cellSelect}
                        value={row.resUnit || '-'}
                        onChange={(e) => handleUpdateRow(row.id, 'resUnit', e.target.value)}
                      >
                        <option value="-">-</option>
                        {knownUnits.map((u) => (
                          <option key={u} value={u}>{u}</option>
                        ))}
                        {['A COY', 'B COY', 'C COY', 'D COY', 'Commando Platoon', '12 Infantry Battalion', '41 Infantry Brigade', '223 Armoured Brigade']
                          .filter((u) => !knownUnits.includes(u))
                          .map((u) => (
                            <option key={u} value={u}>{u}</option>
                          ))}
                        {row.resUnit && row.resUnit !== '-' && !knownUnits.includes(row.resUnit) && (
                          <option value={row.resUnit}>{row.resUnit}</option>
                        )}
                      </select>
                      <span className={styles.selectChevron}>⌵</span>
                    </div>
                  </td>

                  {/* Column 3: Tasks (Line 1: Select + Ctgcy, Line 2: Task Desc, Line 3: Exec Code) */}
                  <td className={styles.colTasks}>
                    <div className={styles.taskCellStack}>
                      <div className={styles.taskLine1}>
                        <div className={styles.cellSelectWrapper}>
                          <select
                            className={styles.taskVerbSelect}
                            value={row.task}
                            onChange={(e) => handleUpdateRow(row.id, 'task', e.target.value)}
                          >
                            <option value="-">-</option>
                            <option value="Capture">Capture</option>
                            <option value="Provide Firebase">Provide Firebase</option>
                            <option value="Act as reserve">Act as reserve</option>
                            <option value="Induct">Induct</option>
                            <option value="Infiltrate">Infiltrate</option>
                            <option value="Establish Roadblock">Establish Roadblock</option>
                            <option value="Establish">Establish</option>
                            <option value="Demolish">Demolish</option>
                            <option value="Isolate">Isolate</option>
                            <option value="Breach">Breach</option>
                            <option value="Attack">Attack</option>
                            <option value="Defend">Defend</option>
                            <option value="Support">Support</option>
                            <option value="Invest">Invest</option>
                            <option value="Move">Move</option>
                            {row.task && !['-', 'Capture', 'Provide Firebase', 'Act as reserve', 'Induct', 'Infiltrate', 'Establish Roadblock', 'Establish', 'Demolish', 'Isolate', 'Breach', 'Attack', 'Defend', 'Support', 'Invest', 'Move'].includes(row.task) && (
                              <option value={row.task}>{row.task}</option>
                            )}
                          </select>
                          <span className={styles.selectChevron}>⌵</span>
                        </div>
                        <label className={styles.ctgcyCheckboxLabel}>
                          <input
                            type="checkbox"
                            checked={row.isCtgcy}
                            onChange={(e) => handleUpdateRow(row.id, 'isCtgcy', e.target.checked)}
                          />
                          <span>Ctgcy</span>
                        </label>
                      </div>

                      <input
                        type="text"
                        className={styles.taskDescInput}
                        value={row.taskDesc || ''}
                        placeholder={rowIndex === 0 ? "Capture en COY A" : rowIndex === 1 ? "Capture en COY B" : "-"}
                        onChange={(e) => handleUpdateRow(row.id, 'taskDesc', e.target.value)}
                      />

                      <input
                        type="text"
                        className={styles.execCodeInput}
                        value={row.execCode || ''}
                        placeholder="Enter Exec. Code"
                        onChange={(e) => handleUpdateRow(row.id, 'execCode', e.target.value)}
                      />
                    </div>
                  </td>

                  {/* Column 5: Time (Selects for timing type and end type on ALL rows) */}
                  <td className={styles.colTime}>
                    <div className={styles.timeCellStack}>
                      <div className={styles.timeRow}>
                        <div className={styles.timeSelectWrapper}>
                          <select
                            className={styles.timeTypeSelect}
                            value={row.timingType || ''}
                            onChange={(e) => handleUpdateRow(row.id, 'timingType', e.target.value)}
                          >
                            <option value="">–</option>
                            <option value="On Order">On Order</option>
                            <option value="H Hr">H Hr</option>
                            <option value="ST">ST</option>
                            <option value="DTG">DTG</option>
                            <option value="By">By</option>
                            <option value="ET">ET</option>
                            <option value="NLT">NLT</option>
                            <option value="NET">NET</option>
                            <option value="NB">NB</option>
                            <option value="From">From</option>
                            <option value="absolute">absolute</option>
                            <option value="relative">relative</option>
                          </select>
                          <span className={styles.selectChevron}>⌵</span>
                        </div>
                        <input
                          type="text"
                          className={styles.timeValInput}
                          value={row.startTime || ''}
                          placeholder=""
                          onChange={(e) => handleUpdateRow(row.id, 'startTime', e.target.value)}
                        />
                      </div>

                      <div className={styles.timeRow}>
                        <div className={styles.timeSelectWrapper}>
                          <select
                            className={styles.timeTypeSelect}
                            value={row.endType || ''}
                            onChange={(e) => handleUpdateRow(row.id, 'endType', e.target.value)}
                          >
                            <option value="">–</option>
                            <option value="By">By</option>
                            <option value="ET">ET</option>
                            <option value="To">To</option>
                            <option value="NLT">NLT</option>
                            <option value="NET">NET</option>
                            <option value="NB">NB</option>
                            <option value="DTG">DTG</option>
                            <option value="ST">ST</option>
                            <option value="H Hr">H Hr</option>
                            <option value="absolute">absolute</option>
                            <option value="relative">relative</option>
                          </select>
                          <span className={styles.selectChevron}>⌵</span>
                        </div>
                        <input
                          type="text"
                          className={styles.timeValInput}
                          value={row.endTime || ''}
                          placeholder=""
                          onChange={(e) => handleUpdateRow(row.id, 'endTime', e.target.value)}
                        />
                      </div>
                    </div>
                  </td>

                  {/* Column 5: Actions (Stacked Circle ✕ and + buttons) */}
                  <td className={styles.colActions}>
                    <div className={styles.rowActionsStack}>
                      <button
                        type="button"
                        className={styles.circleDeleteBtn}
                        title="Delete Row"
                        onClick={() => handleDeleteRow(row.id)}
                      >
                        ✕
                      </button>
                      <button
                        type="button"
                        className={styles.circleAddBtn}
                        title="Add Row Below"
                        onClick={() => handleInsertRowAfter(row.id)}
                      >
                        +
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
          </>
        )}

        {activeTab === 'metaData' && (
          <div className={styles.dbTabSection}>
            <div className={styles.dbTabHeader}>
              <h2 className={styles.tasksTitle}>MetaData</h2>
            </div>

            <div className={styles.tableWrapper}>
              <table className={styles.table}>
                <thead>
                  <tr className={styles.tableHeaderRow}>
                    <th style={{ width: '34%' }}>Attribute</th>
                    <th style={{ width: '66%' }}>Value</th>
                  </tr>
                </thead>
                <tbody>
                  {META_DATA_FIELDS.map((field) => (
                    <tr key={field} className={styles.tableRow}>
                      <td className={styles.metaAttrCell}>{field}</td>
                      <td>
                        {field === 'Mission' ? (
                          <textarea
                            className={styles.metaTextarea}
                            rows={2}
                            value={metaDataValues[field] || ''}
                            onChange={(e) => handleUpdateMetaDataField(field, e.target.value)}
                          />
                        ) : (
                          <input
                            type="text"
                            className={styles.cellInput}
                            value={metaDataValues[field] || ''}
                            onChange={(e) => handleUpdateMetaDataField(field, e.target.value)}
                          />
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {activeTab !== 'taskSync' && activeTab !== 'metaData' && (
          <div className={styles.dbTabSection}>
            <div className={styles.dbTabHeader}>
              <h2 className={styles.tasksTitle}>{DB_TABLE_SCHEMAS[activeTab].label}</h2>
              <button
                type="button"
                className={styles.newPhaseBtn}
                onClick={() => handleAddDbTableRow(activeTab)}
              >
                + Add Row
              </button>
            </div>

            <div className={styles.dbTableWrapper}>
              <table className={styles.dbTable}>
                <thead>
                  <tr className={styles.tableHeaderRow}>
                    {DB_TABLE_SCHEMAS[activeTab].fields.map((field) => (
                      <th key={field} className={styles.dbColHeader}>
                        {field}
                      </th>
                    ))}
                    <th className={styles.dbActionHeader}></th>
                  </tr>
                </thead>
                <tbody>
                  {dbTables[activeTab].length === 0 ? (
                    <tr className={styles.tableRow}>
                      <td
                        colSpan={DB_TABLE_SCHEMAS[activeTab].fields.length + 1}
                        className={styles.emptyPrelimCell}
                      >
                        Click <strong>+ Add Row</strong> to add a row.
                      </td>
                    </tr>
                  ) : (
                    dbTables[activeTab].map((row) => (
                      <tr key={row.id} className={styles.tableRow}>
                        {DB_TABLE_SCHEMAS[activeTab].fields.map((field) => (
                          <td key={field} className={styles.dbCell}>
                            <input
                              type="text"
                              className={styles.cellInput}
                              value={row.values[field] || ''}
                              onChange={(e) =>
                                handleUpdateDbTableCell(activeTab, row.id, field, e.target.value)
                              }
                            />
                          </td>
                        ))}
                        <td className={styles.dbActionCell}>
                          <div className={styles.rowActionsStack}>
                            <button
                              type="button"
                              className={styles.circleDeleteBtn}
                              title="Delete Row"
                              onClick={() => handleDeleteDbTableRow(activeTab, row.id)}
                            >
                              ✕
                            </button>
                            <button
                              type="button"
                              className={styles.circleAddBtn}
                              title="Add Row Below"
                              onClick={() => handleAddDbTableRow(activeTab, row.id)}
                            >
                              +
                            </button>
                          </div>
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
