import { useEffect, useState } from 'react';
import { Bot, Eye, Layers, AlertTriangle, CheckCircle2, LoaderCircle, Upload, Download } from 'lucide-react';
import type { V2Workspace, ChangesResponse, AgentRun } from '../types';
import { SiteCanvas } from '../components/SiteCanvas';
import { api, jsonPost } from '../api';

interface Props {
  workspace: V2Workspace;
  changes: ChangesResponse | null;
  agentRuns: AgentRun[];
  busy: boolean;
  onActivateRevision: (revId: string) => void;
  onRunAgent: (goal?: string, executionMode?: string, provider?: string) => void;
  onResumeAgent?: (runId: string) => void;
  onOpenDoc: (docId: string, title?: string) => void;
  onUploadRevision: (payload: { revision_code: string; stated_description: string; save_as_draft?: boolean; site_geometry: Record<string, any> }) => void;
  onPromoteDraft?: (
    revId: string,
    forceReconcile?: boolean,
    extra?: {
      expected_active_revision_id?: string | null;
      expected_active_fingerprint?: string;
      expected_draft_revision_id?: string;
      expected_draft_fingerprint?: string;
      expected_reconciliation_fingerprint?: string;
      conflict_resolutions?: Record<string, string>;
    },
  ) => void;
  onDiscardDraft?: (revId: string) => void;
}

export function DesignWorkspaceView({
  workspace, changes, agentRuns, busy, onActivateRevision, onRunAgent, onResumeAgent, onOpenDoc, onUploadRevision, onPromoteDraft, onDiscardDraft,
}: Props) {
  const [viewMode, setViewMode] = useState<'canvas' | 'overlay' | 'sidebyside'>('canvas');
  const [changeFilter, setChangeFilter] = useState<'all' | 'undeclared' | 'declared'>('all');
  const [selectedEl, setSelectedEl] = useState<string>('EL-DRIVEWAY');
  const [showImport, setShowImport] = useState<boolean>(!workspace.active_revision || !workspace.project.is_demo);
  const [revCode, setRevCode] = useState<string>(workspace.revisions.length === 0 ? 'R01' : 'R02');
  const [revNote, setRevNote] = useState<string>('');
  const [geomJson, setGeomJson] = useState<string>('');
  const [valMsg, setValMsg] = useState<string>('');
  const [valOk, setValOk] = useState<boolean | null>(null);
  const [reconPreview, setReconPreview] = useState<any | null>(null);
  const [conflictChoices, setConflictChoices] = useState<Record<string, string>>({});

  useEffect(() => {
    setReconPreview(null);
    setConflictChoices({});
  }, [workspace.project.active_revision_id, workspace.draft_revisions]);

  async function loadReconPreview(revId: string, choices?: Record<string, string>) {
    try {
      const res = await api<any>(
        `/api/v2/projects/${workspace.project.id}/revisions/${revId}/reconcile-preview`,
        jsonPost({ conflict_resolutions: choices ?? {}, replace_all_from_draft: false }),
      );
      setReconPreview(res);
      if (!choices) setConflictChoices({});
    } catch (e) {
      setValOk(false);
      setValMsg(e instanceof Error ? e.message : 'Failed to load reconciliation preview.');
    }
  }
  const [agentGoal, setAgentGoal] = useState<string>('');
  const [execMode, setExecMode] = useState<string>('offline_deterministic');
  const authorizedProviders = workspace.ai_provider?.authorized_providers?.length
    ? workspace.ai_provider.authorized_providers
    : ['deterministic_fallback'];
  const [providerChoice, setProviderChoice] = useState<string>(authorizedProviders[0] || 'deterministic_fallback');

  const loadTemplate = async (kind: 'baseline' | 'revision') => {
    try {
      const tpl = await api<any>('/api/v2/templates/custom-project');
      if (kind === 'baseline') {
        setRevCode(tpl.revision_code || 'R01');
        setRevNote(tpl.description || 'Baseline angled site template.');
        setGeomJson(JSON.stringify(tpl.site_geometry, null, 2));
      } else if (tpl.sample_revision) {
        setRevCode(tpl.sample_revision.revision_code || 'R02');
        setRevNote(tpl.sample_revision.stated_description || 'Sample revised geometry.');
        setGeomJson(JSON.stringify(tpl.sample_revision.site_geometry, null, 2));
      }
      setValMsg('Loaded starter template JSON. Click Validate or Upload to proceed.');
      setValOk(true);
    } catch (e) {
      setValMsg(e instanceof Error ? e.message : 'Unable to load template.');
      setValOk(false);
    }
  };

  const downloadJson = () => {
    if (!geomJson.trim()) return;
    const blob = new Blob([geomJson], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `${revCode || 'site'}_geometry.json`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const validateJson = async () => {
    try {
      const parsed = JSON.parse(geomJson);
      const res = await api<any>(`/api/v2/projects/${workspace.project.id}/validate-geometry`, jsonPost({ site_geometry: parsed }));
      setValOk(Boolean(res.valid));
      setValMsg(res.valid ? `Valid geometry (${res.frontage_status}, ${res.frontages?.length || 0} permitted frontage(s)).` : `Invalid: ${(res.errors || []).join('; ')}`);
    } catch (e) {
      setValOk(false);
      setValMsg(e instanceof Error ? e.message : 'Invalid JSON.');
    }
  };

  const submitImport = (asDraft = false) => {
    try {
      const parsed = JSON.parse(geomJson);
      onUploadRevision({ revision_code: revCode.trim() || 'R01', stated_description: revNote.trim(), save_as_draft: asDraft, site_geometry: parsed });
      setValMsg('');
    } catch (e) {
      setValOk(false);
      setValMsg(e instanceof Error ? e.message : 'Invalid JSON.');
    }
  };

  const drafts = workspace.draft_revisions || [];
  const draftsPanel = drafts.length > 0 ? (
    <div className="pl-card" style={{ marginBottom: 16 }}>
      <div className="pl-card-head">
        <h3>Isolated Drafts ({drafts.length})</h3>
        <span className="pl-badge neutral">Active revision unchanged until promoted</span>
      </div>
      {drafts.map(d => {
        const lstate = d.lifecycle_state || 'draft';
        const errs = d.validation_summary?.errors || [];
        return (
          <div key={d.id} style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 10, padding: '8px 0', borderBottom: '1px solid var(--border)', flexWrap: 'wrap' }}>
            <div>
              <strong className="pl-mono">{d.id}</strong>{' '}
              <span className={`pl-badge ${lstate === 'validation_failed' ? 'err' : 'warn'}`}>{lstate}</span>
              {d.is_stale && <span className="pl-badge err" style={{ marginLeft: 4 }}>Stale Draft</span>}
              <div className="pl-muted" style={{ fontSize: 11.5 }}>{d.stated_description || 'No description'}</div>
              {d.is_stale && d.stale_reason && <div style={{ fontSize: 11, color: 'var(--red)', marginTop: 2 }}>{d.stale_reason}</div>}
              {errs.length > 0 && <div style={{ fontSize: 11, color: 'var(--red)' }}>{errs.join('; ')}</div>}
            </div>
            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
              {onPromoteDraft && lstate !== 'validation_failed' && (
                <button className="pl-btn sm primary" disabled={busy} onClick={() => onPromoteDraft(d.id, false)}>Promote</button>
              )}
              {onPromoteDraft && lstate !== 'validation_failed' && d.is_stale && (
                <>
                  <button className="pl-btn sm" disabled={busy} onClick={() => void loadReconPreview(d.id)}>Preview Reconciliation</button>
                  <button
                    className="pl-btn sm"
                    disabled={busy || reconPreview?.draft_revision_id !== d.id}
                    title={reconPreview?.draft_revision_id !== d.id ? 'Click Preview Reconciliation first' : 'Reconcile and promote using reviewed preview'}
                    onClick={() => {
                      const extra = reconPreview?.draft_revision_id === d.id
                        ? {
                            expected_active_revision_id: reconPreview.current_revision_id,
                            expected_active_fingerprint: reconPreview.current_active_fingerprint,
                            expected_draft_revision_id: reconPreview.draft_revision_id,
                            expected_draft_fingerprint: reconPreview.draft_fingerprint,
                            expected_reconciliation_fingerprint: reconPreview.reconciliation_fingerprint,
                            conflict_resolutions: conflictChoices,
                          }
                        : {};
                      onPromoteDraft(d.id, true, extra);
                      setReconPreview(null);
                    }}
                  >
                    Reconcile &amp; Promote
                  </button>
                </>
              )}
              {onDiscardDraft && (
                <button className="pl-btn sm danger" disabled={busy} onClick={() => onDiscardDraft(d.id)}>Discard</button>
              )}
            </div>
          </div>
        );
      })}
      {reconPreview && (
        <div style={{ marginTop: 10, padding: 10, background: 'var(--surface-alt)', border: '1px solid var(--border)', borderRadius: 6, fontSize: 12 }}>
          <div style={{ fontWeight: 700, marginBottom: 4 }}>
            3-Way Reconciliation Preview: <span className="pl-mono">{reconPreview.draft_revision_id}</span> (base: {reconPreview.base_revision_id || 'none'} → current: {reconPreview.current_revision_id || 'none'})
          </div>
          <div>Retained from current: <span className="pl-mono">{(reconPreview.retained_from_current || []).join(', ') || 'none'}</span></div>
          <div>Applied from draft: <span className="pl-mono">{(reconPreview.applied_from_draft || []).join(', ') || 'none'}</span></div>
          {(reconPreview.conflicts || []).length > 0 && (
            <div style={{ marginTop: 6 }}>
              <strong style={{ color: 'var(--red)' }}>Conflicts requiring explicit resolution:</strong>
              {reconPreview.conflicts.map((c: any) => (
                <div key={c.layer} style={{ display: 'flex', alignItems: 'center', gap: 8, marginTop: 4 }}>
                  <span className="pl-mono">{c.layer} ({c.conflict_type})</span>
                  <select
                    className="pl-select"
                    style={{ width: 170 }}
                    value={conflictChoices[c.layer] || ''}
                    onChange={e => {
                      const next = { ...conflictChoices, [c.layer]: e.target.value };
                      setConflictChoices(next);
                      void loadReconPreview(reconPreview.draft_revision_id, next);
                    }}
                  >
                    <option value="">Select resolution…</option>
                    <option value="keep_current">Keep Current</option>
                    <option value="apply_draft">Apply Draft</option>
                  </select>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  ) : null;

  const importPanel = (
    <div className="pl-card" style={{ marginBottom: 16 }}>
      <div className="pl-card-head">
        <h3>Geometry Import & Revision Upload</h3>
        <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
          <button className="pl-btn sm" onClick={() => void loadTemplate('baseline')}>Load Starter Template (R01)</button>
          <button className="pl-btn sm" onClick={() => void loadTemplate('revision')}>Load Sample Revision (R02)</button>
          {geomJson && <button className="pl-btn sm" onClick={downloadJson}><Download size={12} /> Download JSON</button>}
        </div>
      </div>
      <div className="pl-grid pl-grid-2" style={{ marginBottom: 8 }}>
        <div>
          <label className="pl-label">Revision code</label>
          <input className="pl-input" value={revCode} onChange={e => setRevCode(e.target.value)} placeholder="e.g. R01" />
        </div>
        <div>
          <label className="pl-label">Stated revision description</label>
          <input className="pl-input" value={revNote} onChange={e => setRevNote(e.target.value)} placeholder="e.g. Baseline angled frontage plan" />
        </div>
      </div>
      <div style={{ marginBottom: 8 }}>
        <label className="pl-label">Upload JSON file or edit directly</label>
        <input
          type="file"
          accept=".json,application/json"
          onChange={e => {
            const f = e.target.files?.[0];
            if (!f) return;
            f.text().then(txt => setGeomJson(txt));
          }}
        />
      </div>
      <textarea
        className="pl-textarea pl-mono"
        rows={5}
        value={geomJson}
        onChange={e => setGeomJson(e.target.value)}
        placeholder='Paste structured site_geometry JSON (units, coordinate_reference, plot_boundary, ...)'
      />
      {valMsg && (
        <div className={`pl-banner ${valOk ? 'info' : 'err'}`} style={{ marginTop: 8, marginBottom: 0 }}>
          <span>{valMsg}</span>
        </div>
      )}
      <div style={{ display: 'flex', gap: 8, marginTop: 10, flexWrap: 'wrap' }}>
        <button className="pl-btn sm" disabled={busy || !geomJson.trim()} onClick={() => void validateJson()}>Validate Geometry</button>
        <button className="pl-btn sm" disabled={busy || !geomJson.trim() || !revCode.trim()} onClick={() => submitImport(true)}>
          Save as Draft
        </button>
        <button className="pl-btn sm primary" disabled={busy || !geomJson.trim() || !revCode.trim()} onClick={() => submitImport(false)}>
          <Upload size={13} /> {workspace.revisions.length === 0 ? 'Upload Baseline Revision' : 'Upload Revision'}
        </button>
      </div>
    </div>
  );

  const activeRev = workspace.active_revision;
  const baseRev = workspace.revisions.find(r => r.is_baseline === 1) || workspace.revisions[0];

  if (!activeRev || !baseRev) {
    return (
      <div>
        <div className="pl-page-header">
          <div>
            <div className="pl-eyebrow">Custom Project Setup</div>
            <h1>{workspace.project.name} — Awaiting Baseline Geometry</h1>
            <p>Load the angled starter template or upload your own validated structured site geometry JSON to establish a baseline revision.</p>
          </div>
        </div>
        <div className="pl-banner info" style={{ marginBottom: 14 }}>
          <span style={{ flex: 1 }}>This project has no established baseline. Upload and validate a baseline before comparing revisions.</span>
          <button className="pl-btn sm" disabled={busy} onClick={() => onRunAgent('Compare revisions')}>Compare revisions</button>
        </div>
        {importPanel}
        {draftsPanel}
      </div>
    );
  }

  const filteredChanges = (changes?.changes || []).filter(c =>
    changeFilter === 'all' ? true : changeFilter === 'undeclared' ? !c.declared : c.declared
  );
  const latestRun = agentRuns[0];
  const baselineDoc = workspace.documents.find(d => d.revision_id === baseRev.id && d.drawing_id === 'A-101');
  const activeDoc = workspace.documents.find(d => d.revision_id === activeRev.id && d.drawing_id === 'A-101');

  return (
    <div>
      <div className="pl-page-header">
        <div>
          <div className="pl-eyebrow">Invisible Change Detection · Interactive 2D Geometry</div>
          <h1>Design Workspace</h1>
          <p>Stated revision note for <strong>{activeRev.revision_code}</strong>: “{activeRev.stated_description}”</p>
        </div>
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
          <select
            className="pl-select"
            style={{ width: 250 }}
            aria-label="Select revision"
            value={activeRev.id}
            disabled={busy}
            onChange={e => onActivateRevision(e.target.value)}
          >
            {workspace.revisions.map(r => (
              <option key={r.id} value={r.id}>{r.label}</option>
            ))}
          </select>
          <button className="pl-btn sm" onClick={() => setShowImport(v => !v)}>
            <Upload size={13} /> {showImport ? 'Hide Import' : 'Import Revision'}
          </button>
          <input
            className="pl-input"
            style={{ width: 240, padding: '5px 8px' }}
            aria-label="Custom agent goal"
            value={agentGoal}
            onChange={e => setAgentGoal(e.target.value)}
            placeholder="Custom goal (optional)..."
          />
          <select
            className="pl-select"
            style={{ width: 175, padding: '5px 6px' }}
            aria-label="Agent execution mode"
            value={execMode}
            onChange={e => setExecMode(e.target.value)}
          >
            <option value="offline_deterministic">Offline deterministic</option>
            <option value="model_assisted_multiturn">Model-assisted multi-turn</option>
          </select>
          <select
            className="pl-select"
            style={{ width: 155, padding: '5px 6px' }}
            aria-label="AI provider"
            value={authorizedProviders.includes(providerChoice) ? providerChoice : authorizedProviders[0]}
            onChange={e => setProviderChoice(e.target.value)}
          >
            {authorizedProviders.map(p => (
              <option key={p} value={p}>{p}</option>
            ))}
          </select>
          <button className="pl-btn primary" disabled={busy} onClick={() => onRunAgent(agentGoal.trim() || undefined, execMode, providerChoice || undefined)}>
            {busy ? <LoaderCircle size={14} className="pl-spin" /> : <Bot size={14} />}
            Investigate with Agent
          </button>
        </div>
      </div>

      {showImport && importPanel}
      {draftsPanel}

      {changes?.has_undeclared_changes && (
        <div className="pl-banner warn">
          <AlertTriangle size={16} />
          <span>
            <strong>Undeclared modification detected:</strong> {changes.undeclared_count} geometric change(s) are not disclosed in the stated revision note (“{changes.stated_revision_note}”).
          </span>
        </div>
      )}

      {/* View mode switcher */}
      <div style={{ display: 'flex', gap: 8, marginBottom: 12 }}>
        <button className={`pl-btn sm ${viewMode === 'canvas' ? 'primary' : ''}`} onClick={() => setViewMode('canvas')}><Layers size={13} /> Structured 2D Canvas</button>
        <button className={`pl-btn sm ${viewMode === 'overlay' ? 'primary' : ''}`} onClick={() => setViewMode('overlay')}><Eye size={13} /> PDF Diff Overlay (OpenCV)</button>
        <button className={`pl-btn sm ${viewMode === 'sidebyside' ? 'primary' : ''}`} onClick={() => setViewMode('sidebyside')}>Side-by-Side Vector PDFs</button>
      </div>

      <div className="pl-grid" style={{ gridTemplateColumns: 'minmax(0, 1.7fr) minmax(300px, 1fr)', alignItems: 'start' }}>
        <div>
          {viewMode === 'canvas' && (
            <SiteCanvas
              siteGeometry={activeRev.site_geometry}
              baselineDrivewayBbox={baseRev.site_geometry?.driveway?.bbox}
              undeclaredDriveway={Boolean(changes?.has_undeclared_changes)}
              onSelectElement={setSelectedEl}
            />
          )}
          {viewMode === 'overlay' && (
            <div className="pl-card">
              <div className="pl-card-head">
                <h3>OpenCV PDF Alignment & Pixel Diff ({baseRev.id} → {activeRev.id})</h3>
                <span className="pl-badge neutral">Red: removed · Green: added · Purple box: changed region</span>
              </div>
              <img
                src={`/api/v2/projects/${workspace.project.id}/changes/overlay?from_rev=${baseRev.id}&to_rev=${activeRev.id}&page=1`}
                alt="PDF change overlay"
                style={{ width: '100%', borderRadius: 6, border: '1px solid var(--border)' }}
              />
            </div>
          )}
          {viewMode === 'sidebyside' && (
            <div className="pl-grid pl-grid-2">
              <div className="pl-card">
                <div className="pl-card-head">
                  <h3>Baseline ({baseRev.id})</h3>
                  {baselineDoc && <button className="pl-btn sm" onClick={() => onOpenDoc(baselineDoc.id, baselineDoc.title)}>Open PDF</button>}
                </div>
                {baselineDoc ? <img src={`/api/v2/documents/${baselineDoc.id}/pages/1`} alt="Baseline PDF" style={{ width: '100%', borderRadius: 4, border: '1px solid var(--border)' }} /> : <p className="pl-muted">Unavailable</p>}
              </div>
              <div className="pl-card">
                <div className="pl-card-head">
                  <h3>Active ({activeRev.id})</h3>
                  {activeDoc && <button className="pl-btn sm" onClick={() => onOpenDoc(activeDoc.id, activeDoc.title)}>Open PDF</button>}
                </div>
                {activeDoc ? <img src={`/api/v2/documents/${activeDoc.id}/pages/1`} alt="Active PDF" style={{ width: '100%', borderRadius: 4, border: '1px solid var(--border)' }} /> : <p className="pl-muted">No site plan PDF for this revision.</p>}
              </div>
            </div>
          )}

          {/* Legend */}
          <div style={{ display: 'flex', gap: 14, flexWrap: 'wrap', marginTop: 10, fontSize: 11.5, color: 'var(--ink-muted)' }}>
            <span><span className="pl-swatch" style={{ background: '#c23333', marginRight: 5 }} />Removed / Emergency corridor</span>
            <span><span className="pl-swatch" style={{ background: '#147a52', marginRight: 5 }} />Added / Feasible / Accessible</span>
            <span><span className="pl-swatch" style={{ background: '#d97706', marginRight: 5 }} />11kV / Review required</span>
            <span><span className="pl-swatch" style={{ background: '#6b38b3', marginRight: 5 }} />Undeclared modification</span>
          </div>
        </div>

        {/* Right inspector panel */}
        <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
          <div className="pl-card">
            <div className="pl-card-head">
              <h3>Selected Element</h3>
              <span className="pl-mono pl-badge neutral">{selectedEl}</span>
            </div>
            <div style={{ fontSize: 12.5 }}>
              {selectedEl === 'EL-DRIVEWAY' && (
                <>
                  <p><strong>Main Vehicle Driveway</strong></p>
                  <p className="pl-muted">Centre X: {(activeRev.site_geometry?.driveway?.center_x_m ?? 0).toFixed(1)} m · Width: {(activeRev.site_geometry?.driveway?.width_m ?? 0).toFixed(1)} m</p>
                  <p className="pl-muted">Baseline X: {(baseRev.site_geometry?.driveway?.center_x_m ?? 0).toFixed(1)} m</p>
                </>
              )}
              {selectedEl !== 'EL-DRIVEWAY' && <p className="pl-muted">Synthetic 2D element inspected from structured site geometry (LOCAL_PLOT_METRES).</p>}
            </div>
          </div>

          <div className="pl-card">
            <div className="pl-card-head">
              <h3>Detected Changes ({filteredChanges.length})</h3>
              <select className="pl-select" style={{ width: 125, padding: '4px 6px' }} value={changeFilter} onChange={e => setChangeFilter(e.target.value as any)}>
                <option value="all">All</option>
                <option value="undeclared">Undeclared</option>
                <option value="declared">Declared</option>
              </select>
            </div>
            {filteredChanges.map(ch => (
              <div key={ch.id} style={{ padding: '9px 0', borderBottom: '1px solid var(--border)' }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8, marginBottom: 3 }}>
                  <strong style={{ fontSize: 12.5 }}>{ch.element_name}</strong>
                  <span className={`pl-badge ${ch.declared ? 'warn' : 'purple'}`}>{ch.declared ? 'DECLARED' : 'UNDECLARED'}</span>
                </div>
                <p className="pl-muted" style={{ fontSize: 12 }}>{ch.explanation}</p>
              </div>
            ))}
            {!filteredChanges.length && <p className="pl-muted" style={{ fontSize: 12 }}><CheckCircle2 size={13} style={{ verticalAlign: 'middle' }} /> No changes match the selected filter.</p>}
          </div>

          <div className="pl-card">
            <div className="pl-card-head">
              <h3>Observable Agent Timeline</h3>
              {latestRun && (
                <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                  {latestRun.stopping_reason && (
                    <span className={`pl-badge ${latestRun.stopping_reason === 'goal_satisfied' ? 'ok' : latestRun.stopping_reason === 'insufficient_evidence' ? 'warn' : 'err'}`}>
                      {latestRun.stopping_reason}
                    </span>
                  )}
                  <span className="pl-badge neutral">
                    {latestRun.execution_mode === 'live_model_assisted'
                      ? 'Live model-assisted'
                      : latestRun.execution_mode === 'mocked_model_assisted'
                        ? 'Mocked model-assisted'
                        : latestRun.execution_mode === 'mocked_hybrid'
                          ? 'Mocked hybrid'
                          : latestRun.execution_mode === 'hybrid'
                            ? 'Hybrid execution'
                            : latestRun.execution_mode === 'deterministic_recovery'
                              ? 'Deterministic recovery'
                              : latestRun.execution_mode === 'fallback_used'
                                ? 'Fallback used'
                                : 'Offline deterministic'}
                  </span>
                  {latestRun.inference_provenance && latestRun.inference_provenance !== 'none' && (
                    <span className="pl-badge neutral">{latestRun.inference_provenance}</span>
                  )}
                </div>
              )}
            </div>
            <div style={{ display: 'flex', gap: 5, flexWrap: 'wrap', marginBottom: 8 }}>
              {[
                'Check water utility conflicts and wheelchair access',
                'Identify missing evidence',
                'Compare revisions',
              ].map((preset) => (
                <button key={preset} className="pl-btn sm" style={{ fontSize: 10.5 }} onClick={() => setAgentGoal(preset)}>
                  {preset}
                </button>
              ))}
            </div>
            {latestRun ? (
              <div>
                <p style={{ fontSize: 12, marginBottom: 6 }}><strong>{latestRun.summary}</strong></p>
                {latestRun.investigation_trace && (
                  <div className="pl-muted" style={{ fontSize: 10.5, marginBottom: 6 }}>
                    Requested: <span className="pl-mono">{latestRun.investigation_trace.requested_provider || latestRun.provider}</span>
                    {' · '}Actual: <span className="pl-mono">{latestRun.investigation_trace.actual_provider || latestRun.provider}</span>
                    {latestRun.investigation_trace.model ? ` (${latestRun.investigation_trace.model})` : ''}
                    {' · '}HTTP: <span className="pl-mono">{latestRun.investigation_trace.actual_http_attempts ?? 0}</span>
                    {' · '}OK: <span className="pl-mono">{latestRun.investigation_trace.successful_generation_count ?? 0}</span>
                    {latestRun.investigation_trace.token_usage && typeof latestRun.investigation_trace.token_usage.total_tokens === 'number'
                      ? ` · Tokens: ${latestRun.investigation_trace.token_usage.input_tokens ?? '–'}/${latestRun.investigation_trace.token_usage.output_tokens ?? '–'} (${latestRun.investigation_trace.token_usage.total_tokens})`
                      : ''}
                    {latestRun.inference_provenance ? ` · Proof: ${latestRun.inference_provenance}` : ''}
                    {typeof latestRun.investigation_trace.remaining_calls === 'number' ? ` · Rem: ${latestRun.investigation_trace.remaining_calls}` : ''}
                    {typeof latestRun.investigation_trace.duration_ms === 'number' ? ` · ${latestRun.investigation_trace.duration_ms.toFixed(0)} ms` : ''}
                  </div>
                )}
                {latestRun.requested_execution_mode && latestRun.requested_execution_mode !== latestRun.execution_mode && (
                  <div className="pl-muted" style={{ fontSize: 11, marginBottom: 6 }}>
                    Requested: <span className="pl-mono">{latestRun.requested_execution_mode}</span> · Actual: <span className="pl-mono">{latestRun.execution_mode}</span>
                    {latestRun.fallback_reason ? ` (${latestRun.fallback_reason})` : ''}
                  </div>
                )}
                {onResumeAgent && (latestRun.stopping_reason === 'insufficient_evidence' || latestRun.status === 'awaiting_evidence' || latestRun.status === 'partially_completed') && (
                  <button className="pl-btn sm primary" style={{ marginBottom: 8 }} disabled={busy} onClick={() => onResumeAgent(latestRun.id)}>
                    Resume investigation with new evidence
                  </button>
                )}
                {(latestRun as any).investigation_state?.objective_outcomes && (
                  <div style={{ display: 'flex', gap: 5, flexWrap: 'wrap', marginBottom: 8 }}>
                    {Object.entries((latestRun as any).investigation_state.objective_outcomes as Record<string, string>).map(([k, v]) => (
                      <span key={k} className={`pl-badge ${v === 'satisfied' ? 'ok' : v.startsWith('blocked') ? 'err' : 'warn'}`}>{k}: {v}</span>
                    ))}
                  </div>
                )}
                {latestRun.final_assessment && (
                  <div style={{ marginBottom: 8, padding: 8, background: 'var(--surface-alt)', borderRadius: 6, border: '1px solid var(--border)', fontSize: 11.5 }}>
                    <div style={{ fontWeight: 700, marginBottom: 3 }}>
                      Authoritative Assessment ({latestRun.final_assessment.grounding_status || 'verified_observation_backed'})
                    </div>
                    {latestRun.final_assessment.authoritative_assessment?.conclusion_categories && (
                      <div style={{ display: 'flex', gap: 4, flexWrap: 'wrap', marginBottom: 4 }}>
                        {latestRun.final_assessment.authoritative_assessment.conclusion_categories.map((cat) => (
                          <span key={cat} className={`pl-badge ${cat === 'observed_geometric_conflict' ? 'err' : cat === 'insufficient_evidence' || cat === 'unverified_condition' ? 'warn' : 'neutral'}`} style={{ fontSize: 10 }}>
                            {cat}
                          </span>
                        ))}
                      </div>
                    )}
                    {latestRun.final_assessment.outcome && (
                      <div style={{ marginBottom: 4 }}>{latestRun.final_assessment.outcome}</div>
                    )}
                    {latestRun.final_assessment.model_interpretation?.summary && (
                      <div className="pl-muted" style={{ marginBottom: 4, borderTop: '1px solid var(--border)', paddingTop: 4 }}>
                        <strong>Model-selected investigation priorities (server-rendered):</strong> {latestRun.final_assessment.model_interpretation.summary}
                      </div>
                    )}
                    {(latestRun.final_assessment.confirmed_contradictions || []).length > 0 && (
                      <div style={{ marginBottom: 4, borderTop: '1px solid var(--border)', paddingTop: 4 }}>
                        <strong style={{ color: 'var(--red)' }}>Confirmed evidence contradictions:</strong>
                        {(latestRun.final_assessment.confirmed_contradictions || []).map((c, idx) => (
                          <div key={c.contradiction_id || idx} className="pl-muted">• {c.deterministic_explanation}</div>
                        ))}
                      </div>
                    )}
                    {(latestRun.final_assessment.proposed_discrepancies || []).length > 0 && (
                      <div style={{ marginBottom: 4, borderTop: '1px solid var(--border)', paddingTop: 4 }}>
                        <strong>Proposed discrepancies (requires review):</strong>
                        {(latestRun.final_assessment.proposed_discrepancies || []).map((d, idx) => (
                          <div key={idx} className="pl-muted">• {(d.evidence_ids || []).join(', ')}: {d.reason}</div>
                        ))}
                      </div>
                    )}
                    {(latestRun.final_assessment.missing_information || []).length > 0 && (
                      <div style={{ marginBottom: 4, borderTop: '1px solid var(--border)', paddingTop: 4 }}>
                        <strong>Missing evidence:</strong>
                        {(latestRun.final_assessment.missing_information || []).slice(0, 3).map((m, idx) => (
                          <div key={idx} className="pl-muted">• {m}</div>
                        ))}
                      </div>
                    )}
                    {(latestRun.final_assessment.required_human_review || []).length > 0 && (
                      <div style={{ marginBottom: 4, borderTop: '1px solid var(--border)', paddingTop: 4 }}>
                        <strong>Professional review required:</strong>
                        {(latestRun.final_assessment.required_human_review || []).slice(0, 2).map((r, idx) => (
                          <div key={idx} className="pl-muted">• {r}</div>
                        ))}
                      </div>
                    )}
                    {(latestRun.final_assessment.recommended_actions || []).slice(0, 2).map((act, idx) => (
                      <div key={idx} className="pl-muted">• {act}</div>
                    ))}
                    {(latestRun.final_assessment.supporting_citations || []).length > 0 && (
                      <div style={{ marginTop: 4, display: 'flex', gap: 4, flexWrap: 'wrap' }}>
                        {(latestRun.final_assessment.supporting_citations || []).slice(0, 4).map((cit) => (
                          <button
                            key={cit.evidence_id}
                            className="pl-btn sm"
                            style={{ fontSize: 10, padding: '2px 5px' }}
                            onClick={() => cit.evidence_id.startsWith('DOC-') ? onOpenDoc(cit.evidence_id, cit.document_title) : undefined}
                          >
                            {cit.evidence_id}{cit.revision_id ? ` (${cit.revision_id})` : ''}
                          </button>
                        ))}
                      </div>
                    )}
                  </div>
                )}
                {latestRun.steps.slice(0, 8).map(st => (
                  <div className="pl-timeline-item" key={st.step} style={{ padding: '6px 0' }}>
                    <span className="pl-timeline-dot" />
                    <div>
                      <div className="pl-mono" style={{ fontWeight: 700, fontSize: 11 }}>
                        {st.tool}{' '}
                        {st.execution_status === 'failed' && <span className="pl-badge err">failed</span>}
                        {st.observation_status === 'invalid_request' && <span className="pl-badge err">invalid_request</span>}
                      </div>
                      <div className="pl-muted" style={{ fontSize: 11.5 }}>{st.summary}</div>
                    </div>
                  </div>
                ))}
              </div>
            ) : (
              <p className="pl-muted" style={{ fontSize: 12 }}>Click “Investigate with Agent” to run the adaptive tool workflow.</p>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
