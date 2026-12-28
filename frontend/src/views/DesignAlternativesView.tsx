import { useState } from 'react';
import { Sparkles, CheckCircle2, XCircle, ArrowRight } from 'lucide-react';
import type { V2Workspace, ScenarioResult, DesignAlternative } from '../types';
import { SiteCanvas } from '../components/SiteCanvas';

interface Props {
  workspace: V2Workspace;
  scenario: ScenarioResult | null;
  busy: boolean;
  onSimulate: (centerX: number, width: number) => void;
  onNlSimulate: (text: string) => void;
  onApplyScenario: (scenarioId: string, altId: string) => void;
}

export function DesignAlternativesView({ workspace, scenario, busy, onSimulate, onNlSimulate, onApplyScenario }: Props) {
  const activeDv = workspace.active_revision?.site_geometry?.driveway;
  const [reqX, setReqX] = useState<number>(activeDv?.center_x_m ?? 17);
  const [widthM, setWidthM] = useState<number>(activeDv?.width_m ?? 6);
  const [nlText, setNlText] = useState('Find an entrance location that preserves the accessible pedestrian route.');
  const [previewAlt, setPreviewAlt] = useState<DesignAlternative | null>(null);

  if (!workspace.active_revision) {
    return (
      <div className="pl-card">
        <h2>Project Setup Required</h2>
        <p className="pl-muted" style={{ marginTop: 8 }}>Upload valid baseline site geometry in Design Workspace before simulating driveway alternatives.</p>
      </div>
    );
  }

  const selected = previewAlt || scenario?.alternatives?.[0] || null;

  return (
    <div>
      <div className="pl-page-header">
        <div>
          <div className="pl-eyebrow">Reverse Design · Isolated Scenario Simulator</div>
          <h1>Design Alternatives & Trade-Offs</h1>
          <p>Hard constraints are enforced before ranking. Testing alternatives never alters baseline evidence until you explicitly click “Apply”.</p>
        </div>
      </div>

      {/* Controls */}
      <div className="pl-card" style={{ marginBottom: 16 }}>
        <div className="pl-grid pl-grid-2">
          <div>
            <label className="pl-label">Natural language modification request</label>
            <div style={{ display: 'flex', gap: 8 }}>
              <input className="pl-input" value={nlText} onChange={e => setNlText(e.target.value)} placeholder="e.g. Move the driveway six metres east" />
              <button className="pl-btn primary" disabled={busy || !nlText.trim()} onClick={() => onNlSimulate(nlText)}>
                <Sparkles size={14} /> Run
              </button>
            </div>
            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginTop: 8 }}>
              {[
                'Find an entrance location that preserves the accessible pedestrian route',
                'Move the driveway six metres east',
                'Minimise interference with public infrastructure',
              ].map((q, i) => (
                <button key={i} className="pl-btn sm" onClick={() => setNlText(q)}>{q.slice(0, 34)}…</button>
              ))}
            </div>
          </div>

          <div>
            <div className="pl-grid pl-grid-2" style={{ gap: 10 }}>
              <div>
                <label className="pl-label">Requested centre X (m): {reqX.toFixed(1)}</label>
                <input type="range" min={4} max={56} step={0.5} value={reqX} onChange={e => setReqX(Number(e.target.value))} style={{ width: '100%' }} />
              </div>
              <div>
                <label className="pl-label">Driveway width (m): {widthM.toFixed(1)}</label>
                <input type="range" min={4.5} max={8.5} step={0.5} value={widthM} onChange={e => setWidthM(Number(e.target.value))} style={{ width: '100%' }} />
              </div>
            </div>
            <div style={{ marginTop: 10, display: 'flex', gap: 8 }}>
              <button className="pl-btn primary" disabled={busy} onClick={() => onSimulate(reqX, widthM)}>
                Generate 3 Feasible Candidates
              </button>
              <button className="pl-btn" onClick={() => { setReqX(9); setWidthM(6); setPreviewAlt(null); }}>Restore Baseline (9m)</button>
            </div>
          </div>
        </div>
      </div>

      <div className="pl-grid" style={{ gridTemplateColumns: 'minmax(0, 1.55fr) minmax(320px, 1fr)', alignItems: 'start' }}>
        <SiteCanvas
          siteGeometry={workspace.active_revision.site_geometry}
          draggable
          onDrivewayCenterChange={x => setReqX(x)}
          candidateDriveway={selected ? { center_x_m: selected.driveway_center_x_m, width_m: selected.driveway_width_m, label: selected.label, feasible: selected.feasible } : undefined}
        />

        <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
          <div className="pl-card">
            <div className="pl-card-head">
              <h3>Ranked Candidates {scenario ? `(${scenario.feasible_count} feasible of ${scenario.total_positions_evaluated})` : ''}</h3>
              {scenario && <span className="pl-badge neutral">Isolated scenario</span>}
            </div>
            {scenario?.explanation && <div className="pl-banner warn">{scenario.explanation}</div>}
            {scenario?.alternatives.map((alt, i) => (
              <div
                key={alt.id}
                onClick={() => setPreviewAlt(alt)}
                style={{
                  padding: 12, borderRadius: 6, marginBottom: 8, cursor: 'pointer',
                  border: selected?.id === alt.id ? '2px solid var(--accent)' : '1px solid var(--border)',
                  background: selected?.id === alt.id ? 'var(--accent-soft)' : 'var(--surface)',
                }}
              >
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 4 }}>
                  <strong style={{ fontSize: 13 }}>#{i + 1} · {alt.label}</strong>
                  <span className={`pl-badge ${alt.feasible ? 'ok' : 'err'}`}>
                    {alt.feasible ? <CheckCircle2 size={11} /> : <XCircle size={11} />}
                    {alt.feasible ? `J=${alt.objective_score?.toFixed(3)}` : 'INFEASIBLE'}
                  </span>
                </div>
                <p className="pl-muted" style={{ fontSize: 11.5 }}>{alt.ranking_reason}</p>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: 8 }}>
                  <span className="pl-muted" style={{ fontSize: 11 }}>{alt.affected_document_ids.length} doc review(s) · {alt.affected_decision_ids.length} decision(s)</span>
                  {alt.feasible && (
                    <button
                      className="pl-btn sm primary"
                      disabled={busy || scenario.applied}
                      onClick={e => { e.stopPropagation(); onApplyScenario(scenario.id, alt.id); }}
                    >
                      {scenario.applied ? 'Applied' : <>Apply as Revision <ArrowRight size={12} /></>}
                    </button>
                  )}
                </div>
              </div>
            ))}
            {!scenario && <p className="pl-muted" style={{ fontSize: 12.5 }}>Run the natural language prompt or click “Generate 3 Feasible Candidates” to evaluate valid frontage positions.</p>}
            {scenario && scenario.feasible_count === 0 && (scenario.provisional_alternatives || []).length > 0 && (
              <div style={{ marginTop: 12, borderTop: '1px solid var(--border)', paddingTop: 10 }}>
                <div style={{ fontSize: 12, fontWeight: 700, marginBottom: 6 }}>
                  Provisional Non-Worsening Options (NOT Verified Feasible)
                </div>
                <p className="pl-muted" style={{ fontSize: 11.5, marginBottom: 8 }}>
                  Driveway relocation alone cannot resolve pre-existing or unverified accessibility deficiencies.
                  These options are displayed separately for manual engineering review and cannot be applied as verified alternatives.
                </p>
                {(scenario.provisional_alternatives || []).map((alt) => (
                  <div
                    key={alt.id}
                    onClick={() => setPreviewAlt(alt)}
                    style={{
                      padding: 10, borderRadius: 6, marginBottom: 6, cursor: 'pointer',
                      border: selected?.id === alt.id ? '2px solid var(--amber)' : '1px solid var(--border)',
                      background: 'var(--surface-alt)',
                    }}
                  >
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 3 }}>
                      <strong style={{ fontSize: 12.5 }}>{alt.label}</strong>
                      <span className="pl-badge warn">{alt.candidate_status || 'provisional_incomplete_evidence'}</span>
                    </div>
                    <p className="pl-muted" style={{ fontSize: 11 }}>{alt.ranking_reason}</p>
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className="pl-disclaimer" style={{ marginTop: 0 }}>
            All generated alternatives are <strong>preliminary engineering scenarios subject to professional review</strong>.
          </div>
        </div>
      </div>
    </div>
  );
}
