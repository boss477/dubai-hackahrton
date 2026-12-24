import React, { useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { ArrowDownToLine, ArrowRight, ArrowUpRight, Check, ChevronDown, CircleCheck, Clock3, FileText, Files, Flag, Layers3, LoaderCircle, Plus, RotateCcw, ScanLine, ShieldCheck, Upload, X } from 'lucide-react';
import './style.css';
import { DifferenceViewer } from './DifferenceViewer';

type Document = { id: string; name: string; role: string; page_count: number; has_text: boolean };
type Finding = { id: string; title: string; detail: string; owner: string; document_id: string; page: number; quote: string; status: string; note: string; reply_id: string | null; baseline_id: string; revised_id: string; baseline_page: number; revised_page: number };
type Project = { id: string; name: string; location: string; demo: number; documents: Document[]; findings: Finding[]; analysis: { change?: string; warnings?: string[]; reviewed_at?: string }; events: { id: string; action: string; detail: string; created_at: string }[] };
type Summary = Pick<Project, 'id' | 'name'>;
const roles: Record<string, string> = { baseline: 'Baseline plan', revised: 'Revised plan', road: 'Road drawing', utility: 'Utility letter', supporting: 'Supporting document', reply: 'Review reply' };
const fileURL = (id: string, page = 1) => `/api/documents/${id}/file#page=${page}&toolbar=0&navpanes=0&view=FitH`;
async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`/api${path}`, init);
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(typeof body.detail === 'string' ? body.detail : `Request failed (${response.status}). Check your inputs and try again.`);
  }
  return response.json();
}
const json = (data: unknown, method = 'POST') => ({ method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data) });

function App() {
  const [projects, setProjects] = useState<Summary[]>([]);
  const [project, setProject] = useState<Project | null>(null);
  const [tab, setTab] = useState('Review workspace');
  const [modal, setModal] = useState<'upload' | 'new' | 'decision' | null>(null);
  const [evidence, setEvidence] = useState<{ id: string; page: number } | null>(null);
  const [selected, setSelected] = useState<Finding | null>(null);
  const [filter, setFilter] = useState('all');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [uploadRole, setUploadRole] = useState('supporting');
  const [file, setFile] = useState<File | null>(null);
  const [name, setName] = useState('');
  const [note, setNote] = useState('');
  const [reply, setReply] = useState('');
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [confirmed, setConfirmed] = useState(false);

  async function refresh(id?: string) {
    const list = await api<Summary[]>('/projects');
    setProjects(list);
    const target = id || project?.id || list[0]?.id;
    if (target) setProject(await api<Project>(`/projects/${target}`));
  }
  useEffect(() => { refresh().catch(e => setError(e.message)); }, []);
  useEffect(() => {
    if (!notice) return;
    const timer = setTimeout(() => setNotice(''), 6000);
    return () => clearTimeout(timer);
  }, [notice]);
  useEffect(() => {
    const close = (event: KeyboardEvent) => { if (event.key === 'Escape' && !busy) { setModal(null); setEvidence(null); } };
    window.addEventListener('keydown', close);
    return () => window.removeEventListener('keydown', close);
  }, [busy]);
  async function act(work: () => Promise<void>) {
    setBusy(true); setError('');
    try { await work(); } catch (e) { setError(e instanceof Error ? e.message : 'Something went wrong.'); }
    finally { setBusy(false); }
  }
  function openDecision(finding: Finding) {
    setSelected(finding); setNote(''); setReply(''); setConfirmed(false); setModal('decision');
  }
  const open = project?.findings.filter(f => f.status === 'open').length || 0;
  const resolved = project?.findings.filter(f => f.status === 'resolved').length || 0;
  const baseline = project?.documents.find(d => d.role === 'baseline');
  const revised = project?.documents.find(d => d.role === 'revised');
  const replies = project?.documents.filter(d => d.role === 'reply') || [];
  const shown = project?.findings.filter(f => filter === 'all' || f.status === filter) || [];

  return <div className="app-shell">
    <aside className="sidebar">
      <a className="brand" href="/" aria-label="Plotline home"><span className="brand-icon"><Layers3 size={23}/></span>plotline<span className="brand-dot">.</span></a>
      <div className="workspace-label">YOUR WORKSPACE <span>01</span></div>
      <nav aria-label="Workspace">{[['Review workspace', ScanLine], ['Documents', Files], ['Activity log', Clock3]].map(([label, Icon]) => <button key={String(label)} className={`nav-item ${tab === label ? 'active' : ''}`} onClick={() => setTab(String(label))}><Icon size={18}/>{String(label)}{label === 'Documents' && <span>{project?.documents.length || 0}</span>}</button>)}</nav>
      <div className="sidebar-card"><ShieldCheck size={24}/><strong>Engineer in control.</strong><p>Evidence to support your review. Every finding needs a human decision.</p><span>PRE-SUBMISSION REVIEW <ArrowUpRight size={12}/></span></div>
      <div className="sidebar-bottom"><div className="avatar">PE</div><div><strong>Project engineer</strong><small>Local workspace</small></div><span className="online-dot"/></div>
    </aside>
    <div className="main-shell">
      <header className="topbar"><div className="breadcrumb">Projects <span>/</span><select aria-label="Select project" value={project?.id || ''} disabled={busy} onChange={e => void act(async () => { await refresh(e.target.value); setEvidence(null); setFilter('all'); })}>{projects.map(p => <option value={p.id} key={p.id}>{p.name}</option>)}</select><ChevronDown size={13}/></div><div className="top-actions"><span className="local-badge"><span/>Local prototype</span><button className="button small" disabled={busy} onClick={() => { setName(''); setModal('new'); }}><Plus size={15}/>New project</button></div></header>
      <main>
        {error && <div role="alert" className="alert error">{error}<button aria-label="Dismiss error" onClick={() => setError('')}><X size={16}/></button></div>}
        {notice && <div role="status" className="alert success">{notice}<button aria-label="Dismiss notification" onClick={() => setNotice('')}><X size={16}/></button></div>}
        {!project ? <div className="empty"><LoaderCircle className="spin"/><h2>Opening your workspace</h2><p>Start the API on port 8000 if this takes longer than a moment.</p><button className="button" onClick={() => void act(() => refresh())}>Retry connection</button></div> : <>
          <div className="page-heading"><div><div className="eyebrow">DESIGN CHANGE REVIEW {project.demo ? <span>FICTIONAL DEMO</span> : null}</div><h1>{project.name}</h1><p>{project.location} <span className="dot-sep">·</span> Document coordination before submission</p></div><button className="button primary" disabled={busy} onClick={() => { setFile(null); setUploadRole(!baseline ? 'baseline' : !revised ? 'revised' : 'supporting'); setModal('upload'); }}><Upload size={16}/>Add documents</button></div>
          <div className="metrics"><div><span className="metric-icon"><Files size={20}/></span><div><strong>{String(project.documents.length).padStart(2, '0')}</strong><p>Documents in review</p></div></div><div><span className="metric-icon amber"><Flag size={20}/></span><div><strong>{String(open).padStart(2, '0')}</strong><p>Open review items</p></div><span className="metric-hint">{open ? 'Needs attention' : 'No open items'}</span></div><div><span className="metric-icon green"><CircleCheck size={20}/></span><div><strong>{String(resolved).padStart(2, '0')}</strong><p>Engineer-confirmed items</p></div></div></div>
          {tab === 'Review workspace' && <>
            <section className="comparison panel"><div className="section-heading"><div><div className="eyebrow">01 / UNDERSTAND THE CHANGE</div><h2>One change. See the full picture.</h2></div><button className="button" disabled={busy || !baseline || !revised} onClick={() => void act(async () => { await api(`/projects/${project.id}/review`, { method: 'POST' }); await refresh(); setNotice('Text review complete. Check the evidence and limitations below.'); })}>{busy ? <LoaderCircle className="spin" size={15}/> : <ScanLine size={15}/>}Run text review</button></div>
              <div className="plan-grid">{[[baseline, 'BASELINE', 'Earlier submission'], [revised, 'REVISED', 'Updated design']].map(([document, label, subtitle], index) => { const d = document as Document | undefined; return <div className="plan" key={index}><div className="plan-heading"><span className={`version-label ${index ? 'new' : ''}`}>{String(label)}</span><span>{String(subtitle)}</span>{d && <button aria-label={`Open ${label} PDF`} onClick={() => setEvidence({ id: d.id, page: 1 })}><ArrowUpRight size={16}/></button>}</div>{d ? <button className="plan-preview" aria-label={`Inspect ${label} plan`} onClick={() => setEvidence({ id: d.id, page: 1 })}><img alt={`${label} plan, page 1`} src={`/api/documents/${d.id}/pages/1`}/></button> : <button className="plan-empty" onClick={() => { setUploadRole(index ? 'revised' : 'baseline'); setFile(null); setModal('upload'); }}><Plus size={24}/>Upload {String(label).toLowerCase()} plan</button>}<div className="plan-caption"><FileText size={13}/><span>{d?.name || 'No plan uploaded'}</span><small>{d ? `${d.page_count} page${d.page_count > 1 ? 's' : ''}` : 'PDF'}</small></div></div>; })}</div>
              {baseline && revised && <DifferenceViewer key={project.id} projectId={project.id} pages={Math.min(baseline.page_count, revised.page_count)}/> }
              <div className="change-strip"><span><ArrowRight size={16}/><strong>{project.analysis.change || 'Add two plans to begin comparison'}</strong></span><small>Text rules · visual geometry not evaluated</small></div>
            </section>
            <section className="findings-section"><div className="section-heading"><div><div className="eyebrow">02 / FOLLOW THE EVIDENCE</div><h2>Your review checklist <span className="count">{project.findings.length}</span></h2></div><a className="text-button" href={`/api/projects/${project.id}/export`} download><ArrowDownToLine size={15}/>Export review</a></div>
              <div className="checklist-tools"><div className="tabs" aria-label="Filter findings">{[['all', 'All items', project.findings.length], ['open', 'Open', open], ['resolved', 'Resolved', resolved]].map(([value, label, total]) => <button key={value} className={filter === value ? 'selected' : ''} onClick={() => setFilter(String(value))}>{label}<span>{total}</span></button>)}</div><span className="muted">Nothing is cleared automatically</span></div>
              <div className="findings">{shown.map((finding, i) => { const doc = project.documents.find(d => d.id === finding.document_id); return <article className={`finding panel ${finding.status}`} key={finding.id}><div className="finding-number">{String(i + 1).padStart(2, '0')}</div><div className="finding-body"><div className="finding-top"><span className={`status ${finding.status}`}>{finding.status === 'open' ? <Flag size={11}/> : <Check size={12}/>}{finding.status === 'open' ? 'REVIEW REQUIRED' : 'ENGINEER CONFIRMED'}</span><span className="owner">{finding.owner}</span></div><h3>{finding.title}</h3><p>{finding.detail}</p><div className="evidence-quote">“{finding.quote}”</div><div><button className="text-button" disabled={busy} onClick={() => void act(async () => {
                    const draft = await api<{question: string}>(`/projects/${project.id}/findings/${finding.id}/question`, {method: 'POST'});
                    setDrafts(previous => ({...previous, [finding.id]: draft.question}));
                  })}>Draft a review question</button>
                  {drafts[finding.id] && <p className="evidence-quote"><strong>AI draft for engineer review</strong> · {drafts[finding.id]}</p>}
                  </div><div className="finding-footer"><button className="source-link" onClick={() => setEvidence({ id: finding.document_id, page: finding.page })}><FileText size={14}/>{doc?.name} <span>p. {finding.page}</span><ArrowUpRight size={13}/></button><button className="review-button" disabled={busy} onClick={() => openDecision(finding)}>{finding.status === 'open' ? 'Review & resolve' : 'View / reopen'}<ArrowRight size={14}/></button></div>{finding.status === 'resolved' && <div className="resolution"><CircleCheck size={14}/><span>{finding.note}</span>{finding.reply_id && <button className="text-button" onClick={() => setEvidence({ id: finding.reply_id!, page: 1 })}>View reply</button>}</div>}</div></article>; })}{!shown.length && <div className="empty panel"><ScanLine size={30}/><h3>{project.analysis.reviewed_at ? 'No items in this view' : 'Your first review starts with two plans'}</h3><p>{project.analysis.reviewed_at ? 'A rule-based review cannot establish that a submission is complete or approved.' : 'Add baseline and revised plans, then supporting drawings and letters.'}</p></div>}</div>
            </section>
            {project.demo && <div className="demo-strip"><div><span className="eyebrow">TRY THE DEMO</span><strong>A reply arrives from the roads team.</strong><p>Add a fictional reply, then confirm only the road finding. The utility item stays open.</p></div><button className="button" disabled={busy} onClick={() => void act(async () => { if (replies.some(d => d.name === 'Simulated roads reply.pdf')) { setTab('Documents'); setNotice('The simulated reply is already in your documents.'); return; } await api(`/projects/${project.id}/sample-reply`, { method: 'POST' }); await refresh(); setNotice('Sample reply added. Open the road finding to review and confirm it.'); })}><Plus size={15}/>Add sample reply</button></div>}
          </>}
          {tab === 'Documents' && <section className="panel document-panel"><div className="section-heading"><div><div className="eyebrow">PROJECT EVIDENCE</div><h2>Document register</h2></div><span className="muted">PDF · up to 20 MB / 200 pages each</span></div>{revised && <button className="button" disabled={busy} onClick={() => void act(async () => {
              const next = await api<{id: string}>(`/projects/${project.id}/next-revision`, {method: 'POST'});
              await refresh(next.id);
              setTab('Review workspace');
              setNotice('Previous revised plan copied as baseline. Upload the new revision to compare.');
            })}>Start next revision</button>}<div className="document-table"><div className="document-row table-head"><span>DOCUMENT</span><span>ROLE</span><span>PAGES</span><span>TEXT</span><span/></div>{project.documents.map(d => <div className="document-row" key={d.id}><span><FileText size={18}/>{d.name}</span><span className="role-tag">{roles[d.role]}</span><span>{d.page_count}</span><span className={d.has_text ? 'text-ready' : 'text-warning'}>{d.has_text ? 'Extracted' : 'Review / OCR needed'}</span><button className="text-button" onClick={() => setEvidence({ id: d.id, page: 1 })}>Open<ArrowUpRight size={14}/></button></div>)}</div>{!project.documents.length && <div className="empty"><Files size={30}/><h3>No documents yet</h3><p>Use Add documents to start your project.</p></div>}</section>}
          {tab === 'Activity log' && <section className="panel activity-panel"><div className="section-heading"><div><div className="eyebrow">REVIEW HISTORY</div><h2>Every action, recorded.</h2></div><span className="muted">Local audit trail</span></div>{project.events.map(event => <div className="event" key={event.id}><span className="event-dot"/><div><strong>{event.action}</strong><p>{event.detail}</p></div><time>{new Date(event.created_at).toLocaleString()}</time></div>)}</section>}
          <div className="limitations"><ShieldCheck size={18}/><div><strong>Review support. Authority decisions stay with the authority.</strong><p>This foundation checks explicit drawing references and left/right labels in PDF text. It does not evaluate geometry, validate approvals, or determine regulatory requirements. English OCR runs on image-only pages. Verify recognized text against the original sheet.</p>{project.analysis.warnings?.map((w, i) => <p className="warning" key={i}>{w}</p>)}</div></div>
          <footer><span>PLOTLINE <span className="dot-sep">/</span> Clearer documents. Better coordination.</span><span>Foundation v0.1 · Stored on this computer</span></footer>
        </>}
      </main>
    </div>
    {(modal || evidence) && <div className="modal-backdrop" onClick={e => { if (e.target === e.currentTarget && !busy) { setModal(null); setEvidence(null); } }}><section role="dialog" aria-modal="true" aria-label={evidence ? 'Document evidence' : modal === 'new' ? 'Create project' : modal === 'upload' ? 'Upload document' : 'Review finding'} className={`modal ${evidence ? 'pdf-modal' : ''}`}><button className="close-modal" aria-label="Close dialog" disabled={busy} onClick={() => { setModal(null); setEvidence(null); }}><X size={20}/></button>
      {evidence && <><div className="eyebrow">SOURCE EVIDENCE / PAGE {evidence.page}</div><h2>{project?.documents.find(d => d.id === evidence.id)?.name}</h2><div className="evidence-toolbar"><button className="button small" disabled={evidence.page <= 1} onClick={() => setEvidence({ ...evidence, page: evidence.page - 1 })}>Previous page</button><span>Page {evidence.page} of {project?.documents.find(d => d.id === evidence.id)?.page_count || 1}</span><button className="button small" disabled={evidence.page >= (project?.documents.find(d => d.id === evidence.id)?.page_count || 1)} onClick={() => setEvidence({ ...evidence, page: evidence.page + 1 })}>Next page</button></div><div className="evidence-preview"><img alt={`Document evidence, page ${evidence.page}`} src={`/api/documents/${evidence.id}/pages/${evidence.page}`}/></div><a className="text-button" href={fileURL(evidence.id, evidence.page)} target="_blank" rel="noreferrer">Open PDF in a new tab<ArrowUpRight size={14}/></a></>}
      {!evidence && modal === 'upload' && <form onSubmit={e => { e.preventDefault(); void act(async () => { if (!file || !project) return; if (file.size > 20 * 1024 * 1024) throw new Error('PDF must be 20 MB or smaller.'); const data = new FormData(); data.append('role', uploadRole); data.append('file', file); await api(`/projects/${project.id}/documents`, { method: 'POST', body: data }); await refresh(); setModal(null); setNotice('Document added. Run text review to check new evidence.'); }); }}><div className="eyebrow">ADD PROJECT EVIDENCE</div><h2>A clearer picture starts here.</h2><p>Select the document’s role so it is compared in the right context.</p><label>Document role<select value={uploadRole} onChange={e => setUploadRole(e.target.value)}>{Object.entries(roles).map(([value, label]) => <option disabled={(value === 'baseline' && !!baseline) || (value === 'revised' && !!revised)} key={value} value={value}>{label}</option>)}</select></label><label className="file-input"><Upload size={25}/><strong>{file?.name || 'Choose a PDF document'}</strong><span>Maximum 20 MB · 200 pages · Unencrypted</span><input required type="file" accept=".pdf,application/pdf" onChange={e => setFile(e.target.files?.[0] || null)}/></label><button className="button primary wide" disabled={busy || !file}>{busy ? 'Adding document…' : 'Add document'}<ArrowRight size={16}/></button></form>}
      {!evidence && modal === 'new' && <form onSubmit={e => { e.preventDefault(); void act(async () => { const result = await api<{ id: string }>('/projects', json({ name })); await refresh(result.id); setModal(null); setTab('Review workspace'); setFilter('all'); }); }}><div className="eyebrow">A NEW REVIEW</div><h2>Create a project</h2><p>Start with an empty document pack. Each project compares one baseline and one revised plan.</p><label>Project name<input autoFocus required maxLength={100} value={name} onChange={e => setName(e.target.value)} placeholder="e.g. Jumeirah residential project"/></label><button className="button primary wide" disabled={busy || !name.trim()}>Create project<ArrowRight size={16}/></button></form>}
      {!evidence && modal === 'decision' && selected && <form onSubmit={e => { e.preventDefault(); void act(async () => { await api(`/projects/${project!.id}/findings/${selected.id}`, json({ status: selected.status === 'open' ? 'resolved' : 'open', reply_id: reply || null, note, confirmed }, 'PATCH')); await refresh(); setModal(null); setNotice(selected.status === 'open' ? 'Finding resolved with your confirmation. Other items are unchanged.' : 'Finding reopened for review.'); }); }}><div className="eyebrow">ENGINEER REVIEW</div><h2>{selected.status === 'open' ? 'Confirm this item only.' : 'Reopen this finding'}</h2><p>{selected.title}</p><blockquote>“{selected.quote}”</blockquote><div className="decision-evidence"><a className="text-button" href={fileURL(selected.document_id, selected.page)} target="_blank" rel="noreferrer">Flagged source · p. {selected.page}<ArrowUpRight size={13}/></a><a className="text-button" href={fileURL(selected.baseline_id, selected.baseline_page)} target="_blank" rel="noreferrer">Baseline · p. {selected.baseline_page}<ArrowUpRight size={13}/></a><a className="text-button" href={fileURL(selected.revised_id, selected.revised_page)} target="_blank" rel="noreferrer">Revised · p. {selected.revised_page}<ArrowUpRight size={13}/></a></div>{selected.status === 'resolved' && <p className="previous-note">Previous decision: {selected.note}</p>}{selected.status === 'open' && <><label>Resolution evidence<select required value={reply} onChange={e => setReply(e.target.value)}><option value="">Select a reply document</option>{replies.map(d => <option key={d.id} value={d.id}>{d.name}</option>)}</select></label>{reply && <a className="text-button" target="_blank" rel="noreferrer" href={fileURL(reply)}>Read selected reply<ArrowUpRight size={14}/></a>}{!replies.length && <p className="warning">Add a reply document before resolving. The demo provides a simulated roads reply.</p>}</>}<label>Review note<textarea required minLength={8} maxLength={2000} rows={3} value={note} onChange={e => setNote(e.target.value)} placeholder={selected.status === 'open' ? 'Explain how this reply addresses this specific finding…' : 'Explain why this item needs another review…'}/></label>{selected.status === 'open' && <label className="checkbox"><input type="checkbox" required checked={confirmed} onChange={e => setConfirmed(e.target.checked)}/><span>I reviewed the evidence and confirm this specific item is resolved. This is not an authority approval.</span></label>}<button className="button primary wide" disabled={busy || note.trim().length < 8 || (selected.status === 'open' && (!reply || !confirmed))}>{selected.status === 'open' ? <Check size={16}/> : <RotateCcw size={16}/>}{busy ? 'Saving…' : selected.status === 'open' ? 'Confirm resolution' : 'Reopen finding'}</button></form>}
      {error && <p role="alert" className="modal-error">{error}</p>}
    </section></div>}
  </div>;
}

createRoot(document.getElementById('root')!).render(<React.StrictMode><App/></React.StrictMode>);
