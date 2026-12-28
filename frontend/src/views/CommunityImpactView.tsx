import { Footprints, Accessibility, Droplets, Flame, Leaf, AlertTriangle } from 'lucide-react';
import type { CommunityImpactResponse } from '../types';
import { statusLabel, statusTone } from '../api';

const DOMAIN_ICONS: Record<string, any> = {
  pedestrian_connectivity: Footprints,
  accessibility: Accessibility,
  public_utilities: Droplets,
  emergency_access: Flame,
  sustainability_rework: Leaf,
};

export function CommunityImpactView({ impact }: { impact: CommunityImpactResponse | null }) {
  if (!impact) return <div className="pl-card"><p className="pl-muted">Loading community impact analysis…</p></div>;
  const idx = impact.transparent_comparison_index;

  return (
    <div>
      <div className="pl-page-header">
        <div>
          <div className="pl-eyebrow">Best Societal AI Agent · Five Public-Interest Domains</div>
          <h1>Community Impact Dashboard</h1>
          <p>Deterministic 2D geometric and route-continuity assessment for revision <strong>{impact.revision_id}</strong>. All proxies are derived strictly from supplied geometry.</p>
        </div>
        <div className="pl-kpi" style={{ minWidth: 210 }}>
          <div className="pl-kpi-label">Disruption Index (Proxy)</div>
          <div className="pl-kpi-val">{idx.value !== null && idx.value !== undefined ? idx.value.toFixed(3) : 'N/A'}</div>
          <div className="pl-kpi-sub">{idx.value !== null && idx.value !== undefined ? 'Exposed deterministic weights' : 'Insufficient evidence'}</div>
        </div>
      </div>

      <div className="pl-grid pl-grid-2" style={{ marginBottom: 16 }}>
        {impact.domains.map(d => {
          const Icon = DOMAIN_ICONS[d.domain] || Leaf;
          return (
            <div className="pl-card" key={d.domain}>
              <div className="pl-card-head">
                <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                  <Icon size={18} color="var(--accent)" />
                  <h3>{d.title}</h3>
                </div>
                <span className={`pl-badge ${statusTone(d.status)}`}>{statusLabel(d.status)}</span>
              </div>
              <p style={{ fontSize: 12.5, marginBottom: 10 }}>{d.summary}</p>
              <div style={{ background: 'var(--surface-alt)', border: '1px solid var(--border)', borderRadius: 6, padding: 10, marginBottom: 8 }}>
                {Object.entries(d.metrics).map(([k, v]) => (
                  <div key={k} style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12, padding: '2px 0' }}>
                    <span className="pl-muted">{k.replace(/_/g, ' ')}</span>
                    <span className="pl-mono" style={{ fontWeight: 700 }}>{v === null || v === undefined ? 'Unknown (unavailable)' : String(v)}</span>
                  </div>
                ))}
              </div>
              {d.evidence_limitations.map((lim, i) => (
                <div key={i} className="pl-muted" style={{ fontSize: 11.5 }}>• {lim}</div>
              ))}
              <div className="pl-muted" style={{ fontSize: 10.5, marginTop: 6, fontStyle: 'italic' }}>{d.disclaimer}</div>
            </div>
          );
        })}

        {/* Missing Evidence & Transparent Weights */}
        <div className="pl-card">
          <div className="pl-card-head">
            <h3><AlertTriangle size={15} style={{ verticalAlign: 'middle', marginRight: 6, color: 'var(--amber)' }} />Missing Evidence & Weights</h3>
          </div>
          <p className="pl-muted" style={{ fontSize: 12, marginBottom: 8 }}>Items requiring subsurface or field investigation before final engineering sign-off:</p>
          <ul style={{ margin: '0 0 14px 18px', padding: 0, fontSize: 12.5 }}>
            {impact.missing_evidence.map((m, i) => <li key={i} style={{ marginBottom: 4 }}>{m}</li>)}
          </ul>
          <h4 style={{ fontSize: 12, fontWeight: 700, marginBottom: 6 }}>Transparent Index Weights (NOT an AI Score)</h4>
          {Object.entries(idx.weights).map(([k, w]) => (
            <div key={k} style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12, padding: '3px 0', borderBottom: '1px solid var(--border)' }}>
              <span>{k.replace(/_/g, ' ')}</span>
              <span className="pl-mono">w={w} · penalty={idx.component_penalties[k]}</span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
