import { RotateCcw, ArrowRight, ShieldAlert, FileText, Play, AlertTriangle } from 'lucide-react';
import type { V2Workspace, CommunityImpactResponse, ChangesResponse, ScenarioResult } from '../types';
import { statusLabel, statusTone } from '../api';

interface Props {
  workspace: V2Workspace;
  impact: CommunityImpactResponse | null;
  changes: ChangesResponse | null;
  scenario: ScenarioResult | null;
  benchmark: any;
  busy: boolean;
  onNavigate: (tab: string) => void;
  onActivateRevision: (revId: string) => void;
  onResetDemo: () => void;
  onOpenDoc: (docId: string, title?: string) => void;
}

export function OverviewView({
  workspace, impact, changes, scenario, benchmark, busy, onNavigate, onActivateRevision, onResetDemo, onOpenDoc,
}: Props) {
  const openFindings = workspace.findings.filter(f => !['resolved_by_engineer', 'superseded'].includes(f.verification_status));
  const reopenedFindings = workspace.findings.filter(f => f.verification_status === 'reopened');
  const openTasks = workspace.tasks.filter(t => t.status !== 'resolved_by_engineer');
  const activeRev = workspace.active_revision;
  const isDemo = Boolean(workspace.project.is_demo);

  // Derived honestly from REAL live state (no hardcoded `true` indicators!)
  const altReady = Boolean(
    activeRev &&
    scenario &&
    scenario.base_revision_id === activeRev.id &&
    scenario.feasible_count > 0 &&
    scenario.alternatives.some(a => a.feasible),
  );
  const benchPassed = Boolean(
    benchmark &&
    benchmark.total_cases > 0 &&
    benchmark.overall_passed === benchmark.total_cases,
  );
  const benchHasRun = Boolean(benchmark && benchmark.total_cases > 0);
  const impactFlagged = Boolean(
    impact &&
    impact.domains.some(d => d.status === 'confirmed_geometric_inconsistency' || d.status === 'potential_impact_review_required'),
  );
  const missingData = Boolean(
    impact &&
    impact.domains.some(d => d.status === 'insufficient_evidence' || d.status === 'partially_assessed' || d.status === 'invalid_geometry'),
  );

  return (
    <div>
      <div className="pl-page-header">
        <div>
          <div className="pl-eyebrow">
            Best Societal AI Agent · {isDemo ? 'Synthetic Demonstration' : 'Custom Project'}
          </div>
          <h1>{workspace.project.name}</h1>
          <p>{workspace.project.description || 'Evidence-backed engineering memory and societal impact review workspace.'}</p>
        </div>
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          {isDemo && (
            <button className="pl-btn" disabled={busy} onClick={onResetDemo}><RotateCcw size={14} /> Reset Demo</button>
          )}
          <button className="pl-btn primary" disabled={busy} onClick={() => onNavigate('workspace')}>
            Open Design Workspace <ArrowRight size={14} />
          </button>
        </div>
      </div>

      {/* Dynamic evidence-backed executive summary */}
      {!activeRev && (
        <div className="pl-banner info" style={{ marginBottom: 16 }}>
          <AlertTriangle size={16} />
          <span>
            <strong>Project setup required:</strong> No baseline revision has been uploaded yet. Open <strong>Design Workspace</strong> to load the starter template or upload validated site geometry.
          </span>
        </div>
      )}

      {changes?.has_undeclared_changes && activeRev && (
        <div className="pl-banner warn" style={{ marginBottom: 16 }}>
          <AlertTriangle size={16} />
          <span>
            <strong>Undeclared change detected in {activeRev.revision_code}:</strong> {changes.undeclared_count} geometric modification(s) are not disclosed in the stated revision note (“{changes.stated_revision_note}”). {openFindings.length} approval finding(s) currently require attention.
          </span>
        </div>
      )}

      {missingData && (
        <div className="pl-banner warn" style={{ marginBottom: 16 }}>
          <AlertTriangle size={16} />
          <span>
            <strong>Incomplete evidence:</strong> One or more engineering domains have missing or invalid geometry and cannot be declared clear.
          </span>
        </div>
      )}

      {/* Demo Workflow Rail (derived indicators only!) */}
      <div className="pl-card" style={{ marginBottom: 16 }}>
        <div className="pl-card-head">
          <div>
            <h2>{isDemo ? 'Competition Demonstration Flow (Live Computed)' : 'Project Review Status (Live Computed)'}</h2>
            <p className="pl-muted" style={{ fontSize: 12 }}>Every badge reflects actual backend state — no indicators are hardcoded.</p>
          </div>
          {isDemo && (
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
              <button className="pl-btn sm" disabled={busy} onClick={() => onActivateRevision('REV-06')}>1. Baseline REV-06</button>
              <button className="pl-btn sm primary" disabled={busy} onClick={() => onActivateRevision('REV-07')}><Play size={12} /> 2. Load Undeclared REV-07</button>
              <button className="pl-btn sm" disabled={busy} onClick={() => onNavigate('alternatives')}>3. Find Alternative</button>
              <button className="pl-btn sm" disabled={busy} onClick={() => onNavigate('coordination')}>4. Authority Replies</button>
              <button className="pl-btn sm danger" disabled={busy} onClick={() => onActivateRevision('REV-08B')}>5. Regression REV-08B</button>
            </div>
          )}
        </div>
        <div className="pl-step-rail">
          {[
            ['Baseline Available', workspace.revisions.some(r => r.is_baseline === 1)],
            ['Undeclared Change', (changes?.undeclared_count || 0) > 0],
            ['Findings Open', openFindings.length > 0],
            ['Community Impact Flagged', impactFlagged],
            [altReady ? 'Alternative Ready' : 'Alternative Not Run', altReady],
            ['Tasks Active', openTasks.length > 0],
            [benchHasRun ? (benchPassed ? `PlotBench ${benchmark.overall_passed}/${benchmark.total_cases}` : `PlotBench ${benchmark.overall_passed}/${benchmark.total_cases} Failed`) : 'PlotBench Not Run', benchPassed],
          ].map(([label, done], i) => (
            <span key={i} className={`pl-step-chip ${done ? 'done' : ''}`}>{i + 1}. {String(label)}</span>
          ))}
        </div>
      </div>

      {/* KPI Row */}
      <div className="pl-grid pl-grid-4" style={{ marginBottom: 16 }}>
        <div className="pl-kpi">
          <div className="pl-kpi-label">Active Revision</div>
          <div className="pl-kpi-val">{activeRev ? activeRev.revision_code : 'SETUP'}</div>
          <div className="pl-kpi-sub">{workspace.documents.length} connected document(s)</div>
        </div>
        <div className="pl-kpi">
          <div className="pl-kpi-label">Undeclared Changes</div>
          <div className="pl-kpi-val" style={{ color: (changes?.undeclared_count || 0) > 0 ? 'var(--purple)' : 'var(--green)' }}>
            {changes?.undeclared_count ?? 0}
          </div>
          <div className="pl-kpi-sub">{changes?.total_changes ?? 0} total geometric delta(s) vs baseline</div>
        </div>
        <div className="pl-kpi">
          <div className="pl-kpi-label">Open Findings</div>
          <div className="pl-kpi-val" style={{ color: openFindings.length > 0 ? 'var(--red)' : 'var(--green)' }}>
            {openFindings.length}
          </div>
          <div className="pl-kpi-sub">{reopenedFindings.length} reopened · {openTasks.length} coordination task(s)</div>
        </div>
        <div className="pl-kpi">
          <div className="pl-kpi-label">Disruption Proxy</div>
          <div className="pl-kpi-val">{impact && impact.transparent_comparison_index.value !== null ? impact.transparent_comparison_index.value.toFixed(2) : 'N/A'}</div>
          <div className="pl-kpi-sub">0 = none · 1 = high (N/A = missing data)</div>
        </div>
      </div>

      <div className="pl-grid pl-grid-2">
        <div className="pl-card">
          <div className="pl-card-head">
            <h3>Public Infrastructure & Community Safeguards</h3>
            <button className="pl-btn sm" onClick={() => onNavigate('impact')}>View details</button>
          </div>
          {impact?.domains.map(d => (
            <div key={d.domain} style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '8px 0', borderBottom: '1px solid var(--border)', gap: 10 }}>
              <div>
                <div style={{ fontWeight: 600, fontSize: 12.5 }}>{d.title}</div>
                <div className="pl-muted" style={{ fontSize: 11.5 }}>{d.summary}</div>
              </div>
              <span className={`pl-badge ${statusTone(d.status)}`}>{statusLabel(d.status)}</span>
            </div>
          ))}
        </div>

        <div className="pl-card">
          <div className="pl-card-head">
            <h3>Recent Audit & Reassessment Activity</h3>
            <button className="pl-btn sm" onClick={() => onNavigate('memory')}>Project memory</button>
          </div>
          {workspace.events.slice(0, 7).map(ev => (
            <div className="pl-timeline-item" key={ev.id}>
              <span className="pl-timeline-dot" style={{ background: ev.event_type.includes('reopen') ? 'var(--red)' : 'var(--accent)' }} />
              <div style={{ minWidth: 0 }}>
                <div style={{ fontWeight: 600, fontSize: 12 }}>{ev.detail}</div>
                <div className="pl-muted" style={{ fontSize: 11 }}>{ev.event_type} · {ev.actor} · {new Date(ev.created_at).toLocaleTimeString()}</div>
              </div>
            </div>
          ))}
          {!workspace.events.length && <p className="pl-muted">No activity recorded yet.</p>}
        </div>
      </div>

      {workspace.documents.length > 0 && (
        <div className="pl-card" style={{ marginTop: 16 }}>
          <div className="pl-card-head">
            <h3>Connected Project Documents ({workspace.documents.length})</h3>
            {isDemo && <span className="pl-badge warn">All authority documents are fictional demos</span>}
          </div>
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            {workspace.documents.slice(0, 10).map(doc => (
              <button key={doc.id} className="pl-btn sm" onClick={() => onOpenDoc(doc.id, doc.title)}>
                <FileText size={13} /> {doc.drawing_id || doc.id} ({doc.revision_label})
              </button>
            ))}
          </div>
        </div>
      )}

      <div className="pl-disclaimer">
        <ShieldAlert size={13} style={{ verticalAlign: 'middle', marginRight: 6 }} />
        <strong>Tagline:</strong> Every building has a memory. Every design decision has a public consequence. · AI Mode: <strong>{workspace.ai_provider.inference_mode}</strong> ({workspace.ai_provider.provider}).
      </div>
    </div>
  );
}
