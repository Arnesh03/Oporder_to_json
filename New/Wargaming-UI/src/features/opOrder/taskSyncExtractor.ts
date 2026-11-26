import { OpOrderData } from './opOrder.types';

export interface TaskSyncRow {
  id: string;
  asltUnit: string;          // 2. UnitName (e.g. "A Company", "41 Infantry Brigade")
  relatedFrom: string;       // 4. Related from (Parent formation, e.g. "12 Infantry Battalion")
  formation: string;         // 11. Formation (e.g. "Two-front formation", "Column", "Line")
  task: string;              // 3. Task (Verb: "Capture", "Establish", "Isolate", "Breach", etc.)
  objective: string;         // 7. Objective (e.g. "Kigali North", "Paris", "Bridgehead")
  taskDesc: string;          // Task description or purpose clause
  isCtgcy: boolean;          // Contingency / On Orders
  resUnit: string;           // 5. RelatedTo (Supported / Reserve unit, e.g. "D Company", "223 Armoured Brigade")
  relatedToPurpose: string;  // 6. RelatedToPuropse (Purpose to related unit, e.g. "Provide Firebase")
  fireUnit: string;          // Fire support unit (e.g. "Divisional Artillery Brigade")
  startLoc: string;          // 12. StartLoc (e.g. "FUP Alpha", "Assembly Area RED")
  timingType: string;        // 8. TimingType (e.g. "DTG", "H Hr", "ST", "NLT", "NET", "on-order")
  startTime: string;         // 9. DTG / start time (e.g. "110100Z FEB 25", "100600")
  endType: string;           // End qualifier ("By", "ET", "To", "NLT")
  endTime: string;           // End time / DTG
  east: string;              // East grid / coordinate
  north: string;             // North grid / coordinate
  successSignal: string;     // 10. Success Signal (e.g. "Green star flare", "Codeword VICTOR")
  remarks: string;           // 13. Remarks (e.g. "Maintain radio silence", "ROE Alpha")
  execCode: string;          // Exec code / codeword

  // ---- provenance, set only by the multi-agent pipeline -------------------
  // The client-side extractor leaves these undefined, which is how the UI
  // tells a pipeline row from a locally derived one.
  phaseno?: number | null;   // the phase the pipeline assigned
  dtgRaw?: string;           // the DTG exactly as the order wrote it
  startType?: string;        // start qualifier the text actually used (NET/NB/ST)
  startText?: string;        // human-readable start when there is no clock time
  endText?: string;          // human-readable end, likewise
  syncedFrom?: string;       // where this row's timing came from
  phaseRecovered?: boolean;  // phase rebuilt from the source lines, not extracted
  phaseRecoveredHow?: string;
  peerVerified?: Array<{     // fields a sibling agent supplied and the
    field: string;           // orchestrator committed, with its stated reason
    from: unknown;
    to: unknown;
    by: string;
    status: string;
    reason: string;
    changedValue: boolean;   // false when the proposal restated the existing value
    ambiguousRow?: boolean;  // the audit record names a unit, not a task
  }>;
}

export interface TaskSyncPhase {
  id: string;
  name: string;
  label: string;
  taskType: string;
  taskDesc: string;
  fromTime: string;
  toTime: string;
  east: string;
  north: string;
  color: string;
  objectives: Array<{ id: string; label: string; text: string }>;
  rows: TaskSyncRow[];
  /** True for the group holding tasks the order stated without a phase. */
  isUnphased?: boolean;
}

export interface TaskSyncData {
  planName: string;
  isCtgcy: boolean;
  overallFrom: string;
  overallTo: string;
  phases: TaskSyncPhase[];

  // ---- additive context, set only by the multi-agent pipeline ------------
  anchorMonYr?: string;            // the order's anchor month and year
  issuingUnit?: string;            // the issuing authority
  mandates?: string[];             // phase mandates carrying no phase number
  overallFromSource?: string;      // which paragraph the window start came from
  overallToSource?: string;        // ...and its end
  unphasedCount?: number;          // tasks shown in the "Unphased" group
  phaseRecoveredCount?: number;    // phases rebuilt from the source lines
}

export interface ParsedTiming {
  timingType: string;
  startTime: string;
  endType: string;
  endTime: string;
}

export function inferTaskVerb(text: string): string {
  if (!text) return '-';
  const lower = text.toLowerCase();
  if (lower.includes('firebase')) return 'Provide Firebase';
  if (lower.includes('reserve')) return 'Act as reserve';
  if (lower.includes('induct')) return 'Induct';
  if (lower.includes('infiltrate')) return 'Infiltrate';
  if (lower.includes('roadblock')) return 'Establish Roadblock';
  if (lower.includes('demolish') || lower.includes('destroy') || lower.includes('breach')) return 'Demolish';
  if (lower.includes('establish') || lower.includes('bridgehead') || lower.includes('foothold')) return 'Establish';
  if (lower.includes('capture') || lower.includes('seize')) return 'Capture';
  if (lower.includes('isolate')) return 'Isolate';
  if (lower.includes('invest')) return 'Invest';
  if (lower.includes('support') || lower.includes('assist') || lower.includes('detach')) return 'Support';
  if (lower.includes('attack') || lower.includes('assault') || lower.includes('secure') || lower.includes('engage')) return 'Attack';
  if (lower.includes('hold') || lower.includes('defend')) return 'Defend';
  if (lower.includes('move') || lower.includes('progress') || lower.includes('break out') || lower.includes('breaking out')) return 'Move';
  return 'Capture';
}

const MONTH_REGEX_STR = '(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)';
const MONTH_NUM_MAP: Record<string, number> = {
  JAN: 1, FEB: 2, MAR: 3, APR: 4, MAY: 5, JUN: 6,
  JUL: 7, AUG: 8, SEP: 9, OCT: 10, NOV: 11, DEC: 12,
};

function normalizeMonYr(monRaw?: string, yrRaw?: string, fallbackMonYr?: string): string {
  if (monRaw) {
    const mon = monRaw.trim().slice(0, 3).toUpperCase();
    let yy = '';
    if (yrRaw) {
      const yrDigits = yrRaw.replace(/\D/g, '');
      yy = yrDigits.length >= 2 ? yrDigits.slice(-2) : yrDigits;
    } else if (fallbackMonYr && fallbackMonYr.includes(' ')) {
      yy = fallbackMonYr.split(/\s+/).pop() || '';
    }
    return yy ? `${mon} ${yy}` : mon;
  }
  return fallbackMonYr || '';
}

function formatMilitaryDtg(day: string, hhmm: string, monYr: string = '', anchorMonYr?: string): string {
  const core = day ? `${day}${hhmm}` : hhmm;
  const suffix = monYr || anchorMonYr || '';
  return suffix ? `${core} ${suffix}`.trim() : core;
}

export function extractTimeFromText(
  text: string,
  kind: 'start' | 'end' = 'start',
  anchorDay?: string,
  anchorMonYr?: string
): string {
  if (!text) return '';
  const isoMatch = text.match(/(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/);
  if (isoMatch) {
    const day = isoMatch[3];
    const hour = isoMatch[4];
    const min = isoMatch[5];
    return formatMilitaryDtg(day, `${hour}${min}`, '', anchorMonYr);
  }
  const dtgMatch = text.match(
    new RegExp(`\\b([0-3][0-9])([0-2][0-9][0-5][0-9])Z?(?:\\s+${MONTH_REGEX_STR}(?:\\s*(\\d{2,4})[a-z]?)?)?\\b`, 'i')
  );
  if (dtgMatch) {
    const monYr = normalizeMonYr(dtgMatch[3], dtgMatch[4], anchorMonYr);
    return formatMilitaryDtg(dtgMatch[1], dtgMatch[2].toUpperCase(), monYr, anchorMonYr);
  }
  const lightRegex = new RegExp(
    `(?:\\b(starting\\s+not\\s+before|commence\\s+not\\s+before|not\\s+before|before|after|at|on|NB)\\s+)?\\b(last\\s+light|first\\s+light|light)\\b(?:\\s*(?:on\\s+)?([0-3]?[0-9])\\s+${MONTH_REGEX_STR}(?:\\s+(\\d{2,4})(?:\\s*(?:hrs?|hours?))?)?)?`,
    'i'
  );
  if (kind === 'start') {
    const lmFirst = text.match(lightRegex);
    if (lmFirst && lmFirst[1] && /\b(?:starting\s+not\s+before|commence\s+not\s+before|not\s+before|NB)\b/i.test(lmFirst[1])) {
      const hhmm = lmFirst[2].toLowerCase().includes('last') ? '1800' : '0600';
      const day = lmFirst[3]?.padStart(2, '0') || anchorDay || '';
      const monYr = normalizeMonYr(lmFirst[4], lmFirst[5], anchorMonYr);
      return formatMilitaryDtg(day, hhmm, monYr, anchorMonYr);
    }
  }
  const ddmmyyMatch = text.match(
    new RegExp(`\\b([0-2][0-9][0-5][0-9])\\s*(?:hrs?|hours?)?\\s*(?:on\\s+)?([0-3]?[0-9])\\s+${MONTH_REGEX_STR}(?:\\s*(\\d{2,4})[a-z]?)?`, 'i')
  );
  if (ddmmyyMatch) {
    const time = ddmmyyMatch[1];
    const day = ddmmyyMatch[2]?.padStart(2, '0') || anchorDay || '';
    const monYr = normalizeMonYr(ddmmyyMatch[3], ddmmyyMatch[4], anchorMonYr);
    return formatMilitaryDtg(day, time, monYr, anchorMonYr);
  }
  const lightMatch = text.match(lightRegex);
  if (lightMatch && (lightMatch[2].toLowerCase() !== 'light' || lightMatch[1] || lightMatch[3])) {
    const hhmm = lightMatch[2].toLowerCase().includes('last') ? '1800' : '0600';
    const day = lightMatch[3]?.padStart(2, '0') || anchorDay || '';
    const monYr = normalizeMonYr(lightMatch[4], lightMatch[5], anchorMonYr);
    return formatMilitaryDtg(day, hhmm, monYr, anchorMonYr);
  }
  // Bare HHMM hrs (guarding against matching 4-digit year after month like "Feb 2025 hrs")
  const hrsRegex = /([0-2][0-9][0-5][0-9])\s*(?:hrs?|hours?)\b/gi;
  let m: RegExpExecArray | null;
  while ((m = hrsRegex.exec(text)) !== null) {
    const prefix = text.slice(Math.max(0, m.index - 15), m.index);
    if (new RegExp(`${MONTH_REGEX_STR}\\s*$`, 'i').test(prefix)) {
      continue;
    }
    const day = anchorDay || '';
    return formatMilitaryDtg(day, m[1], '', anchorMonYr);
  }
  const rawMatch = text.match(/\b([0-3][0-9])([0-2][0-9][0-5][0-9])\b/);
  return rawMatch ? formatMilitaryDtg(rawMatch[1], rawMatch[2], '', anchorMonYr) : '';
}

function detectAnchorDate(texts: string[]): { anchorDay: string; anchorMonYr: string } {
  const counts: Record<string, number> = {};
  const monYrCounts: Record<string, number> = {};
  const dayPat = new RegExp(`\\b([0-3]?[0-9])\\s+${MONTH_REGEX_STR}(?:\\s+(\\d{2,4})[a-z]?)?\\b`, 'gi');
  for (const t of texts) {
    if (!t) continue;
    let m: RegExpExecArray | null;
    while ((m = dayPat.exec(t)) !== null) {
      const d = m[1].padStart(2, '0');
      counts[d] = (counts[d] || 0) + 1;
      const my = normalizeMonYr(m[2], m[3]);
      if (my) monYrCounts[my] = (monYrCounts[my] || 0) + 1;
    }
  }
  const entries = Object.entries(counts);
  entries.sort((a, b) => b[1] - a[1]);
  const anchorDay = entries.length > 0 ? entries[0][0] : '';

  const myEntries = Object.entries(monYrCounts);
  const withYr = myEntries.filter(([k]) => k.includes(' ')).sort((a, b) => b[1] - a[1]);
  const fallbackMy = myEntries.sort((a, b) => b[1] - a[1]);
  const anchorMonYr = withYr.length > 0 ? withYr[0][0] : (fallbackMy.length > 0 ? fallbackMy[0][0] : '');

  return { anchorDay, anchorMonYr };
}

function dtgNum(t: string): number {
  const s = String(t || '').trim().toUpperCase();
  if (!s) return 999999999999;
  const full = s.match(/^(\d{2})(\d{4})Z?\s*([A-Z]{3})\s*(\d{2,4})?$/);
  if (full) {
    const dd = parseInt(full[1], 10);
    const hhmm = parseInt(full[2], 10);
    const mon = MONTH_NUM_MAP[full[3]] || 0;
    const yy = parseInt((full[4] || '00').slice(-2), 10);
    return yy * 100000000 + mon * 1000000 + dd * 10000 + hhmm;
  }
  const core = s.match(/^(\d{2})(\d{4})Z?$/);
  if (core) {
    return parseInt(core[1], 10) * 10000 + parseInt(core[2], 10);
  }
  const d = s.replace(/\D/g, '');
  return d ? parseInt(d, 10) : 999999999999;
}

export function parseTaskTime(
  time: any,
  fallbackTimingType: string = 'ST',
  anchorDay?: string,
  anchorMonYr?: string
): ParsedTiming {
  if (!time) {
    return { timingType: fallbackTimingType, startTime: '', endType: 'By', endTime: '' };
  }

  let kind = '';
  let raw = '';
  let startIso = '';
  let endIso = '';

  if (typeof time === 'object' && time !== null) {
    kind = String(time.kind || time.type || time.timing_type || '');
    raw = String(time.raw || time.text || time.value || '');
    startIso = String(time.start_iso || time.start || '');
    endIso = String(time.end_iso || time.end || '');
  } else if (typeof time === 'string') {
    raw = time;
  }

  let timingType = fallbackTimingType;
  if (/NLT/i.test(kind)) timingType = 'NLT';
  else if (/\b(?:NB|not\s+before)\b/i.test(raw) || /NB/i.test(kind)) timingType = 'NB';
  else if (/NET/i.test(raw) || /NET/i.test(kind)) timingType = 'NET';
  else if (/H\s*[-+]?\s*\d*|H\s*Hr/i.test(raw) || /H\s*Hr/i.test(kind)) timingType = 'H Hr';
  else if (/ST\b/i.test(kind)) timingType = 'ST';
  else if (/From/i.test(raw) || /From/i.test(kind)) timingType = 'From';
  else if (kind && !/By|NLT|ET|O\/O/i.test(kind)) timingType = kind;

  let startTime = startIso ? extractTimeFromText(startIso, 'start', anchorDay, anchorMonYr) : '';
  let endTime = endIso ? extractTimeFromText(endIso, 'end', anchorDay, anchorMonYr) : '';

  if (raw && (!startTime || !endTime)) {
    // Check explicit range "DDHHMM [MON YY] - DDHHMM [MON YY]"
    const rangeMatch = raw.match(/\b([0-3][0-9][0-2][0-9][0-5][0-9](?:\s+[A-Za-z]{3}\s+\d{2,4})?)\s*[-–to]+\s*([0-3][0-9][0-2][0-9][0-5][0-9](?:\s+[A-Za-z]{3}\s+\d{2,4})?)\b/i);
    if (rangeMatch) {
      if (!startTime) startTime = extractTimeFromText(rangeMatch[1], 'start', anchorDay, anchorMonYr) || rangeMatch[1];
      if (!endTime) endTime = extractTimeFromText(rangeMatch[2], 'end', anchorDay, anchorMonYr) || rangeMatch[2];
    } else {
      const single = extractTimeFromText(raw, 'start', anchorDay, anchorMonYr);
      if (single) {
        const isDeadline = /\b(by|nlt|not\s+later\s+than|ebnlt|until|et|to)\b/i.test(raw) || /^(by|nlt|et|to)$/i.test(kind.trim());
        if (isDeadline) {
          if (!endTime) endTime = single;
        } else {
          if (!startTime) startTime = single;
        }
      }
    }
  }

  let endType = 'By';
  if (/\b(?:NLT|not\s+later\s+than|EBNLT)\b/i.test(raw) || /NLT/i.test(kind)) endType = 'NLT';
  else if (/NET/i.test(kind)) endType = 'NET';
  else if (/To\b/i.test(kind)) endType = 'To';
  else if (/ET\b/i.test(kind)) endType = 'ET';

  return { timingType, startTime, endType, endTime };
}

function lookupSiblingTiming(
  unitStartMap: Record<string, string>,
  unitEndMap: Record<string, string>,
  unitEndTypeMap: Record<string, string>,
  relTo: string
): { startTime: string; endTime: string; endType: string } {
  if (!relTo || relTo === '-') return { startTime: '', endTime: '', endType: '' };
  if (unitStartMap[relTo] || unitEndMap[relTo]) {
    return {
      startTime: unitStartMap[relTo] || '',
      endTime: unitEndMap[relTo] || '',
      endType: unitEndTypeMap[relTo] || 'By',
    };
  }
  const tokens = relTo
    .split(/\s*(?:,|\/|\band\b|\bor\b)\s*/i)
    .map((t) => formatMilitaryTitle(t.trim()).toLowerCase())
    .filter(Boolean);
  let minStart = '';
  let maxEnd = '';
  let endType = '';
  for (const tok of tokens) {
    for (const key of Object.keys(unitEndMap)) {
      const kLow = key.toLowerCase();
      if (kLow === tok || kLow.includes(tok) || tok.includes(kLow)) {
        const s = unitStartMap[key] || '';
        const e = unitEndMap[key] || '';
        if (s && (!minStart || dtgNum(s) < dtgNum(minStart))) minStart = s;
        if (e && (!maxEnd || dtgNum(e) > dtgNum(maxEnd))) {
          maxEnd = e;
          endType = unitEndTypeMap[key] || 'By';
        }
      }
    }
  }
  return { startTime: minStart, endTime: maxEnd, endType: endType || 'By' };
}

function stripPreliminaryOpsFromGeneral(text: string): string {
  if (!text) return '';
  return text
    .replace(
      /(?:^|\n)\s*(?:\([a-z0-9]+\)\s*)?Preliminary\s+Operations\.?[\s\S]*?(?=\n\s*(?:\([a-z0-9]+\)\s*)?Phase\s*\d+\b|\n\s*\d+[\.\)]|$)/gi,
      '\n'
    )
    .replace(
      /(?:\([a-z0-9]+\)\s*)?Preliminary\s+Operations\.?[\s\S]*?(?=(?:\([a-z0-9]+\)\s*)?Phase\s*\d+\b|$)/gi,
      ''
    );
}

function resolveDocumentTimingWindows(missionText: string, executionText: string, ownText: string = '') {
  const { anchorDay, anchorMonYr } = detectAnchorDate([missionText, executionText, ownText]);
  let missionDeadline = '';
  let missionStart = '';
  if (missionText) {
    const mParsed = parseTaskTime(missionText, 'By', anchorDay, anchorMonYr);
    missionDeadline = mParsed.endTime || extractTimeFromText(missionText, 'end', anchorDay, anchorMonYr);
    missionStart = mParsed.startTime;
  }

  let ownStart = '';
  if (ownText) {
    const ownStartMatch = ownText.match(
      /\b(?:starting\s+not\s+before|commence\s+not\s+before|not\s+before|NB|NET)\s+([^,.;\n]+)/i
    );
    if (ownStartMatch) {
      ownStart = extractTimeFromText(ownStartMatch[0], 'start', anchorDay, anchorMonYr);
    }
  }

  let generalSlice = '';
  const phaseDeadlines: Record<string, string> = {};
  const phaseStarts: Record<string, string> = {};

  if (executionText) {
    // Flatten line breaks inside General section spans (strictly skipping Preliminary Operations handled by PrelimOpsAgent)
    const execFirstUnitIdx = executionText.search(
      /(?:^|\n)(?:[0-9]+\.\s*)?(?:[A-D]\s+(?:Company|Coy)|Commando\s+Platoon|Support\s+Company|[0-9]+\s*(?:Infantry|Armoured|Mechanised)\s+(?:Brigade|Battalion|Regiment)|Divisional\s+(?:Artillery|Integral)|[A-D]\s+Squadron|Assault\s+Bridging)\b/i
    );
    const rawGeneral = execFirstUnitIdx > 0 ? executionText.slice(0, execFirstUnitIdx) : executionText;
    generalSlice = stripPreliminaryOpsFromGeneral(rawGeneral).replace(/\s+/g, ' ').trim();

    for (const pNum of ['1', '2', '3']) {
      const nextNum = parseInt(pNum, 10) + 1;
      const mPhase = generalSlice.match(
        new RegExp(`(?<!\\bin\\s)(?:\\([a-z0-9]+\\)\\s*)?\\bPhase\\s*${pNum}(?:\\.\\s*|:\\s*|\\s*-\\s*)([\\s\\S]*?)(?:\\([a-z0-9]+\\)\\s*Phase\\s*\\d+\\b|\\bPhase\\s*${nextNum}(?:\\.|:|\\s*-)|(?<=[.!?])\\s+[A-Z][^.?!]*\\b(?:reserve\\s+to\\s+all\\s+phases|duly\\s+assisted\\s+by)\\b|$)`, 'i')
      );
      if (mPhase && mPhase[1]) {
        const pt = parseTaskTime(mPhase[1], 'ST', anchorDay, anchorMonYr);
        if (pt.endTime) {
          if (!phaseDeadlines[pNum] || dtgNum(pt.endTime) > dtgNum(phaseDeadlines[pNum])) {
            phaseDeadlines[pNum] = pt.endTime;
          }
        }
        if (pt.startTime) {
          if (!phaseStarts[pNum] || dtgNum(pt.startTime) < dtgNum(phaseStarts[pNum])) {
            phaseStarts[pNum] = pt.startTime;
          }
        }
      }
    }
  }

  return { anchorDay, anchorMonYr, missionStart, missionDeadline, ownStart, generalSlice, phaseStarts, phaseDeadlines };
}

export function extractTaskSyncFromOpOrder(
  opOrder: Partial<OpOrderData>,
  structuredJson?: any
): TaskSyncData {
  const executionText = opOrder.execution || '';
  const missionText = opOrder.mission || '';
  const ownText = opOrder.own || '';

  const docWin = resolveDocumentTimingWindows(missionText, executionText, ownText);
  const docUnitBlocks = parseUnitTaskSections(executionText, ownText, docWin.anchorDay, docWin.anchorMonYr);
  const phases = buildPhases(executionText, missionText, ownText, docUnitBlocks, structuredJson, docWin);

  const ts = structuredJson?.timing_summary;
  const overallFrom = String(
    ts?.overall_from ||
      docWin.missionStart ||
      docWin.ownStart ||
      phases[0]?.fromTime ||
      ''
  );
  const overallTo = String(
    ts?.overall_to ||
      docWin.missionDeadline ||
      phases[phases.length - 1]?.toTime ||
      ''
  );

  return {
    planName: opOrder.reportNumber || structuredJson?.metadata?.operation_name || 'OPERATION DELTA',
    isCtgcy: false,
    overallFrom,
    overallTo,
    phases,
  };
}

function inferPhaseTaskVerb(text: string): string {
  if (!text) return 'Capture';
  const low = text.toLowerCase();
  const capIdx = low.includes('capture') ? low.indexOf('capture') : low.indexOf('seize');
  const estIdx = low.indexOf('establish');
  if (estIdx !== -1 && (capIdx === -1 || estIdx < capIdx)) return 'Establish';
  if (capIdx !== -1) return 'Capture';
  if (low.includes('bridgehead') || low.includes('foothold')) return 'Establish';
  return inferTaskVerb(text);
}

function summarizePhaseTaskDesc(clauses: string[], fallbackVerb: string): string {
  const actionParts: string[] = [];
  for (const cl of clauses) {
    const c = (cl || '').replace(/^[,.\s]+|[,.\s]+$/g, '');
    if (!c) continue;
    const mAct = c.match(
      /\bwill\s+((?:capture|establish|isolate|invest|breach|demolish|secure|seize|defend|support|assist|attack|induct|infiltrate|advance|progress|consolidate|break\s+out|act\s+as\s+reserve)[\s\S]*)$/i
    );
    let act = mAct ? mAct[1].trim() : c;
    act = act.replace(/\s+respectively$/i, '').replace(/^[,.\s]+|[,.\s]+$/g, '');
    if (act) {
      actionParts.push(act.charAt(0).toUpperCase() + act.slice(1));
    }
  }
  if (actionParts.length === 0) return '';
  if (actionParts.length === 1) return actionParts[0];

  const firstVerb = actionParts[0].split(/\s+/)[0].toLowerCase();
  const restTargets: string[] = [];
  let sameVerb = true;
  for (const act of actionParts.slice(1)) {
    const mSplit = act.match(/^(\S+)\s+([\s\S]+)$/);
    if (mSplit && mSplit[1].toLowerCase() === firstVerb) {
      restTargets.push(mSplit[2].trim());
    } else {
      sameVerb = false;
      break;
    }
  }
  if (sameVerb && restTargets.length > 0) {
    return `${actionParts[0]} and ${restTargets.join(' and ')}`;
  }
  return actionParts.join('; ') || `${fallbackVerb} designated objectives`;
}

function synthesizePhaseFromRows(
  phaseNum: string,
  rows?: TaskSyncRow[]
): { taskType: string; taskDesc: string; objectives: Array<{ id: string; label: string; text: string }> } {
  if (!rows || rows.length === 0) {
    return {
      taskType: 'Capture',
      taskDesc: `Phase ${phaseNum} Execution`,
      objectives: [{ id: 'obj-1', label: 'Obj 1', text: '' }],
    };
  }
  const primary = rows.filter(
    (r) =>
      !r.isCtgcy &&
      !/^(?:Act as reserve|Provide Firebase|Provide Firm Base|Support|Induct|-)$/i.test(r.task || '')
  );
  const pool = primary.length > 0 ? primary : rows;
  const counts: Record<string, number> = {};
  for (const r of pool) {
    if (r.task && r.task !== '-') counts[r.task] = (counts[r.task] || 0) + 1;
  }
  const topVerb = Object.entries(counts).sort((a, b) => b[1] - a[1])[0]?.[0] || pool[0]?.task || 'Capture';
  const objSet: string[] = [];
  const seen = new Set<string>();
  for (const r of pool) {
    const cand = (r.objective || r.taskDesc || '').trim();
    if (cand && !seen.has(cand.toLowerCase())) {
      seen.add(cand.toLowerCase());
      objSet.push(cand);
    }
  }
  const joined = objSet.length <= 2 ? objSet.join(' and ') : objSet.join(', ');
  const taskDesc =
    joined && !joined.toLowerCase().startsWith(topVerb.toLowerCase())
      ? `${topVerb} ${joined}`
      : joined || `Phase ${phaseNum} Execution`;
  return {
    taskType: topVerb === '-' ? 'Capture' : topVerb,
    taskDesc,
    objectives:
      objSet.length > 0
        ? objSet.map((t, idx) => ({ id: `obj-${idx + 1}`, label: `Obj ${idx + 1}`, text: t }))
        : [{ id: 'obj-1', label: 'Obj 1', text: '' }],
  };
}

function extractPhaseGeneralMeta(
  generalSlice: string,
  phaseNum: string,
  json?: any,
  rows?: TaskSyncRow[]
): { taskType: string; taskDesc: string; objectives: Array<{ id: string; label: string; text: string }> } {
  const tsPhase = json?.timing_summary?.phases?.[phaseNum];
  if (tsPhase && Array.isArray(tsPhase.objectives) && tsPhase.objectives.length > 0) {
    const rawObjs = tsPhase.objectives.map((t: string) => String(t || '').trim()).filter(Boolean);
    const objs = rawObjs.map((t: string, idx: number) => ({ id: `obj-${idx + 1}`, label: `Obj ${idx + 1}`, text: t }));
    const taskVerb = tsPhase.task_type || inferPhaseTaskVerb(tsPhase.task_desc || rawObjs[0] || '');
    const conciseDesc = tsPhase.task_desc || summarizePhaseTaskDesc(rawObjs, taskVerb) || rawObjs[0] || `Phase ${phaseNum} Execution`;
    return {
      taskType: taskVerb,
      taskDesc: conciseDesc,
      objectives: objs,
    };
  }

  let rawClause = '';
  const phaseInfoArr = Array.isArray(json?.phase_info) ? json.phase_info : [];
  const matchedPhTasks = phaseInfoArr
    .filter((p: any) => String(p?.PhNumer ?? '') === String(phaseNum) && typeof p?.Task === 'string' && p.Task.trim())
    .map((p: any) => p.Task.trim());
  if (matchedPhTasks.length > 0) {
    rawClause = matchedPhTasks.join(' ').trim();
  }

  if (!rawClause && generalSlice) {
    const nextNum = parseInt(phaseNum, 10) + 1;
    const mPh = generalSlice.match(
      new RegExp(`(?<!\\bin\\s)(?:\\([a-z0-9]+\\)\\s*)?\\bPhase\\s*${phaseNum}(?:\\.\\s*|:\\s*|\\s*-\\s*)([\\s\\S]*?)(?:\\([a-z0-9]+\\)\\s*Phase\\s*\\d+\\b|\\bPhase\\s*${nextNum}(?:\\.|:|\\s*-)|(?<=[.!?])\\s+[A-Z][^.?!]*\\b(?:reserve\\s+to\\s+all\\s+phases|duly\\s+assisted\\s+by)\\b|$)`, 'i')
    );
    if (mPh && mPh[1]) rawClause = mPh[1].trim();
  }

  if (!rawClause) {
    return synthesizePhaseFromRows(phaseNum, rows);
  }

  const trimmedClause = rawClause
    .replace(/(?<=[.!?])\s+(?:\d+[\.\)]\s+(?:[A-Z]\s+Company|Brigades|Divisional|Supporting|[A-Z][a-z]+)\b|[A-Z][^.?!]*\b(?:reserve\s+to\s+all\s+phases|duly\s+assisted\s+by)\b)[\s\S]*$/i, '')
    .trim();
  const noPrefix = trimmedClause.replace(/^(?:\([a-z0-9]+\)\s*)?(?:In\s+)?Phase\s*\d+[\.\,\:\-\s]*/i, '').trim();
  const noTime = noPrefix
    .replace(
      new RegExp(`\\s*\\b(?:earliest\\s+by\\s+not\\s+later\\s+than|not\\s+later\\s+than|starting\\s+not\\s+before|commence\\s+not\\s+before|by|nlt|nb|from|at)\\s+(?:last\\s+light|first\\s+light|\\d{4}\\s*(?:hrs?|hours?)?)(?:\\s*(?:on\\s+)?\\d{1,2}\\s+${MONTH_REGEX_STR}(?:\\s*\\d{2,4}[a-z]?)?)?[\\s\\.]*$`, 'i'),
      ''
    )
    .replace(/[\s\.]+$/, '')
    .trim();

  const desc = noTime || noPrefix;
  if (!desc) {
    return synthesizePhaseFromRows(phaseNum, rows);
  }
  const parts = desc
    .split(/,\s+and\s+(?=\d+\s+[A-Za-z]+|[A-D]\s+(?:Compan|Coy))/i)
    .map((p) => p.replace(/^[,.\s]+|[,.\s]+$/g, ''))
    .filter(Boolean);

  const objTexts = parts.length > 0 ? parts : [desc];
  const taskVerb = inferPhaseTaskVerb(desc);
  const conciseDesc = summarizePhaseTaskDesc(objTexts, taskVerb) || desc;
  return {
    taskType: taskVerb,
    taskDesc: conciseDesc,
    objectives: objTexts.map((t, idx) => ({ id: `obj-${idx + 1}`, label: `Obj ${idx + 1}`, text: t })),
  };
}

interface ParsedUnitTask {
  unitName: string;
  grouping: string;
  relatedFrom: string;
  formation: string;
  startLoc: string;
  successSignal: string;
  remarks: string;
  objective: string;
  phase1Task: string;
  phase1Time: string;
  phase2Task: string;
  phase2Time: string;
  generalTask: string;
}

export function extractRelatedToText(taskText: string): string {
  if (!taskText) return '-';
  const mAfter = taskText.match(/\bafter\s+[\w\s]+?\bby\s+(\d+\s+(?:Infantry\s+Battalion|Inf\s+Bn|Infantry\s+Brigade|Inf\s+Bde|Mechanised\s+Battalion|Armoured\s+Regiment)|[A-D]\s+(?:Company|Coy))\b/i);
  if (mAfter) {
    return formatMilitaryTitle(mAfter[1]);
  }
  const mCompound = taskText.match(/\b(\d+\s+(?:and|or)\s+\d+\s+(?:Infantry\s+Brigades?|Infantry\s+Battalions?|Inf\s+Bdes?|Inf\s+Bns?))\b/i);
  if (mCompound) {
    return mCompound[1].trim();
  }
  const m = taskText.match(/\b(?:to|for|with|induct|support|assist(?:\s+elements\s+of)?)\s+([A-D]\s+(?:Company|Coy)|Commando\s+Platoon|Divisional\s+(?:Integral\s+)?Armoured\s+Regiment|\d+\s+(?:Infantry\s+Battalion|Inf\s+Bn|Infantry\s+Brigade|Inf\s+Bde|Mechanised\s+Battalion|Armoured\s+Regiment|Armoured\s+Brigade))\b/i);
  if (m) {
    return formatMilitaryTitle(m[1]);
  }
  return '-';
}

function parseUnitTaskSections(executionText: string, ownText: string, anchorDay?: string, anchorMonYr?: string): ParsedUnitTask[] {
  const combined = executionText + '\n\n' + ownText;
  const units: ParsedUnitTask[] = [];

  const unitHeadingRegex = /(?:^|\n)(?:[0-9]+\.\s*)?([A-D]\s+(?:Company|Coy)|Commando\s+Platoon|Support\s+Company|Assault\s+Bridging\s+Troop(?:\s*\([^\)]*\))?|[A-D]\s+Squadron\s+ex\s+[^\n:]+|[0-9]+\s*(?:Infantry\s*Brigade|Infantry\s*Battalion|Mechanised\s*Battalion|Armoured\s*Brigade|Armoured\s*Regiment|INF\s*BDE|INF\s*BN|MECH\s*BN|ARMD\s*BDE)|Divisional\s*(?:Integral\s*)?Armoured\s*Regiment|Divisional\s*Artillery\s*Brigade|[0-9]+\s*Corps|[0-9]+\s*Infantry\s*Division)/gi;
  const matches = Array.from(combined.matchAll(unitHeadingRegex));

  if (matches.length > 0) {
    for (let i = 0; i < matches.length; i++) {
      const match = matches[i];
      const unitName = match[1].trim();
      const startIndex = match.index! + match[0].length;
      const endIndex = i + 1 < matches.length ? matches[i + 1].index! : combined.length;
      const unitBlock = combined.slice(startIndex, endIndex);

      const groupingMatch = unitBlock.match(/Grouping\.?([\s\S]*?)(?:Tasks\.?|Tasks\b|$)/i);
      const groupingText = groupingMatch ? cleanGroupingText(groupingMatch[1]) : '-';

      const tasksOnlyMatch = unitBlock.match(/Tasks\.?([\s\S]*?)(?:Coordination|$)/i);
      const taskScope = tasksOnlyMatch ? tasksOnlyMatch[1] : unitBlock;

      const p1Match = taskScope.match(/Phase\s*1\.?([\s\S]*?)(?:\(?[a-z0-9]*\)?\s*Phase\s*2\.?|Subsequent\s*Operations\.?|$)/i);
      const p1Text = p1Match ? cleanTaskText(p1Match[1]) : '';
      const p1Time = extractTimeFromText(p1Text, 'end', anchorDay, anchorMonYr);

      const p2Match = taskScope.match(/Phase\s*2\.?([\s\S]*?)(?:Subsequent\s*Operations\.?|Coordination|$)/i);
      let p2Text = p2Match ? cleanTaskText(p2Match[1]) : '';
      let p2Time = extractTimeFromText(p2Text, 'end', anchorDay, anchorMonYr);

      const generalText = tasksOnlyMatch ? cleanTaskText(tasksOnlyMatch[1]) : '';
      if (!p1Text && !p2Text && generalText && /\bafter\s+[\w\s]+?\bby\s+[A-Za-z0-9\s]+/i.test(generalText)) {
        p2Text = generalText;
        p2Time = extractTimeFromText(p2Text, 'end', anchorDay, anchorMonYr);
      }

      units.push({
        unitName,
        grouping: groupingText,
        relatedFrom: extractRelatedFromText(unitBlock, ownText),
        formation: extractFormationFromText(unitBlock),
        startLoc: extractStartLocFromText(unitBlock),
        successSignal: extractSuccessSignalFromText(unitBlock),
        remarks: extractRemarksFromText(unitBlock),
        objective: extractObjectiveFromText(unitBlock),
        phase1Task: p1Text,
        phase1Time: p1Time,
        phase2Task: p2Text,
        phase2Time: p2Time,
        generalTask: generalText,
      });
    }
  }

  return units;
}

function splitSubClauses(taskStr: string): string[] {
  const parts = taskStr.split(/\s*\((?:i|ii|iii|iv|v)\)\s*/i).map((p) => p.trim()).filter((p) => p.length > 3);
  return parts.length > 1 ? parts : [taskStr];
}

function buildPhases(
  executionText: string,
  missionText: string,
  ownText: string,
  docUnits: ParsedUnitTask[],
  json?: any,
  docWin?: ReturnType<typeof resolveDocumentTimingWindows>
): TaskSyncPhase[] {
  if (json) {
    const llmPhases = parseLlmPhases(json, docUnits, docWin);
    if (llmPhases && llmPhases.length > 0) {
      return llmPhases;
    }
  }

  const phases: TaskSyncPhase[] = [];
  const flatVerb = json?.task_verb ? inferTaskVerb(json.task_verb) : '';
  const flatTaskDesc = json?.task_verb || json?.purpose || '';
  const anchorDay = docWin?.anchorDay || '';
  const anchorMonYr = docWin?.anchorMonYr || '';

  const hasPhase1Units = docUnits.some((u) => u.phase1Task);
  const hasPhase2Units = docUnits.some((u) => u.phase2Task);

  // Derive Phase 1 & Phase 2 windows from document anchors (never fabricate Phase 1/2 start timestamps)
  let p1From = docWin?.phaseStarts['1'] || docWin?.ownStart || '';
  let p1To = docWin?.phaseDeadlines['1'] || '';
  if (!p1To) {
    for (const u of docUnits) {
      if (u.phase1Time && (!p1To || dtgNum(u.phase1Time) > dtgNum(p1To))) p1To = u.phase1Time;
    }
  }

  let p2From = docWin?.phaseStarts['2'] || '';
  let p2To = docWin?.phaseDeadlines['2'] || '';
  if (!p2To) {
    for (const u of docUnits) {
      if (u.phase2Time && (!p2To || dtgNum(u.phase2Time) > dtgNum(p2To))) p2To = u.phase2Time;
    }
  }
  if (!p2To && hasPhase2Units && docWin?.missionDeadline) {
    if (!p2From || dtgNum(p2From) <= dtgNum(docWin.missionDeadline)) p2To = docWin.missionDeadline;
  }
  if (!p1To && !hasPhase2Units && docWin?.missionDeadline) {
    if (!p1From || dtgNum(p1From) <= dtgNum(docWin.missionDeadline)) p1To = docWin.missionDeadline;
  }

  const p1UnitEndMap: Record<string, string> = {};
  const p1UnitStartMap: Record<string, string> = {};
  const p1UnitEndTypeMap: Record<string, string> = {};

  if (hasPhase1Units) {
    const p1Rows: TaskSyncRow[] = [];

    docUnits.forEach((u) => {
      if (!u.phase1Task) return;
      const clauses = splitSubClauses(u.phase1Task);
      clauses.forEach((clause) => {
        const uNorm = formatMilitaryTitle(u.unitName);
        const parsed = parseTaskTime(clause, 'ST', anchorDay, anchorMonYr);
        if (parsed.endTime && !p1UnitEndMap[uNorm]) {
          p1UnitEndMap[uNorm] = parsed.endTime;
          p1UnitEndTypeMap[uNorm] = parsed.endType || 'By';
        }
        if (parsed.startTime && !p1UnitStartMap[uNorm]) p1UnitStartMap[uNorm] = parsed.startTime;
      });
    });

    docUnits.forEach((u) => {
      if (!u.phase1Task) return;
      const clauses = splitSubClauses(u.phase1Task);
      clauses.forEach((clause) => {
        const uNorm = formatMilitaryTitle(u.unitName);
        const verb = inferTaskVerb(clause || uNorm);
        const relTo = extractRelatedToText(clause);
        const isCtgcy = /\b(be\s+prepared|on\s+orders|if\s+required|if\s+assessed|contingency)\b/i.test(clause);
        const isSupporting = relTo !== '-' || /\b(reserve|firebase|firm\s+base|support|induct|assist)\b/i.test(clause);
        const parsed = parseTaskTime(clause, 'ST', anchorDay, anchorMonYr);
        const sibTiming = lookupSiblingTiming(p1UnitStartMap, p1UnitEndMap, p1UnitEndTypeMap, relTo);

        let endTime = parsed.endTime || sibTiming.endTime || p1To;
        let startTime = parsed.startTime || (isCtgcy ? '' : sibTiming.startTime || p1From);
        if (startTime && endTime && dtgNum(startTime) > dtgNum(endTime)) startTime = '';

        const timingType = (isSupporting || isCtgcy) ? 'ST' : parsed.timingType !== 'ST' ? parsed.timingType : 'H Hr';
        const endType = parsed.endTime ? (parsed.endType || 'By') : (isSupporting || isCtgcy ? 'ET' : (endTime ? 'By' : 'ET'));

        p1Rows.push({
          id: `row-1-${p1Rows.length + 1}`,
          asltUnit: uNorm,
          relatedFrom: u.relatedFrom || '12 Infantry Battalion',
          formation: u.formation || 'Two-front formation',
          task: verb,
          objective: extractObjectiveFromText(clause) || u.objective || '',
          taskDesc: clause || `${verb} designated objectives`,
          isCtgcy,
          resUnit: relTo,
          relatedToPurpose: '',
          fireUnit: '-',
          startLoc: u.startLoc || 'FUP Alpha',
          timingType,
          startTime,
          endType,
          endTime,
          east: '',
          north: '',
          successSignal: u.successSignal || 'Green star flare',
          remarks: u.remarks || 'Maintain radio silence during induction',
          execCode: `EX-1-${p1Rows.length + 1}`,
        });
      });
    });

    const p1Meta = extractPhaseGeneralMeta(docWin?.generalSlice || '', '1', json, p1Rows);
    phases.push({
      id: 'phase-1',
      name: 'Phase 1',
      label: 'Phase One',
      taskType: p1Meta.taskType || 'Capture',
      taskDesc: p1Meta.taskDesc || flatTaskDesc || 'Phase 1 Execution',
      fromTime: p1From || p1Rows[0]?.startTime || '',
      toTime: p1To || p1Rows[p1Rows.length - 1]?.endTime || '',
      east: '',
      north: '',
      color: '#d946ef',
      objectives: p1Meta.objectives,
      rows: p1Rows.length > 0 ? p1Rows : createDefaultRows('Phase 1'),
    });
  }

  if (hasPhase2Units) {
    const p2Rows: TaskSyncRow[] = [];
    const p2UnitEndMap: Record<string, string> = {};
    const p2UnitStartMap: Record<string, string> = {};
    const p2UnitEndTypeMap: Record<string, string> = {};

    docUnits.forEach((u) => {
      if (!u.phase2Task) return;
      const clauses = splitSubClauses(u.phase2Task);
      clauses.forEach((clause) => {
        const uNorm = formatMilitaryTitle(u.unitName);
        const parsed = parseTaskTime(clause, 'ST', anchorDay, anchorMonYr);
        if (parsed.endTime && !p2UnitEndMap[uNorm]) {
          p2UnitEndMap[uNorm] = parsed.endTime;
          p2UnitEndTypeMap[uNorm] = parsed.endType || 'By';
        }
        if (parsed.startTime && !p2UnitStartMap[uNorm]) p2UnitStartMap[uNorm] = parsed.startTime;
      });
    });

    docUnits.forEach((u) => {
      if (!u.phase2Task) return;
      const clauses = splitSubClauses(u.phase2Task);
      clauses.forEach((clause) => {
        const uNorm = formatMilitaryTitle(u.unitName);
        const verb = inferTaskVerb(clause || uNorm);
        const relTo = extractRelatedToText(clause);
        const isCtgcy = /\b(be\s+prepared|on\s+orders|if\s+required|if\s+assessed|contingency)\b/i.test(clause);
        const isSupporting = relTo !== '-' || /\b(reserve|firebase|firm\s+base|support|induct|assist)\b/i.test(clause);
        const parsed = parseTaskTime(clause, 'ST', anchorDay, anchorMonYr);
        const sibTiming = lookupSiblingTiming(p2UnitStartMap, p2UnitEndMap, p2UnitEndTypeMap, relTo);

        let seqStart = '';
        const afterMatch = clause.match(/\bafter\s+[\w\s]+?\bby\s+([A-Za-z0-9\s]+?)(?:\s+on\s+orders|\.|,|;|$)/i);
        if (afterMatch) {
          const priorDep = lookupSiblingTiming(p1UnitStartMap, p1UnitEndMap, p1UnitEndTypeMap, afterMatch[1].trim());
          if (priorDep.endTime) seqStart = priorDep.endTime;
        }

        let endTime = parsed.endTime || sibTiming.endTime || p2To;
        let startTime = parsed.startTime || seqStart || (isCtgcy ? '' : sibTiming.startTime || p2From);
        if (startTime && endTime && dtgNum(startTime) > dtgNum(endTime)) startTime = '';

        const timingType = 'ST';
        const endType = parsed.endTime ? (parsed.endType || 'By') : (isSupporting || isCtgcy ? 'ET' : (endTime ? 'By' : 'ET'));

        p2Rows.push({
          id: `row-2-${p2Rows.length + 1}`,
          asltUnit: uNorm,
          relatedFrom: u.relatedFrom || '12 Infantry Battalion',
          formation: u.formation || 'Line formation',
          task: verb,
          objective: extractObjectiveFromText(clause) || u.objective || '',
          taskDesc: clause || `${verb} designated objectives`,
          isCtgcy,
          resUnit: relTo,
          relatedToPurpose: '',
          fireUnit: '-',
          startLoc: u.startLoc || 'ORP Charlie',
          timingType,
          startTime,
          endType,
          endTime,
          east: '',
          north: '',
          successSignal: u.successSignal || 'Red star flare x 2',
          remarks: u.remarks || 'On orders of Force Commander',
          execCode: `EX-2-${p2Rows.length + 1}`,
        });
      });
    });

    if (p2Rows.length > 0) {
      const p2Meta = extractPhaseGeneralMeta(docWin?.generalSlice || '', '2', json, p2Rows);
      phases.push({
        id: 'phase-2',
        name: 'Phase 2',
        label: 'Phase Two',
        taskType: p2Meta.taskType || 'Capture',
        taskDesc: p2Meta.taskDesc || 'Phase 2 Execution',
        fromTime: p2From || '',
        toTime: p2To || p2Rows[p2Rows.length - 1]?.endTime || '',
        east: '',
        north: '',
        color: '#3b82f6',
        objectives: p2Meta.objectives,
        rows: p2Rows,
      });
    }
  }

  if (phases.length === 0) {
    const p1Meta = extractPhaseGeneralMeta(docWin?.generalSlice || '', '1', json);
    phases.push({
      id: 'phase-1',
      name: 'Phase 1',
      label: 'Phase One',
      taskType: p1Meta.taskType || 'Establish',
      taskDesc: p1Meta.taskDesc || 'Phase 1 Execution',
      fromTime: '',
      toTime: '',
      east: '',
      north: '',
      color: '#d946ef',
      objectives: p1Meta.objectives,
      rows: createDefaultRows('Phase 1'),
    });
  }

  return phases;
}

function normalizePhaseKey(key: string): string {
  if (!key) return '';
  const numMatch = key.match(/[0-9]+/);
  if (numMatch) return `phase${numMatch[0]}`;
  const romanMap: Record<string, string> = { i: '1', ii: '2', iii: '3', iv: '4', v: '5' };
  const cleaned = key.toLowerCase().replace(/[^a-z0-9]/g, '');
  for (const [r, n] of Object.entries(romanMap)) {
    if (cleaned.endsWith(r)) return `phase${n}`;
  }
  return cleaned;
}

function parseLlmPhases(
  json: any,
  docUnits: ParsedUnitTask[],
  docWin?: ReturnType<typeof resolveDocumentTimingWindows>
): TaskSyncPhase[] | null {
  const colorPalette = ['#d946ef', '#3b82f6', '#10b981', '#f59e0b', '#8b5cf6'];
  const numberWordMap: Record<string, string> = {
    '1': 'One',
    '2': 'Two',
    '3': 'Three',
    '4': 'Four',
    '5': 'Five',
  };

  // Case A: Single Command array (OrderRecord list with 13 canonical fields from multi-agent unit pipeline or single command parser)
  const singleCommandArray = Array.isArray(json)
    ? json
    : Array.isArray(json?.flat_tasks)
    ? json.flat_tasks
    : Array.isArray(json?.tasks)
    ? json.tasks
    : Array.isArray(json?.commands)
    ? json.commands
    : Array.isArray(json?.records)
    ? json.records
    : Array.isArray(json?.orders)
    ? json.orders
    : null;

  if (singleCommandArray && singleCommandArray.length > 0 && (singleCommandArray[0].UnitName || singleCommandArray[0].unit_name || singleCommandArray[0].Task || singleCommandArray[0].task)) {
    // 1. Group items by phase
    const rawPhaseBuckets: Record<string, any[]> = {};
    singleCommandArray.forEach((item: any) => {
      // Agents / tasks whose phase is not given are NOT added (e.g. Commando Platoon)
      const pRaw = item.Phaseno !== undefined && item.Phaseno !== null ? item.Phaseno : (item.phaseno !== undefined && item.phaseno !== null ? item.phaseno : item.phase);
      if (pRaw === null || pRaw === undefined || pRaw === 0 || pRaw === '0' || pRaw === '' || String(pRaw).trim() === '-' || String(pRaw).toLowerCase().includes('prelim') || String(pRaw).toLowerCase() === 'general' || String(pRaw).toLowerCase() === 'n/a') {
        return; // Skip agents/tasks whose phase is not given!
      }
      const numMatch = String(pRaw).match(/[1-9][0-9]*/);
      if (!numMatch) {
        return; // No valid phase number given, do not add!
      }
      const phaseNum = numMatch[0];
      const phaseKey = `Phase ${phaseNum}`;
      if (!rawPhaseBuckets[phaseKey]) rawPhaseBuckets[phaseKey] = [];
      rawPhaseBuckets[phaseKey].push(item);
    });

    const sortedPhaseKeys = Object.keys(rawPhaseBuckets).sort((a, b) => {
      const na = parseInt(a.replace(/\D/g, '') || '0', 10);
      const nb = parseInt(b.replace(/\D/g, '') || '0', 10);
      return na - nb;
    });

    const phaseMap: Record<string, TaskSyncRow[]> = {};
    const computedPhaseBounds: Record<string, { fromTime: string; toTime: string }> = {};
    const anchorDay = docWin?.anchorDay || '';
    const anchorMonYr = docWin?.anchorMonYr || '';
    const tsPhases = json?.timing_summary?.phases || {};

    sortedPhaseKeys.forEach((phaseKey, phaseOrderIdx) => {
      const phaseItems = rawPhaseBuckets[phaseKey];
      const numMatch = phaseKey.match(/[0-9]+/);
      const phaseNum = numMatch ? numMatch[0] : '1';
      phaseMap[phaseKey] = [];

      const tsPhaseWin = tsPhases[phaseNum] || {};
      let phaseFrom = String(tsPhaseWin.from_time || docWin?.phaseStarts?.[phaseNum] || '');
      let phaseTo = String(tsPhaseWin.to_time || docWin?.phaseDeadlines?.[phaseNum] || '');

      // Pre-pass: Build unit -> start/end time maps within this phase
      const unitStartMap: Record<string, string> = {};
      const unitEndMap: Record<string, string> = {};
      const unitEndTypeMap: Record<string, string> = {};

      phaseItems.forEach((item: any) => {
        const u = formatMilitaryTitle(item.UnitName || item.unit_name || '');
        const parsed = parseTaskTime(item.DTG || item.dtg || item.time || item.TimingType, 'ST', anchorDay, anchorMonYr);
        const sTime = item.StartTime || parsed.startTime || '';
        const eTime = item.EndTime || parsed.endTime || '';
        const eType = item.EndType || parsed.endType || 'By';
        if (sTime && u && !unitStartMap[u]) unitStartMap[u] = sTime;
        if (eTime && u && !unitEndMap[u]) {
          unitEndMap[u] = eTime;
          unitEndTypeMap[u] = eType;
        }
        if (eTime && (!phaseTo || dtgNum(eTime) > dtgNum(phaseTo))) {
          if (!tsPhaseWin.to_time && !docWin?.phaseDeadlines?.[phaseNum]) phaseTo = eTime;
        }
      });

      if (!phaseFrom) {
        const candFrom = phaseOrderIdx === 0 ? (docWin?.ownStart || '') : '';
        if (candFrom && (!phaseTo || dtgNum(candFrom) <= dtgNum(phaseTo))) {
          phaseFrom = candFrom;
        }
      }
      if (!phaseTo && phaseOrderIdx === sortedPhaseKeys.length - 1 && docWin?.missionDeadline) {
        if (!phaseFrom || dtgNum(phaseFrom) <= dtgNum(docWin.missionDeadline)) {
          phaseTo = docWin.missionDeadline;
        }
      }
      computedPhaseBounds[phaseKey] = { fromTime: phaseFrom, toTime: phaseTo };

      phaseItems.forEach((item: any, idx: number) => {
        const rawUnit = item.UnitName || item.unit_name || `Unit ${idx + 1}`;
        const uName = formatMilitaryTitle(rawUnit);
        const relFrom = item['Related from'] || item.related_from || item.relatedFrom || item.RelatedFrom || json?.issuing_unit_name || '12 Infantry Battalion';
        const formation = item.Formation || item.formation || 'Two-front formation';
        const rawTask = String(item.Task || item.task || '').trim();
        const task = inferTaskVerb(rawTask);
        const rawObj = item.Objective || item.objective || '';
        const obj = (rawObj && rawObj !== '-' && rawObj !== 'None' && rawObj !== 'Not Available') ? rawObj.trim() : '';
        const rawRelTo = item.RelatedTo || item.related_to || item.relatedTo || '';
        const relTo = (rawRelTo && rawRelTo !== '-' && rawRelTo !== 'None' && rawRelTo !== 'Not Available')
          ? formatMilitaryTitle(rawRelTo)
          : '';
        const rawRelPurpose = item.RelatedToPuropse || item.RelatedToPurpose || item.related_to_purpose || item.relatedToPurpose || '';
        const relToPurpose = (rawRelPurpose && rawRelPurpose !== '-' && rawRelPurpose !== 'None' && rawRelPurpose !== 'Not Available')
          ? rawRelPurpose.trim()
          : '';

        const succSignal = item['Success Signal'] || item.success_signal || item.successSignal || item.SuccessSignal || 'Green star flare';
        const startLoc = item.StartLoc || item.start_loc || item.startLoc || 'FUP Alpha';
        const remarks = item.Remarks || item.remarks || 'Maintain radio silence';
        const isCtgcy = /\b(be\s+prepared|on\s+orders|if\s+required|if\s+assessed|contingency)\b/i.test(`${remarks} ${relToPurpose} ${rawTask}`);
        const isSupporting = Boolean(relTo) || /\b(reserve|firebase|firm\s+base|support|induct|assist)\b/i.test(rawTask);

        // Use explicit TimingAgent start/end fields first, fallback cleanly to DTG parsing & phase window grounding
        const parsed = parseTaskTime(item.DTG || item.dtg || item.time || item.TimingType, 'ST', anchorDay, anchorMonYr);
        let startTime = String(item.StartTime || parsed.startTime || '');
        let endTime = String(item.EndTime || parsed.endTime || '');
        let endType = String(item.EndType || parsed.endType || '');

        const sibTiming = lookupSiblingTiming(unitStartMap, unitEndMap, unitEndTypeMap, relTo);
        if (!endTime && sibTiming.endTime) {
          endTime = sibTiming.endTime;
          if (!endType) endType = 'ET';
        }
        if (!startTime && !isCtgcy && sibTiming.startTime) {
          startTime = sibTiming.startTime;
        }
        if (!startTime && !isCtgcy && phaseFrom && (!endTime || dtgNum(phaseFrom) <= dtgNum(endTime))) {
          startTime = phaseFrom;
        }
        if (!endTime && phaseTo && (!startTime || dtgNum(startTime) <= dtgNum(phaseTo))) {
          endTime = phaseTo;
        }
        if (!endType) {
          endType = (isSupporting || isCtgcy || !endTime) ? 'ET' : 'By';
        }

        let timingType = String(item.StartType || '');
        if (!timingType || timingType === 'O/O') {
          if (parsed.timingType && parsed.timingType !== 'ST' && parsed.timingType !== 'O/O') timingType = parsed.timingType;
          else timingType = (phaseNum === '1' && !isSupporting && !isCtgcy) ? 'H Hr' : 'ST';
        }

        // Determine Related To: Only set if this task explicitly coordinates with / supports / is related to another unit
        let resUnit = '-';
        if (relTo && relTo !== 'None' && relTo !== 'Not Available' && relTo !== '-') {
          resUnit = relTo;
        }

        const fireUnit = '-';

        // Descriptive task text (eliminates empty input placeholder)
        let taskDesc = '';
        if (rawTask) {
          if (obj && relTo) {
            taskDesc = `${rawTask} ${obj} (with ${relTo})`;
          } else if (obj) {
            taskDesc = `${rawTask} ${obj}`;
          } else if (relTo && relToPurpose) {
            taskDesc = `${rawTask} for ${relTo} (${relToPurpose})`;
          } else if (relTo) {
            taskDesc = `${rawTask} for ${relTo}`;
          } else if (relToPurpose) {
            taskDesc = `${rawTask} for ${relToPurpose}`;
          } else {
            taskDesc = rawTask;
          }
        } else if (obj) {
          taskDesc = `${task} ${obj}`;
        } else {
          taskDesc = `${task} designated objective`;
        }

        phaseMap[phaseKey].push({
          id: `row-${phaseNum}-${phaseMap[phaseKey].length + 1}`,
          asltUnit: uName,
          relatedFrom: relFrom !== 'Not Available' ? relFrom : '12 Infantry Battalion',
          formation: formation !== 'Not Available' ? formation : 'Two-front formation',
          task: task,
          objective: obj,
          taskDesc: taskDesc,
          isCtgcy,
          resUnit: resUnit,
          relatedToPurpose: relToPurpose,
          fireUnit: fireUnit,
          startLoc: startLoc !== 'Not Available' ? startLoc : 'FUP Alpha',
          timingType,
          startTime,
          endType,
          endTime,
          east: item.east || item.grid_east || '',
          north: item.north || item.grid_north || '',
          successSignal: succSignal !== 'Not Available' ? succSignal : 'Green star flare',
          remarks: remarks !== 'Not Available' ? remarks : 'Maintain radio silence',
          execCode: `EX-${phaseNum}-${idx + 1}`,
        });
      });
    });

    const parsedPhases: TaskSyncPhase[] = [];
    sortedPhaseKeys.forEach((pName, pIdx) => {
      const rows = phaseMap[pName];
      const numMatch = pName.match(/[0-9]+/);
      const phaseNum = numMatch ? numMatch[0] : `${pIdx + 1}`;
      const wordNum = numberWordMap[phaseNum] || `${phaseNum}`;
      const bounds = computedPhaseBounds[pName] || { fromTime: '', toTime: '' };

      let minRowStart = bounds.fromTime;
      let maxRowEnd = bounds.toTime;
      for (const r of rows) {
        if (!bounds.toTime && r.endTime && (!maxRowEnd || dtgNum(r.endTime) > dtgNum(maxRowEnd))) {
          maxRowEnd = r.endTime;
        }
      }

      const pMeta = extractPhaseGeneralMeta(docWin?.generalSlice || '', phaseNum, json, rows);
      parsedPhases.push({
        id: `phase-${phaseNum}`,
        name: pName,
        label: `Phase ${wordNum}`,
        taskType: pMeta.taskType || 'Capture',
        taskDesc: pMeta.taskDesc || `${pName} Execution`,
        fromTime: minRowStart || '',
        toTime: maxRowEnd || '',
        east: '',
        north: '',
        color: colorPalette[pIdx % colorPalette.length],
        objectives: pMeta.objectives,
        rows,
      });
    });

    if (parsedPhases.length > 0) return parsedPhases;
  }

  // Case B: Standard schema array `json.tasks` + `json.phases`
  if (json?.tasks && Array.isArray(json.tasks) && json.tasks.length > 0) {
    const rawPhases: any[] = Array.isArray(json.phases) && json.phases.length > 0 ? json.phases : [
      { phase_id: 'PHASE_1', name: 'Phase 1', description: 'Phase One Execution' },
      { phase_id: 'PHASE_2', name: 'Phase 2', description: 'Phase Two Execution' },
    ];

    const unitsList: any[] = Array.isArray(json.grouping?.units) ? json.grouping.units : [];
    const getUnitName = (uid: string) => {
      const found = unitsList.find((u) => u.unit_id === uid || u.name === uid);
      return formatMilitaryTitle(found?.name || uid);
    };

    const getUnitGrouping = (uid: string, formattedName: string) => {
      const found = unitsList.find((u) => u.unit_id === uid || u.name === uid);
      if (found?.notes && found.notes !== '-') return found.notes;
      const matchedDoc = docUnits.find((du) =>
        du.unitName.toLowerCase().includes(formattedName.toLowerCase()) ||
        formattedName.toLowerCase().includes(du.unitName.toLowerCase())
      );
      return matchedDoc?.grouping && matchedDoc.grouping !== '-' ? matchedDoc.grouping : '-';
    };

    const phaseTasksMap: Record<string, any[]> = {};
    json.tasks.forEach((t: any) => {
      const rawPid = String(t.phase_id || t.phase || 'PHASE_1');
      const normKey = normalizePhaseKey(rawPid);
      if (!phaseTasksMap[normKey]) phaseTasksMap[normKey] = [];
      phaseTasksMap[normKey].push(t);
      if (!phaseTasksMap[rawPid]) phaseTasksMap[rawPid] = [];
      phaseTasksMap[rawPid].push(t);
    });

    const parsedFromTasks: TaskSyncPhase[] = [];
    rawPhases.forEach((pMeta, pIdx) => {
      const pId = pMeta.phase_id || `PHASE_${pIdx + 1}`;
      const normPid = normalizePhaseKey(pId);
      const numMatch = (pMeta.name || pId).match(/[0-9]+/);
      const phaseNum = numMatch ? numMatch[0] : `${pIdx + 1}`;
      const normByNum = `phase${phaseNum}`;

      const tasksInPhase = phaseTasksMap[normPid] || phaseTasksMap[normByNum] || phaseTasksMap[pId] || [];
      const wordNum = numberWordMap[phaseNum] || `${phaseNum}`;
      const phaseName = pMeta.name || `Phase ${phaseNum}`;
      const phaseLabel = `Phase ${wordNum}`;
      const phaseColor = colorPalette[pIdx % colorPalette.length];

      const rows: TaskSyncRow[] = [];
      let phaseFirstTask = '';

      if (tasksInPhase.length > 0) {
        tasksInPhase.forEach((t: any, rIdx: number) => {
          const uName = getUnitName(t.unit || `Unit ${rIdx + 1}`);
          const uGrouping = getUnitGrouping(t.unit, uName);
          const taskVerb = inferTaskVerb(t.task_verb || t.task || t.purpose || t.name || '');
          const taskDesc = t.purpose || t.description || t.task_verb || `${taskVerb} designated objectives`;
          if (!phaseFirstTask) phaseFirstTask = taskDesc;

          const timing = parseTaskTime(t.time, rIdx === 0 && pIdx === 0 ? 'H Hr' : 'ST', docWin?.anchorDay, docWin?.anchorMonYr);

          let objective = t.objective || t.Objective || '';
          if (!objective && t.objective_refs && Array.isArray(t.objective_refs) && t.objective_refs.length > 0) {
            objective = t.objective_refs.map((o: any) => o.description || o.name || o.cm_id || o.loc_id || '').filter(Boolean).join(', ');
          }

          rows.push({
            id: `row-${pIdx + 1}-${rIdx + 1}`,
            asltUnit: uName,
            relatedFrom: t.related_from || t['Related from'] || '11 Infantry Division',
            formation: t.formation || t.Formation || 'Two-front formation',
            task: taskVerb,
            objective: objective,
            taskDesc: taskDesc,
            isCtgcy: /be prepared|on orders|contingency/i.test(taskDesc),
            resUnit: (t.related_to && t.related_to !== 'None' && t.related_to !== '-')
              ? formatMilitaryTitle(t.related_to)
              : (t.RelatedTo && t.RelatedTo !== 'None' && t.RelatedTo !== '-')
              ? formatMilitaryTitle(t.RelatedTo)
              : '-',
            relatedToPurpose: t.related_to_purpose || t.RelatedToPuropse || '',
            fireUnit: '-',
            startLoc: t.start_loc || t.StartLoc || 'FUP Alpha',
            timingType: timing.timingType,
            startTime: timing.startTime,
            endType: timing.endType,
            endTime: timing.endTime,
            east: t.east || t.grid_east || '',
            north: t.north || t.grid_north || '',
            successSignal: t.success_signal || t['Success Signal'] || 'Green star flare',
            remarks: t.remarks || t.Remarks || 'Standard Tactical ROE',
            execCode: `EX-${phaseNum}-${rIdx + 1}`,
          });
        });
      } else if (pIdx === 1 && docUnits.length > 0) {
        docUnits.forEach((u, rIdx) => {
          const taskStr = u.phase2Task || u.generalTask;
          const verb = inferTaskVerb(taskStr || u.unitName);
          rows.push({
            id: `row-${pIdx + 1}-${rIdx + 1}`,
            asltUnit: u.unitName,
            relatedFrom: u.relatedFrom || '11 Infantry Division',
            formation: u.formation || 'Line formation',
            task: verb,
            objective: u.objective || '',
            taskDesc: taskStr || `${verb} designated objectives`,
            isCtgcy: /be prepared|on orders/i.test(taskStr || ''),
            resUnit: '-',
            relatedToPurpose: '',
            fireUnit: '-',
            startLoc: u.startLoc || 'ORP Charlie',
            timingType: 'ST',
            startTime: '',
            endType: u.phase2Time ? 'By' : 'ET',
            endTime: u.phase2Time || '',
            east: '',
            north: '',
            successSignal: u.successSignal || 'Red star flare x 2',
            remarks: u.remarks || 'Standard Tactical ROE',
            execCode: `EX-${phaseNum}-${rIdx + 1}`,
          });
        });
      }

      if (rows.length > 0) {
        const pTiming = parseTaskTime(pMeta.time, 'ST', docWin?.anchorDay, docWin?.anchorMonYr);
        const genMeta = extractPhaseGeneralMeta(docWin?.generalSlice || '', `${pIdx + 1}`, json, rows);
        parsedFromTasks.push({
          id: `phase-${phaseNum.toLowerCase()}`,
          name: phaseName,
          label: phaseLabel,
          taskType: genMeta.taskType || inferTaskVerb(phaseFirstTask || phaseName),
          taskDesc: pMeta.description || pMeta.purpose || genMeta.taskDesc || phaseFirstTask || `${phaseName} Execution`,
          fromTime: pTiming.startTime || rows[0]?.startTime || '',
          toTime: pTiming.endTime || rows[rows.length - 1]?.endTime || rows[0]?.endTime || '',
          east: '',
          north: '',
          color: phaseColor,
          objectives: genMeta.objectives,
          rows,
        });
      }
    });

    if (parsedFromTasks.length > 0) return parsedFromTasks;
  }

  // Case C: Hierarchical execution.general.phases or nested dicts
  let phasesContainer: any =
    json?.execution?.general?.phases ??
    json?.execution?.phases ??
    json?.phases ??
    json?.execution?.general ??
    json?.execution;

  if (!phasesContainer || typeof phasesContainer !== 'object') return null;

  let phaseObjectsMap: Record<string, any> = {};

  if (Array.isArray(phasesContainer)) {
    phasesContainer.forEach((item, idx) => {
      if (typeof item === 'object' && item !== null) {
        const keys = Object.keys(item);
        const hasPhaseKey = keys.some((k) => /^phase[_\-\s]*[0-9]+/i.test(k));
        if (hasPhaseKey) {
          keys.forEach((k) => {
            if (/^phase[_\-\s]*[0-9]+/i.test(k)) {
              phaseObjectsMap[k] = item[k];
            }
          });
        } else if (item.name || item.phase) {
          const pName = item.name || item.phase;
          phaseObjectsMap[pName || `phase_${idx + 1}`] = item;
        } else {
          phaseObjectsMap[`phase_${idx + 1}`] = item;
        }
      }
    });
  } else if (typeof phasesContainer === 'object' && phasesContainer !== null) {
    const keys = Object.keys(phasesContainer);
    const hasPhaseKey = keys.some((k) => /^phase[_\-\s]*[0-9]+/i.test(k));
    if (hasPhaseKey) {
      keys.forEach((k) => {
        if (/^phase[_\-\s]*[0-9]+/i.test(k)) {
          phaseObjectsMap[k] = phasesContainer[k];
        }
      });
    } else {
      const hasUnitKeys = keys.some((k) => /brigade|battalion|regiment|company|corps|division/i.test(k));
      if (hasUnitKeys) {
        phaseObjectsMap['phase_1'] = phasesContainer;
      }
    }
  }

  const phaseKeys = Object.keys(phaseObjectsMap);
  if (phaseKeys.length === 0) return null;

  const parsedPhases: TaskSyncPhase[] = [];

  phaseKeys.forEach((pKey, pIdx) => {
    const phaseContent = phaseObjectsMap[pKey];
    const numMatch = pKey.match(/[0-9]+/);
    const phaseNum = numMatch ? numMatch[0] : `${pIdx + 1}`;
    const wordNum = numberWordMap[phaseNum] || `${phaseNum}`;
    const phaseName = `Phase ${phaseNum}`;
    const phaseLabel = `Phase ${wordNum}`;
    const phaseColor = colorPalette[pIdx % colorPalette.length];

    const rows: TaskSyncRow[] = [];
    let phaseFirstTask = '';

    if (typeof phaseContent === 'object' && phaseContent !== null) {
      const unitKeys = Object.keys(phaseContent);

      unitKeys.forEach((uKey, uIdx) => {
        const uVal = phaseContent[uKey];
        const unitFormatted = formatMilitaryTitle(uKey);

        const matchedDocUnit = docUnits.find(
          (du) => du.unitName.toLowerCase().includes(unitFormatted.toLowerCase()) ||
                  unitFormatted.toLowerCase().includes(du.unitName.toLowerCase())
        );
        const resUnit = '-';

        const tasksObj = uVal?.tasks || uVal?.task || (typeof uVal === 'object' && !uVal.tasks ? uVal : null);

        if (tasksObj && typeof tasksObj === 'object') {
          const taskKeys = Object.keys(tasksObj);

          taskKeys.forEach((tKey, tIdx) => {
            const tVal = tasksObj[tKey];
            const taskNameRaw = typeof tVal === 'string' ? tVal : (tVal?.name || tVal?.description || tKey);
            const taskFormatted = formatMilitaryTitle(taskNameRaw);
            const verb = inferTaskVerb(taskFormatted);

            if (!phaseFirstTask) phaseFirstTask = taskFormatted;

            const timing = parseTaskTime(tVal?.time || tVal?.timing, rows.length === 0 && pIdx === 0 ? 'H Hr' : 'ST', docWin?.anchorDay, docWin?.anchorMonYr);

            rows.push({
              id: `row-${pIdx + 1}-${rows.length + 1}`,
              asltUnit: unitFormatted,
              relatedFrom: matchedDocUnit?.relatedFrom || '11 Infantry Division',
              formation: matchedDocUnit?.formation || 'Two-front formation',
              task: verb,
              objective: matchedDocUnit?.objective || '',
              taskDesc: taskFormatted,
              isCtgcy: /be prepared|on orders|contingency/i.test(taskFormatted),
              resUnit: resUnit,
              relatedToPurpose: '',
              fireUnit: '-',
              startLoc: matchedDocUnit?.startLoc || 'FUP Alpha',
              timingType: timing.timingType,
              startTime: timing.startTime,
              endType: timing.endType,
              endTime: timing.endTime,
              east: '',
              north: '',
              successSignal: matchedDocUnit?.successSignal || 'Green star flare',
              remarks: matchedDocUnit?.remarks || 'Maintain radio silence',
              execCode: `EX-${phaseNum}-${rows.length + 1}`,
            });
          });
        } else {
          const desc = typeof uVal === 'string' ? uVal : formatMilitaryTitle(uKey);
          const verb = inferTaskVerb(desc);
          rows.push({
            id: `row-${pIdx + 1}-${rows.length + 1}`,
            asltUnit: unitFormatted,
            relatedFrom: matchedDocUnit?.relatedFrom || '11 Infantry Division',
            formation: matchedDocUnit?.formation || 'Two-front formation',
            task: verb,
            objective: matchedDocUnit?.objective || '',
            taskDesc: desc,
            isCtgcy: false,
            resUnit: resUnit,
            relatedToPurpose: '',
            fireUnit: '-',
            startLoc: matchedDocUnit?.startLoc || 'FUP Alpha',
            timingType: rows.length === 0 && pIdx === 0 ? 'H Hr' : 'ST',
            startTime: '',
            endType: rows.length === 0 && pIdx === 0 ? 'By' : 'ET',
            endTime: '',
            east: '',
            north: '',
            successSignal: matchedDocUnit?.successSignal || 'Green star flare',
            remarks: matchedDocUnit?.remarks || 'Standard Tactical ROE',
            execCode: `EX-${phaseNum}-${rows.length + 1}`,
          });
        }
      });
    }

    if (rows.length > 0) {
      const topVerb = inferTaskVerb(phaseFirstTask || phaseName);
      const genMeta = extractPhaseGeneralMeta(docWin?.generalSlice || '', `${pIdx + 1}`, json, rows);
      parsedPhases.push({
        id: `phase-${phaseNum.toLowerCase()}`,
        name: phaseName,
        label: phaseLabel,
        taskType: genMeta.taskType || topVerb,
        taskDesc: genMeta.taskDesc || phaseFirstTask || `${topVerb} designated objectives`,
        fromTime: rows[0]?.startTime || '',
        toTime: rows[rows.length - 1]?.endTime || '',
        east: '',
        north: '',
        color: phaseColor,
        objectives: genMeta.objectives,
        rows,
      });
    }
  });

  return parsedPhases.length > 0 ? parsedPhases : null;
}

function extractStartLocFromText(text: string): string {
  const match = text.match(/(?:from|starting from|at|AA|FUP|ORP)\s+([A-Za-z0-9\s\-]+?(?:FUP|Assembly Area|AA|Position|ORP|Sector|Alpha|Bravo|Charlie|Delta|RED|BLUE|GREEN|Lion)[A-Za-z0-9\s\-]*)/i);
  if (match) return match[1].trim().replace(/^(?:from|at)\s+/i, '');
  const directMatch = text.match(/\b(FUP\s+[A-Za-z0-9]+|AA\s+[A-Za-z0-9]+|Assembly Area\s+[A-Za-z0-9]+|ORP\s+[A-Za-z0-9]+|LD-[A-Za-z0-9]+)\b/i);
  return directMatch ? directMatch[1].trim() : 'FUP Alpha';
}

function extractFormationFromText(text: string): string {
  const match = text.match(/(?:in\s+)?([a-z0-9\-\s]+formation|two-front formation|single file|column formation|line formation|box formation|wedge formation|wedge|column|line|echelon)/i);
  return match ? formatMilitaryTitle(match[1].trim()) : 'Two-front formation';
}

function extractSuccessSignalFromText(text: string): string {
  const match = text.match(/(?:success signal|signaling success with|signal success with|codeword)\s*[:\-]?\s*([^\n;,\.]+)/i);
  return match ? match[1].trim() : 'Green star flare';
}

function extractRemarksFromText(text: string): string {
  const match = text.match(/(?:remarks|note|instructions|roe|restrictions)\s*[:\-]?\s*([^\n;\.]+)/i);
  if (match) return match[1].trim();
  if (/maintain radio silence/i.test(text)) return 'Maintain radio silence';
  if (/on orders/i.test(text)) return 'On orders of Force Commander';
  return 'Standard Tactical ROE';
}

function extractObjectiveFromText(text: string): string {
  const match = text.match(/(?:to\s+(?:capture|secure|seize|isolate|establish|invest)\s+)([A-Za-z0-9\s\-]+?)(?:\s+(?:by|at|from|to|in|with|signaling|NLT|DTG)|\.|\,|$)/i);
  return match ? match[1].trim() : '';
}

function extractRelatedFromText(unitBlock: string, ownText: string): string {
  const match = unitBlock.match(/(?:under\s+command|from|parent formation|integral to)\s+([0-9]+\s+[A-Za-z\s]+(?:Division|Corps|Brigade))/i);
  if (match) return match[1].trim();
  const ownMatch = ownText.match(/([0-9]+\s+[A-Za-z\s]+(?:Division|Corps|Bde|Brigade))/i);
  return ownMatch ? ownMatch[1].trim() : '11 Infantry Division';
}

function formatMilitaryTitle(str: string): string {
  if (!str) return '';
  return str
    .replace(/[_\-]+/g, ' ')
    .replace(/([a-z])([A-Z])/g, '$1 $2')
    .replace(/\b([A-D])\s+Company\b/gi, '$1 COY')
    .replace(/\b(?:commando|commondo|comdo)\b/gi, 'COMDO')
    .split(/\s+/)
    .map((word) => {
      const lower = word.toLowerCase();
      if (/^(fzdl|ulm|cop|fob|opord|hhr|tacp|arty|bde|bn|div|res|orp|fup|aa|roe|dtg|nlt|net|comdo|coy|plt|sqn|bty|inf|armd|mech|engr)$/i.test(lower)) {
        return lower.toUpperCase();
      }
      return word.charAt(0).toUpperCase() + word.slice(1);
    })
    .join(' ');
}

function cleanGroupingText(text: string): string {
  const lines = text
    .split(/\r?\n/)
    .map((l) => l.replace(/^\s*\([a-z0-9]+\)\s*/i, '').trim())
    .filter((l) => l.length > 3 && !/others|xxx/i.test(l));
  return lines.join(', ') || '-';
}

function cleanTaskText(text: string): string {
  return text
    .replace(/(?:^|\n)\s*\d+\s+This\s+order\/grouping[^\n]*/gi, '')
    .replace(/^\s*\([a-z0-9]+\)\s*/i, '')
    .replace(/^\s*Phase\s*[0-9]+\.?\s*/i, '')
    .replace(/\s+/g, ' ')
    .trim();
}

function createDefaultRows(phase: string): TaskSyncRow[] {
  return [
    {
      id: 'row-1',
      asltUnit: '41 INF BDE',
      relatedFrom: '11 Infantry Division',
      formation: 'Two-front formation',
      task: 'Establish',
      objective: '',
      taskDesc: 'Establish bridgehead across the canal',
      isCtgcy: false,
      resUnit: '-',
      relatedToPurpose: '',
      fireUnit: '-',
      startLoc: 'FUP Alpha',
      timingType: 'NLT',
      startTime: '',
      endType: 'By',
      endTime: '',
      east: '',
      north: '',
      successSignal: 'Green star flare',
      remarks: 'Maintain radio silence during induction',
      execCode: '',
    }
  ];
}
