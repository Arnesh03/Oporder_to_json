import React, { useState, useEffect } from 'react';
import { TaskSyncTable } from '../opOrder/TaskSyncTable';
import { TaskSyncData } from '../opOrder/taskSyncExtractor';
import { ExtractionOutcome } from '../opOrder/pipeline.types';
import { PipelineProvenancePanel } from '../opOrder/PipelineProvenancePanel';
import { LoadingWorkspaceModal } from './LoadingWorkspaceModal';
import styles from './EditorScreen.module.css';

interface EditorScreenProps {
  onBack: () => void;
  initialTaskSyncData?: TaskSyncData | null;
  isLoadingWorkspace?: boolean;
  /** Which engine produced the task table, and its provenance. */
  extraction?: ExtractionOutcome | null;
}

export function EditorScreen({
  onBack,
  initialTaskSyncData,
  isLoadingWorkspace = false,
  extraction = null,
}: EditorScreenProps) {
  const [showLoader, setShowLoader] = useState<boolean>(isLoadingWorkspace);
  const [showTaskSync, setShowTaskSync] = useState(!isLoadingWorkspace);
  const [showProvenance, setShowProvenance] = useState(false);
  const [showOpOverlay, setShowOpOverlay] = useState(true);
  const [selectedOverlayTab, setSelectedOverlayTab] = useState('Terrain');
  const [selectedDrawTool, setSelectedDrawTool] = useState('pen');
  const [selectedColor, setSelectedColor] = useState('#2563eb');

  useEffect(() => {
    if (isLoadingWorkspace) {
      setShowLoader(true);
      setShowTaskSync(false);
    } else {
      // Failsafe: when backend generation completes (isLoadingWorkspace=false), guarantee loader closes and task sync displays
      const fallbackTimer = setTimeout(() => {
        setShowLoader(false);
        setShowTaskSync(true);
      }, 2300);
      return () => clearTimeout(fallbackTimer);
    }
  }, [isLoadingWorkspace]);

  return (
    <div className={styles.editorContainer}>
      {/* Floating Exit Button */}
      <button
        type="button"
        className={styles.exitBtn}
        onClick={onBack}
        title="Exit to Preparation / OPORD Wizard"
      >
        ✕
      </button>

      {/* 3. Main Workspace Area: Clean White Canvas with Floating Panels */}
      <div className={styles.workspace}>
        {/* Loader Overlay */}
        {showLoader && (
          <div className={styles.loaderOverlay}>
            <LoadingWorkspaceModal
              isLoading={isLoadingWorkspace}
              onComplete={() => {
                setShowLoader(false);
                setShowTaskSync(true);
              }}
            />
          </div>
        )}

        {/* Left Floating Panel: "Op Overlay" */}
        {showOpOverlay && (
          <div className={styles.opOverlayPanel}>
            <div className={styles.opOverlayHeader}>
              <span className={styles.opOverlayTitle}>Op Overlay</span>
              <div className={styles.opOverlayControls}>
                <span>—</span>
                <span>⤢</span>
                <span
                  style={{ cursor: 'pointer' }}
                  onClick={() => setShowOpOverlay(false)}
                >
                  ✕
                </span>
              </div>
            </div>

            <div className={styles.opOverlaySearch}>
              <input type="text" placeholder="Search" className={styles.opSearchInput} />
              <span className={styles.searchIcon}>🔍</span>
            </div>

            <div className={styles.opOverlayActionRow}>
              <button type="button" className={styles.opPlanPill}>Op Plan 1 +</button>
              <button type="button" className={styles.addLayerBtn}>[Add Layer]</button>
              <div className={styles.opActionCircleBtns}>
                <button type="button" className={styles.opCircleBtn}>📄</button>
                <button type="button" className={styles.opCircleBtn}>≡</button>
              </div>
            </div>

            <div className={styles.opOverlayCategories}>
              <div className={styles.categoryRow}>
                <button
                  type="button"
                  className={`${styles.catPill} ${selectedOverlayTab === 'Terrain' ? styles.catPillActive : ''}`}
                  onClick={() => setSelectedOverlayTab('Terrain')}
                >
                  Terrain
                </button>
                <button
                  type="button"
                  className={`${styles.catPill} ${selectedOverlayTab === 'En & Oth' ? styles.catPillActive : ''}`}
                  onClick={() => setSelectedOverlayTab('En & Oth')}
                >
                  En &amp; Oth
                </button>
                <button
                  type="button"
                  className={`${styles.catPill} ${selectedOverlayTab === 'Civilian' ? styles.catPillActive : ''}`}
                  onClick={() => setSelectedOverlayTab('Civilian')}
                >
                  Civilian
                </button>
              </div>
              <div className={styles.categoryRow}>
                <button
                  type="button"
                  className={`${styles.catPill} ${selectedOverlayTab === 'Unit & Eqpt' ? styles.catPillActive : ''}`}
                  onClick={() => setSelectedOverlayTab('Unit & Eqpt')}
                >
                  Unit &amp; Eqpt
                </button>
                <button
                  type="button"
                  className={`${styles.catPill} ${selectedOverlayTab === 'Ctrl Measure' ? styles.catPillActive : ''}`}
                  onClick={() => setSelectedOverlayTab('Ctrl Measure')}
                >
                  Ctrl Measure
                </button>
                <button
                  type="button"
                  className={`${styles.catPill} ${selectedOverlayTab === 'Support Pln' ? styles.catPillActive : ''}`}
                  onClick={() => setSelectedOverlayTab('Support Pln')}
                >
                  Support Pln
                </button>
              </div>
            </div>

            <div className={styles.layerTreeList}>
              {/* Natural Obstacles */}
              <div className={styles.treeSection}>
                <div className={styles.treeGroupHeader}>
                  <span className={styles.treeArrow}>▾</span>
                  <span className={styles.treeEye}>👁</span>
                  <span className={styles.treeSectionName}>Natural Obstacles</span>
                </div>
                <div className={styles.treeSubItem}>
                  <span className={styles.treeArrow}>▾</span>
                  <span className={styles.treeEye}>👁</span>
                  <span className={styles.treeItemName}>Canal</span>
                </div>
                <div className={styles.treeSubItem}>
                  <span className={styles.treeArrow}>▾</span>
                  <span className={styles.treeEye}>👁</span>
                  <span className={styles.treeItemName}>Reserve Forest</span>
                </div>
              </div>

              {/* Manmade Obstacles */}
              <div className={styles.treeSection}>
                <div className={styles.treeGroupHeader}>
                  <span className={styles.treeArrow}>▾</span>
                  <span className={styles.treeEye}>👁</span>
                  <span className={styles.treeSectionName}>Manmade Obstacles</span>
                </div>
                <div className={styles.treeSubItem}>
                  <span className={styles.treeArrow}>▸</span>
                  <span className={styles.treeEye}>👁</span>
                  <span className={styles.treeItemName}>Minefield</span>
                </div>
                <div className={styles.treeSubItem}>
                  <span className={styles.treeArrow}>▸</span>
                  <span className={styles.treeEye}>👁</span>
                  <span className={styles.treeItemName}>Fence</span>
                </div>
                <div className={styles.treeSubItem}>
                  <span className={styles.treeArrow}>▸</span>
                  <span className={styles.treeEye}>👁</span>
                  <span className={styles.treeItemName}>Anti tank ditch</span>
                </div>
                <div className={styles.treeSubItem}>
                  <span className={styles.treeArrow}>▸</span>
                  <span className={styles.treeEye}>👁</span>
                  <span className={styles.treeItemName}>Ditch cum bund (DCB)</span>
                </div>
              </div>

              {/* Resources */}
              <div className={styles.treeSection}>
                <div className={styles.treeGroupHeader}>
                  <span className={styles.treeArrow}>▾</span>
                  <span className={styles.treeEye}>👁</span>
                  <span className={styles.treeSectionName}>Resources</span>
                </div>
                <div className={styles.treeSubItem}>
                  <span className={styles.treeArrow}>▾</span>
                  <span className={styles.treeEye}>👁</span>
                  <span className={styles.treeItemName}>Water</span>
                </div>
                <div className={styles.treeSubItem}>
                  <span className={styles.treeArrow}>▾</span>
                  <span className={styles.treeEye}>👁</span>
                  <span className={styles.treeItemName}>Ration</span>
                </div>
                <div className={styles.treeSubItem}>
                  <span style={{ width: '12px' }} />
                  <span className={styles.treeEye}>👁</span>
                  <span className={styles.treeItemName}>Hospitals</span>
                </div>
                <div className={styles.treeSubItem}>
                  <span style={{ width: '12px' }} />
                  <span className={styles.treeEye}>👁</span>
                  <span className={styles.treeItemName}>Airstrips</span>
                </div>
              </div>
            </div>
          </div>
        )}

        {/* Right Floating Panel: "Task Sync" Table */}
        {showTaskSync && (
          <div className={styles.taskSyncFloatingPanel}>
            {/* Where the table came from. Open by default after a pipeline run
                so the per-agent provenance is seen, not merely available. */}
            <button
              type="button"
              className={styles.provenanceToggle}
              onClick={() => setShowProvenance((open) => !open)}
              aria-expanded={showProvenance}
            >
              <span
                className={`${styles.provenanceDot} ${
                  extraction?.source === 'unit_pipeline'
                    ? styles.provenanceDotPipeline
                    : styles.provenanceDotFallback
                }`}
              />
              {extraction?.source === 'unit_pipeline'
                ? `Multi-agent · ${extraction.run?.provenance.totals.tasks ?? 0} tasks · ${
                    extraction.run?.provenance.totals.peerChangesCommitted ?? 0
                  } peer-verified`
                : 'Local extraction — no agent provenance'}
              <span className={styles.provenanceChevron}>{showProvenance ? '▾' : '▸'}</span>
            </button>

            {showProvenance && (
              <PipelineProvenancePanel
                outcome={extraction}
                onClose={() => setShowProvenance(false)}
              />
            )}

            <TaskSyncTable
              onClose={() => setShowTaskSync(false)}
              initialData={initialTaskSyncData}
              initialDbTables={extraction?.dbTables ?? null}
              initialMetaData={extraction?.metaData ?? null}
            />
          </div>
        )}

        {/* Bottom Center Floating Toolbar Palette */}
        <div className={styles.bottomPalette}>
          <div className={styles.paletteToolsLeft}>
            <button type="button" className={styles.paletteBtn} title="Undo">↩</button>
            <button type="button" className={styles.paletteBtn} title="Redo">↪</button>
            <div className={styles.paletteDivider} />
            <button type="button" className={styles.paletteBtn} title="Ruler">📐</button>
            <button
              type="button"
              className={`${styles.paletteBtn} ${selectedDrawTool === 'pen' ? styles.paletteBtnActive : ''}`}
              onClick={() => setSelectedDrawTool('pen')}
              title="Pen"
            >
              🖊️
            </button>
            <button
              type="button"
              className={`${styles.paletteBtn} ${selectedDrawTool === 'highlighter' ? styles.paletteBtnActive : ''}`}
              onClick={() => setSelectedDrawTool('highlighter')}
              title="Highlighter"
            >
              🖍️
            </button>
            <button
              type="button"
              className={`${styles.paletteBtn} ${selectedDrawTool === 'eraser' ? styles.paletteBtnActive : ''}`}
              onClick={() => setSelectedDrawTool('eraser')}
              title="Eraser"
            >
              🧹
            </button>
          </div>

          <div className={styles.paletteDivider} />

          {/* Color Swatches */}
          <div className={styles.colorSwatches}>
            {[
              '#000000',
              '#1e3a8a',
              '#0284c7',
              '#06b6d4',
              '#10b981',
              '#facc15',
              '#f97316',
              '#ec4899',
              '#dc2626',
              '#8b5cf6',
            ].map((color) => (
              <div
                key={color}
                className={`${styles.colorDot} ${selectedColor === color ? styles.colorDotSelected : ''}`}
                style={{ background: color }}
                onClick={() => setSelectedColor(color)}
              />
            ))}
          </div>

          <div className={styles.paletteDivider} />

          <div className={styles.strokeSettings}>
            <span className={styles.strokeFillBox}>Fill</span>
            <span className={styles.strokeText}>Stroke: 1</span>
          </div>

          <div className={styles.paletteDivider} />

          {/* Tactical Element Categories */}
          <div className={styles.tacticalCategories}>
            {['Weapons', 'Sensors', 'Lines', 'Manoever', 'Areas', 'Obstacle', 'Resource', 'Civilian', 'Routes', 'Boundary', 'Shapes'].map((cat) => (
              <button key={cat} type="button" className={styles.catToolBtn}>
                {cat}
              </button>
            ))}
          </div>

          <div className={styles.layerSheetsIcon} title="Layer Management">
            📑
          </div>
        </div>

        {/* Bottom Map HUD Status Bar */}
        <div className={styles.bottomMapHud}>
          <div className={styles.bottomHudLeft}>
            <span>Ex. Name: <strong>Operation Vikram</strong></span>
            <span className={styles.hudDivider}>|</span>
            <span>Map Sheet No.: <strong>GH/44A, RJ/22F, RD/41B</strong></span>
            <span className={styles.hudDivider}>|</span>
            <span className={styles.prototypePlayerTag}>Prototype Player</span>
          </div>

          <div className={styles.bottomHudRight}>
            <span>Grid: <strong>RJ E 78051 N 78051</strong></span>
            <span className={styles.hudDivider}>|</span>
            <span>Grid Fig. <strong>⌃</strong></span>
            <span className={styles.hudDivider}>|</span>
            <span>Apprx Ht.: <strong>200 m</strong></span>
            <span className={styles.hudDivider}>|</span>
            <span>Lat: <strong>40051</strong></span>
            <span className={styles.hudDivider}>|</span>
            <span>Lon: <strong>40051</strong></span>
            <span className={styles.hudDivider}>|</span>
            <span>Scale: <strong>1:50000</strong></span>
          </div>
        </div>
      </div>
    </div>
  );
}
