import React, { useEffect, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import {
  LayoutDashboard, Layers, Dna, Users, Compass, ClipboardCheck,
  Network, BarChart3, LoaderCircle, X, ShieldCheck, Plus,
} from 'lucide-react';
import './style.css';
import { api, jsonPost } from './api';
import type {
  V2Workspace, ChangesResponse, ApprovalCondition, CommunityImpactResponse,
  ScenarioResult, AgentRun,
} from './types';
import { OverviewView } from './views/OverviewView';
import { DesignWorkspaceView } from './views/DesignWorkspaceView';
import { ApprovalDnaView } from './views/ApprovalDnaView';
import { CommunityImpactView } from './views/CommunityImpactView';
import { DesignAlternativesView } from './views/DesignAlternativesView';
import { CoordinationCentreView } from './views/CoordinationCentreView';
import { ProjectMemoryView } from './views/ProjectMemoryView';
import { BenchmarkView } from './views/BenchmarkView';
import { PdfEvidenceModal } from './components/PdfEvidenceModal';

interface ProjectListItem {
  id: string;
  name: string;
  active_revision_id: string;
  is_demo: number;
}

function App() {
  const [tab, setTab] = useState('overview');
  const [projects, setProjects] = useState<ProjectListItem[]>([]);
  const [activeProjectId, setActiveProjectId] = useState<string>('');
  const [workspace, setWorkspace] = useState<V2Workspace | null>(null);
  const [changes, setChanges] = useState<ChangesResponse | null>(null);
  const [conditions, setConditions] = useState<ApprovalCondition[]>([]);
  const [staleDocs, setStaleDocs] = useState<any[]>([]);
  const [impact, setImpact] = useState<CommunityImpactResponse | null>(null);
  const [scenario, setScenario] = useState<ScenarioResult | null>(null);
  const [agentRuns, setAgentRuns] = useState<AgentRun[]>([]);
  const [memory, setMemory] = useState<any>(null);
  const [regulatory, setRegulatory] = useState<any>(null);
  const [benchmark, setBenchmark] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [pdfModal, setPdfModal] = useState<{ id: string; title?: string; page: number } | null>(null);
  const [newProjOpen, setNewProjOpen] = useState(false);
  const [newProjName, setNewProjName] = useState('');
  const refreshSeqRef = useRef(0);

  async function refreshAll(targetId?: string) {
    const seq = ++refreshSeqRef.current;
    await api('/api/v2/demo/ensure', { method: 'POST' });
    const list = await api<ProjectListItem[]>('/api/v2/projects');
    if (seq !== refreshSeqRef.current) return;
    setProjects(list);
    const pid = targetId || activeProjectId || list[0]?.id;
    if (!pid) return;
    if (pid !== activeProjectId) {
      setActiveProjectId(pid);
      setScenario(null);
    }
    const [ws, chg, dna, imp, runs, mem, reg, scns, bench] = await Promise.all([
      api<V2Workspace>(`/api/v2/projects/${pid}`),
      api<ChangesResponse>(`/api/v2/projects/${pid}/changes`).catch(() => null),
      api<{ conditions: ApprovalCondition[]; stale_supporting_documents: any[] }>(`/api/v2/projects/${pid}/approval-dna`).catch(() => ({ conditions: [], stale_supporting_documents: [] })),
      api<CommunityImpactResponse>(`/api/v2/projects/${pid}/community-impact`).catch(() => null),
      api<AgentRun[]>(`/api/v2/projects/${pid}/agent/runs`).catch(() => []),
      api<any>(`/api/v2/projects/${pid}/memory`).catch(() => null),
      api<any>('/api/v2/regulatory').catch(() => null),
      api<ScenarioResult[]>(`/api/v2/projects/${pid}/scenarios`).catch(() => []),
      api<any>('/api/v2/benchmark/latest').catch(() => null),
    ]);
    if (seq !== refreshSeqRef.current) return;
    setWorkspace(ws);
    setChanges(chg);
    setConditions(dna.conditions || []);
    setStaleDocs(dna.stale_supporting_documents || []);
    setImpact(imp);
    setAgentRuns(runs);
    setMemory(mem);
    setRegulatory(reg);
    setScenario(scns.length ? scns[0] : null);
    if (bench && bench.systems) setBenchmark(bench);
  }

  useEffect(() => {
    refreshAll().catch(e => setError(e instanceof Error ? e.message : 'Unable to connect to Plotline API.'));
  }, []);

  useEffect(() => {
    if (!notice) return;
    const t = setTimeout(() => setNotice(''), 5500);
    return () => clearTimeout(t);
  }, [notice]);

  async function act(fn: () => Promise<void>) {
    setBusy(true);
    setError('');
    try {
      await fn();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Operation failed.');
    } finally {
      setBusy(false);
    }
  }

  const openFindingsCount = workspace?.findings.filter(f => !['resolved_by_engineer', 'superseded'].includes(f.verification_status)).length || 0;
  const openTasksCount = workspace?.tasks.filter(t => t.status !== 'resolved_by_engineer').length || 0;

  const navItems = [
    { id: 'overview', label: 'Project Overview', icon: LayoutDashboard },
    { id: 'workspace', label: 'Design Workspace', icon: Layers, badge: changes?.undeclared_count || undefined, alert: (changes?.undeclared_count || 0) > 0 },
    { id: 'dna', label: 'Approval DNA', icon: Dna, badge: openFindingsCount || undefined, alert: openFindingsCount > 0 },
    { id: 'impact', label: 'Community Impact', icon: Users },
    { id: 'alternatives', label: 'Design Alternatives', icon: Compass },
    { id: 'coordination', label: 'Coordination Centre', icon: ClipboardCheck, badge: openTasksCount || undefined },
    { id: 'memory', label: 'Project Memory', icon: Network },
    { id: 'benchmark', label: 'PlotBench Metrics', icon: BarChart3 },
  ];

  return (
    <div className="pl-shell">
      <aside className="pl-sidebar">
        <div className="pl-brand">
          <div className="pl-brand-mark">
            <img src="/brand/building-2.svg" alt="" width="19" height="19" style={{ filter: 'brightness(0) invert(1)' }} />
          </div>
          <div className="pl-brand-text">
            <div>Plotline</div>
            <div className="pl-brand-sub">Dubai Societal AI</div>
          </div>
        </div>

        <div className="pl-nav-group-label">Engineering Workspace</div>
        <nav aria-label="Primary navigation">
          {navItems.map(item => {
            const Icon = item.icon;
            return (
              <button
                key={item.id}
                className={`pl-nav-btn ${tab === item.id ? 'active' : ''}`}
                onClick={() => setTab(item.id)}
              >
                <Icon size={17} />
                <span className="pl-nav-label">{item.label}</span>
                {item.badge !== undefined && (
                  <span className={`pl-nav-badge ${item.alert ? 'alert' : ''}`}>{item.badge}</span>
                )}
              </button>
            );
          })}
        </nav>

        <div className="pl-sidebar-footer">
          <span className="pl-category-pill">Best Societal AI Agent</span>
          <div style={{ lineHeight: 1.45 }}>
            <ShieldCheck size={12} style={{ verticalAlign: 'middle', marginRight: 4 }} />
            Engineer remains in control. All authority replies are fictional demos.
          </div>
        </div>
      </aside>

      <div className="pl-main-wrap">
        <header className="pl-topbar">
          <div className="pl-topbar-left">
            <select
              className="pl-select"
              style={{ width: 280, padding: '5px 8px' }}
              aria-label="Select active project"
              value={activeProjectId}
              disabled={busy}
              onChange={e => void act(() => refreshAll(e.target.value))}
            >
              {projects.map(p => (
                <option key={p.id} value={p.id}>{p.name} ({p.active_revision_id})</option>
              ))}
            </select>
            <button className="pl-btn sm" disabled={busy} onClick={() => setNewProjOpen(true)}>
              <Plus size={13} /> New Project
            </button>
          </div>
          <div className="pl-topbar-right">
            {workspace && (
              <span className="pl-badge neutral">{workspace.project.is_demo ? 'Synthetic Demo Mode' : 'Custom Project'}</span>
            )}
            {workspace && (() => {
              const st = (workspace.ai_provider as { status?: string }).status || 'not_configured';
              const badge = st === 'available' || st === 'inference_succeeded'
                ? { text: 'Model-Assisted Ready', cls: 'ok' }
                : st === 'configured_unverified'
                  ? { text: 'Model Configured (Unverified)', cls: 'warn' }
                  : st === 'disabled'
                    ? { text: 'Model Assistance Disabled', cls: 'neutral' }
                    : st === 'health_check_failed' || st === 'inference_failed'
                      ? { text: 'Provider Fallback', cls: 'err' }
                      : { text: 'Deterministic Offline', cls: 'neutral' };
              return <span className={`pl-badge ${badge.cls}`}>{badge.text}</span>;
            })()}
          </div>
        </header>

        <main className="pl-content">
          {error && (
            <div className="pl-banner err" role="alert">
              <span style={{ flex: 1 }}>{error}</span>
              <button aria-label="Dismiss error" onClick={() => setError('')}><X size={15} /></button>
            </div>
          )}
          {notice && (
            <div className="pl-banner info" role="status">
              <span style={{ flex: 1 }}>{notice}</span>
              <button aria-label="Dismiss notice" onClick={() => setNotice('')}><X size={15} /></button>
            </div>
          )}

          {!workspace ? (
            <div className="pl-card" style={{ textAlign: 'center', padding: 48 }}>
              <LoaderCircle className="pl-spin" size={28} color="var(--accent)" />
              <h2 style={{ marginTop: 12 }}>Loading Plotline workspace…</h2>
              <p className="pl-muted" style={{ marginTop: 6 }}>Ensure FastAPI is running on port 8000.</p>
            </div>
          ) : (
            <>
              {tab === 'overview' && (
                <OverviewView
                  workspace={workspace}
                  impact={impact}
                  changes={changes}
                  scenario={scenario}
                  benchmark={benchmark}
                  busy={busy}
                  onNavigate={setTab}
                  onActivateRevision={revId => void act(async () => {
                    await api(`/api/v2/projects/${activeProjectId}/revisions/activate`, jsonPost({ revision_id: revId, run_agent: true }));
                    await refreshAll(activeProjectId);
                    setNotice(`Activated ${revId} — ran geometry diff, Approval DNA reassessment, and agent investigation.`);
                  })}
                  onResetDemo={() => void act(async () => {
                    await api('/api/v2/demo/reset', { method: 'POST' });
                    setScenario(null);
                    await refreshAll(activeProjectId);
                    setNotice('Fictional demo project reset to baseline REV-06.');
                  })}
                  onOpenDoc={(id, title) => setPdfModal({ id, title, page: 1 })}
                />
              )}

              {tab === 'workspace' && (
                <DesignWorkspaceView
                  workspace={workspace}
                  changes={changes}
                  agentRuns={agentRuns}
                  busy={busy}
                  onActivateRevision={revId => void act(async () => {
                    await api(`/api/v2/projects/${activeProjectId}/revisions/activate`, jsonPost({ revision_id: revId, run_agent: true }));
                    await refreshAll(activeProjectId);
                    setNotice(`Activated ${revId} and updated Approval DNA.`);
                  })}
                  onRunAgent={(goal, executionMode, provider) => void act(async () => {
                    const body: Record<string, any> = {};
                    if (goal) body.goal = goal;
                    if (executionMode) body.execution_mode = executionMode;
                    if (provider) body.provider = provider;
                    const run = await api<AgentRun>(`/api/v2/projects/${activeProjectId}/agent/investigate`, jsonPost(body));
                    await refreshAll(activeProjectId);
                    setNotice(`Agent run ${run.id} completed (${run.steps.length} step(s), stop: ${(run as any).stopping_reason}).`);
                  })}
                  onResumeAgent={runId => void act(async () => {
                    const run = await api<AgentRun>(`/api/v2/projects/${activeProjectId}/agent/runs/${runId}/resume`, jsonPost({}));
                    await refreshAll(activeProjectId);
                    setNotice(`Resumed investigation ${run.id} from ${runId} (stop: ${(run as any).stopping_reason}).`);
                  })}
                  onOpenDoc={(id, title) => setPdfModal({ id, title, page: 1 })}
                  onUploadRevision={payload => void act(async () => {
                    const out = await api<any>(`/api/v2/projects/${activeProjectId}/upload-revision`, jsonPost(payload));
                    await refreshAll(activeProjectId);
                    setNotice(
                      out.is_draft
                        ? `Saved isolated draft ${out.revision_id} (${out.lifecycle_state}); active revision unchanged.`
                        : `Uploaded revision ${out.revision_id}${out.is_baseline ? ' (established as baseline)' : ''}.`,
                    );
                  })}
                  onPromoteDraft={(revId, forceReconcile = false, extra = {}) => void act(async () => {
                    await api(`/api/v2/projects/${activeProjectId}/revisions/${revId}/promote`, jsonPost({ confirmed: true, force_reconcile: forceReconcile, ...extra }));
                    await refreshAll(activeProjectId);
                    setNotice(forceReconcile ? `Reconciled and promoted draft ${revId} to active revision.` : `Promoted draft ${revId} to active revision.`);
                  })}
                  onDiscardDraft={revId => void act(async () => {
                    await api(`/api/v2/projects/${activeProjectId}/revisions/${revId}`, { method: 'DELETE' });
                    await refreshAll(activeProjectId);
                    setNotice(`Archived draft ${revId}.`);
                  })}
                />
              )}

              {tab === 'dna' && (
                <ApprovalDnaView
                  conditions={conditions}
                  findings={workspace.findings}
                  staleDocs={staleDocs}
                  busy={busy}
                  onOpenDoc={(id, title, page = 1) => setPdfModal({ id, title, page })}
                  onUpdateCondition={(cid, patch) => void act(async () => {
                    await api(`/api/v2/projects/${activeProjectId}/conditions/${cid}`, jsonPost(patch, 'PATCH'));
                    await refreshAll(activeProjectId);
                    setNotice(`Updated condition ${cid}.`);
                  })}
                />
              )}

              {tab === 'impact' && <CommunityImpactView impact={impact} />}

              {tab === 'alternatives' && (
                <DesignAlternativesView
                  workspace={workspace}
                  scenario={scenario}
                  busy={busy}
                  onSimulate={(centerX, width) => void act(async () => {
                    const res = await api<ScenarioResult>(
                      `/api/v2/projects/${activeProjectId}/scenarios/simulate`,
                      jsonPost({ requested_center_x_m: centerX, requested_width_m: width, max_candidates: 3 }),
                    );
                    setScenario(res);
                    setNotice(`Generated ${res.alternatives.length} feasible candidate(s) (baseline unchanged).`);
                  })}
                  onNlSimulate={text => void act(async () => {
                    const res = await api<ScenarioResult>(
                      `/api/v2/projects/${activeProjectId}/scenarios/nl`,
                      jsonPost({ request_text: text }),
                    );
                    setScenario(res);
                    setNotice(`Evaluated NL request: ${res.feasible_count} feasible position(s) found.`);
                  })}
                  onApplyScenario={(sid, aid) => void act(async () => {
                    const out = await api<any>(`/api/v2/projects/${activeProjectId}/scenarios/${sid}/apply`, jsonPost({ alternative_id: aid }));
                    await refreshAll(activeProjectId);
                    setNotice(`Applied alternative as new revision ${out.new_revision_id}.`);
                  })}
                />
              )}

              {tab === 'coordination' && (
                <CoordinationCentreView
                  workspace={workspace}
                  busy={busy}
                  onSubmitResponse={(fid, preset, disc, text) => void act(async () => {
                    const res = await api<any>(
                      `/api/v2/projects/${activeProjectId}/responses`,
                      jsonPost({
                        title: `Response (${preset})`,
                        issuing_discipline: disc,
                        response_text: text || `Simulated preset ${preset}`,
                        target_finding_id: fid,
                        scenario_preset: preset,
                      }),
                    );
                    await refreshAll(activeProjectId);
                    setNotice(`Response classified as ${res.classification} → ${res.recommended_state}.`);
                  })}
                  onConfirmFinding={(fid, status, note, confirmed, resolutionType = 'evidence_backed', overrideReason) => void act(async () => {
                    await api(
                      `/api/v2/projects/${activeProjectId}/findings/${fid}/confirm`,
                      jsonPost({ status, resolution_type: resolutionType, engineer_note: note, confirmed, override_reason: overrideReason }, 'PATCH'),
                    );
                    await refreshAll(activeProjectId);
                    setNotice(`Finding updated to ${status} (${resolutionType}).`);
                  })}
                  onOpenDoc={(id, title, page = 1) => setPdfModal({ id, title, page })}
                />
              )}

              {tab === 'memory' && <ProjectMemoryView projectId={activeProjectId} memory={memory} regulatory={regulatory} />}

              {tab === 'benchmark' && (
                <BenchmarkView
                  benchmark={benchmark}
                  busy={busy}
                  onRunBenchmark={() => void act(async () => {
                    const res = await api<any>('/api/v2/benchmark/run', { method: 'POST' });
                    setBenchmark(res);
                    setNotice(`PlotBench ${res.run_id} finished: ${res.overall_passed}/${res.total_cases} passed.`);
                  })}
                />
              )}
            </>
          )}
        </main>
      </div>

      {pdfModal && (
        <PdfEvidenceModal
          docId={pdfModal.id}
          title={pdfModal.title}
          page={pdfModal.page}
          onClose={() => setPdfModal(null)}
        />
      )}

      {newProjOpen && (
        <div className="pl-modal-backdrop" onClick={e => { if (e.target === e.currentTarget) setNewProjOpen(false); }}>
          <div className="pl-modal" style={{ maxWidth: 460 }} role="dialog" aria-modal="true" aria-label="Create custom project">
            <button className="pl-modal-close" aria-label="Close modal" onClick={() => setNewProjOpen(false)}><X size={18} /></button>
            <div className="pl-eyebrow">Isolated Custom Project</div>
            <h2 style={{ fontSize: 18, marginBottom: 10 }}>Create New V2 Project</h2>
            <p className="pl-muted" style={{ fontSize: 12.5, marginBottom: 12 }}>Creates an isolated custom project without modifying the Al Safa demonstration.</p>
            <label className="pl-label">Project name</label>
            <input className="pl-input" value={newProjName} onChange={e => setNewProjName(e.target.value)} placeholder="e.g. Marina West Plot 14" />
            <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8, marginTop: 14 }}>
              <button className="pl-btn" onClick={() => setNewProjOpen(false)}>Cancel</button>
              <button
                className="pl-btn primary"
                disabled={busy || newProjName.trim().length < 2}
                onClick={() => void act(async () => {
                  const res = await api<{ id: string }>('/api/v2/projects/custom', jsonPost({ name: newProjName.trim() }));
                  setNewProjOpen(false);
                  setNewProjName('');
                  setTab('overview');
                  await refreshAll(res.id);
                  setNotice(`Created isolated project ${res.id}.`);
                })}
              >
                Create Project
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

createRoot(document.getElementById('root')!).render(
  <React.StrictMode><App /></React.StrictMode>,
);
