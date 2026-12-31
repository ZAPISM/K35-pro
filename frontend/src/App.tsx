import React, { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { api, fmtDate, fmtShort, fmtMoney, fmtMs, statusTone, relative, getSession, setSession } from './api';
import { Icon } from './icons';
import { ChatPage } from './ChatPage';

type Page = 'chat'|'overview'|'teams'|'workflows'|'runs'|'approvals'|'knowledge'|'tools'|'evaluations'|'observability'|'deployments'|'settings';
type Dict = Record<string, any>;

const NAV: {id: Page; label: string; icon: string}[] = [
  {id:'overview', label:'Overview', icon:'grid'},
  {id:'teams', label:'Agent Teams', icon:'users'},
  {id:'workflows', label:'Workflow Builder', icon:'workflow'},
  {id:'runs', label:'Runs & Tasks', icon:'play'},
  {id:'approvals', label:'Approvals', icon:'shield'},
  {id:'knowledge', label:'Knowledge & Memory', icon:'book'},
  {id:'tools', label:'Tools & Integrations', icon:'tool'},
  {id:'evaluations', label:'Evaluations', icon:'checkCircle'},
  {id:'observability', label:'Observability', icon:'activity'},
  {id:'deployments', label:'Deployments', icon:'layers'},
  {id:'settings', label:'Settings', icon:'settings'},
];

function cx(...parts: Array<string|false|null|undefined>) { return parts.filter(Boolean).join(' '); }
function uid(prefix='n') { return prefix + '_' + Math.random().toString(36).slice(2,9); }

function Badge({status, label}:{status:string; label?:string}) {
  const t = statusTone(status);
  return <span className={cx('status-pill', `st-${t}`)}><span className="status-lamp"/> {label || status.replace(/_/g,' ')}</span>;
}
function Btn(props: React.ButtonHTMLAttributes<HTMLButtonElement> & {kind?: 'primary'|'ghost'|'danger'|'soft', small?:boolean}) {
  const {kind='ghost', small, className, ...rest} = props;
  return <button {...rest} className={cx('btn', `btn-${kind}`, small && 'btn-small', className)} />;
}
function Card({title, sub, right, children, className}:{title?:React.ReactNode; sub?:React.ReactNode; right?:React.ReactNode; children?:React.ReactNode; className?:string}) {
  return <div className={cx('card', className)}>
    {(title || right) && <div className="card-head"><div><div className="card-title">{title}</div>{sub && <div className="card-sub">{sub}</div>}</div>{right && <div>{right}</div>}</div>}
    {children}
  </div>;
}
function Empty({title, body, action}:{title:string; body:string; action?:React.ReactNode}) {
  return <div className="empty"><div className="empty-icon"><Icon name="search" size={20} /></div><div className="empty-title">{title}</div><div className="empty-body">{body}</div>{action && <div style={{marginTop:14}}>{action}</div>}</div>;
}
function Field({label, hint, children}:{label:string; hint?:string; children:React.ReactNode}) {
  return <label className="field"><span className="field-label">{label}</span>{children}{hint && <span className="field-hint">{hint}</span>}</label>;
}
function Input(props: React.InputHTMLAttributes<HTMLInputElement>) { return <input {...props} className={cx('input', props.className)} />; }
function TextArea(props: React.TextareaHTMLAttributes<HTMLTextAreaElement>) { return <textarea {...props} className={cx('input textarea', props.className)} />; }
function Select(props: React.SelectHTMLAttributes<HTMLSelectElement>) { return <select {...props} className={cx('input', props.className)} />; }

function usePoll<T>(fn: () => Promise<T>, deps: any[], ms = 4000, enabled=true) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string>('');
  const [loading, setLoading] = useState(true);
  const fnRef = useRef(fn); fnRef.current = fn;
  const load = async () => { try { const v = await fnRef.current(); setData(v); setError(''); } catch(e:any){ setError(e.message||String(e)); } finally { setLoading(false); } };
  useEffect(() => { let alive = true; setLoading(true); load(); const t = enabled ? setInterval(()=>{ if(alive) load(); }, ms) : null; return ()=>{ alive=false; if(t) clearInterval(t); }; }, deps); // eslint-disable-line
  return { data, error, loading, reload: load, setData };
}

function Modal({title, onClose, children, wide}:{title:string; onClose:()=>void; children:React.ReactNode; wide?:boolean}) {
  return <div className="modal-backdrop" onMouseDown={(e)=>{ if(e.target===e.currentTarget) onClose(); }}>
    <div className={cx('modal', wide && 'modal-wide')}>
      <div className="modal-head"><div className="modal-title">{title}</div><button className="icon-btn" onClick={onClose} title="Close"><Icon name="close" size={16} /></button></div>
      <div className="modal-body">{children}</div>
    </div>
  </div>;
}

function Stat({label, value, sub, tone}:{label:string; value:React.ReactNode; sub?:string; tone?:string}) {
  return <div className="stat"><div className="stat-label">{label}</div><div className={cx('stat-value', tone && `tone-text-${tone}`)}>{value}</div>{sub && <div className="stat-sub">{sub}</div>}</div>;
}

function PageHead({title, sub, right}:{title:string; sub?:string; right?:React.ReactNode}) {
  return <div className="page-head"><div><div className="page-title">{title}</div>{sub && <div className="page-sub">{sub}</div>}</div><div className="page-head-right">{right}</div></div>;
}

function OverviewPage({ctx, onNav}:{ctx:Dict; onNav:(p:Page, s?:Dict)=>void}) {
  const {data, error, reload} = usePoll<any>(() => api.get('/api/overview').then((r:any)=>r.data), [ctx.workspace?.id, ctx.project?.id], 5000);
  const stats = data?.stats || {};
  return <div className="page">
    <PageHead title="Overview" sub="Human-supervised multi-agent operations at a glance." right={<Btn kind="primary" onClick={()=>onNav('workflows')}>Create workflow</Btn>} />
    {error && <div className="banner banner-bad">Could not load overview: {error}</div>}
    <div className="stats-grid">
      <Stat label="Active runs" value={stats.active_runs ?? '-'} sub="queued / running / waiting" tone="live" />
      <Stat label="Pending approvals" value={stats.pending_approvals ?? '-'} sub="human decisions required" tone={stats.pending_approvals? 'warn':'good'} />
      <Stat label="Completed runs" value={stats.completed_runs ?? '-'} sub="successful executions" tone="good" />
      <Stat label="Failed / escalated" value={stats.failed_runs ?? '-'} sub="needs attention" tone={stats.failed_runs? 'bad':'muted'} />
      <Stat label="Agents" value={stats.agents ?? '-'} sub="registered definitions" />
      <Stat label="Usage (est.)" value={fmtMoney(stats.total_cost_usd)} sub={`${Number(stats.total_tokens||0).toLocaleString()} tokens`} />
    </div>
    <div className="grid-2">
      <Card title="Recent workflow runs" sub="Latest execution history across the workspace." right={<Btn small onClick={()=>onNav('runs')}>Open runs</Btn>}>
        <div className="table-wrap"><table className="table"><thead><tr><th>Run</th><th>Workflow</th><th>Status</th><th>Mode</th><th>Cost</th><th>When</th></tr></thead>
          <tbody>
            {(data?.recent_runs||[]).map((r:any)=>(<tr key={r.id} className="row-click" onClick={()=>onNav('runs',{runId:r.id})}>
              <td className="mono">#{r.id}</td><td>{r.workflow_name||'-'}<div className="muted small">{(r.objective||'').slice(0,70)}</div></td>
              <td><Badge status={r.status}/></td><td>{r.simulation ? <span className="pill-sim">SIMULATED</span> : <span className="pill-live">LIVE</span>}</td>
              <td className="mono">{fmtMoney(r.total_cost)}</td><td className="muted">{relative(r.created_at)}</td>
            </tr>))}
            {!data?.recent_runs?.length && <tr><td colSpan={6}><div className="muted" style={{padding:16}}>No runs yet. Start the demo workflow from Workflow Builder.</div></td></tr>}
          </tbody></table></div>
      </Card>
      <Card title="Agent health" sub="Registered agents and task outcomes." right={<Btn small onClick={()=>onNav('teams')}>Manage teams</Btn>}>
        <div className="list">
          {(data?.agent_health||[]).slice(0,8).map((a:any)=>(
            <div className="list-row" key={a.id}>
              <div><div className="list-title">{a.name}</div><div className="muted small">{a.role_key}</div></div>
              <div className="list-right">
                <span className="muted small">{a.completed_tasks||0} ok / {a.failed_tasks||0} failed</span>
                <Badge status={a.is_active ? 'active':'paused'} label={a.is_active?'active':'inactive'} />
              </div>
            </div>
          ))}
        </div>
      </Card>
    </div>
    <div className="grid-2">
      <Card title="Recent activity" sub="Events and audit-relevant actions." right={<Btn small onClick={()=>onNav('observability')}>Observability</Btn>}>
        <div className="list">
          {(data?.recent_events||[]).map((e:any)=>(
            <div className="list-row" key={e.id}>
              <div><div className="list-title">{e.message}</div><div className="muted small mono">{e.type} - {e.actor || 'system'}</div></div>
              <div className="muted small">{relative(e.created_at)}</div>
            </div>
          ))}
          {!data?.recent_events?.length && <div className="muted" style={{padding:16}}>No events yet.</div>}
        </div>
      </Card>
      <Card title="Model providers" sub="Configured LLM/runtime endpoints. Keys are stored server-side." right={<Btn small onClick={()=>onNav('settings')}>Settings</Btn>}>
        <div className="list">
          {(data?.providers||[]).map((p:any)=>(
            <div className="list-row" key={p.id}>
              <div><div className="list-title">{p.name} {p.simulated && <span className="pill-sim">SIMULATION</span>}</div><div className="muted small">{p.kind} - {p.default_model || 'no default model'}</div></div>
              <div className="list-right"><Badge status={p.enabled ? p.status : 'disabled'} label={p.enabled ? p.status : 'disabled'} /></div>
            </div>
          ))}
        </div>
      </Card>
    </div>
  </div>;
}

function TeamsPage({ctx}:{ctx:Dict}) {
  const [teams, setTeams] = useState<any[]>([]);
  const [agents, setAgents] = useState<any[]>([]);
  const [roles, setRolesList] = useState<any[]>([]);
  const [selected, setSelected] = useState<any|null>(null);
  const [err, setErr] = useState('');
  const [busy, setBusy] = useState('');
  const [objective, setObjective] = useState('Research a niche market and prepare a launch plan for a new product.');
  const [proposal, setProposal] = useState<any|null>(null);
  const [newTeamName, setNewTeamName] = useState('');

  const load = async () => {
    try {
      const [t,a,r] = await Promise.all([api.get('/api/teams'), api.get('/api/agents'), api.get('/api/roles')]);
      setTeams(t.data||[]); setAgents(a.data||[]); setRolesList(r.data||[]);
      if (selected) {
        const fresh = (t.data||[]).find((x:any)=>x.id===selected.id);
        if (fresh) setSelected(fresh);
      } else if ((t.data||[]).length) setSelected(t.data[0]);
    } catch(e:any) { setErr(e.message); }
  };
  useEffect(()=>{ load(); }, [ctx.workspace?.id, ctx.project?.id]); // eslint-disable-line

  const createTeam = async (mode:string, fromProposal?:any) => {
    setBusy('create'); setErr('');
    try {
      const body:any = { name: fromProposal?.name || newTeamName || 'New Agent Team', mode, objective, description: fromProposal?.description || '', members: fromProposal?.members || [] };
      const r:any = await api.post('/api/teams', body);
      setNewTeamName(''); setProposal(null);
      await load(); setSelected(r.data);
    } catch(e:any) { setErr(e.message); } finally { setBusy(''); }
  };
  const propose = async () => {
    setBusy('propose'); setErr('');
    try { const r:any = await api.post('/api/teams/propose', {objective}); setProposal(r.data); } catch(e:any){ setErr(e.message); } finally { setBusy(''); }
  };
  const saveTeam = async (patch:Dict) => {
    if (!selected) return;
    try { const r:any = await api.put(`/api/teams/${selected.id}`, patch); setSelected(r.data); await load(); } catch(e:any){ setErr(e.message); }
  };
  const addMember = async (agentId?:number, roleKey?:string) => {
    if (!selected) return;
    setErr('');
    try { const r:any = await api.post(`/api/teams/${selected.id}/members`, {agent_definition_id: agentId||null, role_key: roleKey||agents.find(a=>a.id===agentId)?.role_key||'specialist'}); setSelected(r.data); await load(); } catch(e:any){ setErr(e.message); }
  };
  const removeMember = async (id:number) => { if (!selected) return; const r:any = await api.del(`/api/teams/${selected.id}/members/${id}`); setSelected(r.data); await load(); };
  const moveMember = async (id:number, dir:-1|1) => {
    if (!selected) return;
    const ids = selected.members.map((m:any)=>m.id);
    const i = ids.indexOf(id); const j = i+dir; if (i<0||j<0||j>=ids.length) return;
    [ids[i], ids[j]] = [ids[j], ids[i]];
    const r:any = await api.post(`/api/teams/${selected.id}/members/reorder`, {order: ids}); setSelected(r.data); await load();
  };
  const updateMember = async (id:number, patch:Dict) => { if (!selected) return; const r:any = await api.put(`/api/teams/${selected.id}/members/${id}`, patch); setSelected(r.data); await load(); };
  const testTeam = async () => { if (!selected) return; setBusy('test'); try { const r:any = await api.post(`/api/teams/${selected.id}/test`, {}); alert(`Team check: ${r.data.passed ? 'PASSED' : 'ISSUES FOUND'} (score ${r.data.score}/100)\n\n` + r.data.checks.map((c:any)=>`${c.passed?'PASS':'-'} ${c.name}: ${c.detail}`).join('\n')); } catch(e:any){ setErr(e.message);} finally{setBusy('');} };
  const deleteTeam = async () => { if (!selected || !confirm(`Delete team "${selected.name}"?`)) return; await api.del(`/api/teams/${selected.id}`); setSelected(null); await load(); };

  return <div className="page">
    <PageHead title="Agent Team Studio" sub="Assemble human-supervised agent teams. Use automatic proposals or manual control." right={<div className="row">
      <Btn onClick={propose} disabled={busy==='propose'}>{busy==='propose'?'Analyzing...':'Auto-propose team'}</Btn>
      <Btn kind="primary" onClick={()=>createTeam('manual')}>New team</Btn>
    </div>} />
    {err && <div className="banner banner-bad">{err}</div>}
    <div className="grid-2" style={{gridTemplateColumns:'340px 1fr'}}>
      <Card title="Teams" sub={`${teams.length} team(s)`} right={<span className="muted small">Workspace</span>}>
        <div className="list">
          {teams.map((t:any)=>(<div key={t.id} className={cx('list-row row-click', selected?.id===t.id && 'row-selected')} onClick={()=>setSelected(t)}>
            <div><div className="list-title">{t.name}</div><div className="muted small">{t.mode} - {t.member_count} members</div></div>
            <Badge status={t.status||'draft'} />
          </div>))}
          {!teams.length && <div className="muted" style={{padding:16}}>No teams yet.</div>}
        </div>
        <div className="divider"/>
        <Field label="Mission objective (used for auto-proposal)">
          <TextArea value={objective} onChange={e=>setObjective(e.target.value)} rows={4} />
        </Field>
        <Field label="New team name"><Input value={newTeamName} onChange={e=>setNewTeamName(e.target.value)} placeholder="e.g. Launch Planning Team"/></Field>
      </Card>

      <div className="stack">
        {proposal && <Card title="Proposed team" sub={`Confidence ${Math.round((proposal.confidence||0)*100)}% - ${proposal.rationale || ''}`} right={<div className="row"><Btn small onClick={()=>setProposal(null)}>Dismiss</Btn><Btn small kind="primary" onClick={()=>createTeam('automatic', proposal)}>Create this team</Btn></div>}>
          <div className="chips">{(proposal.signals||[]).map((s:any,i:number)=><span className="chip" key={i}>{s.domain}: {s.hits?.join(', ')}</span>)}</div>
          <div className="table-wrap" style={{marginTop:10}}><table className="table"><thead><tr><th>Role</th><th>Agent</th><th>Responsibilities</th></tr></thead><tbody>
            {(proposal.members||[]).map((m:any,i:number)=>(<tr key={i}><td><Badge status="active" label={m.role_key}/></td><td>{agents.find(a=>a.id===m.agent_definition_id)?.name || m.name}</td><td className="muted small">{m.responsibilities}</td></tr>))}
          </tbody></table></div>
          {proposal.recommended_additions?.length>0 && <div className="muted small" style={{marginTop:10}}><strong>Recommended additions:</strong> {proposal.recommended_additions.map((r:any)=>`${r.role_key} (${r.reason})`).join(' - ')}</div>}
        </Card>}

        {selected ? <Card title={selected.name} sub={`${selected.mode} mode - ${selected.member_count} members - ${selected.missing_agents||0} missing agents`} right={<div className="row">
          <Btn small onClick={testTeam} disabled={busy==='test'}>{busy==='test'?'Testing...':'Test team'}</Btn>
          <Btn small kind="danger" onClick={deleteTeam}>Delete</Btn>
        </div>}>
          <div className="grid-3">
            <Field label="Team name"><Input value={selected.name} onChange={e=>setSelected({...selected,name:e.target.value})} onBlur={e=>saveTeam({name:e.target.value})}/></Field>
            <Field label="Assignment mode">
              <Select value={selected.mode} onChange={e=>saveTeam({mode:e.target.value})}>
                <option value="manual">Manual</option><option value="automatic">Automatic</option><option value="hybrid">Hybrid</option>
              </Select>
            </Field>
            <Field label="Status">
              <Select value={selected.status||'draft'} onChange={e=>saveTeam({status:e.target.value})}>
                <option value="draft">Draft</option><option value="proposed">Proposed</option><option value="confirmed">Confirmed</option>
              </Select>
            </Field>
          </div>
          <Field label="Objective / mission"><TextArea rows={2} value={selected.objective||''} onChange={e=>setSelected({...selected,objective:e.target.value})} onBlur={e=>saveTeam({objective:e.target.value})}/></Field>
          <div className="divider"/>
          <div className="row" style={{justifyContent:'space-between', marginBottom:8}}>
            <div className="section-title">Team members (drag/order with arrows)</div>
            <div className="row">
              <Select id="add-agent" defaultValue="" onChange={e=>{ if(e.target.value) { addMember(Number(e.target.value)); e.target.value=''; } }}>
                <option value="">+ Add existing agent...</option>
                {agents.filter(a=>a.is_active).map((a:any)=><option key={a.id} value={a.id}>{a.name} ({a.role_key})</option>)}
              </Select>
              <Select defaultValue="" onChange={e=>{ if(e.target.value){ addMember(undefined, e.target.value); e.target.value=''; } }}>
                <option value="">+ Add empty role...</option>
                {roles.map((r:any)=><option key={r.key} value={r.key}>{r.name}</option>)}
              </Select>
            </div>
          </div>
          <div className="table-wrap"><table className="table"><thead><tr><th>#</th><th>Agent</th><th>Role</th><th>Model</th><th>Responsibilities</th><th>Tools</th><th></th></tr></thead><tbody>
            {(selected.members||[]).map((m:any, idx:number)=>(<tr key={m.id}>
              <td className="mono muted">{idx+1}</td>
              <td>
                <Select value={m.agent_definition_id || ''} onChange={e=>updateMember(m.id, {agent_definition_id: e.target.value?Number(e.target.value):null})}>
                  <option value="">(unassigned)</option>
                  {agents.map((a:any)=><option key={a.id} value={a.id}>{a.name}</option>)}
                </Select>
                <div className="muted small">{m.name}</div>
              </td>
              <td><Select value={m.role_key} onChange={e=>updateMember(m.id, {role_key: e.target.value})}>{roles.map((r:any)=><option key={r.key} value={r.key}>{r.name}</option>)}</Select></td>
              <td className="muted small">{m.agent?.model || '-'}{m.agent?.simulated ? <span className="pill-sim" style={{marginLeft:6}}>SIM</span>:''}</td>
              <td><Input value={m.responsibilities||''} onChange={e=>{ const ms=selected.members.map((x:any)=>x.id===m.id?{...x,responsibilities:e.target.value}:x); setSelected({...selected,members:ms}); }} onBlur={e=>updateMember(m.id,{responsibilities:e.target.value})} /></td>
              <td className="muted small">{(m.agent?.tools||[]).slice(0,3).join(', ') || '-'}</td>
              <td>
                <div className="row cell-actions">
                  <button className="icon-btn" title="Move up" onClick={()=>moveMember(m.id,-1)}><Icon name="arrowUp" size={14} /></button>
                  <button className="icon-btn" title="Move down" onClick={()=>moveMember(m.id,1)}><Icon name="chevronDown" size={14} /></button>
                  <button className="icon-btn danger" title="Remove" onClick={()=>removeMember(m.id)}><Icon name="close" size={14} /></button>
                </div>
              </td>
            </tr>))}
          </tbody></table></div>
          {!selected.members?.length && <Empty title="No members yet" body="Add agents from the roster or use Auto-propose to build a team for the objective." />}
        </Card> : <Card><Empty title="Select a team" body="Choose a team from the left, or create one manually / from an automatic proposal." /></Card>}
      </div>
    </div>
  </div>;
}

const NODE_W = 210;
const NODE_H = 86;
const PALETTE = [
  {type:'agent', label:'Agent', color:'#1f6a56'},
  {type:'approval', label:'Human Approval', color:'#b46c16'},
  {type:'tool', label:'Tool Action', color:'#2d6a9f'},
  {type:'condition', label:'Condition', color:'#7a5fa8'},
  {type:'join', label:'Join / Merge', color:'#6f6a5f'},
  {type:'end', label:'End', color:'#b1443a'},
];

function WorkflowBuilderPage({ctx, navState}:{ctx:Dict; navState?:Dict}) {
  const [workflows, setWorkflows] = useState<any[]>([]);
  const [selected, setSelected] = useState<any|null>(null);
  const [defn, setDefn] = useState<any>({nodes:[], edges:[], settings:{}});
  const [agents, setAgents] = useState<any[]>([]);
  const [tools, setTools] = useState<any[]>([]);
  const [err, setErr] = useState('');
  const [saving, setSaving] = useState(false);
  const [valid, setValid] = useState<any>(null);
  const [selNode, setSelNode] = useState<string|null>(null);
  const [connectFrom, setConnectFrom] = useState<string|null>(null);
  const [templates, setTemplates] = useState<any[]>([]);
  const [dirty, setDirty] = useState(false);
  const canvasRef = useRef<HTMLDivElement|null>(null);
  const dragRef = useRef<any>(null);

  const load = async (pickId?:number) => {
    const [w,a,t,tmpl] = await Promise.all([api.get('/api/workflows'), api.get('/api/agents'), api.get('/api/tools'), api.get('/api/workflows/templates')]);
    setWorkflows(w.data||[]); setAgents(a.data||[]); setTools(t.data||[]); setTemplates(tmpl.data||[]);
    const id = pickId || selected?.id || navState?.workflowId || (w.data||[])[0]?.id;
    if (id) await openWorkflow(id);
  };
  const openWorkflow = async (id:number) => {
    const r:any = await api.get(`/api/workflows/${id}`);
    setSelected(r.data); setDefn(r.data.definition || {nodes:[],edges:[],settings:{}});
    setValid(r.data.validation || null); setSelNode(null); setConnectFrom(null); setDirty(false); setErr('');
  };
  useEffect(()=>{ load().catch((e:any)=>setErr(e.message)); }, [ctx.workspace?.id]); // eslint-disable-line

  const nodeMap = useMemo(()=>Object.fromEntries((defn.nodes||[]).map((n:any)=>[n.id,n])), [defn]);
  const selectedNode = selNode ? nodeMap[selNode] : null;

  const mutateDefn = (next:any) => { setDefn(next); setDirty(true); setValid(null); };
  const addNode = (type:string) => {
    const label = PALETTE.find(p=>p.type===type)?.label || type;
    const n:any = { id: uid(type), type, name: label, x: 80 + (defn.nodes.length%5)*40, y: 80 + (defn.nodes.length%6)*30, config:{} };
    if (type==='agent') n.config = { agent_id: agents[0]?.id || null, role_key: agents[0]?.role_key || 'specialist', instructions:'', tools:[], limits:{max_retries:1,timeout_s:90,max_tokens:1400,temperature:0.3} };
    if (type==='approval') n.config = { reason:'Human approval required before continuing.', risks:['Review output before proceeding.'], affected_resources:[], revise_node:'', action:'approve_step' };
    if (type==='tool') n.config = { tool_slug: tools[0]?.slug || 'knowledge_search', args:{} };
    if (type==='condition') n.config = { field:'last.score', operator:'gte', value:75, on_false_revise_node:'', max_revisions:2 };
    if (type==='end') n.config = { outcome:'success' };
    mutateDefn({...defn, nodes:[...defn.nodes, n]}); setSelNode(n.id);
  };
  const updateNode = (id:string, patch:any) => {
    mutateDefn({...defn, nodes: defn.nodes.map((n:any)=> n.id===id ? {...n, ...patch, config: {...n.config, ...(patch.config||{})}} : n)});
  };
  const deleteNode = (id:string) => {
    mutateDefn({...defn, nodes: defn.nodes.filter((n:any)=>n.id!==id), edges: defn.edges.filter((e:any)=>e.source!==id && e.target!==id)});
    if (selNode===id) setSelNode(null);
  };
  const addEdge = (source:string, target:string) => {
    if (!source || !target || source===target) return;
    if (defn.edges.some((e:any)=>e.source===source && e.target===target && !e.label)) return;
    const src = nodeMap[source];
    let label = '';
    if (src?.type === 'condition') {
      const hasTrue = defn.edges.some((e:any)=>e.source===source && e.label==='true');
      label = hasTrue ? 'false' : 'true';
    }
    mutateDefn({...defn, edges:[...defn.edges, {id: uid('e'), source, target, label}]});
  };
  const deleteEdge = (id:string) => mutateDefn({...defn, edges: defn.edges.filter((e:any)=>e.id!==id)});
  const onNodeMouseDown = (e:React.MouseEvent, node:any) => {
    if ((e.target as HTMLElement).closest('button')) return;
    e.stopPropagation();
    setSelNode(node.id);
    if (connectFrom && connectFrom !== node.id) { addEdge(connectFrom, node.id); setConnectFrom(null); return; }
    const startX = e.clientX, startY = e.clientY, ox = node.x, oy = node.y;
    dragRef.current = {id: node.id, startX, startY, ox, oy};
    const move = (ev:MouseEvent) => {
      if (!dragRef.current) return;
      const dx = ev.clientX - dragRef.current.startX, dy = ev.clientY - dragRef.current.startY;
      setDefn((d:any)=>({...d, nodes: d.nodes.map((n:any)=> n.id===node.id ? {...n, x: Math.max(10, ox+dx), y: Math.max(10, oy+dy)} : n)}));
      setDirty(true);
    };
    const up = () => { window.removeEventListener('mousemove', move); window.removeEventListener('mouseup', up); dragRef.current=null; };
    window.addEventListener('mousemove', move); window.addEventListener('mouseup', up);
  };

  const save = async () => {
    if (!selected) return;
    setSaving(true); setErr('');
    try {
      const r:any = await api.put(`/api/workflows/${selected.id}`, {name:selected.name, description:selected.description, definition:defn});
      setSelected(r.data); setDefn(r.data.definition); setValid(r.data.validation); setDirty(false);
      await load(selected.id);
    } catch(e:any) { setErr(e?.body?.detail?.message || e.message); if (e?.body?.detail?.validation) setValid(e.body.detail.validation); }
    finally { setSaving(false); }
  };
  const validateNow = async () => {
    if (!selected) return;
    const r:any = await api.post(`/api/workflows/${selected.id}/validate`, {definition:defn});
    setValid(r.data);
  };
  const runNow = async () => {
    if (!selected) return;
    try {
      if (dirty) await save();
      const objective = prompt('Run objective (what should the agents accomplish)?', selected.description || 'Research a niche market and prepare a launch plan for a new product.');
      if (objective === null) return;
      const r:any = await api.post('/api/runs', {workflow_id: selected.id, objective, simulation: true});
      window.location.hash = `#/runs?run=${r.data.id}`;
      window.dispatchEvent(new HashChangeEvent('hashchange'));
    } catch(e:any) { setErr(e?.body?.detail?.message || e.message); }
  };
  const createFromTemplate = async (tmpl:any) => {
    try {
      const r:any = await api.post('/api/workflows', {name: tmpl.name, description: tmpl.description, category: tmpl.category, definition: tmpl.definition});
      await load(r.data.id);
    } catch(e:any) { setErr(e?.body?.detail?.message || e.message); }
  };
  const newBlank = async () => {
    const name = prompt('Workflow name', 'New Workflow'); if (!name) return;
    const def = {nodes:[{id:uid('trigger'), type:'trigger', name:'Trigger', x:60, y:260, config:{}}], edges:[], settings:{max_cost_usd:2,max_tokens:80000,max_steps:60,complexity:'complex'}};
    const r:any = await api.post('/api/workflows', {name, description:'', definition:def});
    await load(r.data.id);
  };

  const nodeColor = (n:any) => n.type==='trigger' ? '#2d6a9f' : n.type==='agent' ? '#1f6a56' : n.type==='approval' ? '#b46c16' : n.type==='tool' ? '#2d6a9f' : n.type==='condition' ? '#7a5fa8' : n.type==='join' ? '#6f6a5f' : '#b1443a';

  return <div className="page" style={{paddingBottom:8}}>
    <PageHead title="Workflow Builder" sub="Design multi-agent workflows with approvals, conditions, tools and human gates." right={<div className="row">
      <Btn onClick={newBlank}>New blank</Btn>
      <Btn onClick={validateNow}>Validate</Btn>
      <Btn onClick={save} disabled={!selected || saving}>{saving?'Saving...':dirty?'Save *':'Save'}</Btn>
      <Btn kind="primary" onClick={runNow} disabled={!selected}>Run (simulation)</Btn>
    </div>} />
    {err && <div className="banner banner-bad">{err}</div>}
    <div className="builder-layout">
      <div className="builder-left">
        <Card title="Workflows" sub="Select a workflow">
          <div className="list" style={{maxHeight:220, overflow:'auto'}}>
            {workflows.map((w:any)=>(<div key={w.id} className={cx('list-row row-click', selected?.id===w.id && 'row-selected')} onClick={()=>openWorkflow(w.id)}>
              <div><div className="list-title">{w.name}</div><div className="muted small">v{w.version||1} - {w.node_count} nodes</div></div>
              <Badge status={w.valid?'ready':'draft'} label={w.valid?'valid':'needs fixes'} />
            </div>))}
          </div>
        </Card>
        <Card title="Node palette" sub="Click to add">
          <div className="palette">
            {PALETTE.map(p=>(<button key={p.type} className="palette-item" onClick={()=>addNode(p.type)}><span className="palette-dot" style={{background:p.color}}/> {p.label}</button>))}
          </div>
          <div className="muted small" style={{marginTop:10}}>Tip: click "Connect from..." on a node, then click a target node to create an edge. Condition nodes create true/false branches.</div>
        </Card>
        <Card title="Templates" sub="Start from a working pattern">
          <div className="list">
            {templates.map((t:any)=>(<div key={t.key} className="list-row">
              <div><div className="list-title">{t.name}</div><div className="muted small">{t.description}</div></div>
              <Btn small onClick={()=>createFromTemplate(t)}>Use</Btn>
            </div>))}
          </div>
        </Card>
      </div>

      <div className="builder-center">
        <div className="canvas-wrap">
          <div className="canvas-head">
            <div>{selected ? <><strong>{selected.name}</strong> <span className="muted small">v{selected.version || selected.versions?.[0]?.version || 1} - {defn.nodes?.length||0} nodes - {defn.edges?.length||0} edges {dirty?' -  unsaved':''}</span></> : 'No workflow selected'}</div>
            <div className="muted small">{connectFrom ? `Connecting from ${nodeMap[connectFrom]?.name || connectFrom}... click a target node` : 'Drag nodes. Click to configure.'}</div>
          </div>
          <div className="canvas" ref={canvasRef} onMouseDown={(e)=>{ if(e.target===canvasRef.current) { setSelNode(null); setConnectFrom(null); } }}>
            <svg className="edges-svg">
              <defs><marker id="arrow" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto"><path d="M0,0 L8,4 L0,8 z" fill="#a8a398"/></marker></defs>
              {(defn.edges||[]).map((e:any)=>{
                const a=nodeMap[e.source], b=nodeMap[e.target]; if(!a||!b) return null;
                const x1=a.x+NODE_W, y1=a.y+NODE_H/2, x2=b.x, y2=b.y+NODE_H/2;
                const mx=(x1+x2)/2;
                const d=`M ${x1} ${y1} C ${mx} ${y1}, ${mx} ${y2}, ${x2} ${y2}`;
                return <g key={e.id}>
                  <path d={d} stroke="#b5b0a4" strokeWidth="1.6" fill="none" markerEnd="url(#arrow)" />
                  {e.label && <text x={mx} y={(y1+y2)/2 - 6} fill="#56534c" fontSize="11" textAnchor="middle">{e.label}</text>}
                  <circle cx={mx} cy={(y1+y2)/2} r="8" fill="transparent" onClick={()=>deleteEdge(e.id)} style={{cursor:'pointer'}} />
                </g>;
              })}
            </svg>
            {(defn.nodes||[]).map((n:any)=>(
              <div key={n.id} className={cx('wf-node', selNode===n.id && 'selected', connectFrom===n.id && 'connecting')}
                   style={{left:n.x, top:n.y, width:NODE_W, height:NODE_H, borderColor: nodeColor(n)+'88'}} onMouseDown={(e)=>onNodeMouseDown(e,n)}>
                <div className="wf-node-top"><span className="wf-node-type" style={{color:nodeColor(n)}}>{n.type}</span>{n.type!=='trigger' && <button className="icon-btn danger" title="Delete node" onClick={(e)=>{e.stopPropagation(); deleteNode(n.id);}}><Icon name="close" size={13} /></button>}</div>
                <div className="wf-node-name">{n.name}</div>
                <div className="wf-node-meta">{n.type==='agent' ? (agents.find(a=>a.id===n.config?.agent_id)?.name || n.config?.role_key || 'agent') : n.type==='approval' ? 'human gate' : n.type==='tool' ? (n.config?.tool_slug||'tool') : n.type==='condition' ? `${n.config?.field||'field'} ${n.config?.operator||'>='} ${n.config?.value ?? ''}` : n.type==='end' ? (n.config?.outcome||'end') : n.type}
                </div>
                <div className="wf-node-actions">
                  <button className="mini-link" onClick={(e)=>{e.stopPropagation(); setConnectFrom(n.id);}}>Connect from...</button>
                </div>
              </div>
            ))}
          </div>
        </div>
        <Card title="Validation & run readiness" sub={valid ? (valid.valid ? 'Workflow is valid.' : `${valid.errors?.length||0} error(s), ${valid.warnings?.length||0} warning(s)`) : 'Run validation before deployment or execution.'}>
          <div className="list">
            {(valid?.issues||[]).map((it:any, i:number)=>(<div className="list-row" key={i}><div><div className="list-title" style={{color: it.level==='error' ? '#b1443a' : '#9c5d15'}}>{it.level}</div><div className="muted small">{it.message}{it.node_id?` (${it.node_id})`:''}</div></div></div>))}
            {!valid && <div className="muted small">No validation run yet.</div>}
            {valid && !valid.issues?.length && <div className="muted small">No issues found.</div>}
          </div>
        </Card>
      </div>

      <div className="builder-right">
        <Card title="Inspector" sub={selectedNode ? `${selectedNode.type} node` : 'Select a node'}>
          {selectedNode ? <div className="stack">
            <Field label="Name"><Input value={selectedNode.name} onChange={e=>updateNode(selectedNode.id,{name:e.target.value})}/></Field>
            <div className="muted small mono">id: {selectedNode.id}</div>
            {selectedNode.type==='agent' && <>
              <Field label="Agent"><Select value={selectedNode.config?.agent_id||''} onChange={e=>{ const aid=e.target.value?Number(e.target.value):null; const a=agents.find(x=>x.id===aid); updateNode(selectedNode.id,{config:{agent_id:aid, role_key:a?.role_key||selectedNode.config?.role_key}}); }}>
                <option value="">(unassigned - use role)</option>{agents.map((a:any)=><option key={a.id} value={a.id}>{a.name} ({a.role_key})</option>)}
              </Select></Field>
              <Field label="Role"><Select value={selectedNode.config?.role_key||'specialist'} onChange={e=>updateNode(selectedNode.id,{config:{role_key:e.target.value}})}>{Array.from(new Set(agents.map((a:any)=>a.role_key))).map((rk:any)=><option key={rk} value={rk}>{rk}</option>)}</Select></Field>
              <Field label="Instructions"><TextArea rows={5} value={selectedNode.config?.instructions||''} onChange={e=>updateNode(selectedNode.id,{config:{instructions:e.target.value}})} /></Field>
              <div className="grid-2">
                <Field label="Max retries"><Input type="number" min={0} max={5} value={selectedNode.config?.limits?.max_retries ?? 1} onChange={e=>updateNode(selectedNode.id,{config:{limits:{...(selectedNode.config?.limits||{}), max_retries:Number(e.target.value)}}})} /></Field>
                <Field label="Max tokens"><Input type="number" min={1} max={32000} value={selectedNode.config?.limits?.max_tokens ?? 1400} onChange={e=>updateNode(selectedNode.id,{config:{limits:{...(selectedNode.config?.limits||{}), max_tokens:Number(e.target.value)}}})} /></Field>
              </div>
            </>}
            {selectedNode.type==='approval' && <>
              <Field label="Reason"><TextArea rows={3} value={selectedNode.config?.reason||''} onChange={e=>updateNode(selectedNode.id,{config:{reason:e.target.value}})} /></Field>
              <Field label="Revise target node id (optional)"><Input value={selectedNode.config?.revise_node||''} onChange={e=>updateNode(selectedNode.id,{config:{revise_node:e.target.value}})} placeholder="node id to send back on changes_requested" /></Field>
            </>}
            {selectedNode.type==='tool' && <>
              <Field label="Tool"><Select value={selectedNode.config?.tool_slug||''} onChange={e=>updateNode(selectedNode.id,{config:{tool_slug:e.target.value}})}>{tools.map((t:any)=><option key={t.id} value={t.slug}>{t.name} ({t.mode})</option>)}</Select></Field>
              <Field label="Args (JSON)"><TextArea rows={6} value={JSON.stringify(selectedNode.config?.args||{}, null, 2)} onChange={e=>{ try{ updateNode(selectedNode.id,{config:{args: JSON.parse(e.target.value)}}); setErr(''); } catch { /* allow typing */ } }} /></Field>
              <div className="muted small">Use {'{{objective}}'} or {'{{upstream}}'} in string args.</div>
            </>}
            {selectedNode.type==='condition' && <>
              <Field label="Field"><Input value={selectedNode.config?.field||''} onChange={e=>updateNode(selectedNode.id,{config:{field:e.target.value}})} placeholder="last.score" /></Field>
              <div className="grid-2">
                <Field label="Operator"><Select value={selectedNode.config?.operator||'gte'} onChange={e=>updateNode(selectedNode.id,{config:{operator:e.target.value}})}>{['gte','gt','lte','lt','eq','neq','contains','exists'].map(o=><option key={o} value={o}>{o}</option>)}</Select></Field>
                <Field label="Value"><Input value={String(selectedNode.config?.value ?? '')} onChange={e=>updateNode(selectedNode.id,{config:{value: e.target.value===''? '': (isNaN(Number(e.target.value))? e.target.value:Number(e.target.value))}})} /></Field>
              </div>
              <Field label="On false: revise node id"><Input value={selectedNode.config?.on_false_revise_node||''} onChange={e=>updateNode(selectedNode.id,{config:{on_false_revise_node:e.target.value}})} /></Field>
              <Field label="Max revisions"><Input type="number" min={0} max={5} value={selectedNode.config?.max_revisions ?? 0} onChange={e=>updateNode(selectedNode.id,{config:{max_revisions:Number(e.target.value)}})} /></Field>
            </>}
            {selectedNode.type==='end' && <Field label="Outcome"><Select value={selectedNode.config?.outcome||'success'} onChange={e=>updateNode(selectedNode.id,{config:{outcome:e.target.value}})}><option value="success">success</option><option value="escalated">escalated</option></Select></Field>}
            {selectedNode.type==='trigger' && <div className="muted small">Trigger starts the run. Connect it to the first agent/action node.</div>}
          </div> : <div className="muted small">Select a node on the canvas to edit its configuration. Use "Connect from..." then click a target to draw edges. Click an edge midpoint to delete it.</div>}
        </Card>
      </div>
    </div>
  </div>;
}

function RunsPage({ctx, navState}:{ctx:Dict; navState?:Dict}) {
  const [runs, setRuns] = useState<any[]>([]);
  const [selected, setSelected] = useState<any|null>(null);
  const [err, setErr] = useState('');
  const [busy, setBusy] = useState('');

  const loadRuns = async () => { const r:any = await api.get('/api/runs?limit=100'); setRuns(r.data||[]); return r.data||[]; };
  const loadRun = async (id:number) => { const r:any = await api.get(`/api/runs/${id}`); setSelected(r.data); };
  const refresh = async () => {
    try {
      const list = await loadRuns();
      const wanted = navState?.runId || selected?.id || list[0]?.id;
      if (wanted) await loadRun(Number(wanted));
    } catch(e:any) { setErr(e.message); }
  };
  useEffect(()=>{ refresh(); const t=setInterval(refresh, 2500); return ()=>clearInterval(t); }, [ctx.workspace?.id, navState?.runId]); // eslint-disable-line

  const act = async (action:string) => {
    if (!selected) return; setBusy(action); setErr('');
    try { const r:any = await api.post(`/api/runs/${selected.id}/${action}`, {}); setSelected(r.data); await loadRuns(); }
    catch(e:any){ setErr(e.message); } finally { setBusy(''); }
  };

  const tasks = selected?.tasks || [];
  const msgs = selected?.messages || [];
  const events = selected?.events || [];
  return <div className="page">
    <PageHead title="Runs & Tasks" sub="Monitor execution, inspect agent outputs, and control live runs." right={selected && <div className="row">
      <Btn small onClick={()=>act('pause')} disabled={busy!=='' || !['running','queued'].includes(selected.status)}>Pause</Btn>
      <Btn small onClick={()=>act('resume')} disabled={busy!=='' || !['paused','waiting_approval','failed','escalated'].includes(selected.status)}>Resume</Btn>
      <Btn small kind="danger" onClick={()=>act('cancel')} disabled={busy!=='' || ['completed','cancelled','failed','escalated'].includes(selected.status)}>Cancel</Btn>
      <Btn small onClick={()=>act('replay')} disabled={busy!==''}>Replay</Btn>
    </div>} />
    {err && <div className="banner banner-bad">{err}</div>}
    <div className="grid-2" style={{gridTemplateColumns:'360px 1fr'}}>
      <Card title="Run history" sub="Newest first">
        <div className="list" style={{maxHeight:'70vh', overflow:'auto'}}>
          {runs.map((r:any)=>(<div key={r.id} className={cx('list-row row-click', selected?.id===r.id && 'row-selected')} onClick={()=>loadRun(r.id)}>
            <div><div className="list-title">#{r.id} - {r.workflow_name || 'Workflow'}</div>
              <div className="muted small">{(r.objective||'').slice(0,80)}</div>
              <div className="muted small">{r.simulation ? 'SIMULATED' : 'LIVE'} - {fmtMoney(r.total_cost)} - {r.node_progress?.done||0}/{r.node_progress?.total||0} steps</div>
            </div>
            <Badge status={r.status} />
          </div>))}
          {!runs.length && <div className="muted" style={{padding:16}}>No runs yet.</div>}
        </div>
      </Card>
      <div className="stack">
        {selected ? <>
          <Card title={`Run #${selected.id} - ${selected.workflow_name || ''}`} sub={selected.objective} right={<div className="row"><Badge status={selected.status}/>{selected.simulation && <span className="pill-sim">SIMULATED</span>}</div>}>
            <div className="stats-grid" style={{gridTemplateColumns:'repeat(5,1fr)'}}>
              <Stat label="Progress" value={`${selected.node_progress?.percent||0}%`} sub={`${selected.node_progress?.done||0}/${selected.node_progress?.total||0} nodes`} />
              <Stat label="Tokens" value={Number(selected.total_tokens||0).toLocaleString()} sub="estimated where simulated" />
              <Stat label="Cost" value={fmtMoney(selected.total_cost)} sub="provider-reported / estimated" />
              <Stat label="Duration" value={fmtMs(selected.duration_ms)} sub={selected.started_at ? `started ${relative(selected.started_at)}` : 'not started'} />
              <Stat label="Approvals" value={selected.approval_count||0} sub={selected.pending_approvals?.length? `${selected.pending_approvals.length} pending`:'none pending'} tone={selected.pending_approvals?.length?'warn':'muted'} />
            </div>
            {selected.stop_reason && <div className="banner" style={{marginTop:10}}>{selected.stop_reason}</div>}
            {selected.error && <div className="banner banner-bad" style={{marginTop:10}}>{selected.error}</div>}
          </Card>

          <div className="grid-2">
            <Card title="Task / node states" sub="Live workflow progress">
              <div className="list">
                {tasks.map((t:any)=>(<div className="list-row" key={t.id}>
                  <div style={{flex:1}}>
                    <div className="list-title">{t.title} <span className="muted small mono">({t.node_id})</span></div>
                    <div className="muted small">{t.agent_name || t.role_key || t.description || ''}</div>
                    {t.error && <div className="small" style={{color:'#b1443a', marginTop:4}}>{t.error}</div>}
                  </div>
                  <div className="list-right"><Badge status={t.status}/>{t.retries ? <span className="muted small">retry {t.retries}</span>:null}</div>
                </div>))}
              </div>
            </Card>
            <Card title="Agent outputs / messages" sub="Most recent first">
              <div className="list" style={{maxHeight:360, overflow:'auto'}}>
                {msgs.map((m:any)=>(<div className="list-row" key={m.id} style={{alignItems:'flex-start'}}>
                  <div style={{flex:1}}>
                    <div className="list-title">{m.from_agent} <span className="muted small"> to {m.to_agent}</span></div>
                    <pre className="output-pre">{(m.content||'').slice(0,1200)}</pre>
                  </div>
                  <div className="muted small">{relative(m.created_at)}</div>
                </div>))}
                {!msgs.length && <div className="muted" style={{padding:16}}>No agent messages yet.</div>}
              </div>
            </Card>
          </div>

          <Card title="Execution trace" sub="Events and system actions (newest first)">
            <div className="table-wrap" style={{maxHeight:320, overflow:'auto'}}><table className="table"><thead><tr><th>Time</th><th>Level</th><th>Type</th><th>Actor</th><th>Message</th></tr></thead><tbody>
              {events.slice(0,120).map((e:any)=>(<tr key={e.id}><td className="muted small mono">{fmtShort(e.created_at)}</td><td><Badge status={e.level==='error'?'failed':e.level==='warning'?'warning':'completed'} label={e.level}/></td><td className="mono small">{e.type}</td><td className="small">{e.actor}</td><td className="small">{e.message}</td></tr>))}
            </tbody></table></div>
          </Card>

          <Card title="Final output" sub="Latest deliverable/result payload">
            {selected.result?.deliverable_markdown || selected.result?.summary
              ? <pre className="output-pre" style={{maxHeight:380}}>{selected.result?.deliverable_markdown || selected.result?.summary}</pre>
              : <div className="muted">No final output yet.</div>}
          </Card>
        </> : <Card><Empty title="Select a run" body="Choose a run to inspect progress, messages, approvals and outputs." /></Card>}
      </div>
    </div>
  </div>;
}

function ApprovalsPage({ctx, navState}:{ctx:Dict; navState?:Dict}) {
  const [items, setItems] = useState<any[]>([]);
  const [selected, setSelected] = useState<any|null>(null);
  const [filter, setFilter] = useState('pending');
  const [note, setNote] = useState('');
  const [err, setErr] = useState('');
  const load = async () => {
    const r:any = await api.get(`/api/approvals${filter && filter!=='all' ? `?status=${filter}`:''}`);
    setItems(r.data||[]);
    const wanted = navState?.approvalId || selected?.id;
    if (wanted) {
      const d:any = await api.get(`/api/approvals/${wanted}`).catch(()=>null);
      if (d?.data) setSelected(d.data);
    } else if (!selected && (r.data||[]).length) setSelected(r.data[0]);
  };
  useEffect(()=>{ load().catch((e:any)=>setErr(e.message)); const t=setInterval(()=>load().catch(()=>{}), 4000); return ()=>clearInterval(t); }, [ctx.workspace?.id, filter]); // eslint-disable-line
  const decide = async (decision:string) => {
    if (!selected) return; setErr('');
    try {
      const r:any = await api.post(`/api/approvals/${selected.id}/decide`, {decision, note, resume_run: decision==='approved'});
      setNote(''); setSelected(r.data.approval); await load();
      if (r.data.run) alert(`Approval ${decision}. Run #${r.data.run.id} resumed.`);
    } catch(e:any) { setErr(e.message); }
  };
  return <div className="page">
    <PageHead title="Approval Center" sub="Human-in-the-loop control. No protected action executes without an approved server-side record." />
    {err && <div className="banner banner-bad">{err}</div>}
    <div className="grid-2" style={{gridTemplateColumns:'420px 1fr'}}>
      <Card title="Requests" sub="Pending first" right={<Select value={filter} onChange={e=>setFilter(e.target.value)} style={{width:160}}><option value="pending">Pending</option><option value="approved">Approved</option><option value="rejected">Rejected</option><option value="changes_requested">Changes requested</option><option value="all">All</option></Select>}>
        <div className="list" style={{maxHeight:'70vh', overflow:'auto'}}>
          {items.map((a:any)=>(<div key={a.id} className={cx('list-row row-click', selected?.id===a.id && 'row-selected')} onClick={async()=>{ const d:any=await api.get(`/api/approvals/${a.id}`); setSelected(d.data); }}>
            <div><div className="list-title">{a.title}</div><div className="muted small">{a.kind} - run #{a.run_id || '-'} - {a.requesting_agent || 'system'}</div></div>
            <Badge status={a.status} />
          </div>))}
          {!items.length && <Empty title="No approvals" body={filter==='pending' ? "Nothing is waiting for human review." : "No approvals match this filter."} />}
        </div>
      </Card>
      <div className="stack">
        {selected ? <Card title={selected.title} sub={`Approval #${selected.id} - ${selected.kind}`} right={<Badge status={selected.status} />}>
          <div className="detail-grid">
            <div><div className="muted small">Requesting agent</div><div>{selected.requesting_agent || '-'}</div></div>
            <div><div className="muted small">Action</div><div className="mono small">{selected.action || '-'}</div></div>
            <div><div className="muted small">Run / node</div><div className="mono small">#{selected.run_id || '-'} / {selected.node_id || '-'}</div></div>
            <div><div className="muted small">Estimated cost</div><div>{fmtMoney(selected.estimated_cost)}</div></div>
          </div>
          <div className="divider"/>
          <div className="section-title">Reason</div>
          <div className="muted" style={{whiteSpace:'pre-wrap'}}>{selected.reason || '-'}</div>
          <div className="section-title" style={{marginTop:12}}>Risks</div>
          <ul className="plain-list">{(selected.risks||[]).map((r:any,i:number)=><li key={i}>{String(r)}</li>)}{!selected.risks?.length && <li className="muted">None listed.</li>}</ul>
          <div className="section-title" style={{marginTop:12}}>Affected resources</div>
          <div className="chips">{(selected.affected_resources||[]).map((r:any,i:number)=><span className="chip" key={i}>{String(r)}</span>)}{!selected.affected_resources?.length && <span className="muted small">None listed.</span>}</div>
          <div className="section-title" style={{marginTop:12}}>Evidence / inputs</div>
          <pre className="output-pre" style={{maxHeight:220}}>{JSON.stringify({inputs:selected.inputs, outputs:selected.outputs, evidence:selected.evidence}, null, 2)}</pre>
          {selected.decision_note && <><div className="section-title" style={{marginTop:12}}>Decision note</div><div className="muted">{selected.decision_note}</div></>}
          <div className="divider"/>
          {selected.status === 'pending' ? <>
            <Field label="Decision note (optional)"><TextArea rows={3} value={note} onChange={e=>setNote(e.target.value)} placeholder="Why you approved/rejected, or what must change..." /></Field>
            <div className="row">
              <Btn kind="primary" onClick={()=>decide('approved')}>Approve & resume run</Btn>
              <Btn kind="soft" onClick={()=>decide('changes_requested')}>Request changes</Btn>
              <Btn kind="danger" onClick={()=>decide('rejected')}>Reject</Btn>
            </div>
            <div className="muted small" style={{marginTop:8}}>Approval is enforced by the backend execution engine. Approving records the decision and resumes the run; rejecting stops the protected action.</div>
          </> : <div className="banner">This request is {selected.status}. {selected.decided_at ? `Decided ${fmtDate(selected.decided_at)}.` : ''}</div>}
        </Card> : <Card><Empty title="Select a request" body="Choose an approval request to see full context and make a decision." /></Card>}
      </div>
    </div>
  </div>;
}

function KnowledgePage({ctx}:{ctx:Dict}) {
  const [data, setData] = useState<any>({documents:[],sources:[]});
  const [memory, setMemory] = useState<any[]>([]);
  const [q, setQ] = useState('market launch plan pricing');
  const [results, setResults] = useState<any[]>([]);
  const [err, setErr] = useState('');
  const [title, setTitle] = useState('');
  const [content, setContent] = useState('');
  const [memKey, setMemKey] = useState('');
  const [memContent, setMemContent] = useState('');
  const [memLayer, setMemLayer] = useState('project');
  const load = async () => {
    const [k,m] = await Promise.all([api.get('/api/knowledge'), api.get('/api/memory')]);
    setData(k.data||{documents:[],sources:[]}); setMemory(m.data||[]);
  };
  useEffect(()=>{ load().catch((e:any)=>setErr(e.message)); }, [ctx.workspace?.id]); // eslint-disable-line
  const search = async () => { try { const r:any = await api.post('/api/knowledge/search', {query:q, top_k:5}); setResults(r.data?.results||[]);} catch(e:any){ setErr(e.message);} };
  const addDoc = async () => { try { await api.post('/api/knowledge/documents', {title, content}); setTitle(''); setContent(''); await load(); } catch(e:any){ setErr(e.message);} };
  const delDoc = async (id:number) => { if(!confirm('Delete this document and its indexed chunks?')) return; await api.del(`/api/knowledge/documents/${id}`); await load(); };
  const addMem = async () => { try { await api.post('/api/memory', {key:memKey, content:memContent, layer:memLayer, source:'manual', approved:true}); setMemKey(''); setMemContent(''); await load(); } catch(e:any){ setErr(e.message);} };
  const delMem = async (id:number) => { await api.del(`/api/memory/${id}`); await load(); };
  return <div className="page">
    <PageHead title="Knowledge & Memory" sub="RAG knowledge base, project memory and agent memory. Retrieval is local (hashed vectors) and cited." />
    {err && <div className="banner banner-bad">{err}</div>}
    <div className="grid-2">
      <Card title="Knowledge documents" sub={`${data.document_count||0} docs - ${data.chunk_count||0} chunks indexed`}>
        <div className="list" style={{maxHeight:280, overflow:'auto'}}>
          {(data.documents||[]).map((d:any)=>(<div className="list-row" key={d.id}><div><div className="list-title">{d.title}</div><div className="muted small">v{d.version} - {d.chunk_count} chunks - {d.source_name}</div></div><Btn small kind="danger" onClick={()=>delDoc(d.id)}>Delete</Btn></div>))}
        </div>
        <div className="divider"/>
        <Field label="Add document title"><Input value={title} onChange={e=>setTitle(e.target.value)} placeholder="Document title" /></Field>
        <Field label="Content (will be chunked + indexed)"><TextArea rows={6} value={content} onChange={e=>setContent(e.target.value)} placeholder="Paste knowledge content..." /></Field>
        <Btn kind="primary" onClick={addDoc} disabled={!title.trim() || content.trim().length<20}>Index document</Btn>
      </Card>
      <Card title="Semantic search" sub="Test retrieval and citations">
        <div className="row"><Input value={q} onChange={e=>setQ(e.target.value)} placeholder="Search knowledge..." /><Btn kind="primary" onClick={search}>Search</Btn></div>
        <div className="list" style={{marginTop:10}}>
          {results.map((r:any,i:number)=>(<div className="list-row" key={i} style={{alignItems:'flex-start'}}><div><div className="list-title">[{i+1}] {r.title} <span className="muted small">score {r.score}</span></div><div className="muted small">{r.ref} - {r.source_name}</div><div className="small" style={{marginTop:6, whiteSpace:'pre-wrap'}}>{r.snippet}</div></div></div>))}
          {!results.length && <div className="muted small" style={{padding:10}}>Run a search to see retrieved chunks.</div>}
        </div>
      </Card>
    </div>
    <Card title="Memory layers" sub="Agent / project / long-term memory entries (approved entries are retrievable).">
      <div className="grid-3">
        <Field label="Layer"><Select value={memLayer} onChange={e=>setMemLayer(e.target.value)}><option value="project">Project memory</option><option value="agent">Agent memory</option><option value="long_term">Long-term knowledge</option></Select></Field>
        <Field label="Key"><Input value={memKey} onChange={e=>setMemKey(e.target.value)} placeholder="e.g. launch-goal" /></Field>
        <div style={{display:'flex',alignItems:'end'}}><Btn kind="primary" onClick={addMem} disabled={!memContent.trim()}>Add memory</Btn></div>
      </div>
      <Field label="Content"><TextArea rows={3} value={memContent} onChange={e=>setMemContent(e.target.value)} placeholder="Memory content..." /></Field>
      <div className="table-wrap" style={{marginTop:10}}><table className="table"><thead><tr><th>Layer</th><th>Key</th><th>Content</th><th>Source</th><th>Approved</th><th></th></tr></thead><tbody>
        {memory.map((m:any)=>(<tr key={m.id}><td><Badge status={m.layer==='project'?'active':m.layer==='agent'?'warning':'completed'} label={m.layer}/></td><td className="mono small">{m.key||'-'}</td><td className="small">{m.content}</td><td className="muted small">{m.source}</td><td>{m.approved ? 'yes':'no'}</td><td><Btn small kind="danger" onClick={()=>delMem(m.id)}>Delete</Btn></td></tr>))}
      </tbody></table></div>
    </Card>
  </div>;
}

function ToolsPage({ctx}:{ctx:Dict}) {
  const [tools, setTools] = useState<any[]>([]);
  const [err, setErr] = useState('');
  const [busy, setBusy] = useState<number|null>(null);
  const load = async ()=>{ const r:any = await api.get('/api/tools'); setTools(r.data||[]); };
  useEffect(()=>{ load().catch((e:any)=>setErr(e.message)); }, [ctx.workspace?.id]);
  const toggle = async (t:any, patch:Dict) => { await api.put(`/api/tools/${t.id}`, patch); await load(); };
  const test = async (t:any) => { setBusy(t.id); setErr(''); try { const r:any = await api.post(`/api/tools/${t.id}/test`, {}); alert(`${t.name} test result:\n\n${JSON.stringify(r.data?.result || r.data, null, 2).slice(0,4000)}`); await load(); } catch(e:any){ setErr(e.message); } finally { setBusy(null);} };
  return <div className="page">
    <PageHead title="Tools & Integrations" sub="Registry of tools available to agents. Permissions and approvals are enforced by the backend." />
    {err && <div className="banner banner-bad">{err}</div>}
    <Card title="Tool registry" sub="Simulated connectors are clearly labeled; no external side effects occur unless a real connector is configured and approved.">
      <div className="table-wrap"><table className="table"><thead><tr><th>Tool</th><th>Mode</th><th>Status</th><th>Approval</th><th>Allowed roles</th><th>Executions</th><th></th></tr></thead><tbody>
        {tools.map((t:any)=>(<tr key={t.id}>
          <td><div className="list-title">{t.name}</div><div className="muted small">{t.slug} - {t.description}</div></td>
          <td>{t.mode==='simulated'?<span className="pill-sim">SIMULATED</span>:<span className="pill-live">LIVE</span>}</td>
          <td><Badge status={t.enabled ? t.connection_status : 'disabled'} label={t.enabled ? t.connection_status : 'disabled'} /></td>
          <td>{t.requires_approval ? <Badge status="warning" label="required"/> : <span className="muted small">no</span>}</td>
          <td className="muted small">{(t.allowed_roles||[]).join(', ') || 'all'}</td>
          <td className="muted small">{t.execution_count ? <>{t.execution_count} run{t.execution_count===1?'':'s'}, {Math.round((t.success_rate||0)*100)}% ok</> : 'No runs yet'}</td>
          <td>
            <div className="row cell-actions">
              <Btn small onClick={()=>toggle(t,{enabled: !t.enabled})}>{t.enabled?'Disable':'Enable'}</Btn>
              <Btn small onClick={()=>toggle(t,{requires_approval: !t.requires_approval})}>{t.requires_approval?'Approval on':'Approval off'}</Btn>
              <Btn small kind="soft" onClick={()=>test(t)} disabled={busy===t.id}>{busy===t.id?'Testing...':'Test'}</Btn>
            </div>
          </td>
        </tr>))}
      </tbody></table></div>
    </Card>
  </div>;
}

function EvaluationsPage({ctx}:{ctx:Dict}) {
  const [suites, setSuites] = useState<any[]>([]);
  const [results, setResults] = useState<any[]>([]);
  const [runs, setRuns] = useState<any[]>([]);
  const [err, setErr] = useState('');
  const load = async ()=>{ const [s,r,ru] = await Promise.all([api.get('/api/evaluations/suites'), api.get('/api/evaluations/results'), api.get('/api/runs?limit=20')]); setSuites(s.data||[]); setResults(r.data||[]); setRuns(ru.data||[]); };
  useEffect(()=>{ load().catch((e:any)=>setErr(e.message)); }, [ctx.workspace?.id]);
  const runSuite = async (suiteId:number) => {
    const runId = prompt('Run ID to evaluate (leave blank to evaluate latest run output structure only):', runs[0]?.id ? String(runs[0].id) : '');
    try { await api.post(`/api/evaluations/suites/${suiteId}/run`, {run_id: runId?Number(runId):undefined}); await load(); } catch(e:any){ setErr(e.message); }
  };
  return <div className="page">
    <PageHead title="Evaluations" sub="Deterministic rubric checks for workflow outputs. Scores are evidence, not proof." />
    {err && <div className="banner banner-bad">{err}</div>}
    <Card title="Evaluation suites">
      <div className="table-wrap"><table className="table"><thead><tr><th>Suite</th><th>Threshold</th><th>Criteria</th><th>Last result</th><th></th></tr></thead><tbody>
        {suites.map((s:any)=>(<tr key={s.id}><td><div className="list-title">{s.name}</div><div className="muted small">{s.description}</div></td><td>{Math.round((s.pass_threshold||0)*100)}%</td><td className="muted small">{(s.criteria||[]).length} criteria</td><td>{s.last_result ? <><Badge status={s.last_result.passed?'pass':'failed'} label={s.last_result.passed?'pass':'fail'}/> <span className="mono small">{Math.round((s.last_result.score||0)*100)}%</span></> : <span className="muted small">no runs</span>}</td><td><Btn small kind="primary" onClick={()=>runSuite(s.id)}>Run evaluation</Btn></td></tr>))}
      </tbody></table></div>
    </Card>
    <Card title="Results">
      <div className="table-wrap"><table className="table"><thead><tr><th>When</th><th>Suite</th><th>Run</th><th>Score</th><th>Status</th><th>Summary</th></tr></thead><tbody>
        {results.map((r:any)=>(<tr key={r.id}><td className="muted small">{fmtShort(r.created_at)}</td><td>{r.suite_name||r.suite_id}</td><td className="mono small">#{r.run_id||'-'}</td><td className="mono">{Math.round((r.score||0)*100)}%</td><td><Badge status={r.passed?'pass':'failed'} label={r.passed?'pass':'fail'}/></td><td className="small muted">{r.summary}</td></tr>))}
        {!results.length && <tr><td colSpan={6} className="muted" style={{padding:16}}>No evaluation results yet.</td></tr>}
      </tbody></table></div>
    </Card>
  </div>;
}

function ObservabilityPage({ctx}:{ctx:Dict}) {
  const [events, setEvents] = useState<any[]>([]);
  const [audit, setAudit] = useState<any[]>([]);
  const [q, setQ] = useState('');
  const [err, setErr] = useState('');
  const load = async ()=>{ const [e,a] = await Promise.all([api.get(`/api/events?limit=200${q?`&q=${encodeURIComponent(q)}`:''}`), api.get('/api/audit?limit=200')]); setEvents(e.data||[]); setAudit(a.data||[]); };
  useEffect(()=>{ load().catch((e:any)=>setErr(e.message)); const t=setInterval(()=>load().catch(()=>{}), 5000); return ()=>clearInterval(t); }, [ctx.workspace?.id, q]);
  return <div className="page">
    <PageHead title="Observability" sub="Events, audit trail and execution traces. Searchable and persisted." right={<Input value={q} onChange={e=>setQ(e.target.value)} placeholder="Filter events..." style={{width:260}} />} />
    {err && <div className="banner banner-bad">{err}</div>}
    <div className="grid-2">
      <Card title="Event stream" sub="System, run, model and tool events">
        <div className="table-wrap" style={{maxHeight:560, overflow:'auto'}}><table className="table"><thead><tr><th>Time</th><th>Level</th><th>Type</th><th>Actor</th><th>Message</th></tr></thead><tbody>
          {events.map((e:any)=>(<tr key={e.id}><td className="muted small mono">{fmtShort(e.created_at)}</td><td><Badge status={e.level==='error'?'failed':e.level==='warning'?'warning':'completed'} label={e.level}/></td><td className="mono small">{e.type}</td><td className="small">{e.actor}</td><td className="small">{e.message}</td></tr>))}
        </tbody></table></div>
      </Card>
      <Card title="Audit log" sub="Security- and governance-relevant actions">
        <div className="table-wrap" style={{maxHeight:560, overflow:'auto'}}><table className="table"><thead><tr><th>Time</th><th>Actor</th><th>Action</th><th>Resource</th><th>Summary</th></tr></thead><tbody>
          {audit.map((a:any)=>(<tr key={a.id}><td className="muted small mono">{fmtShort(a.created_at)}</td><td className="small">{a.actor||a.user_name}</td><td className="mono small">{a.action}</td><td className="small">{a.resource_type} {a.resource_id}</td><td className="small">{a.summary}</td></tr>))}
        </tbody></table></div>
      </Card>
    </div>
  </div>;
}

function DeploymentsPage({ctx}:{ctx:Dict}) {
  const [items, setItems] = useState<any[]>([]);
  const [workflows, setWorkflows] = useState<any[]>([]);
  const [err, setErr] = useState('');
  const [wfId, setWfId] = useState('');
  const [env, setEnv] = useState('staging');
  const load = async ()=>{ const [d,w]=await Promise.all([api.get('/api/deployments'), api.get('/api/workflows')]); setItems(d.data||[]); setWorkflows(w.data||[]); if(!wfId && w.data?.[0]) setWfId(String(w.data[0].id)); };
  useEffect(()=>{ load().catch((e:any)=>setErr(e.message)); }, [ctx.workspace?.id]);
  const deploy = async () => {
    setErr('');
    try {
      const r:any = await api.post('/api/deployments', {workflow_id:Number(wfId), environment:env});
      if (r.data?.approval_required) alert('Production deployment requires approval. An approval request was created in the Approval Center.');
      await load();
    } catch(e:any) { setErr(e.message); }
  };
  const rollback = async (id:number) => { await api.post(`/api/deployments/${id}/rollback`, {}); await load(); };
  return <div className="page">
    <PageHead title="Deployments" sub="Versioned workflow deployments with validation and production approval gates." />
    {err && <div className="banner banner-bad">{err}</div>}
    <Card title="Deploy a workflow version" sub="Production deployments require an approved deployment request.">
      <div className="row">
        <Select value={wfId} onChange={e=>setWfId(e.target.value)} style={{minWidth:320}}>{workflows.map((w:any)=><option key={w.id} value={w.id}>{w.name} (v{w.version||1})</option>)}</Select>
        <Select value={env} onChange={e=>setEnv(e.target.value)} style={{width:180}}><option value="draft">draft</option><option value="testing">testing</option><option value="staging">staging</option><option value="production">production</option></Select>
        <Btn kind="primary" onClick={deploy} disabled={!wfId}>Deploy</Btn>
      </div>
    </Card>
    <Card title="Deployment history">
      <div className="table-wrap"><table className="table"><thead><tr><th>When</th><th>Workflow</th><th>Version</th><th>Env</th><th>Status</th><th>Health</th><th>By</th><th></th></tr></thead><tbody>
        {items.map((d:any)=>(<tr key={d.id}><td className="muted small">{fmtShort(d.created_at)}</td><td>{d.workflow_name||d.workflow_id}</td><td className="mono">v{d.version_number||'?'}</td><td>{d.environment}</td><td><Badge status={d.status}/></td><td><Badge status={d.health_status||'unknown'}/></td><td className="small muted">{d.deployed_by_name||'-'}</td><td>{d.status==='active' && <Btn small kind="danger" onClick={()=>rollback(d.id)}>Rollback</Btn>}</td></tr>))}
        {!items.length && <tr><td colSpan={8} className="muted" style={{padding:16}}>No deployments yet.</td></tr>}
      </tbody></table></div>
    </Card>
  </div>;
}

const KIND_PRESETS: Record<string, {base_url:string; default_model:string; name?:string}> = {
  openai_compatible: {base_url:'https://api.openai.com/v1', default_model:'gpt-4o-mini'},
  openai_compatible_free: {base_url:'https://gen.pollinations.ai/v1', default_model:'nvidia/nemotron-3.5-lightning', name:'Free Models (Pollinations)'},
  anthropic: {base_url:'https://api.anthropic.com', default_model:'claude-3-5-haiku-latest'},
  gemini: {base_url:'https://generativelanguage.googleapis.com', default_model:'gemini-2.0-flash'},
  ollama: {base_url:'http://127.0.0.1:11434', default_model:'qwen2.5:7b'},
  simulator: {base_url:'', default_model:'k35-sim-1', name:'K35 Simulation Engine'},
};

function SettingsPage({ctx, onCtxChange}:{ctx:Dict; onCtxChange:()=>void}) {
  const [providersList, setProvidersList] = useState<any[]>([]);
  const [users, setUsers] = useState<any[]>([]);
  const [health, setHealth] = useState<any>(null);
  const [err, setErr] = useState('');
  const [newProv, setNewProv] = useState({name:'', kind:'openai_compatible', base_url:'https://api.openai.com/v1', default_model:'gpt-4o-mini', api_key:''});
  const applyKind = (kind:string) => {
    const preset = KIND_PRESETS[kind] || KIND_PRESETS.openai_compatible;
    // A key entered for one provider must never be sent to a different host.
    setNewProv(prev => ({...prev, kind, base_url: preset.base_url, default_model: preset.default_model, name: prev.name || preset.name || '', api_key: ''}));
  };
  const session = getSession();
  const load = async ()=>{ const [p,m,h] = await Promise.all([api.get('/api/providers'), api.get('/api/me'), api.get('/api/health')]); setProvidersList(p.data||[]); setUsers(m.data?.users||[]); setHealth(h.runtime ? h : h.data); };
  useEffect(()=>{ load().catch((e:any)=>setErr(e.message)); }, [ctx.workspace?.id]);
  const testProv = async (id:number) => { try { const r:any = await api.post(`/api/providers/${id}/test`, {}); alert(`Status: ${r.data.status}\n${r.data.status_message}\nLatency: ${r.data.latency_ms}ms`); await load(); } catch(e:any){ setErr(e.message);} };
  const saveProv = async (id:number, patch:Dict) => { await api.put(`/api/providers/${id}`, patch); await load(); };
  const addProv = async () => { try { await api.post('/api/providers', newProv); setNewProv({name:'',kind:'openai_compatible',base_url:'https://api.openai.com/v1',default_model:'gpt-4o-mini',api_key:''}); await load(); } catch(e:any){ setErr(e.message);} };
  const [editId, setEditId] = useState<number | null>(null);
  const [editForm, setEditForm] = useState({api_key:'', base_url:'', default_model:'', enabled:true, clearKey:false});
  const [savingEdit, setSavingEdit] = useState(false);
  const editProvider = providersList.find((p:any)=>p.id===editId) || null;
  const openEdit = (p:any) => { setErr(''); setEditId(p.id); setEditForm({api_key:'', base_url:p.base_url||'', default_model:p.default_model||'', enabled:!!p.enabled, clearKey:false}); };
  const saveEdit = async () => {
    if (editId == null) return;
    setSavingEdit(true); setErr('');
    try {
      const patch: Dict = { base_url: editForm.base_url.trim(), default_model: editForm.default_model.trim(), enabled: editForm.enabled };
      if (editForm.api_key.trim()) patch.api_key = editForm.api_key.trim();
      if (editForm.clearKey) patch.clear_api_key = true;
      await api.put(`/api/providers/${editId}`, patch);
      setEditId(null);
      await load();
    } catch(e:any) { setErr(e.message); } finally { setSavingEdit(false); }
  };
  return <div className="page">
    <PageHead title="Settings" sub="Workspace identity, RBAC context, and model provider configuration." />
    {err && <div className="banner banner-bad">{err}</div>}
    <div className="grid-2">
      <Card title="Session / role (local demo)" sub="Switch identity to test RBAC. No passwords; this is a local demo context header.">
        <Field label="Act as user">
          <Select value={session.user} onChange={e=>{ setSession({user:e.target.value}); onCtxChange(); }}>
            <option value="">(default: admin)</option>
            {users.map((u:any)=><option key={u.id} value={String(u.id)}>{u.name} - {u.role} ({u.email})</option>)}
          </Select>
        </Field>
        <div className="muted small">Current permissions come from the selected role. Viewer cannot mutate; operator can run/approve; admin can configure.</div>
      </Card>
      <Card title="Add model provider" sub="API keys are encrypted server-side and never returned to the browser.">
        <div className="grid-2">
          <Field label="Name"><Input value={newProv.name} onChange={e=>setNewProv({...newProv,name:e.target.value})} placeholder="My provider" /></Field>
          <Field label="Kind"><Select value={newProv.kind} onChange={e=>applyKind(e.target.value)}><option value="openai_compatible">OpenAI-compatible</option><option value="openai_compatible_free">Free models (OpenAI-compatible)</option><option value="anthropic">Anthropic</option><option value="gemini">Gemini</option><option value="ollama">Ollama (local)</option><option value="simulator">Simulator</option></Select></Field>
        </div>
        <div className="grid-2">
          <Field label="Base URL"><Input value={newProv.base_url} onChange={e=>setNewProv({...newProv,base_url:e.target.value})} /></Field>
          <Field label="Default model"><Input value={newProv.default_model} onChange={e=>setNewProv({...newProv,default_model:e.target.value})} /></Field>
        </div>
        <Field label="API key (optional; stored encrypted)"><Input type="password" value={newProv.api_key} onChange={e=>setNewProv({...newProv,api_key:e.target.value})} placeholder="sk-..." /></Field>
        <Btn kind="primary" onClick={addProv} disabled={!newProv.name.trim()}>Add provider</Btn>
      </Card>
    </div>
    <Card title="Configured providers" sub="Test connections before using live models. The simulator requires no key and is labeled.">
      <div className="table-wrap"><table className="table"><thead><tr><th>Provider</th><th>Kind</th><th>Base URL</th><th>Default model</th><th>Status</th><th>Key</th><th></th></tr></thead><tbody>
        {providersList.map((p:any)=>(<tr key={p.id}>
          <td><div className="list-title">{p.name}</div><div className="muted small">{p.status_message}</div></td>
          <td className="small">{p.kind}</td>
          <td className="small mono">{p.base_url || '-'}</td>
          <td className="small mono">{p.default_model || '-'}</td>
          <td><Badge status={p.enabled ? p.status : 'disabled'} label={p.enabled ? p.status : 'disabled'} /></td>
          <td className="small muted">{p.has_api_key ? 'stored (encrypted)' : (p.kind==='simulator' || p.kind==='ollama' ? 'not required' : (p.kind==='openai_compatible_free' ? ((p.base_url||'').includes('text.pollinations.ai') ? 'not required' : 'free key') : 'missing'))}</td>
          <td>
            <div className="row cell-actions">
              <Btn small kind="soft" onClick={()=>openEdit(p)}>Edit</Btn>
              <Btn small onClick={()=>saveProv(p.id,{enabled: !p.enabled})}>{p.enabled?'Disable':'Enable'}</Btn>
              <Btn small kind="soft" onClick={()=>testProv(p.id)}>Test</Btn>
            </div>
          </td>
        </tr>))}
      </tbody></table></div>
    </Card>
    <div className="info-box">
      <div className="info-box-title">Runtime</div>
      <div className="info-grid">
        <span>Service</span><strong>{health?.service || 'K35'} {health?.version || ''}</strong>
        <span>Operating system</span><strong>{health?.runtime?.os || '-'} ({health?.runtime?.arch || '-'})</strong>
        <span>Python</span><strong>{health?.runtime?.python || '-'}</strong>
        <span>Logical CPUs</span><strong>{health?.runtime?.cpus ?? '-'}</strong>
      </div>
    </div>
    {editProvider && <Modal title={`Edit provider - ${editProvider.name}`} onClose={()=>setEditId(null)}>
      <div style={{display:'grid', gap:12}}>
        <Field label="Base URL"><Input value={editForm.base_url} onChange={e=>setEditForm({...editForm, base_url:e.target.value})} /></Field>
        <Field label="Default model"><Input value={editForm.default_model} onChange={e=>setEditForm({...editForm, default_model:e.target.value})} /></Field>
        <Field label="API key">
          <Input type="password" autoComplete="off" value={editForm.api_key}
            placeholder={editProvider.has_api_key ? 'Key stored encrypted - leave blank to keep it' : 'No key stored - paste to add one'}
            onChange={e=>setEditForm({...editForm, api_key:e.target.value, clearKey:false})} />
        </Field>
        {editProvider.has_api_key && <label className="row" style={{gap:8, fontSize:12, color:'var(--ink-2)'}}>
          <input type="checkbox" checked={editForm.clearKey} onChange={e=>setEditForm({...editForm, clearKey:e.target.checked, api_key: e.target.checked ? '' : editForm.api_key})} />
          Remove the stored key
        </label>}
        <label className="row" style={{gap:8, fontSize:12, color:'var(--ink-2)'}}>
          <input type="checkbox" checked={editForm.enabled} onChange={e=>setEditForm({...editForm, enabled:e.target.checked})} />
          Provider enabled (used for runs and model routing)
        </label>
        <div className="row" style={{justifyContent:'flex-end', gap:8, marginTop:4}}>
          <Btn kind="ghost" onClick={()=>setEditId(null)}>Cancel</Btn>
          <Btn kind="primary" onClick={saveEdit} disabled={savingEdit}>{savingEdit ? 'Saving...' : 'Save changes'}</Btn>
        </div>
      </div>
    </Modal>}
  </div>;
}

function parseHash(): {page: Page; params: Dict} {
  const raw = window.location.hash.replace(/^#\/?/, '');
  const [path, qs] = raw.split('?');
  const page = (path === 'chat' ? 'chat' : (NAV.find(n=>n.id===path)?.id || 'chat')) as Page;
  const params: Dict = {};
  if (qs) new URLSearchParams(qs).forEach((v,k)=>params[k]=v);
  return {page, params};
}

type RunAction = 'open' | 'rename' | 'replay' | 'archive' | 'unarchive' | 'delete';

function SidebarRunItem({ run, active, onAction }: { run: any; active: boolean; onAction: (a: RunAction, r: any) => void }) {
  const [open, setOpen] = useState(false);
  const [pos, setPos] = useState<{ top: number; left: number } | null>(null);
  const kebabRef = useRef<HTMLButtonElement | null>(null);
  const menuRef = useRef<HTMLDivElement | null>(null);
  const title = (run.title || '').trim() || run.objective || run.workflow_name || `Run #${run.id}`;

  const close = () => setOpen(false);
  const toggle = () => {
    if (open) { setOpen(false); return; }
    const rect = kebabRef.current?.getBoundingClientRect();
    const width = 188;
    if (rect) {
      const left = Math.max(8, Math.min(rect.right - width, window.innerWidth - width - 8));
      setPos({ top: rect.bottom + 6, left });
    }
    setOpen(true);
  };

  useLayoutEffect(() => {
    if (!open || !pos || !menuRef.current) return;
    const h = menuRef.current.offsetHeight;
    if (pos.top + h > window.innerHeight - 8) {
      const rect = kebabRef.current?.getBoundingClientRect();
      const top = Math.max(8, (rect?.top ?? pos.top) - h - 6);
      setPos(p => (p ? { ...p, top } : p));
    }
  }, [open, pos]);

  useEffect(() => {
    if (!open) return;
    const onScroll = () => close();
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') close(); };
    window.addEventListener('scroll', onScroll, true);
    window.addEventListener('resize', onScroll);
    window.addEventListener('keydown', onKey);
    return () => {
      window.removeEventListener('scroll', onScroll, true);
      window.removeEventListener('resize', onScroll);
      window.removeEventListener('keydown', onKey);
    };
  }, [open]);

  const item = (action: RunAction, icon: string, label: string, danger = false) => (
    <button type="button" role="menuitem" className={cx('run-menu-item', danger && 'danger')}
      onClick={() => { close(); onAction(action, run); }}>
      <Icon name={icon} size={14} /><span>{label}</span>
    </button>
  );

  return <div className={cx('run-item', active && 'active', open && 'menu-open', run.archived && 'is-archived')}>
    <button type="button" className="run-item-main" title={`#${run.id} ${run.objective || run.workflow_name || ''}`}
      onClick={() => onAction('open', run)}>
      <span className={cx('step-dot', 'sd-' + statusTone(run.status))} />
      <span className="run-item-text">{title}</span>
      <span className="run-item-num">#{run.id}</span>
    </button>
    <button type="button" ref={kebabRef} className="run-kebab" title="Conversation options"
      aria-label="Conversation options" aria-haspopup="menu" aria-expanded={open} onClick={(e) => { e.stopPropagation(); toggle(); }}>
      <Icon name="more" size={16} />
    </button>
    {open && pos && createPortal(<>
      <div className="run-menu-backdrop" onClick={close} />
      <div ref={menuRef} className="run-menu" role="menu" style={{ position: 'fixed', top: pos.top, left: pos.left, width: 188 }}>
        {item('open', 'external', 'Open')}
        {item('rename', 'edit', 'Rename')}
        {item('replay', 'refresh', 'Run again')}
        {run.archived ? item('unarchive', 'archive', 'Unarchive') : item('archive', 'archive', 'Archive')}
        <div className="run-menu-sep" />
        {item('delete', 'trash', 'Delete', true)}
      </div>
    </>, document.body)}
  </div>;
}

export function App() {
  const [route, setRoute] = useState(parseHash());
  const [ctx, setCtx] = useState<Dict>({});
  const [me, setMe] = useState<any>(null);
  const [pending, setPending] = useState(0);
  const [recentRuns, setRecentRuns] = useState<any[]>([]);
  const [openSections, setOpenSections] = useState<Record<string, boolean>>(() => {
    try {
      return {
        conversations: localStorage.getItem('k35_side_conversations') !== '0',
        workspace: localStorage.getItem('k35_side_workspace') !== '0',
      };
    } catch { return { conversations: true, workspace: true }; }
  });
  const [err, setErr] = useState('');
  const [showArchived, setShowArchived] = useState(false);
  const [sideCollapsed, setSideCollapsed] = useState<boolean>(() => {
    try { return localStorage.getItem('k35_side_collapsed') === '1'; } catch { return false; }
  });
  const toggleSidebar = () => setSideCollapsed(v => {
    const next = !v;
    try { localStorage.setItem('k35_side_collapsed', next ? '1' : '0'); } catch { /* ignore */ }
    return next;
  });

  const loadCtx = async () => {
    try {
      const [r, ov, runs] = await Promise.all([api.get('/api/me'), api.get('/api/overview'), api.get('/api/runs?limit=100&include_archived=1')]);
      setMe(r.data);
      setCtx({workspace: r.data.workspace, project: r.data.project, user: r.data.user});
      setPending(ov.data?.stats?.pending_approvals || 0);
      setRecentRuns(runs.data || []);
      setErr('');
    } catch(e:any) { setErr(e.message); }
  };
  useEffect(()=>{ loadCtx(); }, []);
  useEffect(()=>{
    const onHash = () => setRoute(parseHash());
    window.addEventListener('hashchange', onHash);
    return ()=>window.removeEventListener('hashchange', onHash);
  }, []);
  useEffect(()=>{ const t=setInterval(async()=>{ try{ const [ov,runs]=await Promise.all([api.get('/api/overview'), api.get('/api/runs?limit=100&include_archived=1')]); setPending(ov.data?.stats?.pending_approvals||0); setRecentRuns(runs.data||[]); }catch{} }, 8000); return ()=>clearInterval(t); }, []);

  const nav = (page:Page, params?:Dict) => {
    const qs = params && Object.keys(params).length ? '?' + new URLSearchParams(Object.entries(params).map(([k,v])=>[k,String(v)])).toString() : '';
    window.location.hash = `#/${page}${qs}`;
  };
  const page = route.page;
  const navState = route.params;
  const activeRunId = page === 'chat' && !navState?.new ? Number(navState?.run || recentRuns.find((r:any)=>!r.archived)?.id || 0) : 0;
  const activeRuns = recentRuns.filter((r:any)=>!r.archived);
  const archivedRuns = recentRuns.filter((r:any)=>r.archived);

  const runAction = async (action: RunAction, r: any) => {
    try {
      if (action === 'open') { nav('chat', { run: r.id }); return; }
      if (action === 'rename') {
        const next = window.prompt('Rename conversation', (r.title || r.objective || '').slice(0, 200));
        if (next === null) return;
        await api.put(`/api/runs/${r.id}`, { title: next.trim() });
      } else if (action === 'archive') {
        await api.put(`/api/runs/${r.id}`, { archived: true });
      } else if (action === 'unarchive') {
        await api.put(`/api/runs/${r.id}`, { archived: false });
      } else if (action === 'delete') {
        if (!window.confirm(`Delete conversation #${r.id}? Its messages, tasks, approvals, events and logs will be permanently removed.`)) return;
        await api.del(`/api/runs/${r.id}`);
        if (activeRunId === r.id) nav('chat', { new: '1' });
      } else if (action === 'replay') {
        const res: any = await api.post(`/api/runs/${r.id}/replay`, {});
        if (res?.data?.id) nav('chat', { run: res.data.id });
      }
      await loadCtx();
    } catch (e: any) { setErr(e.message); }
  };
  const toggleSection = (key: string) => setOpenSections(prev => {
    const next = !prev[key];
    try { localStorage.setItem(`k35_side_${key}`, next ? '1' : '0'); } catch { /* ignore */ }
    return { ...prev, [key]: next };
  });
  const sideToggle = (key: string, label: string, count?: number) => (
    <button className="side-label side-toggle" aria-expanded={!!openSections[key]} onClick={() => toggleSection(key)}>
      <span>{label}{count !== undefined && <span className="side-count">{count}</span>}</span>
      <Icon name={openSections[key] ? 'chevronDown' : 'chevronRight'} size={14} />
    </button>
  );

  return <div className={cx('app', page==='chat' && 'app-chat')}>
    <aside className={cx('sidebar', sideCollapsed && 'collapsed')} aria-expanded={!sideCollapsed}>
      <div className="brand">
        <div className="brand-mark">K35</div>
        <div className="brand-text">
          <div className="brand-name">K35</div>
          <div className="brand-tag">Agent orchestration</div>
        </div>
      </div>
      <div className="side-scroll">
        <button className="btn btn-primary side-new" onClick={()=>nav('chat',{new:'1'})}><Icon name="plus" size={16} /><span>New conversation</span></button>
        <div className="side-section">
          {sideToggle('conversations', 'Conversations', activeRuns.length)}
          {openSections.conversations && <div className="nav">
            {activeRuns.map((r:any)=>(
              <SidebarRunItem key={r.id} run={r} active={page==='chat' && activeRunId===r.id} onAction={runAction} />
            ))}
            {!activeRuns.length && <div className="muted small" style={{padding:'4px 10px'}}>No conversations yet</div>}
            {archivedRuns.length > 0 && <>
              <button type="button" className="archived-toggle" aria-expanded={showArchived} onClick={()=>setShowArchived(v=>!v)}>
                <Icon name={showArchived ? 'chevronDown' : 'chevronRight'} size={13} />
                <span>Archived</span>
                <span className="side-count">{archivedRuns.length}</span>
              </button>
              {showArchived && archivedRuns.map((r:any)=>(
                <SidebarRunItem key={r.id} run={r} active={page==='chat' && activeRunId===r.id} onAction={runAction} />
              ))}
            </>}
          </div>}
        </div>
        <div className="side-section">
          {sideToggle('workspace', 'Workspace')}
          {openSections.workspace && <nav className="nav">
            {NAV.map(n=>(
              <button key={n.id} className={cx('nav-item', page===n.id && 'active')} onClick={()=>nav(n.id)}>
                <span className="nav-icon"><Icon name={n.icon} size={17} /></span>
                <span className="nav-label">{n.label}</span>
                {n.id==='approvals' && pending>0 && <span className="nav-badge">{pending}</span>}
              </button>
            ))}
          </nav>}
        </div>
      </div>
      <div className="sidebar-foot" title={me?.user?.email || ''}>
        <span className="user-avatar">{(me?.user?.name||'U').slice(0,1)}</span>
        <div>
          <div className="sidebar-foot-name">{me?.user?.name || 'User'}</div>
          <div className="sidebar-foot-role">{me?.user?.role || 'admin'} - {me?.workspace?.name || '-'}</div>
        </div>
      </div>
    </aside>
    <div className="main">
      <header className="topbar">
        <div className="topbar-left">
          <button type="button" className={cx('icon-action', 'sidebar-toggle', sideCollapsed && 'on')}
            onClick={toggleSidebar} title={sideCollapsed ? 'Expand sidebar' : 'Collapse sidebar'}
            aria-label={sideCollapsed ? 'Expand sidebar' : 'Collapse sidebar'} aria-expanded={!sideCollapsed}>
            <Icon name="sidebar" size={17} />
          </button>
          <div className="workspace-pill"><strong>{me?.workspace?.name || 'Workspace'}</strong></div>
          <span className="topbar-sep"/>
          <div className="workspace-pill">{me?.project?.name || 'Project'}</div>
          <span className="mode-tag"><span className="status-lamp"/> SIMULATION READY</span>
        </div>
        <div className="topbar-right">
          <button className="topbar-btn" onClick={()=>nav('approvals')} title="Approvals">
            <Icon name="shield" size={15} /> Approvals {pending>0 && <span className="nav-badge">{pending}</span>}
          </button>
          <button className="topbar-btn" onClick={loadCtx} title="Refresh"><Icon name="refresh" size={15} /></button>
        </div>
      </header>
      {err && <div className="banner banner-bad" style={{margin:'12px 24px 0'}}>{err} - make sure the K35 backend is running on port 8135.</div>}
      <main className={cx('content', page==='chat' && 'chat-content')}>
        {page==='chat' && <ChatPage ctx={ctx} navState={navState} onNav={nav} onActivity={loadCtx} />}
        {page==='overview' && <OverviewPage ctx={ctx} onNav={nav} />}
        {page==='teams' && <TeamsPage ctx={ctx} />}
        {page==='workflows' && <WorkflowBuilderPage ctx={ctx} navState={navState} />}
        {page==='runs' && <RunsPage ctx={ctx} navState={navState} />}
        {page==='approvals' && <ApprovalsPage ctx={ctx} navState={navState} />}
        {page==='knowledge' && <KnowledgePage ctx={ctx} />}
        {page==='tools' && <ToolsPage ctx={ctx} />}
        {page==='evaluations' && <EvaluationsPage ctx={ctx} />}
        {page==='observability' && <ObservabilityPage ctx={ctx} />}
        {page==='deployments' && <DeploymentsPage ctx={ctx} />}
        {page==='settings' && <SettingsPage ctx={ctx} onCtxChange={loadCtx} />}
      </main>
    </div>
  </div>;
}
