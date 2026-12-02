import { useEffect, useMemo, useState } from "react";
import {
  Activity, Archive, ArrowDownRight, ArrowUpRight, Bell, BookOpen, Boxes,
  ChevronDown, CircleHelp, Clock3, Command, Database, FileSearch, Fingerprint,
  Globe2, HardDrive, LayoutDashboard, LockKeyhole, Mail, Network, Plus,
  Search, Settings2, ShieldAlert, ShieldCheck, Sparkles, UserRoundSearch,
  UsersRound, X,
} from "lucide-react";
import { catalogue, catalogueCount } from "../data/catalog";

type Tool = { name: string; group: string; detail: string; state: "Planned" | "Needs setup"; icon: typeof Search; tint: string };
type Case = { id?: string; name: string; target: string; kind: string; updated: string; status: string; finding_count?: number };
type ConnectorInfo = { id: string; name: string; group: string; summary: string; input_types: string[]; runtime: string; ready: boolean; status?: string; status_reason?: string };
const API = "http://127.0.0.1:8765/api/v1";

function guessTargetType(raw: string) {
  const value=raw.trim();
  if (value.includes("@")) return "email";
  if (/^https?:\/\//i.test(value)) { try { const host=new URL(value).hostname; return /^\d{1,3}(?:\.\d{1,3}){3}$/.test(host)||host.includes(":") ? "ip" : "domain"; } catch { return "unknown"; } }
  if (/^\d{1,3}(?:\.\d{1,3}){3}$/.test(value)||value.includes(":")) return "ip";
  return value.includes(".") ? "domain" : "username";
}

function readableDate(value?: string | null) {
  if (!value) return "Not provided by source";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
}

function confidenceDescription(value: number) {
  const score = Math.round((Number(value) || 0) * 100);
  return { score, interpretation: "uncalibrated rule estimate" };
}

function readableRelation(value: string) {
  return value.replace(/_/g, " ").replace(/\b\w/g, (letter: string) => letter.toUpperCase());
}

const tools: Tool[] = [
  { name: "Sherlock", group: "Username research", detail: "Public username presence across sites", state: "Planned", icon: UserRoundSearch, tint: "violet" },
  { name: "Maigret", group: "Username research", detail: "Public profile discovery and reports", state: "Planned", icon: Fingerprint, tint: "blue" },
  { name: "Holehe", group: "Email research", detail: "Service account-presence indicators", state: "Planned", icon: Mail, tint: "cyan" },
  { name: "GHunt", group: "Email research", detail: "Public Google account information", state: "Planned", icon: Search, tint: "amber" },
  { name: "Epieos", group: "Email research", detail: "External service; API access to verify", state: "Needs setup", icon: Globe2, tint: "green" },
  { name: "RDAP + DNS", group: "Domain intelligence", detail: "Registration and DNS observations", state: "Planned", icon: Network, tint: "blue" },
  { name: "URLhaus / ThreatFox", group: "Threat intelligence", detail: "Public threat-feed enrichment", state: "Planned", icon: ShieldAlert, tint: "rose" },
  { name: "ExifTool", group: "File research", detail: "Local metadata extraction", state: "Planned", icon: FileSearch, tint: "amber" },
];

const nav = [
  { label: "Overview", icon: LayoutDashboard },
  { label: "Investigations", icon: Search, badge: "03" },
  { label: "Connectors", icon: Boxes },
  { label: "Evidence vault", icon: Archive },
  { label: "Entity graph", icon: Network },
  { label: "Timeline", icon: Clock3 },
  { label: "Reports", icon: BookOpen },
];

function App() {
  const [active, setActive] = useState("Overview");
  const [query, setQuery] = useState("");
  const [cases, setCases] = useState<Case[]>(() => {
    try { return JSON.parse(localStorage.getItem("spectra-cases") || "[]"); }
    catch { return []; }
  });
  const [showModal, setShowModal] = useState(false);
  const [notice, setNotice] = useState("");
  const [apiOnline, setApiOnline] = useState(false);
  const [connectorsReady, setConnectorsReady] = useState<ConnectorInfo[]>([]);
  const [scopeConfirmed, setScopeConfirmed] = useState(false);
  const [purpose, setPurpose] = useState("Authorized public-source research");
  const [selectedConnectorIds, setSelectedConnectorIds] = useState(["rdap", "dns", "crtsh", "email_dns", "sherlock", "maigret"]);
  const [busy, setBusy] = useState(false);
  const [activeJobId, setActiveJobId] = useState<string | null>(null);
  const [latestJob, setLatestJob] = useState<any>(null);
  const [selectedCaseId, setSelectedCaseId] = useState<string | null>(null);
  const [latestFindings, setLatestFindings] = useState<any[]>([]);
  const filteredTools = useMemo(() => tools.filter((tool) => `${tool.name} ${tool.group}`.toLowerCase().includes(query.toLowerCase())), [query]);

  async function refreshCases() {
    try {
      const response = await fetch(`${API}/investigations`);
      if (!response.ok) throw new Error("Local service is unavailable");
      const rows = await response.json();
      const mapped: Case[] = rows.map((row: any) => ({
        id: row.id,
        name: row.name,
        target: row.target,
        kind: row.target_type.toUpperCase(),
        updated: new Date(row.updated_at).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }),
        status: row.latest_status === "completed" ? "Complete" : row.latest_status || "Draft",
        finding_count: row.finding_count,
      }));
      setCases(mapped);
      localStorage.setItem("spectra-cases", JSON.stringify(mapped));
      setApiOnline(true);
      const connectorResponse = await fetch(`${API}/connectors`);
      if (connectorResponse.ok) setConnectorsReady(await connectorResponse.json());
    } catch {
      setApiOnline(false);
    }
  }

  useEffect(() => { void refreshCases(); }, []);
  useEffect(() => { if (apiOnline) return; const timer=window.setInterval(()=>void refreshCases(),3000); return ()=>window.clearInterval(timer); }, [apiOnline]);

  useEffect(() => {
    if (!activeJobId) return;
    const timer = window.setInterval(async () => {
      try {
        const response = await fetch(`${API}/jobs/${activeJobId}`);
        if (!response.ok) return;
        const job = await response.json();
        setLatestJob(job);
        if (["completed", "partial", "failed", "cancelled"].includes(job.status)) {
          setLatestFindings(job.findings || []);
          setActiveJobId(null);
          setNotice(`Collection ${job.status}: ${job.findings?.length || 0} findings recorded.`);
          await refreshCases();
        }
      } catch { /* keep polling while the local service is starting */ }
    }, 1400);
    return () => window.clearInterval(timer);
  }, [activeJobId]);

  async function addCase() {
    const target = query.trim();
    if (!target || !scopeConfirmed || purpose.trim().length < 8) return;
    const kind = target.includes("@") ? "Email" : target.includes(".") && !target.includes(" ") ? "Domain or URL" : "Username / indicator";
    setBusy(true);
    let createdId: string | null = null;
    try {
      if (apiOnline) {
        const createdResponse = await fetch(`${API}/investigations`, {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ target, purpose: purpose.trim(), scope_confirmed: true }),
        });
        const createdText = await createdResponse.text();
        if (!createdResponse.ok) throw new Error(JSON.parse(createdText).detail || "Could not create investigation.");
        const created = JSON.parse(createdText);
        createdId = created.id;
        const newCase: Case = { id: created.id, name: created.name, target: created.target, kind: created.target_type.toUpperCase(), updated: "Just now", status: "Draft", finding_count: 0 };
        setCases((current) => [newCase, ...current.filter((item) => item.id !== created.id)]);
        setSelectedCaseId(created.id);
        setLatestFindings([]);
        const compatible = connectorsReady.filter((connector) => connector.ready && selectedConnectorIds.includes(connector.id) && connector.input_types.includes(created.target_type)).map((connector) => connector.id);
        if (compatible.length) {
          const runResponse = await fetch(`${API}/investigations/${created.id}/collect`, {
            method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ connector_ids: compatible }),
          });
          const runText = await runResponse.text();
          if (!runResponse.ok) throw new Error(JSON.parse(runText).detail || "Could not start collection.");
          const run = JSON.parse(runText);
          setActiveJobId(run.id);
          setLatestJob(run);
          newCase.status = "queued";
          setNotice(`Case created. ${compatible.length} compatible connector${compatible.length === 1 ? "" : "s"} queued.`);
        } else {
          setNotice(`Case created. No selected connector currently supports ${created.target_type} indicators.`);
        }
        await refreshCases();
      } else {
        const next = [{ name: `${kind} investigation`, target, kind, updated: "Just now", status: "Local draft" }, ...cases];
        setCases(next);
        localStorage.setItem("spectra-cases", JSON.stringify(next));
        setNotice("Local service is offline. Saved a browser-only draft; no collection ran.");
      }
      setQuery("");
      setShowModal(false);
      setActive("Investigations");
      setScopeConfirmed(false);
    } catch (error) {
      const message = error instanceof Error ? error.message : "Unexpected error.";
      setNotice(createdId ? `Investigation created, but a later step failed: ${message}` : message);
    } finally { setBusy(false); }
  }

  async function openCase(item: Case) {
    setActive("Investigations");
    setSelectedCaseId(item.id || null);
    if (!item.id || !apiOnline) { setLatestFindings([]); return; }
    try {
      const response = await fetch(`${API}/investigations/${item.id}`);
      if (!response.ok) throw new Error("Could not load case.");
      const detail = await response.json();
      setLatestFindings(detail.findings || []);
      const jobs = detail.jobs || [];
      if (jobs.length) { setLatestJob(jobs[0]); if (["queued","running"].includes(jobs[0].status)) setActiveJobId(jobs[0].id); }
    } catch { setNotice("Could not load investigation details."); }
  }

  function closeNewCase() { setShowModal(false); setScopeConfirmed(false); }

  const visibleCases = cases.slice(0, 4);
  return <div className="app-shell">
    <aside className="sidebar">
      <div className="brand"><div className="brand-mark"><span /><span /><span /></div><div><strong>SPECTRA</strong><small>INTELLIGENCE WORKSPACE</small></div></div>
      <div className="workspace-switch"><div className="workspace-icon">P</div><div className="workspace-label"><span>Personal workspace</span><small>Local environment</small></div><ChevronDown size={15} /></div>
      <div className="nav-caption">WORKSPACE</div>
      <nav>{nav.map(({label, icon: Icon, badge}) => <button key={label} className={`nav-item ${active === label ? "selected" : ""}`} onClick={() => setActive(label)}><Icon size={17} strokeWidth={1.8} /><span>{label}</span>{badge && <b>{cases.length.toString().padStart(2,"0")}</b>}</button>)}</nav>
      <div className="nav-caption tools-caption">INTELLIGENCE MODULES</div>
      <nav className="module-nav">
        <button className="nav-item" onClick={() => {setActive("Social & identity"); document.getElementById("connectors")?.scrollIntoView({behavior:"smooth"});}}><UsersRound size={17}/><span>Social & identity</span><i className="dot dot-violet" /></button>
        <button className="nav-item" onClick={() => {setActive("Email OSINT"); document.getElementById("connectors")?.scrollIntoView({behavior:"smooth"});}}><Mail size={17}/><span>Email OSINT</span></button>
        <button className="nav-item" onClick={() => {setActive("Infrastructure"); document.getElementById("connectors")?.scrollIntoView({behavior:"smooth"});}}><Globe2 size={17}/><span>Infrastructure</span></button>
        <button className="nav-item" onClick={() => {setActive("Threat intel"); document.getElementById("connectors")?.scrollIntoView({behavior:"smooth"});}}><ShieldCheck size={17}/><span>Threat intelligence</span></button>
      </nav>
      <div className="sidebar-bottom"><div className="secure-note"><LockKeyhole size={15}/><span>Local-first storage</span><span className="secure-dot" /></div><button className="nav-item" onClick={() => setNotice("Settings are coming in the next milestone.")}><Settings2 size={17}/><span>Settings</span></button><button className="nav-item" onClick={() => setNotice("Help and documentation are being prepared.")}><CircleHelp size={17}/><span>Help & documentation</span></button><div className="profile"><div className="avatar">A</div><div><strong>Analyst</strong><small>Personal edition</small></div><MoreDots /></div></div>
    </aside>

    <main className="main-area">
      <header className="topbar"><div className="breadcrumbs"><span>Workspace</span><span className="slash">/</span><strong>{active}</strong></div><div className="top-actions"><div className="system-status"><span className="pulse"/>Local engine <b className={apiOnline ? "engine-online" : ""}>{apiOnline ? "Online" : "Offline"}</b></div><button className="icon-button" aria-label="Notifications" onClick={() => setNotice("No new notifications.")}><Bell size={17}/><i/></button><div className="top-avatar">A</div></div></header>
      <div className="content">
        {active === "Connectors" ? <CataloguePage connectors={connectorsReady} apiOnline={apiOnline} /> : active === "Investigations" ? <InvestigationWorkspace cases={cases} onOpen={openCase} selectedCaseId={selectedCaseId} findings={latestFindings} /> : active === "Entity graph" ? <GraphWorkspace cases={cases} /> : active === "Evidence vault" ? <EvidenceWorkspace cases={cases} /> : active === "Timeline" ? <TimelineWorkspace cases={cases} /> : active === "Reports" ? <ReportsWorkspace cases={cases} /> : <>
        <div className="welcome-row"><div><div className="eyebrow"><span className="eyebrow-line"/> YOUR INTELLIGENCE DESK</div><h1>Good morning, Analyst <span className="wave">✳</span></h1><p className="subtitle">A clearer view of your investigations, sources, and signals.</p></div><button className="button-primary" onClick={() => setShowModal(true)}><Plus size={16}/> New investigation</button></div>

        <section className="hero-card"><div className="hero-copy"><div className="hero-tag"><Sparkles size={13}/> INVESTIGATION ORCHESTRATOR <span className="tag-beta">LOCAL ENGINE</span></div><h2>Where should we<br/><em>start looking?</em></h2><p>Enter a public indicator to set up a scoped investigation. Choose the sources you want to consult before collecting.</p><div className="search-box"><Search size={18}/><input value={query} onChange={(e) => setQuery(e.target.value)} onKeyDown={(e) => e.key === "Enter" && setShowModal(true)} placeholder="Domain, IP, email, username, or public URL…"/><button onClick={() => setShowModal(true)}>Configure <ArrowUpRight size={15}/></button></div><div className="hero-foot"><LockKeyhole size={13}/> {apiOnline ? "Cases and evidence are stored in the local SQLite database" : "Local service offline · draft storage only"} <span>·</span> No source runs without confirmation</div></div><div className="hero-art" aria-hidden="true"><div className="orbit orbit-one"/><div className="orbit orbit-two"/><div className="orbit orbit-three"/><div className="art-core"><div className="core-glow"/><Activity size={32}/></div><div className="orbit-node node-a"><Fingerprint size={15}/></div><div className="orbit-node node-b"><Globe2 size={15}/></div><div className="orbit-node node-c"><ShieldCheck size={15}/></div><div className="art-label label-a">IDENTITY</div><div className="art-label label-b">INFRASTRUCTURE</div><div className="art-label label-c">THREAT DATA</div></div></section>

        <div className="section-heading"><div><div className="section-kicker">YOUR WORKSPACE</div><h2>At a glance</h2></div><button className="text-link" onClick={() => setActive("Investigations")}>View investigations <ArrowUpRight size={14}/></button></div>
        <div className="stats-grid"><Stat icon={Search} label="Investigations" value={String(cases.length).padStart(2,"0")} trend="Saved locally" tint="purple"/><Stat icon={Database} label="Evidence items" value={String(cases.reduce((n, item) => n + (item.finding_count || 0), 0)).padStart(2,"0")} trend="SHA-256 indexed" tint="cyan"/><Stat icon={Boxes} label="Connectors ready" value={String(connectorsReady.filter((item) => item.ready).length).padStart(2,"0")} trend={apiOnline ? "Local adapters" : "Service offline"} tint="amber"/><Stat icon={Clock3} label="Last activity" value={latestJob?.status ? latestJob.status.slice(0, 3).toUpperCase() : "—"} trend={latestJob?.status || "No collection runs"} tint="green"/></div>

        <div className="lower-grid">
          <section className="panel cases-panel"><div className="panel-heading"><div><div className="section-kicker">RECENT WORK</div><h3>Recent investigations</h3></div><button className="more-button" onClick={() => setActive("Investigations")}>View all <ArrowUpRight size={14}/></button></div><div className="case-list">{visibleCases.length ? visibleCases.map((item, i) => <div className="case-row" key={item.id || `${item.target}-${i}`}><div className={`case-icon case-${item.kind.toLowerCase().includes("domain") ? "domain" : item.kind.toLowerCase().includes("ip") ? "ip" : item.kind.toLowerCase().includes("email") ? "email" : "user"}`}>{item.kind.toLowerCase().includes("domain") ? <Globe2/> : item.kind.toLowerCase().includes("ip") ? <Network/> : item.kind.toLowerCase().includes("email") ? <Mail/> : <Fingerprint/>}</div><div className="case-main"><strong>{item.name}</strong><span>{item.target}</span></div><span className="case-kind">{item.kind}</span><span className={`case-status ${["Complete","completed"].includes(item.status) ? "ready" : "draft"}`}>{item.status}</span><span className="case-time">{item.updated}</span><button className="row-chevron" aria-label={`Open ${item.name}`} onClick={() => void openCase(item)}>›</button></div>) : <div className="cases-empty">Create an investigation to start collecting source-backed findings.</div>}</div><div className="panel-footer"><span>Showing {visibleCases.length} of {cases.length} investigations</span><button onClick={() => setActive("Investigations")}>Open workspace <ArrowUpRight size={13}/></button></div></section>
          <section className="panel activity-panel"><div className="panel-heading"><div><div className="section-kicker">SYSTEM</div><h3>Collection activity</h3></div><span className="live-label"><i/> {activeJobId ? "RUNNING" : "LOCAL"}</span></div><div className="empty-activity"><div className="empty-icon"><Activity size={20}/></div><strong>{latestJob ? `Latest run: ${latestJob.status}` : "Ready for a scoped collection"}</strong><p>{latestJob?.error || (apiOnline ? "Select supported sources when creating a case. Each connector runs independently." : "Start the local service to enable real source collection.")}</p>{activeJobId&&<button className="cancel-run" onClick={async()=>{try{await fetch(`${API}/jobs/${activeJobId}/cancel`,{method:"POST"});setLatestJob((job:any)=>({...job,status:"cancelling"}));}catch{setNotice("Could not cancel the collection job.");}}}>Cancel collection</button>}<button onClick={() => setActive("Connectors")}>Explore connectors <ArrowUpRight size={13}/></button></div><div className="activity-foot"><span className="local-lock"><LockKeyhole size={13}/> Local workspace</span><span>{apiOnline ? "API connected" : "API offline"}</span></div></section>
        </div>

        {latestFindings.length > 0 && <section className="panel findings-panel"><div className="panel-heading"><div><div className="section-kicker">RESULTS</div><h3>What the sources found</h3><p className="results-intro">These are leads reported by the selected sources. SPECTRA’s rule score is uncalibrated and is not a probability. Review each source before drawing conclusions.</p></div><span className="live-label">{latestFindings.length} FINDINGS</span></div><div className="findings-list">{latestFindings.slice(0,8).map((finding:any) => {const confidence=confidenceDescription(finding.confidence);return <article className="result-card" key={finding.id}><div className="result-card-head"><div><span className="result-label">POSSIBLE MATCH</span><h4>{finding.canonical_value}</h4></div><span className="finding-source">{finding.source}</span></div><p className="result-summary">{finding.summary}</p><div className="result-details"><span><b>Relationship</b>{readableRelation(finding.relation||"observation")}</span><span><b>Rule score · not probability</b>{confidence.score}% · uncalibrated</span><span><b>Seen by source</b>{readableDate(finding.observed_at)}</span></div><details className="result-provenance"><summary>Source quality and evidence details</summary><p>{finding.confidence_explanation}</p><span>Source reliability baseline: {Math.round((Number(finding.source_reliability)||0)*100)}% (provisional)</span><code>Evidence SHA-256: {finding.evidence_sha256 || "not available"}</code></details></article>;})}</div><div className="panel-footer"><span>Source matches are observations, not proof of identity or ownership.</span>{selectedCaseId && <div className="report-links"><a href={`${API}/investigations/${selectedCaseId}/reports/json`}>JSON</a><a href={`${API}/investigations/${selectedCaseId}/reports/csv`}>CSV</a><a href={`${API}/investigations/${selectedCaseId}/reports/pdf`}>PDF</a><a href={`${API}/investigations/${selectedCaseId}/reports/stix`}>STIX 2.1</a></div>}</div></section>}

        <section className="connectors-section" id="connectors"><div className="section-heading connector-heading"><div><div className="section-kicker">THE TOOLKIT</div><h2>Connectors & sources</h2><p>One workspace, many sources. Connectors will run only when you select and start them.</p></div><button className="text-link" onClick={() => setActive("Connectors")}>Browse all sources <ArrowUpRight size={14}/></button></div><div className="tool-grid">{filteredTools.slice(0,4).map((tool) => <ToolCard key={tool.name} tool={tool} onClick={() => setNotice(`${tool.name}: ${tool.state === "Planned" ? "adapter is planned; no collection runs yet." : "external access and credentials need review."}`)}/>)}</div><div className="connector-note"><div className="note-icon"><ShieldCheck size={16}/></div><div><strong>Evidence before conclusions</strong><p>Every future finding will retain its source, collection time, and verification status. A match is a lead, not proof of identity.</p></div><button onClick={() => setNotice("Connector setup will include version, license, rate limits, and data handling details.")}><span>How connectors work</span><ArrowUpRight size={14}/></button></div></section>
        <footer><span>© 2026 SPECTRA</span><span>PERSONAL INTELLIGENCE WORKSPACE</span><span className="footer-version"><span className="pulse"/> FOUNDATION BUILD 0.1</span></footer>
        </>}
      </div>
    </main>

    {showModal && <div className="modal-backdrop" onClick={() => !busy && closeNewCase()}><div className="modal modal-wide" onClick={(e) => e.stopPropagation()}><button className="modal-close" onClick={() => !busy && closeNewCase()} aria-label="Close"><X size={18}/></button><div className="modal-icon"><Search size={20}/></div><div className="section-kicker">START A CASE</div><h2>New investigation</h2><p>Choose the purpose and confirm scope. Collection only starts for sources you select and that support this indicator type.</p><label htmlFor="case-target">Indicator</label><div className="modal-input"><Search size={16}/><input id="case-target" autoFocus value={query} onChange={(e) => setQuery(e.target.value)} onKeyDown={(e) => e.key === "Enter" && addCase()} placeholder="example.com, IP address, email, username…"/></div><label htmlFor="case-purpose" className="purpose-label">Investigation purpose</label><input id="case-purpose" className="purpose-input" value={purpose} onChange={(e) => setPurpose(e.target.value)} maxLength={500}/><div className="source-picker"><div className="source-picker-head"><span>AVAILABLE SOURCES</span><small>{apiOnline ? `${connectorsReady.filter((source) => source.ready).length} ready` : "Service offline"}</small></div>{connectorsReady.map((connector) => <label className={`source-option ${connector.ready ? "" : "source-disabled"}`} key={connector.id}><input type="checkbox" disabled={!connector.ready || Boolean(query.trim()) && !connector.input_types.includes(guessTargetType(query))} checked={selectedConnectorIds.includes(connector.id) && (!query.trim() || connector.input_types.includes(guessTargetType(query)))} onChange={(e) => setSelectedConnectorIds((current) => e.target.checked ? [...current, connector.id] : current.filter((id) => id !== connector.id))}/><span><strong>{connector.name}</strong><small>{connector.summary} · {connector.input_types.join(", ")}</small></span><i>{connector.ready ? connector.runtime : "Not installed"}</i></label>)}{!connectorsReady.length && <div className="source-offline">Start the local API to see compatible sources. You can still save a browser-only draft.</div>}</div><label className="scope-check"><input type="checkbox" checked={scopeConfirmed} onChange={(e) => setScopeConfirmed(e.target.checked)}/><span>I confirm I am authorized to conduct this research. Selected sources may receive the indicator under their published terms.</span></label><div className="modal-actions"><button className="button-quiet" onClick={closeNewCase} disabled={busy}>Cancel</button><button className="button-primary" disabled={!query.trim() || purpose.trim().length < 8 || !scopeConfirmed || busy} onClick={() => void addCase()}>{busy ? "Creating…" : "Create & collect"} <ArrowUpRight size={14}/></button></div></div></div>}
    {notice && <div className="toast"><span className="toast-mark"><ShieldCheck size={15}/></span><span>{notice}</span><button onClick={() => setNotice("")} aria-label="Dismiss"><X size={15}/></button></div>}
  </div>;
}

function Stat({icon: Icon,label,value,trend,tint}:{icon:typeof Search;label:string;value:string;trend:string;tint:string}) { return <div className="stat-card"><div className="stat-top"><div className={`stat-icon ${tint}`}><Icon size={17}/></div><span className="stat-trend">{trend}</span></div><div className="stat-value">{value}</div><div className="stat-label">{label}</div></div>; }
function ToolCard({tool,onClick}:{tool:Tool;onClick:()=>void}) { const Icon=tool.icon; return <button className="tool-card" onClick={onClick}><div className={`tool-icon ${tool.tint}`}><Icon size={18}/></div><div className="tool-title"><strong>{tool.name}</strong><span className={`tool-state ${tool.state === "Needs setup" ? "needs" : "planned"}`}><i/>{tool.state}</span></div><p>{tool.detail}</p><div className="tool-bottom"><span>{tool.group}</span><ArrowDownRight size={15}/></div></button>; }
function MoreDots() { return <span className="more-dots"><i/><i/><i/></span>; }

function InvestigationWorkspace({cases,onOpen,selectedCaseId,findings}:{cases:Case[];onOpen:(item:Case)=>void;selectedCaseId:string|null;findings:any[]}) {
  const selected=cases.find((item)=>item.id===selectedCaseId);
  return <div className="data-page"><div className="page-title"><div><div className="eyebrow"><span className="eyebrow-line"/> CASE MANAGEMENT</div><h1>Investigations</h1><p>Review locally stored cases and open their source-backed findings.</p></div></div><section className="panel investigations-panel"><div className="panel-heading"><div><div className="section-kicker">LOCAL CASES</div><h3>{cases.length} investigations</h3></div><span className="live-label"><i/> SQLITE</span></div>{cases.length?cases.map((item,index)=><button className={`investigation-row ${item.id===selectedCaseId?"investigation-selected":""}`} key={item.id||`${item.target}-${index}`} onClick={()=>void onOpen(item)}><div className="case-icon case-domain"><Search size={14}/></div><span><strong>{item.name}</strong><small>{item.target} · {item.kind}</small></span><b>{item.finding_count||0} findings</b><i>{item.status}</i><ArrowUpRight size={14}/></button>):<div className="graph-empty"><Search size={26}/><strong>No investigations yet</strong><span>Create a case with a clear purpose and authorized scope to begin.</span></div>}</section>{selected&&<section className="panel case-detail-panel"><div className="panel-heading"><div><div className="section-kicker">SELECTED CASE</div><h3>{selected.target}</h3></div><div className="report-links"><a href={`${API}/investigations/${selected.id}/reports/json`}>JSON</a><a href={`${API}/investigations/${selected.id}/reports/csv`}>CSV</a></div></div>{findings.length?findings.slice(0,6).map((item:any)=><div className="case-finding" key={item.id}><strong>{item.canonical_value}</strong><span>{item.summary}</span><small>{item.source} · confidence {Math.round(item.confidence*100)}% · {item.collected_at}</small></div>):<div className="case-detail-empty">This case has no findings yet. Select compatible connectors and start a collection from the overview.</div>}</section>}</div>;
}

function CataloguePage({connectors, apiOnline}:{connectors:ConnectorInfo[];apiOnline:boolean}) {
  const [selected, setSelected] = useState("all");
  const [filter, setFilter] = useState("");
  const [versions, setVersions] = useState<Record<string,string>>({});
  const selectedCategory = catalogue.find((category) => category.id === selected);
  const categories = selectedCategory ? [selectedCategory] : catalogue;
  const readyIds = new Set(connectors.filter((connector) => connector.ready).map((connector) => connector.id));
  const statusFor = (entry:string) => {
    if (!apiOnline) return "API offline";
    const connector = connectors.find((item) => item.name.toLowerCase() === entry.toLowerCase());
    if (!connector) return "Not registered";
    return connector.status === "ready" ? "Ready" : connector.status === "setup_required" ? "Setup required" : "Planned";
  };
  const cliIdFor = (entry:string) => entry === "Sherlock" ? "sherlock" : entry === "Maigret" ? "maigret" : "";
  const checkVersion = async (id:string) => { try { const response=await fetch(`${API}/connectors/${id}/check`,{method:"POST"}); const data=await response.json(); setVersions((current)=>({...current,[id]:data.version||"version not available"})); } catch { setVersions((current)=>({...current,[id]:"check failed"})); } };
  const visible = categories.map((category) => ({
    ...category,
    entries: category.entries.filter((entry) => `${entry} ${category.name} ${category.summary}`.toLowerCase().includes(filter.toLowerCase())),
  })).filter((category) => category.entries.length > 0);

  return <div className="catalogue-page">
    <div className="catalogue-head"><div><div className="eyebrow"><span className="eyebrow-line"/> MASTER INTEGRATION CATALOGUE</div><h1>One workspace. <span>Many sources.</span></h1><p>Browse the full SPECTRA integration roadmap across social, email, infrastructure, media, threat intelligence, and analysis.</p></div><div className="catalogue-total"><strong>{catalogueCount}</strong><span>catalogue entries</span><small>{catalogue.length} integration groups</small></div></div>
    <div className="catalogue-banner"><ShieldCheck size={17}/><div><strong>{apiOnline ? `${readyIds.size} adapters ready · ${connectors.length} catalogue entries` : "Local connector service offline"}</strong><span>The catalogue is connected to the local API. Planned entries are visible for discovery but cannot run until an adapter, configuration, and source terms are reviewed.</span></div><span className="catalogue-zero">{readyIds.size} READY</span></div>
    <div className="catalogue-controls"><div className="catalogue-search"><Search size={16}/><input value={filter} onChange={(event) => setFilter(event.target.value)} placeholder="Search tools, platforms, and sources…"/></div><div className="catalogue-count"><Boxes size={15}/>{visible.reduce((n, category) => n + category.entries.length, 0)} shown</div></div>
    <div className="catalogue-layout"><aside className="category-list"><button className={selected === "all" ? "category-active" : ""} onClick={() => setSelected("all")}><span>All categories</span><b>{catalogueCount}</b></button>{catalogue.map((category) => <button key={category.id} className={selected === category.id ? "category-active" : ""} onClick={() => setSelected(category.id)}><span>{category.name}</span><b>{category.entries.length}</b></button>)}</aside><div className="category-results">{visible.map((category) => <section className="catalogue-group" key={category.id}><div className="catalogue-group-head"><div><div className="section-kicker">INTEGRATION GROUP</div><h2>{category.name}</h2><p>{category.summary}</p></div><span>{category.entries.length} entries</span></div><div className="catalogue-entries">{category.entries.map((entry, index) => {const status=statusFor(entry);const cliId=cliIdFor(entry);const installed=Boolean(cliId&&readyIds.has(cliId));return <div className="catalogue-entry" key={`${entry}-${index}`}><span className="entry-mark"><Boxes size={14}/></span><span className="entry-name">{entry}</span><span className={`entry-state ${status === "Ready" || installed ? "entry-ready" : ""}`} title={connectors.find((item)=>item.name.toLowerCase()===entry.toLowerCase())?.status_reason}><i/> {cliId ? installed ? versions[cliId] ? "Version checked" : "Installed" : "Not installed" : status}</span>{installed&&<button className="version-button" onClick={()=>void checkVersion(cliId)}>{versions[cliId]||"Check version"}</button>}</div>;})}</div></section>)}{visible.length === 0 && <div className="catalogue-empty"><Search size={22}/><strong>No catalogue entries match</strong><span>Try a different name or category.</span></div>}</div></div>
    <div className="catalogue-principle"><div className="note-icon"><LockKeyhole size={16}/></div><div><strong>Hybrid by design</strong><p>SPECTRA is being structured to host Python adapters, Go and Rust tools, fixed-argument CLI runners, and HTTP API connectors behind one normalized result model. Every run will be explicit and every finding will retain provenance.</p></div></div>
    <footer><span>© 2026 SPECTRA</span><span>PERSONAL INTELLIGENCE WORKSPACE</span><span className="footer-version"><span className="pulse"/> FOUNDATION BUILD 0.1</span></footer>
  </div>;
}

function GraphWorkspace({cases}:{cases:Case[]}) {
  const [caseId, setCaseId] = useState(cases.find((item) => item.id)?.id || "");
  const [graph, setGraph] = useState<{nodes:any[];edges:any[]}>({nodes:[],edges:[]});
  useEffect(() => { if (!caseId && cases.find((item) => item.id)?.id) setCaseId(cases.find((item) => item.id)!.id!); }, [cases,caseId]);
  useEffect(() => { if (!caseId) return; let alive = true; fetch(`${API}/investigations/${caseId}/graph`).then((r) => r.ok ? r.json() : Promise.reject()).then((data) => {if(alive)setGraph(data);}).catch(() => {if(alive)setGraph({nodes:[],edges:[]});}); return () => {alive=false;}; }, [caseId]);
  const root = graph.nodes[0];
  const satellites = graph.nodes.slice(1);
  const points = satellites.map((node,index) => {const angle=(Math.PI*2*index/Math.max(satellites.length,1))-Math.PI/2;return {...node,x:360+Math.cos(angle)*255,y:180+Math.sin(angle)*112};});
  return <div className="data-page"><div className="page-title"><div><div className="eyebrow"><span className="eyebrow-line"/> RELATIONSHIP ANALYSIS</div><h1>Entity graph</h1><p>Explore source-backed relationships for one investigation. Edges link findings to the original case target.</p></div><select value={caseId} onChange={(e)=>setCaseId(e.target.value)}><option value="">Select investigation</option>{cases.filter((item)=>item.id).map((item)=><option key={item.id} value={item.id}>{item.target}</option>)}</select></div><section className="panel graph-panel">{root && graph.nodes.length>1 ? <svg className="graph-svg" viewBox="0 0 720 360" role="img" aria-label="Investigation relationship graph"><defs><filter id="nodeGlow"><feGaussianBlur stdDeviation="7" result="blur"/><feMerge><feMergeNode in="blur"/><feMergeNode in="SourceGraphic"/></feMerge></filter></defs>{points.map((node,index)=><g key={`edge-${node.id}-${index}`}><line x1="360" y1="180" x2={node.x} y2={node.y} className="graph-edge"/><text x={(360+node.x)/2} y={(180+node.y)/2-6} className="graph-edge-label">{graph.edges[index]?.relation || "observed"}</text></g>)}{points.map((node)=><g key={node.id} className="graph-node"><circle cx={node.x} cy={node.y} r="23" className={`graph-node-circle ${String(node.entity_type).toLowerCase()}`} /><text x={node.x} y={node.y+4} className="graph-node-type">{String(node.entity_type).slice(0,3).toUpperCase()}</text><text x={node.x} y={node.y+42} className="graph-node-label">{String(node.label).slice(0,29)}</text></g>)}<g className="graph-node root"><circle cx="360" cy="180" r="34" className="graph-node-circle root-circle" filter="url(#nodeGlow)"/><text x="360" y="184" className="graph-node-type">{String(root.entity_type).slice(0,8).toUpperCase()}</text><text x="360" y="229" className="graph-node-label">{String(root.label).slice(0,34)}</text></g></svg> : <div className="graph-empty"><Network size={28}/><strong>{caseId ? "No linked findings yet" : "Select an investigation"}</strong><span>{caseId ? "Run compatible connectors to populate the graph. One source match is a lead, not identity proof." : "The graph is built from observations retained in the evidence store."}</span></div>}<div className="graph-footer"><span><i className="legend-root"/> Investigation target</span><span><i className="legend-node"/> Source observation</span><span>{graph.nodes.length} nodes · {graph.edges.length} relationships</span></div></section></div>;
}

function EvidenceWorkspace({cases}:{cases:Case[]}) {
  const [caseId,setCaseId]=useState(cases.find((item)=>item.id)?.id||"");
  const [findings,setFindings]=useState<any[]>([]);
  const [verification,setVerification]=useState<Record<string,string>>({});
  useEffect(()=>{if(!caseId&&cases.find((item)=>item.id)?.id)setCaseId(cases.find((item)=>item.id)!.id!);},[cases,caseId]);
  useEffect(()=>{if(!caseId)return;let alive=true;fetch(`${API}/investigations/${caseId}`).then((r)=>r.ok?r.json():Promise.reject()).then((data)=>{if(alive)setFindings(data.findings||[]);}).catch(()=>{if(alive)setFindings([]);});return()=>{alive=false;};},[caseId]);
  const verify=async(id:string)=>{try{const response=await fetch(`${API}/evidence/${id}/verify`);const result=await response.json();setVerification((current)=>({...current,[id]:result.valid?"Digest valid":"Mismatch"}));}catch{setVerification((current)=>({...current,[id]:"Could not verify"}));}};
  return <div className="data-page"><div className="page-title"><div><div className="eyebrow"><span className="eyebrow-line"/> EVIDENCE & VERIFICATION</div><h1>Evidence vault</h1><p>Each result keeps its source, collection time, an uncalibrated rule score, and an integrity hash.</p></div><select value={caseId} onChange={(e)=>setCaseId(e.target.value)}><option value="">Select investigation</option>{cases.filter((item)=>item.id).map((item)=><option key={item.id} value={item.id}>{item.target}</option>)}</select></div><section className="panel evidence-panel"><div className="panel-heading"><div><div className="section-kicker">SAVED RESULTS</div><h3>{findings.length} evidence records</h3></div><span className="live-label"><i/> STORED LOCALLY</span></div>{findings.length ? <div className="evidence-table">{findings.map((item)=>{const confidence=confidenceDescription(item.confidence);return <article className="evidence-item" key={item.id}><div className="evidence-type">{readableRelation(item.entity_type)}</div><div className="evidence-main"><strong>{item.canonical_value}</strong><span className="evidence-summary">{item.summary}</span><span className="confidence-note" title={item.confidence_explanation}>SPECTRA rule score: {confidence.score}% (uncalibrated, not probability)</span><span className="evidence-observed">Source observed: {readableDate(item.observed_at)}</span></div><div className="evidence-meta"><b>{item.source}</b><span>Collected {readableDate(item.collected_at)}</span><code title={item.evidence_sha256}>Evidence SHA-256: {item.evidence_sha256}</code><button className="verify-button" onClick={()=>void verify(item.id)}>Verify evidence integrity</button>{verification[item.id]&&<small className={verification[item.id]==="Digest valid"?"valid-digest":"invalid-digest"}>{verification[item.id]}</small>}</div></article>;})}</div> : <div className="graph-empty"><Database size={27}/><strong>{caseId ? "No evidence saved yet" : "Choose an investigation"}</strong><span>Results appear here after a collection finishes. Source details stay attached to each saved record.</span></div>}</section></div>;
}

function TimelineWorkspace({cases}:{cases:Case[]}) {
  const [caseId,setCaseId]=useState(cases.find((item)=>item.id)?.id||"");
  const [findings,setFindings]=useState<any[]>([]);
  useEffect(()=>{if(!caseId&&cases.find((item)=>item.id)?.id)setCaseId(cases.find((item)=>item.id)!.id!);},[cases,caseId]);
  useEffect(()=>{if(!caseId)return;let alive=true;fetch(`${API}/investigations/${caseId}`).then((r)=>r.ok?r.json():Promise.reject()).then((data)=>{if(alive)setFindings(data.findings||[]);}).catch(()=>{if(alive)setFindings([]);});return()=>{alive=false;};},[caseId]);
  const ordered=[...findings].sort((a,b)=>String(b.observed_at||b.collected_at).localeCompare(String(a.observed_at||a.collected_at)));
  return <div className="data-page"><div className="page-title"><div><div className="eyebrow"><span className="eyebrow-line"/> RESULT TIMELINE</div><h1>Investigation timeline</h1><p>See when a source recorded an event and when SPECTRA collected it. Rule scores are uncalibrated estimates, not probabilities.</p></div><select value={caseId} onChange={(e)=>setCaseId(e.target.value)}><option value="">Select investigation</option>{cases.filter((item)=>item.id).map((item)=><option key={item.id} value={item.id}>{item.target}</option>)}</select></div><section className="panel timeline-panel">{ordered.length?ordered.map((item)=>{const confidence=confidenceDescription(item.confidence);return <div className="timeline-item" key={item.id}><div className="timeline-rail"><i/></div><div className="timeline-card"><div className="timeline-top"><strong>{item.canonical_value}</strong><span>{item.source}</span></div><p>{item.summary}</p><div className="timeline-times"><span><b>Observed</b>{readableDate(item.observed_at)}</span><span><b>Collected</b>{readableDate(item.collected_at)}</span><span><b>Rule score</b>{confidence.score}% (uncalibrated)</span></div></div></div>;}) : <div className="graph-empty"><Clock3 size={27}/><strong>{caseId?"No observations yet":"Choose an investigation"}</strong><span>Timeline entries appear after a source returns a result.</span></div>}</section></div>;
}

function ReportsWorkspace({cases}:{cases:Case[]}) {
  return <div className="data-page"><div className="page-title"><div><div className="eyebrow"><span className="eyebrow-line"/> INVESTIGATION OUTPUT</div><h1>Reports</h1><p>Export evidence-backed investigation data for review and analysis.</p></div></div><section className="panel reports-panel"><div className="panel-heading"><div><div className="section-kicker">AVAILABLE CASE EXPORTS</div><h3>Investigation reports</h3></div></div>{cases.filter((item)=>item.id).length ? cases.filter((item)=>item.id).map((item)=><div className="report-row" key={item.id}><div><strong>{item.name}</strong><span>{item.target} · {item.finding_count||0} findings</span></div><a href={`${API}/investigations/${item.id}/reports/json`}>JSON <ArrowUpRight size={13}/></a><a href={`${API}/investigations/${item.id}/reports/csv`}>CSV <ArrowUpRight size={13}/></a><a href={`${API}/investigations/${item.id}/reports/pdf`}>PDF <ArrowUpRight size={13}/></a><a href={`${API}/investigations/${item.id}/reports/stix`}>STIX 2.1 <ArrowUpRight size={13}/></a></div>) : <div className="graph-empty"><BookOpen size={27}/><strong>No reports yet</strong><span>Create an investigation and collect source data to export a report.</span></div>}<div className="report-roadmap">Unsupported observable types are excluded from STIX output and counted in the response header.</div></section></div>;
}

export default App;
