import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { api, fmtMoney, fmtMs, relative, statusTone } from './api';
import { Icon } from './icons';
import { Markdown } from './Markdown';

type Dict = Record<string, any>;
type Page = 'overview'|'teams'|'workflows'|'runs'|'approvals'|'knowledge'|'tools'|'evaluations'|'observability'|'deployments'|'settings'|'chat';

const STARTERS = [
  'Research a niche market and prepare a launch plan for a new product.',
  'Compare competitor positioning and recommend a launch angle with evidence.',
  'Draft a go-to-market checklist with risks and human approval points.',
];

function cx(...parts: Array<string | false | null | undefined>) { return parts.filter(Boolean).join(' '); }

function AgentAvatar({ name }: { name: string }) {
  const initials = (name || 'A').split(/\s+/).slice(0, 2).map(w => w[0]).join('').toUpperCase();
  const tones = ['av-1', 'av-2', 'av-3', 'av-4', 'av-5'];
  let h = 0;
  for (let i = 0; i < (name || '').length; i++) h = (h * 31 + name.charCodeAt(i)) % tones.length;
  return <span className={cx('agent-avatar', tones[h])}>{initials}</span>;
}

function Pill({ status, label }: { status: string; label?: string }) {
  return <span className={cx('status-pill', `st-${statusTone(status)}`)}><span className="status-lamp"/>{label || status.replace(/_/g, ' ')}</span>;
}

function ApprovalCard({ item, onDecide, busy }: { item: Dict; onDecide: (id: number, decision: string, note: string) => void; busy: boolean }) {
  const [open, setOpen] = useState(false);
  const [note, setNote] = useState('');
  const pending = item.status === 'pending';
  return <div className={cx('approval-card', pending && 'approval-pending', `ap-${item.status}`)}>
    <div className="approval-top">
      <div className="approval-icon"><Icon name="shield" size={17} /></div>
      <div style={{ flex: 1, minWidth: 0 }}>
        <div className="approval-title">{item.title}</div>
        <div className="approval-meta">
          Human approval gate - {item.requesting_agent || 'system'} - #{item.id}
          {item.run_id ? ` - run #${item.run_id}` : ''}
        </div>
      </div>
      <Pill status={item.status} />
    </div>
    {item.reason && <p className="approval-reason">{item.reason}</p>}
    {(item.risks?.length > 0 || item.affected_resources?.length > 0) && <>
      <button className="disclosure" onClick={() => setOpen(!open)}>
        <Icon name={open ? 'chevronDown' : 'chevronRight'} size={15} />
        Review risks and affected resources
      </button>
      {open && <div className="disclosure-body">
        {item.risks?.length > 0 && <div><div className="mini-label">Risks</div><ul className="plain-list">{item.risks.map((r: any, i: number) => <li key={i}>{String(r)}</li>)}</ul></div>}
        {item.affected_resources?.length > 0 && <div style={{ marginTop: 8 }}><div className="mini-label">Affected resources</div><div className="chips">{item.affected_resources.map((r: any, i: number) => <span className="chip" key={i}>{String(r)}</span>)}</div></div>}
        {item.evidence && <pre className="md-code" style={{ marginTop: 10 }}>{JSON.stringify({ inputs: item.inputs, outputs: item.outputs, evidence: item.evidence }, null, 2)}</pre>}
      </div>}
    </>}
    {pending && <div className="approval-actions">
      <input className="approval-note" value={note} onChange={e => setNote(e.target.value)} placeholder="Decision note (optional)" />
      <div className="row" style={{ gap: 8 }}>
        <button className="btn btn-primary" disabled={busy} onClick={() => onDecide(item.id, 'approved', note)}>
          <Icon name="check" size={15} /> Approve and continue
        </button>
        <button className="btn btn-ghost" disabled={busy} onClick={() => onDecide(item.id, 'changes_requested', note)}>Request changes</button>
        <button className="btn btn-ghost btn-danger-text" disabled={busy} onClick={() => onDecide(item.id, 'rejected', note)}>Reject</button>
      </div>
      <div className="approval-footnote">Enforced by the backend. Nothing proceeds until this decision is recorded.</div>
    </div>}
    {!pending && item.decision_note && <div className="approval-decision">Decision note: {item.decision_note}</div>}
  </div>;
}

export function ChatPage({ ctx, navState, onNav, onActivity }: {
  ctx: Dict;
  navState?: Dict;
  onNav: (p: Page, params?: Dict) => void;
  onActivity?: () => void;
}) {
  const [runs, setRuns] = useState<any[]>([]);
  const [workflows, setWorkflows] = useState<any[]>([]);
  const [providers, setProviders] = useState<any[]>([]);
  const [modelChoice, setModelChoice] = useState<string>(() => {
    try { return localStorage.getItem('k35_chat_model') || 'simulator'; } catch { return 'simulator'; }
  });
  const [activeId, setActiveId] = useState<number | null>(navState?.new ? null : (navState?.run ? Number(navState.run) : null));
  const [run, setRun] = useState<any | null>(null);
  const [approvals, setApprovals] = useState<any[]>([]);
  const [text, setText] = useState('');
  const [workflowId, setWorkflowId] = useState<string>('');
  const [sending, setSending] = useState(false);
  const [deciding, setDeciding] = useState(false);
  const [err, setErr] = useState('');
  const [panelOpen, setPanelOpen] = useState(true);
  const [copied, setCopied] = useState(false);
  const bottomRef = useRef<HTMLDivElement | null>(null);
  const taRef = useRef<HTMLTextAreaElement | null>(null);
  const listSeq = useRef(0);

  const loadLists = useCallback(async () => {
    const seq = ++listSeq.current;
    const [r, w] = await Promise.all([api.get('/api/runs?limit=100'), api.get('/api/workflows')]);
    const runsData = (r.data || []) as any[];
    const wfData = (w.data || []) as any[];
    // A newer refresh supersedes this one; never let an older list overwrite a choice.
    if (seq !== listSeq.current) return runsData;
    setRuns(runsData);
    setWorkflows(wfData);
    setWorkflowId(prev => {
      // Keep a previous choice only while that workflow still exists in this workspace.
      if (prev && wfData.some((x: any) => String(x.id) === String(prev))) return prev;
      const preferred = wfData.find((x: any) => x.category === 'demo') || wfData[0];
      return preferred ? String(preferred.id) : '';
    });
    return runsData;
  }, []);

  // Provider/model catalog is relatively static; load once per workspace.
  useEffect(() => {
    let alive = true;
    api.get('/api/providers').then((r: any) => { if (alive) setProviders(r.data || []); }).catch(() => {});
    return () => { alive = false; };
  }, [ctx.workspace?.id]);

  useEffect(() => {
    try { localStorage.setItem('k35_chat_model', modelChoice); } catch { /* ignore */ }
  }, [modelChoice]);

  const modelGroups = useMemo(() => {
    const free: any[] = [];
    const yours: any[] = [];
    providers.filter((p: any) => p.enabled && p.kind !== 'simulator').forEach((p: any) => {
      const keyless = p.kind === 'openai_compatible_free' && (p.base_url || '').includes('text.pollinations.ai');
      (p.models || []).forEach((m: any) => {
        const opt = {
          value: `${p.id}::${m.id}`, providerId: p.id, model: m.id,
          label: m.label || m.id, provider: p.name,
          free: p.kind === 'openai_compatible_free', keyless,
        };
        (p.kind === 'openai_compatible_free' ? free : yours).push(opt);
      });
    });
    return { free, yours };
  }, [providers]);

  const selectedModel = useMemo(() => {
    if (modelChoice === 'simulator') return { sim: true, keyless: false, label: 'K35 Simulation Engine' };
    const all = [...modelGroups.free, ...modelGroups.yours];
    return all.find((o: any) => o.value === modelChoice) || { sim: true, keyless: false, label: 'K35 Simulation Engine' };
  }, [modelChoice, modelGroups]);

  const loadRun = useCallback(async (id: number) => {
    const [d, a] = await Promise.all([
      api.get(`/api/runs/${id}`),
      api.get(`/api/approvals?status=all&run_id=${id}`).catch(() => ({ data: [] })),
    ]);
    setRun(d.data);
    setApprovals((a.data || []).sort((x: any, y: any) => x.id - y.id));
  }, []);

  useEffect(() => {
    loadLists().then(list => {
      const wanted = navState?.new ? null : (navState?.run ? Number(navState.run) : (list[0]?.id || null));
      setActiveId(wanted);
    }).catch((e: any) => setErr(e.message));
  }, [ctx.workspace?.id, navState?.run, navState?.new, loadLists]);

  useEffect(() => {
    if (activeId) loadRun(activeId).catch((e: any) => setErr(e.message));
    else { setRun(null); setApprovals([]); }
  }, [activeId, loadRun]);

  // Poll active run while it is in motion or waiting for a decision
  const live = run && ['queued', 'running', 'waiting_approval', 'paused'].includes(run.status);
  useEffect(() => {
    if (!activeId || !live) return;
    const t = setInterval(() => {
      loadRun(activeId).catch(() => {});
      loadLists().catch(() => {});
    }, 1600);
    return () => clearInterval(t);
  }, [activeId, live, loadRun, loadLists]);

  // Refresh history periodically even when idle
  useEffect(() => {
    const t = setInterval(() => loadLists().catch(() => {}), 12000);
    return () => clearInterval(t);
  }, [loadLists]);

  useEffect(() => { bottomRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' }); }, [run?.messages?.length, run?.status, approvals.length, activeId]);

  const selectRun = (id: number) => {
    setActiveId(id);
    setErr('');
    window.location.hash = `#/chat?run=${id}`;
  };

  const startRun = async (objective: string) => {
    const goal = (objective || text).trim();
    if (!goal || !workflowId) return;
    setSending(true); setErr('');
    try {
      const chosen = modelChoice === 'simulator'
        ? null
        : [...modelGroups.free, ...modelGroups.yours].find((o: any) => o.value === modelChoice);
      // A stale/unknown choice safely falls back to the labeled simulator.
      const useSim = modelChoice === 'simulator' || !chosen;
      if (modelChoice !== 'simulator' && !chosen) setModelChoice('simulator');
      const model_ref = chosen ? { provider_id: chosen.providerId, model: chosen.model } : undefined;
      const r: any = await api.post('/api/runs', {
        workflow_id: Number(workflowId), objective: goal,
        simulation: useSim, ...(model_ref ? { model_ref } : {}),
      });
      setText('');
      await loadLists();
      selectRun(r.data.id);
      onActivity?.();
    } catch (e: any) { setErr(e.body?.detail?.message || e.message); }
    finally { setSending(false); }
  };

  const decide = async (id: number, decision: string, note: string) => {
    setDeciding(true); setErr('');
    try {
      await api.post(`/api/approvals/${id}/decide`, { decision, note, resume_run: decision === 'approved' });
      if (activeId) await loadRun(activeId);
      await loadLists();
      onActivity?.();
    } catch (e: any) { setErr(e.body?.detail?.message || e.message); }
    finally { setDeciding(false); }
  };

  const control = async (action: string) => {
    if (!run) return;
    setErr('');
    try {
      const r: any = await api.post(`/api/runs/${run.id}/${action}`, {});
      if (action === 'replay' && r.data?.id) selectRun(r.data.id);
      else if (activeId) await loadRun(activeId);
      await loadLists();
      onActivity?.();
    } catch (e: any) { setErr(e.body?.detail?.message || e.message); }
  };

  const deliverable = run?.result?.deliverable_markdown || run?.result?.summary || '';

  // Build a chronological conversation stream from messages + approvals
  const thread = useMemo(() => {
    const items: any[] = [];
    if (run?.objective) {
      items.push({ kind: 'user', id: 'u', created_at: run.created_at, content: run.objective });
    }
    (run?.messages || []).forEach((m: any) => {
      items.push({ ...m, kind: 'message', sort_at: m.created_at });
    });
    approvals.forEach((a: any) => {
      items.push({ ...a, kind: 'approval', sort_at: a.created_at });
    });
    items.sort((a, b) => {
      const ta = Date.parse(a.sort_at || a.created_at || '') || 0;
      const tb = Date.parse(b.sort_at || b.created_at || '') || 0;
      if (ta !== tb) return ta - tb;
      // On the same timestamp, show the message before the approval it triggered
      if (a.kind === 'message' && b.kind === 'approval') return -1;
      if (a.kind === 'approval' && b.kind === 'message') return 1;
      return 0;
    });
    return items;
  }, [run, approvals]);

  const copyOutput = async () => {
    try { await navigator.clipboard.writeText(deliverable); setCopied(true); setTimeout(() => setCopied(false), 1800); } catch { /* ignore */ }
  };

  const selectedWorkflow = workflows.find((w: any) => String(w.id) === workflowId);

  return <div className={cx('chat-shell', panelOpen && 'with-panel')}>
    <section className="chat-main">
      <header className="chat-head">
        <div className="chat-head-left">
          <div className="chat-head-title">{run ? (run.workflow_name || 'Conversation') : 'New conversation'}</div>
          <div className="chat-head-sub">
            {run ? <>Run #{run.id} - <Pill status={run.status} /> {run.simulation && <span className="mode-tag">SIMULATED</span>}</>
              : 'Describe an objective and supervise the agents who carry it out'}
          </div>
        </div>
        <div className="row" style={{ gap: 8 }}>
          {run && <button className="icon-action" title="Open run details" onClick={() => onNav('runs', { runId: run.id })}><Icon name="external" size={17} /></button>}
          <button className={cx('icon-action', panelOpen && 'on')} title="Toggle execution rail" onClick={() => setPanelOpen(!panelOpen)}><Icon name="panel" size={17} /></button>
        </div>
      </header>

      {err && <div className="chat-error"><Icon name="alert" size={16} /> {err}</div>}

      <div className="chat-scroll">
        {!run ? <div className="chat-welcome">
          <div className="welcome-mark">K35</div>
          <h1>Put a team of agents on your objective</h1>
          <p className="welcome-lead">Name the work. K35 plans it, assigns specialist agents, and stops for your approval before protected steps.</p>
          <div className="starter-list">
            {STARTERS.map((s, i) => <button key={i} className="starter" onClick={() => startRun(s)}>
              <span>{s}</span><Icon name="arrowRight" size={16} />
            </button>)}
          </div>
          <div className="welcome-note"><Icon name="shield" size={15} /> Simulation mode runs locally with labeled outputs and no external side effects.</div>
        </div> : <div className="thread">
          {thread.map((item: any) => {
            if (item.kind === 'user') return <div key="user" className="msg-user">
              <div className="msg-user-body">{item.content}</div>
              <div className="msg-user-meta">You - {relative(item.created_at)}</div>
            </div>;
            if (item.kind === 'approval') return <ApprovalCard key={`a-${item.id}`} item={item} onDecide={decide} busy={deciding} />;
            return <div key={`m-${item.id}`} className="msg-agent">
              <AgentAvatar name={item.from_agent || 'Agent'} />
              <div className="msg-agent-content">
                <div className="msg-agent-head">
                  <span className="msg-agent-name">{item.from_agent || 'Agent'}</span>
                  {item.to_agent && item.to_agent !== 'workflow' && <span className="msg-agent-to">to {item.to_agent}</span>}
                  <span className="msg-agent-time">{relative(item.created_at)}</span>
                </div>
                <Markdown text={item.content || ''} compact={item.content?.length > 600} />
              </div>
            </div>;
          })}

          {deliverable && <div className="deliverable">
            <div className="deliverable-head">
              <div>
                <div className="deliverable-label">Final deliverable</div>
                <div className="approval-meta">Produced by the team - {run.workflow_name}</div>
              </div>
              <button className="btn btn-ghost btn-small" onClick={copyOutput}><Icon name={copied ? 'check' : 'copy'} size={14} /> {copied ? 'Copied' : 'Copy'}</button>
            </div>
            <Markdown text={deliverable} />
          </div>}

          {live && run.status !== 'waiting_approval' && <div className="thinking"><span className="thinking-dot"/> Agents are working - {run.node_progress?.done || 0} of {run.node_progress?.total || 0} steps complete</div>}
          {run.status === 'waiting_approval' && !approvals.some((a: any) => a.status === 'pending') && <div className="thinking">Waiting for a human decision</div>}
          {['failed', 'escalated', 'cancelled'].includes(run.status) && <div className="run-notice notice-bad">
            <Icon name="alert" size={16} />
            <div><strong>Run {run.status}</strong>{run.stop_reason || run.error ? ` - ${run.stop_reason || run.error}` : ''}</div>
          </div>}
          <div ref={bottomRef} />
        </div>}
      </div>

      <div className="composer-wrap">
        <div className="composer">
          <textarea
            ref={taRef}
            value={text}
            onChange={e => setText(e.target.value)}
            onKeyDown={e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); if (!sending) startRun(text); } }}
            placeholder="Describe what the agents should work on..."
            rows={2}
          />
          <div className="composer-bar">
            <div className="composer-left">
              <select className="composer-select composer-task-select" value={workflowId} onChange={e => setWorkflowId(e.target.value)} title="Task workflow" aria-label="Task workflow">
                {workflows.map((w: any) => <option key={w.id} value={w.id}>{w.name}</option>)}
              </select>
              <select className="composer-select composer-model-select" value={modelChoice} onChange={e => setModelChoice(e.target.value)} title="AI model" aria-label="AI model">
                <optgroup label="Simulation - no key">
                  <option value="simulator">K35 Simulation Engine</option>
                </optgroup>
                {modelGroups.free.length > 0 && <optgroup label="Free models">
                  {modelGroups.free.map((o: any) => <option key={o.value} value={o.value}>{o.label} - {o.provider}{o.keyless ? ' (no key)' : ''}</option>)}
                </optgroup>}
                {modelGroups.yours.length > 0 && <optgroup label="Your connected providers">
                  {modelGroups.yours.map((o: any) => <option key={o.value} value={o.value}>{o.label} - {o.provider}</option>)}
                </optgroup>}
              </select>
              <span className={cx('mode-tag', !selectedModel.sim && 'mode-tag-live')}>
                <span className="status-lamp" />{selectedModel.sim ? 'SIMULATED' : 'LIVE'}
              </span>
              {selectedWorkflow && <span className="composer-meta">{selectedWorkflow.node_count} steps</span>}
            </div>
            <button className="send-btn" disabled={sending || !text.trim() || !workflowId} onClick={() => startRun(text)} title="Start run">
              <Icon name="arrowUp" size={18} />
            </button>
          </div>
        </div>
        <div className="composer-hint">
          {selectedModel.sim
            ? 'Simulation runs locally with clearly labeled outputs and no external calls.'
            : selectedModel.keyless
              ? 'Keyless free gateway: the anonymous tier is rate limited (about one request per 45s), so a full team run can be slow. Use the Quick Research Brief task for a shorter run.'
              : 'Live model calls use your connected provider and its stored key; usage and cost are recorded.'}
          {' '}Enter to start - Shift+Enter for a new line - every run keeps its full audit trail.
        </div>
      </div>
    </section>

    {panelOpen && <aside className="exec-rail">
      <div className="rail-head">
        <div>
          <div className="rail-title">Execution</div>
          <div className="rail-sub">{run ? `Run #${run.id}` : 'No active run'}</div>
        </div>
        {run && <button className="icon-action" onClick={() => loadRun(run.id)} title="Refresh"><Icon name="refresh" size={16} /></button>}
      </div>

      {run ? <>
        <div className="rail-block">
          <div className="rail-row"><span>Status</span><Pill status={run.status} /></div>
          <div className="progress"><div className="progress-fill" style={{ width: `${run.node_progress?.percent || 0}%` }} /></div>
          <div className="rail-caption">{run.node_progress?.done || 0} of {run.node_progress?.total || 0} steps finished</div>
        </div>

        <div className="rail-block">
          <div className="mini-label">Steps</div>
          <div className="step-list">
            {(run.tasks || []).map((t: any) => <div key={t.id} className="step-row">
              <span className={cx('step-dot', `sd-${statusTone(t.status)}`)} />
              <span className="step-name" title={t.title}>{t.title}</span>
              <span className="step-status">{t.status === 'completed' ? 'done' : t.status.replace(/_/g, ' ')}</span>
            </div>)}
          </div>
        </div>

        <div className="rail-block rail-metrics">
          <div><div className="mini-label">Tokens</div><div className="metric-val">{(run.total_tokens || 0).toLocaleString()}</div></div>
          <div><div className="mini-label">Est. cost</div><div className="metric-val">{fmtMoney(run.total_cost)}</div></div>
          <div><div className="mini-label">Duration</div><div className="metric-val">{fmtMs(run.duration_ms)}</div></div>
        </div>

        {run.events?.length > 0 && <div className="rail-block">
          <div className="mini-label">Recent events</div>
          <div className="rail-events">
            {run.events.slice(0, 8).map((e: any) => <div key={e.id} className="rail-event">
              <span className={cx('event-dot', `sd-${e.level === 'error' ? 'bad' : e.level === 'warning' ? 'warn' : 'good'}`)} />
              <span>{e.message}</span>
            </div>)}
          </div>
          <button className="rail-link" onClick={() => onNav('observability')}>Open observability <Icon name="chevronRight" size={14} /></button>
        </div>}

        <div className="rail-foot">
          <div className="row" style={{ gap: 6, flexWrap: 'wrap' }}>
            {['running', 'queued'].includes(run.status) && <button className="btn btn-small" onClick={() => control('pause')}><Icon name="pause" size={13} /> Pause</button>}
            {['paused', 'waiting_approval', 'failed', 'escalated'].includes(run.status) && <button className="btn btn-small" onClick={() => control('resume')}><Icon name="play" size={13} /> Resume</button>}
            {!['completed', 'cancelled', 'failed', 'escalated'].includes(run.status) && <button className="btn btn-small btn-danger-text" onClick={() => control('cancel')}><Icon name="stop" size={13} /> Cancel</button>}
            <button className="btn btn-small" onClick={() => control('replay')}><Icon name="refresh" size={13} /> Replay</button>
          </div>
          <button className="rail-link" onClick={() => onNav('approvals')}>Approval center <Icon name="chevronRight" size={14} /></button>
        </div>
      </> : <div className="rail-empty">Start a conversation to watch agents plan, research, review and deliver.</div>}
    </aside>}
  </div>;
}
