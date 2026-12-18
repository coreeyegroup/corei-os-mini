import { FirstRunMode } from './PlatformMode';
import { useEffect, useRef, useState } from "react";
import Configuration from "./Configuration";
import Infrastructure, { Health, SignIn } from "./Infrastructure";
import AccessView, { OrgSwitcher, useMe } from "./Access";
import Manual, { openManualFor } from "./Manual";
import { useAudience } from "./audience";
import MarketData from "./MarketData";
import Intelligence from "./Intelligence";
import OptionChainView from "./OptionChain";
import { OrdersView, PortfolioView, RiskView, SignalsView, StrategiesView } from "./TradingViews";
import Cockpit from "./Cockpit";
import CommandView from "./CommandView";
import { PostTradeView } from "./TradingExtras";
import FlowView from "./FlowView";
import StrategyStudio from "./StrategyStudio";
import MyWorkspaces from "./MyWorkspaces";
import WorkbenchIcon from "./WorkbenchIcon";
import ErrorBoundary from "./ErrorBoundary";
import Sidebar, { Feeds, MarketWatch } from "./Sidebar";
import Toolbox from "./Toolbox";
import Stage from "./Pipeline";
import { PIPELINE, stageOf } from "./flow";
import { addReauthHandler, api } from "./Configuration";
import { ReauthDialog } from "./ConfigControls";
import { DESTINATIONS, goto, openRef, type Overview as OverviewData } from "./nav";
import { BlockerPanel } from "./NextStep";
import { initialLayout, launchContext, openWorkspace, useAddressBar } from "./workspaceLinks";
import "./workspaces.css";
import { ViewFocused, ViewVisible } from "./visibility";
import { themes, appearanceKey, defaultAppearance, restoreAppearance, type Appearance } from "./appearance";
import SettingsView from "./SettingsView";
import { SecondaryBar } from "./SecondaryBar";
import { TopBarStatus, TopBarRight } from "./TopBar";
import { setting, useSettings } from "./userSettings";
import { rolePins, useLayoutSync } from "./layoutSync";
import { helpInline, Info, installNoteToggle } from "./Info";
import { installStripScroll } from "./stripScroll";
import { MenuBar, CommandPalette, ResizeHandle, type Command } from "./WorkbenchControls";
import {
  defaults,
  key,
  restore,
  views,
  type Layout,
  type View,
} from "./layout";

type Runtime = {
  project_id: string;
  contract_version: number;
  release: string;
  commit?: string;
  schema?: string;
  database_connected: boolean;
  schema_ready?: boolean;
  demo_enabled: boolean;
  capabilities: {
    id: string;
    label: string;
    available: boolean;
    reason: string;
  }[];
};
const descriptions: Record<View, string> = {
  Overview: "Workspace readiness and capability map",
  "My Workspaces": "Saved trading layouts from market data to post-trade",
  "Market data": "1 · Market data: workspaces › sources › instruments, collection plans, feed quality, backfill, archive and backups",
  Configuration: "Providers, connections, accounts, instruments, symbol mappings and order-sending controls",
  "Option chain": "Indian F&O option chain with COREI intelligence: walls, gamma, max pain, expected move, build-ups, participants, report card, order checks",
  Intelligence: "2 · Market intelligence: select and compare collected data across sources, charts; features, sessions, regimes, screening",
  Signals: "3 · Signal intelligence: signal model, lifecycle, decision engine",
  Strategies: "4 · Strategy intelligence: versions, deployments, runtime, backtest",
  "Strategy Studio": "Simplified instrument observation, strategy scanning, building and results",
  Risk: "5 · Risk intelligence: limits, sizing, loss limits, margin and exposure",
  Portfolio: "6 · Portfolio intelligence: positions, P&L, exposure, capital",
  Execution: "7 · Execution: OMS, MT5 order adapter, routing, fills",
  "Post-trade": "8 · Post-trade: reconciliation, TCA, reports, audit, compliance",
  Operations: "Connection health, service status and operational records",
  Infrastructure: "Server and database health, PostgreSQL tables (view and edit), SQL console and edit log",
  Access: "Organisations, members, roles and grants, separation of duties, delegations, organisation settings, and the developer (platform) console",
  Settings: "Workspace layout and navigation preferences",
  Flow: "Calculation flow: every calculation, formula and equation as nodes and wires (n8n-style), with live values",
  Cockpit: "Signal cockpit: every formula's measured truth on one instrument, the Combination Brain, the trade plan and the chart, watches and decisions",
  Command: "Command view: every account by person, broker, strategy, risk and execution, with what needs attention first",
  Manual: "Manual: how every screen works — architecture, settings, flows and step-by-step workflows, for your role",
};
const activityLabels:Record<View,string>={Overview:'Home','My Workspaces':'Workspaces','Market data':'Market',Intelligence:'Intel','Option chain':'Options',Signals:'Signals',Strategies:'Strategy','Strategy Studio':'Studio',Risk:'Risk',Portfolio:'Portfolio',Execution:'Execution','Post-trade':'Post',Configuration:'Setup',Operations:'Monitor',Infrastructure:'System',Settings:'Settings',Flow:'Flow',Access:'Access',Cockpit:'Cockpit',Command:'Command',Manual:'Manual'};
/* The rail: home, then the trading flow in order (1 market data → 8 post-trade), watching, setting up. */
const RAIL:(View|'-')[]=['Overview','Command','My Workspaces','-','Market data','Intelligence','Option chain','Signals','Cockpit','Strategies','Strategy Studio','Risk','Portfolio','Execution','Post-trade','Flow','-','Operations','-','Configuration','Access','Infrastructure','-','Manual'];
const viewTitle:Record<View,string>={Overview:'Home','My Workspaces':'My workspaces','Market data':'Market data',Intelligence:'Market intelligence','Option chain':'Option chain',Signals:'Signals',Strategies:'Strategies','Strategy Studio':'Strategy Studio',Risk:'Risk',Portfolio:'Portfolio',Execution:'Execution','Post-trade':'Post-trade',Configuration:'Setup',Operations:'Monitor',Infrastructure:'System',Settings:'Settings',Flow:'Calculation flow',Access:'Access & organisations',Cockpit:'Signal cockpit',Command:'Command view',Manual:'Manual'};
const iconIndex:Record<View,number>={Overview:15,'My Workspaces':16,'Market data':1,Intelligence:17,'Option chain':25,Signals:12,Strategies:18,'Strategy Studio':19,Risk:13,Portfolio:20,Execution:21,'Post-trade':14,Configuration:23,Operations:8,Infrastructure:10,Settings:24,Flow:22,Access:26,Cockpit:27,Command:28,Manual:29};
function stored() {
  try {
    return initialLayout(localStorage.getItem(key));
  } catch {
    return initialLayout(null);
  }
}
export default function App() {
  useSettings();
  installNoteToggle();
  installStripScroll();
  const [me] = useMe();   // 1.35.1: platform-only destinations appear in Go to anything only for the developer team
  const aud = useAudience();   // 1.40.0 (DEC-192): installation-wide screens and banners only for the platform team
  const [launch] = useState(() => launchContext(window.location.search));
  const [appearance,setAppearance]=useState<Appearance>(()=>{try{return restoreAppearance(localStorage.getItem(appearanceKey));}catch{return {...defaultAppearance};}});
  const [pinned,setPinned]=useState<View[]>(()=>{try{const x=JSON.parse(localStorage.getItem('corei-os-mini.pins.v1')||'[]');return Array.isArray(x)?views.filter(v=>x.includes(v)):[];}catch{return [];}});
  const [closed,setClosed]=useState<View[]>([]);
  const [context,setContext]=useState<{view:View;group:number;x:number;y:number}|null>(null);
  const [appearanceError,setAppearanceError]=useState('');
  // The one password prompt (0.68.1): any request answered 428 (password needed again) asks here, on top of every
  // screen, then is retried — wherever it came from (Settings › Software update, Setup, a hidden tab…).
  const [reauth,setReauth]=useState<((ok:boolean)=>void)|null>(null);
  useEffect(()=>addReauthHandler(()=>new Promise<boolean>(resolve=>setReauth(()=>resolve))),[]);
  const appearancePatch=(p:Partial<Appearance>)=>setAppearance(a=>({...a,...p}));
  useEffect(()=>{
    document.documentElement.dataset.theme=appearance.theme;
    document.documentElement.style.setProperty('--ui-size',appearance.fontSize+'px');
    try{localStorage.setItem(appearanceKey,JSON.stringify(appearance));localStorage.setItem('corei-os-mini.pins.v1',JSON.stringify(pinned));setAppearanceError('');}catch{setAppearanceError('Appearance preferences could not be saved.');}
  },[appearance,pinned]);
  useEffect(()=>{const dismiss=()=>setContext(null);window.addEventListener('resize',dismiss);return ()=>window.removeEventListener('resize',dismiss);},[]);
  function togglePin(v:View){setPinned(p=>p.includes(v)?p.filter(x=>x!==v):[...p,v]);}
  function closeOthers(v:View, group:number){if(!allowLayoutChange())return;setLayout(x=>({...x,groups:x.groups.map((g,i)=>i===group?g.filter(t=>t===v||pinned.includes(t)):g),active:x.active.map((a,i)=>i===group?v:a)}));}
  // 0.74.0: on a phone-width screen the side bar is a drawer, closed by default, so it never pushes the content (e.g. sign-in)
  // sideways; the saved desktop layout preference is left untouched.
  const [narrow, setNarrow] = useState(() => typeof window !== 'undefined' && !!window.matchMedia?.('(max-width: 700px)').matches);
  const [drawer, setDrawer] = useState(false);
  useEffect(() => {
    const mq = window.matchMedia?.('(max-width: 700px)');
    if (!mq) return;
    const on = () => { setNarrow(mq.matches); setDrawer(false); };
    mq.addEventListener?.('change', on);
    return () => mq.removeEventListener?.('change', on);
  }, []);
  const [layout, setLayout] = useState<Layout>(stored),
    [runtime, setRuntime] = useState<Runtime | null>(null),
    [error, setError] = useState(""),
    [checking, setChecking] = useState(false),
    [events, setEvents] = useState<string[]>([]),
    [palette, setPalette] = useState(false),
    [help, setHelp] = useState(false),
    [bottomTab, setBottomTab] = useState("Activity"),
    [storageError, setStorageError] = useState("");
  const showLeft = narrow ? drawer : layout.left && !layout.maximized;
  const [checkedAt,setCheckedAt]=useState<number|null>(null);
  const alive = useRef(true),
    pending = useRef<AbortController | null>(null);
  const log = (message: string) =>
    setEvents((previous) =>
      [`${new Date().toLocaleTimeString()}  ${message}`, ...previous].slice(
        0,
        100,
      ),
    );
  const patch = (p: Partial<Layout>) => setLayout((x) => ({ ...x, ...p }));
  // 1.26.0 (CR-38, P-E): the layout can follow the account; a role layout pins that role's pages (never hides any).
  useLayoutSync({ layout, appearance, pinned }, (snap) => {
    try { setLayout(initialLayout(JSON.stringify(snap.layout))); } catch { /* keep this browser's layout */ }
    try { setAppearance(restoreAppearance(JSON.stringify(snap.appearance))); } catch { /* keep */ }
    if (Array.isArray(snap.pinned)) setPinned(views.filter((v) => snap.pinned.includes(v)));
  }, !!launch.detached);
  const role = setting<string>('workbench.role');
  const lastRole = useRef(role);
  useEffect(() => {
    if (role === lastRole.current) return;
    lastRole.current = role;
    if (role && role !== 'NONE') setPinned((p) => views.filter((v) => rolePins(role, p, views).includes(v)));
  }, [role]);
  useEffect(() => {
    try {
      if (launch.detached) return; // Detached workspaces must not overwrite the main layout.
      localStorage.setItem(key, JSON.stringify(layout));
      localStorage.setItem(
        `${key}.${layout.workspace}`,
        JSON.stringify(layout),
      );
      setStorageError("");
    } catch {
      setStorageError("Layout could not be saved in this browser.");
    }
  }, [layout]);
  async function refresh() {
    pending.current?.abort();
    const controller = new AbortController();
    pending.current = controller;
    const timer = setTimeout(() => controller.abort(), 8000);
    setChecking(true);
    setRuntime(null);
    setError("");
    try {
      const response = await fetch("/api/workstation", {
        signal: controller.signal,
        cache: "no-store",
      });
      if (!response.ok)
        throw new Error(`Backend returned HTTP ${response.status}`);
      const data = await response.json();
      if (
        data.project_id !== "corei-os-mini" ||
        data.contract_version !== 2 ||
        typeof data.database_connected !== "boolean" ||
        typeof data.demo_enabled !== "boolean" ||
        typeof data.release !== "string" ||
        !Array.isArray(data.capabilities) ||
        !data.capabilities.every(
          (c: Runtime["capabilities"][number]) =>
            typeof c.id === "string" &&
            typeof c.label === "string" &&
            typeof c.available === "boolean" &&
            typeof c.reason === "string",
        )
      )
        throw new Error(
          "Backend identity or capability contract does not match this workstation.",
        );
      if (alive.current && pending.current === controller) {
        setRuntime(data);
        setCheckedAt(Date.now());
        log("Backend identity verified");
      }
    } catch (e) {
      if (alive.current && pending.current === controller) {
        setError(
          controller.signal.aborted
            ? "Backend request timed out or was cancelled."
            : String(e instanceof Error ? e.message : e),
        );
        log("Backend status unavailable");
      }
    } finally {
      clearTimeout(timer);
      if (alive.current && pending.current === controller) setChecking(false);
    }
  }
  useEffect(() => {
    alive.current = true;
    void refresh();
    const interval=setInterval(()=>{if(document.visibilityState!=='hidden')void refresh();},30000);
    return () => {
      clearInterval(interval);
      alive.current = false;
      pending.current?.abort();
    };
  }, []);
  const [overview,setOverview]=useState<OverviewData|null>(null),[signedOut,setSignedOut]=useState(false);
  // Setup landing: until the firm's target track is set up, a session opened without a chosen view starts on the Setup path.
  const [setupState,setSetupState]=useState<{land_on_setup:boolean;done:number;total:number;target_track:string;overrides:number}|null>(null);
  async function loadOverview(){
    try{const d=await api('config/overview');
      // Show status only from a well-formed answer; anything else leaves the last good one.
      if(d&&d.feeds&&Array.isArray(d.order_sending)&&Array.isArray(d.attention)){setOverview(d);setSignedOut(false);}}
    catch(e){if((e as {status?:number}).status===401){setSignedOut(true);setOverview(null);}}
  }
  useEffect(()=>{void loadOverview();const t=setInterval(()=>{if(document.visibilityState!=='hidden')void loadOverview();},15000);
    const onSession=()=>void loadOverview();window.addEventListener('corei-session',onSession);
    return ()=>{clearInterval(t);window.removeEventListener('corei-session',onSession);};},[]);
  useEffect(()=>{const on=(e:Event)=>{const d=(e as CustomEvent).detail as {view:View};if(views.includes(d.view))go(d.view);};
    window.addEventListener('corei-goto',on);return ()=>window.removeEventListener('corei-goto',on);});
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const mod = e.ctrlKey || e.metaKey;
      const typing = e.target instanceof Element && e.target.closest('input,textarea,select,[contenteditable="true"]');
      if (mod && e.shiftKey && e.key.toLowerCase() === 'p') { e.preventDefault(); setPalette(x=>!x); return; }
      if (mod && !e.shiftKey && e.key.toLowerCase() === 'k') { e.preventDefault(); setPalette(x=>!x); return; }
      if (e.key === 'Escape') { setPalette(false); setHelp(false); setContext(null); }
      if (typing || palette || document.querySelector('dialog[open]')) return;
      if (mod && e.key.toLowerCase() === 'b') { e.preventDefault(); if (narrow && !e.altKey) setDrawer(d => !d); else patch(e.altKey?{right:!layout.right}:{left:!layout.left}); }
      if (mod && e.key.toLowerCase() === 'j') { e.preventDefault(); patch({bottom:!layout.bottom}); }
      if (mod && e.key === ',') { e.preventDefault(); go('Settings'); }
      if (mod && !e.shiftKey && (e.key === '=' || e.key === '+')) { e.preventDefault(); appearancePatch({fontSize:Math.min(16,appearance.fontSize+1)}); }
      if (mod && !e.shiftKey && e.key === '-') { e.preventDefault(); appearancePatch({fontSize:Math.max(11,appearance.fontSize-1)}); }
      if (mod && e.key === '\\') { e.preventDefault(); split(); }
      if (mod && ['1','2','3','4'].includes(e.key)) {e.preventDefault(); const i=Number(e.key)-1;if(i<layout.groups.length) patch({focus:i});}
      if (e.altKey && ['ArrowLeft','ArrowRight'].includes(e.key)) {e.preventDefault(); cycle(e.key==='ArrowRight'?1:-1);}
    };
    window.addEventListener('keydown',onKey);
    return ()=>window.removeEventListener('keydown',onKey);
  }, [layout, palette, narrow]);
  function cycle(direction:number) {
    const group=layout.groups[layout.focus];
    open(group[(group.indexOf(layout.active[layout.focus])+direction+group.length)%group.length]);
  }
  function preset(count:number, axis:Layout['axis']) {
    if(!allowLayoutChange())return;
    const selected:View[]=['Overview','Market data','Execution','Operations'];
    patch({groups:selected.slice(0,count).map(v=>[v]),active:selected.slice(0,count),focus:0,axis,maximized:false});
  }
  function open(view: View, group = layout.focus) {
    setLayout((x) => {
      const groups = x.groups.map((g) => [...g]),
        active = [...x.active];
      const target = Math.min(group, groups.length - 1);
      if (!groups[target].includes(view)) groups[target].push(view);
      active[target] = view;
      return { ...x, groups, active, focus: target, activity: view };
    });
    setPalette(false);

  }
  /* Show a view as its own workspace (as in VS Code): focus it where it is already open, otherwise open it as a new
   * tab of the focused group — the screens already open stay open, each keeping its own state. */
  useEffect(()=>{
    if(!overview) return;
    let stop=false;
    const load=()=>api('trading/setup/landing').then(r=>{if(!stop)setSetupState(r);}).catch(()=>undefined);
    void load(); const t=setInterval(load,60_000);
    return ()=>{stop=true;clearInterval(t);};
  },[!!overview]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(()=>{
    const start=setting<string>('workbench.start');
    if(launch.view||!overview) return;
    if(start==='DESKS'){ try{ if(sessionStorage.getItem('corei-os-mini.start.landed')) return; sessionStorage.setItem('corei-os-mini.start.landed','1'); }catch{ /* ignore */ } go('My Workspaces'); return; }
    if(start!=='SETUP_UNTIL_DONE'||!setupState?.land_on_setup) return;
    try{ if(sessionStorage.getItem('corei-os-mini.setup.landed')) return; sessionStorage.setItem('corei-os-mini.setup.landed','1'); }catch{ /* storage may be unavailable: land every time */ }
    goto('Configuration','guide'); go('Configuration');
  },[setupState?.land_on_setup,!!overview]); // eslint-disable-line react-hooks/exhaustive-deps
  function go(view: View) {
    const at = layout.groups.findIndex(g => g.includes(view));
    open(view, at >= 0 ? at : layout.focus);
  }
  function selectDomain(view: View) {
    const openStudioOnMobile = view === 'Strategy Studio' && layout.active[layout.focus] !== view
      && window.matchMedia?.('(max-width: 640px)').matches;
    if (openStudioOnMobile) patch({ left: false, maximized: false });
    else if (!layout.left || layout.maximized) patch({ left: true, maximized: false });
    go(view);
  }
  function close(view: View, group: number) {
    if(!allowLayoutChange())return;
    if(pinned.includes(view)) return;
    setClosed(x=>[view,...x].slice(0,20));
    setLayout((x) => {
      const groups = x.groups.map((g) => [...g]),
        active = [...x.active];
      groups[group] = groups[group].filter((v) => v !== view);
      if (!groups[group].length) {
        if (groups.length === 1) {
          groups[0] = ["Overview"];
          active[0] = "Overview";
        } else {
          groups.splice(group, 1);
          active.splice(group, 1);
        }
      } else if (active[group] === view) active[group] = groups[group][0];
      return {
        ...x,
        groups,
        active,
        focus: Math.min(x.focus, groups.length - 1),
        maximized: false,
      };
    });
  }
  function split() {
    setLayout((x) =>
      x.groups.length >= 4
        ? { ...x, axis: x.axis === "row" ? "column" : "row" }
        : {
            ...x,
            groups: [...x.groups, [x.active[x.focus]]],
            active: [...x.active, x.active[x.focus]],
            focus: x.groups.length,
            maximized: false,
          },
    );
  }
  function moveTab(view: View, from: number, to: number) {
    if(!allowLayoutChange())return;
    if (from === to) {
      setLayout((x) => ({
        ...x,
        groups: x.groups.map((g, i) =>
          i === to ? [...g.filter((v) => v !== view), view] : g,
        ),
      }));
      return;
    }
    setLayout((x) => {
      const groups = x.groups.map((g) => [...g]),
        active = [...x.active];
      groups[from] = groups[from].filter((v) => v !== view);
      if (!groups[to].includes(view)) groups[to].push(view);
      active[to] = view;
      if (!groups[from].length) {
        groups[from] = ["Overview"];
        active[from] = "Overview";
      } else if (active[from] === view) active[from] = groups[from][0];
      return { ...x, groups, active, focus: to };
    });
  }
  const active = layout.active[layout.focus];
  useAddressBar(active, launch.detached, (view, section) => goto(view, section));
  function allowLayoutChange(){return window.dispatchEvent(new Event('corei-before-layout-change',{cancelable:true}));}
  function switchWorkspace(name:string){
    if(!allowLayoutChange())return;
    let saved = defaults(name);
    try { const raw = localStorage.getItem(`${key}.${name}`); if (raw) saved = { ...restore(raw), workspace: name }; } catch {}
    setLayout(saved); log(`Layout switched to ${name}`);
  }

  function body(view: View) {
    if (view === "Configuration") return <Configuration/>;
    if (view === "Infrastructure") return aud.sees(view) ? <Infrastructure/>
      : <div className="content"><p className="cfg-note" role="note">System (server, database and history) belongs to the platform team that runs this installation. Your organisation's settings are under <button type="button" className="linkish" onClick={()=>goto('Access','settings')}>Access › Settings</button>.</p></div>;
    if (view === "Access") return <AccessView/>;
    if (view === "Manual") return <Manual/>;
    if (view === "Market data") return <MarketData/>;
    if (view === "Settings") return <SettingsView appearance={appearance} themes={themes} setAppearance={appearancePatch} resetAppearance={()=>setAppearance({...defaultAppearance})}
      layout={layout} setLayout={p=>patch(p)} resetLayout={()=>{if(!allowLayoutChange())return;patch({...defaults(layout.workspace)});log("Layout reset");}}
      shortcuts={commands} roles={overview?.user.roles??[]}/>;
    if (view === "Overview") return <Home overview={overview} signedOut={signedOut} runtime={runtime} error={error} refresh={()=>{void refresh();void loadOverview();}}/>;
    if (view === "My Workspaces") return <MyWorkspaces username={overview?.user.username} signedOut={signedOut} loadError={error}
      refreshSession={() => window.dispatchEvent(new Event('corei-session'))} />;
    if (view === "Operations") return <Monitor overview={overview} signedOut={signedOut}/>;
    if (view === "Intelligence") return <Intelligence open={v=>goto(v)}/>;
    if (view === "Option chain") return <OptionChainView/>;
    if (view === "Signals") return <SignalsView/>;
    if (view === "Cockpit") return <Cockpit/>;
    if (view === "Command") return <CommandView/>;
    if (view === "Strategies") return <StrategiesView/>;
    if (view === "Strategy Studio") return <StrategyStudio/>;
    if (view === "Risk") return <RiskView/>;
    if (view === "Portfolio") return <PortfolioView/>;
    if (view === "Execution") return <OrdersView/>;
    if (view === "Post-trade") return <PostTradeView/>;
    if (view === "Flow") return <FlowView/>;
    if (stageOf(view)) return <Stage view={view} open={v=>goto(v)}/>;
    return null;
  }
  const commands:Command[] = [
    ...DESTINATIONS.filter(d=>(!d.platform||me?.platform)&&aud.sees(d.view)&&(!d.section||aud.sees(`${d.view}:${d.section}`))).map(d=>({section:'Go to',label:`${d.group} › ${d.label}`,keywords:d.keywords,run:()=>{goto(d.view,d.section);go(d.view);}})),
    // View: what is shown and how it looks
    {section:'View',group:'Commands',label:'Command palette',shortcut:'Ctrl+Shift+P',run:()=>setPalette(true)},
    {section:'View',group:'Commands',label:'Settings',shortcut:'Ctrl+,',run:()=>open('Settings')},
    {section:'View',group:'Show',label:'Side bar',shortcut:'Ctrl+B',checked:layout.left,run:()=>patch({left:!layout.left})},
    {section:'View',group:'Show',label:'Panel',shortcut:'Ctrl+J',checked:layout.bottom,run:()=>patch({bottom:!layout.bottom})},
    {section:'View',group:'Show',label:'Secondary side bar',shortcut:'Ctrl+Alt+B',checked:layout.right,run:()=>patch({right:!layout.right})},
    {section:'View',group:'Show',label:'Activity bar',checked:appearance.activity,run:()=>appearancePatch({activity:!appearance.activity})},
    {section:'View',group:'Show',label:'Status bar',checked:appearance.status,run:()=>appearancePatch({status:!appearance.status})},
    {section:'View',group:'Show',label:'Wrapped tabs',checked:appearance.wrapTabs,run:()=>appearancePatch({wrapTabs:!appearance.wrapTabs})},
    {section:'View',group:'Show',label:'Focus mode',checked:layout.maximized,run:()=>patch({maximized:!layout.maximized})},
    {section:'View',group:'Appearance',label:'Zoom in (text size)',shortcut:'Ctrl+=',run:()=>appearancePatch({fontSize:Math.min(16,appearance.fontSize+1)})},
    {section:'View',group:'Appearance',label:'Zoom out (text size)',shortcut:'Ctrl+-',run:()=>appearancePatch({fontSize:Math.max(11,appearance.fontSize-1)})},
    ...themes.map(theme=>({section:'View',group:'Color theme',label:`Color theme: ${theme}`,checked:appearance.theme===theme,run:()=>appearancePatch({theme})})),
    // Go: moving around
    {section:'Go',group:'Find',label:'Go to anything…',shortcut:'Ctrl+K',run:()=>setPalette(true)},
    {section:'Go',group:'Tabs',label:'Next tab',shortcut:'Alt+Right',run:()=>cycle(1)},
    {section:'Go',group:'Tabs',label:'Previous tab',shortcut:'Alt+Left',run:()=>cycle(-1)},
    ...views.map(v=>({section:'Go',group:'Open',label:`Open ${v}`,run:()=>open(v)})),
    // Window: tabs, groups and saved layouts
    {section:'Window',group:'Tabs',label:'Close active tab',run:()=>close(active,layout.focus)},
    {section:'Window',group:'Tabs',label:'Close other tabs in group',run:()=>closeOthers(active,layout.focus)},
    {section:'Window',group:'Tabs',label:'Reopen last closed tab',run:()=>{if(closed.length){open(closed[0]);setClosed(x=>x.slice(1));}}},
    {section:'Window',group:'Tabs',label:pinned.includes(active)?'Unpin active tab':'Pin active tab',run:()=>togglePin(active)},
    {section:'Window',group:'Groups',label:'Split (add a group, up to four)',shortcut:'Ctrl+\\',run:split},
    {section:'Window',group:'Groups',label:'Single group',run:()=>preset(1,'row')},
    {section:'Window',group:'Groups',label:'Two columns',run:()=>preset(2,'row')},
    {section:'Window',group:'Groups',label:'Two rows',run:()=>preset(2,'column')},
    {section:'Window',group:'Groups',label:'Three columns',run:()=>preset(3,'row')},
    {section:'Window',group:'Groups',label:'Four groups',run:()=>preset(4,'row')},
    {section:'Window',group:'Groups',label:'Change split orientation',run:()=>patch({axis:layout.axis==='row'?'column':'row'})},
    {section:'Window',group:'Groups',label:'Open active view in other group',run:()=>{if(layout.groups.length>1)open(active,(layout.focus+1)%layout.groups.length);}},
    ...["Research","Execution","Operations"].map(name=>({section:'Window',group:'Saved layouts',label:`Saved layout: ${name}`,checked:layout.workspace===name,run:()=>switchWorkspace(name)})),
    {section:'Window',group:'Saved layouts',label:'Reset current layout',run:()=>{if(allowLayoutChange())setLayout(defaults(layout.workspace));}},
    {section:'Window',group:'Saved layouts',label:'Open in new browser window',run:()=>openWorkspace(active,true)},
    // Help
    {section:'Help',label:'Keyboard shortcuts & workbench guide',run:()=>setHelp(true)},
    {section:'Help',label:'Refresh server status',run:()=>void refresh()},
    {section:'Help',label:'About COREI-OS-MINI',run:()=>{goto('Settings','about');go('Settings');}},
    {section:'Help',label:'Check for updates…',run:()=>{goto('Settings','software-update');go('Settings');}},
  ];
  const badge=(v:View)=>!overview?null:v==='Market data'&&overview.feeds.problems?{n:overview.feeds.problems,tone:'bad'}
    :v==='Configuration'&&overview.approvals?{n:overview.approvals,tone:'warn'}
    :v==='Operations'&&overview.attention.some(a=>a.severity==='CRITICAL')?{n:overview.attention.filter(a=>a.severity==='CRITICAL').length,tone:'bad'}:null;
  const live=overview?.order_sending.filter(o=>o.enabled).map(o=>o.environment)??[];
  const multi=layout.groups.length>1;
  return (
    <div data-studio-active={active === 'Strategy Studio' ? true : undefined} className={`app help-${helpInline()?'inline':'icon'} density-${appearance.density.toLowerCase()} ${appearance.wrapTabs?"wrap-tabs":""} ${showLeft?"with-sidebar":""} ${narrow?"narrow":""}`}>
      <a className="skip-workspace" href="#workspace-content" onClick={event => {
        event.preventDefault();
        document.getElementById("workspace-content")?.focus();
      }}>Skip to workspace content</a>
      <BlockerPanel />
      <header className="top">
        <div className="brand"><b>◈</b> COREI<span>OS MINI</span></div>
        <MenuBar commands={commands} compact={setting<string>('workbench.menu')==='COMPACT'}/>
        <button className="command" onClick={() => setPalette(true)} aria-label="Go to anything">
          <span>Go to anything…</span><kbd>Ctrl K</kbd>
        </button>
        <TopBarStatus overview={overview} signedOut={signedOut} setup={setupState} live={live} platform={aud.platform} open={(v,section)=>{if(section)goto(v,section);go(v);}}/>
        <button type="button" className="top-manual" aria-label="Manual for this page" title="Manual for this page (how it works, settings, steps)" onClick={()=>openManualFor(active)}>📖</button>
        {!signedOut && <OrgSwitcher/>}
        <TopBarRight overview={overview} layout={layout} patch={p=>patch(p)} open={(v,section)=>{if(section)goto(v,section);go(v);}} onBell={()=>patch({bottom:true})}/>
      </header>
      {aud.platform&&overview?.platform_mode&&overview.platform_mode.chosen===false&&<FirstRunMode admin={(overview?.user.roles??[]).includes('ADMIN')}
        done={()=>window.dispatchEvent(new Event('corei-session'))}/>}
      {aud.platform&&overview?.platform_mode?.mode==='DEVELOPMENT'&&<button type="button" className="test-banner" role="status" aria-label="Test platform"
        title="Development mode: PAPER and DEMO gates only warn; passwords need 2 characters; test data can be reset. Open Platform mode."
        onClick={()=>goto('Configuration','mode')}>
        <b>TEST</b><span>Development mode · gates warn only · {overview.platform_mode.allow_live_in_development?'LIVE allowed — real money possible':'LIVE order sending off'}</span></button>}
      <div className="shell">
        {appearance.activity && <nav className="activity" aria-label="Activities">
          {narrow && <button className="rail-drawer" aria-label={drawer ? 'Hide side bar' : 'Show side bar'} aria-expanded={drawer}
            onClick={() => setDrawer(d => !d)}>☰</button>}
          {RAIL.filter(v=>v==='-'||aud.sees(v)).map((v,i) => v==='-' ? <span key={'sep'+i} className="rail-sep" aria-hidden="true"/> : (
            <button key={v} title={`${stageOf(v)?`${stageOf(v)!.n} · `:''}${viewTitle[v]} — ${descriptions[v]}`} aria-label={v}
              aria-current={active === v ? "page" : undefined}
              onClick={(e) => { if (e.ctrlKey || e.metaKey) open(v); else selectDomain(v); }}>
              <WorkbenchIcon index={iconIndex[v]}/><span className="sr-only">{activityLabels[v]}</span>
              {(()=>{const b=badge(v);return b?<span className={`rail-badge ${b.tone}`}>{b.n}</span>:null;})()}
            </button>
          ))}
          <span className="rail-spacer"/>
          <button title="Settings — appearance and layout" aria-label="Settings" aria-current={active==='Settings'?'page':undefined} onClick={()=>selectDomain('Settings')}>
            <WorkbenchIcon index={iconIndex.Settings}/><span className="sr-only">Settings</span></button>
        </nav>}
        {showLeft && (
          <aside className="explorer sidebar" style={narrow ? undefined : { width: layout.leftWidth }}>
            <div className="panel-heading">
              <span>{viewTitle[active].toUpperCase()}</span>
              <button title="Hide side bar (Ctrl+B)" aria-label="Hide side bar" onClick={() => narrow ? setDrawer(false) : patch({ left: false })}>×</button>
            </div>
            <div className="sb-scroll"><ErrorBoundary name="Side bar"><Sidebar view={active} overview={overview}/></ErrorBoundary></div>
          </aside>
        )}
        {showLeft && !narrow && <ResizeHandle label="Resize explorer" value={layout.leftWidth} min={160} max={380} change={leftWidth=>patch({leftWidth})}/>}
        <main id="workspace-content" tabIndex={-1}>
          <div className={`groups count-${layout.groups.length}`} style={{ flexDirection: layout.axis }}>
            {layout.groups.map((group, i) => (
              <section hidden={layout.maximized && layout.focus!==i} className={`group ${layout.focus === i ? "focused" : ""}`} key={i}
                onFocus={() => { if (layout.focus !== i) patch({ focus: i }); }}>
                {<div className="tabs" role="tablist" aria-label={`Workspace group ${i + 1}`}
                  onDragOver={(e) => e.preventDefault()}
                  onDrop={(e) => { e.preventDefault(); try { const d = JSON.parse(e.dataTransfer.getData("text/plain"));
                    if (views.includes(d.view) && Number.isInteger(d.from) && layout.groups[d.from]?.includes(d.view)) moveTab(d.view, d.from, i); } catch { /* unrelated drag */ } }}>
                  {[...group].sort((a,b)=>Number(pinned.includes(b))-Number(pinned.includes(a))).map((v) => (
                    <div className={`tab ${layout.active[i] === v ? "active" : ""}`} key={v}
                      onContextMenu={e=>{e.preventDefault();setContext({view:v,group:i,x:Math.max(8,Math.min(e.clientX,window.innerWidth-240)),y:Math.max(8,Math.min(e.clientY,window.innerHeight-180))});}}
                      draggable onDragStart={(e) => e.dataTransfer.setData("text/plain", JSON.stringify({ view: v, from: i }))}>
                      <button role="tab" aria-selected={layout.active[i] === v} tabIndex={layout.active[i]===v?0:-1}
                        onKeyDown={e=>{if(['ArrowLeft','ArrowRight','Home','End'].includes(e.key)){e.preventDefault();const tabs=[...e.currentTarget.closest('.tabs')!.querySelectorAll<HTMLButtonElement>('[role="tab"]')];const at=tabs.indexOf(e.currentTarget);const next=e.key==='Home'?0:e.key==='End'?tabs.length-1:(at+(e.key==='ArrowRight'?1:-1)+tabs.length)%tabs.length;tabs[next].click();tabs[next].focus();}}}
                        onClick={() => open(v, i)} title={descriptions[v]} data-n={stageOf(v)?.n}><span className="tab-ico" aria-hidden="true"><WorkbenchIcon index={iconIndex[v]}/></span>{pinned.includes(v)?"◆ ":""}{viewTitle[v]}</button>
                      <button tabIndex={layout.active[i] === v ? 0 : -1} disabled={pinned.includes(v)} title={pinned.includes(v)?"Unpin this tab to close it":"Close tab"} aria-label={`Close ${v} in group ${i + 1}`} onClick={() => close(v, i)}>×</button>
                    </div>
                  ))}
                  <span className="tab-tools" role="toolbar" aria-label={`${viewTitle[layout.active[i]]} workspace actions`}>
                    <button aria-label={`Split ${layout.active[i]} to the right`} title={layout.groups.length>=4?'Four groups open: this changes the split direction':'Open another workspace group beside this one (Ctrl+\\)'} onClick={split}><span aria-hidden="true">◫</span></button>
                    <button aria-label={`Open ${layout.active[i]} in new tab`} title="Open this workspace in a new tab of this browser" onClick={()=>openWorkspace(layout.active[i],false)}><span aria-hidden="true">↗</span></button>
                    <button aria-label={`Open ${layout.active[i]} in new window`} title="Open this workspace in a new browser window (e.g. on a second monitor)" onClick={()=>openWorkspace(layout.active[i],true)}><span aria-hidden="true">⧉</span></button>
                    {multi && <button aria-label={layout.maximized?'Restore groups':`Maximise ${layout.active[i]}`} title={layout.maximized?'Show every group again':'Show only this group'} onClick={()=>patch({focus:i,maximized:!layout.maximized})}>{layout.maximized?'▭':'▢'}</button>}
                  </span>
                </div>}
                <div className="view" role="tabpanel" aria-label={layout.active[i]}>
                  {group.map(v=><div key={v} hidden={layout.active[i]!==v}><ViewVisible.Provider value={layout.active[i]===v&&!(layout.maximized&&layout.focus!==i)}><ViewFocused.Provider value={layout.focus === i && layout.active[i] === v}><ErrorBoundary name={viewTitle[v]}>{body(v)}</ErrorBoundary></ViewFocused.Provider></ViewVisible.Provider></div>)}
                </div>
              </section>
            ))}
          </div>
          {layout.bottom && !layout.maximized && (
            <section className="bottom toolbox" style={{ height: layout.bottomHeight }}>
              <ResizeHandle label="Resize bottom panel" horizontal reverse value={layout.bottomHeight} min={90} max={500} change={bottomHeight=>patch({bottomHeight})}/>
              <ErrorBoundary name="Toolbox"><Toolbox overview={overview} activity={events} close={()=>patch({ bottom: false })}/></ErrorBoundary>
            </section>
          )}
        </main>
        {layout.right && !layout.maximized && <ResizeHandle label="Resize inspector" reverse value={layout.rightWidth} min={200} max={440} change={rightWidth=>patch({rightWidth})}/>}
        {layout.right && !layout.maximized && (
          <aside className="inspector" style={{ width: layout.rightWidth }}>
            <div className="panel-heading"><span>TRADING</span><button title="Hide secondary side bar (Ctrl+Alt+B)" aria-label="Hide secondary side bar" onClick={() => patch({ right: false })}>×</button></div>
            <div className="sb-scroll"><ErrorBoundary name="Secondary side bar"><SecondaryBar overview={overview} signedOut={signedOut}/></ErrorBoundary></div>
          </aside>
        )}
      </div>
      {appearance.status && <footer>
        <span><span className={`dot ${runtime ? "ready" : ""}`} />{runtime ? (runtime.database_connected ? "Server and database OK" : "Database unavailable") : checking ? "Connecting…" : "Server unavailable"}</span>
        {overview && <button className="footer-link" onClick={()=>{goto('Market data','live');go('Market data');}}>
          {overview.feeds.paused ? 'Market data paused' : overview.feeds.collectors ? `Market data: ${overview.feeds.live} of ${overview.feeds.collectors} feeds live${overview.feeds.problems?` · ${overview.feeds.problems} with a problem`:''}` : `Market data: ${overview.feeds.active_plans} active plan${overview.feeds.active_plans===1?'':'s'}`}</button>}
        {overview && <button className="footer-link" onClick={()=>{goto('Configuration','controls');go('Configuration');}}>Order sending {live.length?`ON (${live.join(', ')})`:'OFF'}</button>}
        {overview && overview.attention.length>0 && <button className="footer-link" onClick={()=>go('Operations')}>{overview.attention.length} item{overview.attention.length>1?'s need':' needs'} attention</button>}
        <span className="push">{appearanceError || storageError || (multi ? `${layout.groups.length} groups · ${layout.workspace} layout` : runtime?.release ?? '')}</span>
      </footer>}
      {context && <div className="context-overlay" onPointerDown={()=>setContext(null)}><div className="tab-context" style={{left:context.x,top:context.y}} role="dialog" aria-label="Tab actions" onPointerDown={e=>e.stopPropagation()} onKeyDown={e=>{if(e.key==='Escape')setContext(null);}}>
        <button autoFocus onClick={()=>{togglePin(context.view);setContext(null);}}>{pinned.includes(context.view)?'Unpin tab':'Pin tab'}</button>
        <button disabled={pinned.includes(context.view)} onClick={()=>{close(context.view,context.group);setContext(null);}}>Close tab</button>
        <button onClick={()=>{closeOthers(context.view,context.group);setContext(null);}}>Close other unpinned tabs</button>
        <button disabled={layout.groups.length<2} onClick={()=>{moveTab(context.view,context.group,(context.group+1)%layout.groups.length);setContext(null);}}>Move to next group</button>
        <button onClick={()=>{openWorkspace(context.view,true);setContext(null);}}>Open in separate window</button>
        <button onClick={()=>setContext(null)}>Dismiss · Esc</button>
      </div></div>}
      {palette && <CommandPalette commands={commands} dismiss={()=>setPalette(false)}/>}
      {reauth && <ReauthDialog done={ok=>{reauth(ok);setReauth(null);}}/>}
      {help && <div className="overlay" onClick={()=>setHelp(false)}><div className="palette guide" role="dialog" aria-modal="true" aria-label="Workbench guide" onClick={e=>e.stopPropagation()}><h2>Working faster</h2><button autoFocus onClick={()=>setHelp(false)}>Close guide · Esc</button>
        <p><b>Ctrl K</b> goes to any screen or section by typing a few letters. The rail on the left shows the main areas; a red number means something there needs attention. Click a status chip at the top to go straight to it.</p>
        <p>Two levels, as in VS Code. <b>Main workspaces</b>: Market data, Market intelligence, Signals, Strategies, Risk, Portfolio, Execution, Post-trade, Setup — each its own tab (top right: <b>Split</b>, <b>New tab</b>, <b>New window</b>). <b>Sub-workspace</b>: inside each, that domain's items are sub-tabs (the side bar opens them); <b>+ Open…</b> adds one, × closes, drag a sub-tab or use <b>Split</b> to see items side by side; ↗ ⧉ open one item in a new tab or window. Right-click a main tab to pin it.</p>
        {commands.filter(c=>c.shortcut).map(c=><div className="shortcut-row" key={c.label}><span>{c.label}</span><kbd>{c.shortcut}</kbd></div>)}
        <p>Ctrl+1–4 focuses a group. Alt+←/→ switches tabs.</p></div></div>}
    </div>
  );
}

function Home({ overview, signedOut, runtime, error, refresh }: { overview: OverviewData | null; signedOut: boolean; runtime: Runtime | null; error: string; refresh: () => void }) {
  const { platform } = useAudience();   // 1.40.0: version, commit and schema are the platform team's
  if (signedOut) return <SignIn title="COREI-OS-MINI" done={() => window.dispatchEvent(new Event('corei-session'))} />;
  const problems = overview?.attention ?? [];
  return <div className="dense-page">
    <div className="dense-bar"><b>Overview</b>
      <span className="muted">{overview ? `${overview.user.username} · ${runtime ? (platform ? `server ${runtime.database_connected ? 'OK' : 'DB DOWN'} · ${runtime.release}${runtime.commit ? ` · ${runtime.commit}` : ''}${runtime.schema ? ` · schema ${String(runtime.schema).slice(0, 3)}` : ''}` : runtime.database_connected ? 'online' : 'service interrupted') : 'server ?'}` : 'Loading…'}</span>
      <span className="push" /><button className="primary" onClick={() => goto('My Workspaces')}>Open My workspaces</button><button onClick={refresh}>Refresh</button></div>
    {error && <div role="alert" className="dense-error">{error}</div>}
    {overview?.setup && overview.setup.next && <div className="dense-next" role="status">
      <span className="muted">Set-up {overview.setup.done}/{overview.setup.total}</span>
      <span className="dense-steps" aria-hidden="true">{overview.setup.steps.map((st, i) => <i key={i} className={st.done ? 'on' : ''} title={st.step} />)}</span>
      <b>Next:</b> <span>{overview.setup.next.step}</span>
      <button onClick={() => goto(overview.setup!.next!.goto.view, overview.setup!.next!.goto.section)}>Open →</button></div>}
    <SystemMap overview={overview} />
    <div className="dense-grid">
      <section className="dense-box wide"><header>Problems <span className="muted">{problems.length}</span></header>
        <table className="dense-table"><tbody>{problems.map((a, n) => <tr key={n} title={`${a.title}\n${a.detail}`} onClick={() => { if (!openRef(a.ref, a.title)) goto(a.goto.view, a.goto.section); }}>
          <td className={`sev ${a.severity}`}>{a.severity === 'CRITICAL' ? '⛔' : '⚠'}</td><td className="muted nowrap">{a.area}</td><td><b>{a.title}</b></td><td className="muted">{a.detail}</td></tr>)}
          {overview && !problems.length && <tr><td className="muted">No problems.</td></tr>}</tbody></table></section>
      <section className="dense-box"><header>Order sending</header>
        <table className="dense-table"><tbody>{(overview?.order_sending ?? []).map(o => <tr key={o.environment} onClick={() => goto('Configuration', 'controls')}>
          <td><b>{o.environment}</b></td><td className={o.enabled ? (o.environment === 'LIVE' ? 'bad' : 'ok') : 'muted'}>{o.enabled ? 'ON' : 'off'}</td></tr>)}
          <tr onClick={() => goto('Configuration', 'approvals')}><td>Approvals waiting</td><td className={overview?.approvals ? 'warn' : 'muted'}>{overview?.approvals ?? '—'}</td></tr>
          <tr onClick={() => goto('Market data', 'plans')}><td>Active collection plans</td><td>{overview?.feeds.active_plans ?? '—'}</td></tr></tbody></table></section>
      <section className="dense-box"><header>Feeds <span className="muted">{overview ? `${overview.feeds.live}/${overview.feeds.collectors} live` : ''}</span></header><div className="dense-list"><Feeds /></div></section>
      <section className="dense-box"><header>Market watch</header><MarketWatch /></section>
    </div>
  </div>;
}

/* How COREI works, on the home page: the eight stages in the order a trade passes through them, each with what it
 * answers and a live figure, and the path a new user follows. Click a stage to open it. */
function SystemMap({ overview }: { overview: OverviewData | null }) {
  const [t, setT] = useState<Record<string, any> | null>(null), [intel, setIntel] = useState<Record<string, any> | null>(null);
  useEffect(() => {
    const load = () => { void api('trading/overview').then(setT).catch(() => setT(null)); void api('intel/overview?timeframe=H1').then(setIntel).catch(() => setIntel(null)); };
    load(); const id = setInterval(load, 30000); return () => clearInterval(id);
  }, []);
  const sum = (o?: Record<string, number>) => Object.values(o ?? {}).reduce((a, b) => a + Number(b), 0);
  const figure: Record<string, string> = {
    'Market data': overview ? `${overview.feeds.live}/${overview.feeds.collectors} feeds live` : '',
    Intelligence: intel ? `${intel.covered ?? intel.instruments ?? 0} instruments analysed` : '',
    Signals: t ? `${sum(t.signals_today)} signals today` : '',
    Strategies: t ? `${t.deployments?.ACTIVE ?? 0} running · ${t.backtests ?? 0} backtests` : '',
    Risk: t ? `${t.kill_switches ?? 0} kill switches · ${t.limits ?? 0} limits` : '',
    Portfolio: t ? `${t.positions ?? 0} open positions` : '',
    Execution: t ? `${sum(t.orders_today)} orders today · ${t.open_orders ?? 0} working` : '',
    'Post-trade': t?.posttrade ? `${t.posttrade.open_total} open breaks · ${t.posttrade.fills_today} fills today` : '',
  };
  const steps: [string, boolean, View, string?][] = [
    ['Connect a broker account', (overview?.setup?.done ?? 0) > 0, 'Configuration', 'brokers'],
    ['Collect its market data', (overview?.feeds.active_plans ?? 0) > 0, 'Market data', 'plans'],
    ['Read the market', !!intel && Number(intel.covered ?? 0) > 0, 'Intelligence', 'dashboard'],
    ['Write and approve a strategy', !!t && sum(t.deployments) > 0, 'Strategies', 'registry'],
    ['Backtest it', !!t && t.backtests > 0, 'Strategies', 'backtest'],
    ['Set risk limits', !!t && t.limits > 0, 'Risk', 'limits'],
    ['Deploy on paper and activate', !!t && (t.deployments?.ACTIVE ?? 0) > 0, 'Strategies', 'deployments'],
    ['Watch signals, orders and P&L', !!t && sum(t.orders_today) > 0, 'Signals', 'overview'],
  ];
  return <section className="dense-box wide sysmap" aria-label="How COREI works">
    <header>How COREI works <Info label="About the trading flow">A trade passes through eight stages, left to right; Setup feeds them all, Monitor watches them all. Hover a stage for the question it answers.</Info></header>
    <ol className="sysmap-flow">{PIPELINE.map(st => <li key={st.view}><button onClick={() => goto(st.view)} title={`${st.question}\nHands on: ${st.feeds}`}>
      <span className="sysmap-n">{st.n}</span><b>{st.title}</b>{helpInline() && <small>{st.question}</small>}<em>{figure[st.view] ?? ''}</em></button></li>)}</ol>
    <div className="sysmap-path"><b>Your path</b>{steps.map(([label, done, v, sec], i) => <button key={label} className={done ? 'done' : ''} onClick={() => goto(v, sec)}>
      <span>{done ? '✓' : i + 1}</span>{label}</button>)}</div>
  </section>;
}

function Monitor({ overview, signedOut }: { overview: OverviewData | null; signedOut: boolean }) {
  const { platform } = useAudience();   // 1.42.0: the server's health checks are the platform team's; a customer sees their own problems
  if (signedOut) return <SignIn title="MONITOR" done={() => window.dispatchEvent(new Event('corei-session'))} />;
  const problems = overview?.attention ?? [];
  return <div className="dense-page monitor">
    <div className="dense-bar"><b>Monitor</b><span className="muted">{platform ? 'problems and the health of every part of the system · refreshes by itself' : 'problems of your organisation · refreshes by itself'}</span></div>
    <section className="dense-box wide"><header>Problems <span className="muted">{problems.length}</span></header>
      <table className="dense-table"><tbody>{problems.map((a, n) => <tr key={n} title={`${a.title}\n${a.detail}`} onClick={() => { if (!openRef(a.ref, a.title)) goto(a.goto.view, a.goto.section); }}>
        <td className={`sev ${a.severity}`}>{a.severity === 'CRITICAL' ? '⛔' : '⚠'}</td><td className="muted nowrap">{a.area}</td><td><b>{a.title}</b></td><td className="muted">{a.detail}</td></tr>)}
        {overview && !problems.length && <tr><td className="muted">No problems.</td></tr>}</tbody></table></section>
    {platform ? <Health /> : <p className="muted">The server and database are watched by the platform team; problems that need you appear above.</p>}
  </div>;
}
