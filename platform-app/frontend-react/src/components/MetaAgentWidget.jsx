import { useState, useEffect, useRef, useId } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import ReactMarkdown from 'react-markdown';
import {
  Sparkles,
  X,
  Send,
  Shield,
  MessageSquarePlus,
  Download,
  FolderSync,
  Compass,
  Layers,
  CheckCircle2,
  AlertCircle,
  Loader2,
  ChevronRight,
  Minimize2,
  SlidersHorizontal,
  GitBranch,
} from 'lucide-react';
import {
  askMetaAgent,
  toggleGuardrailsRuntime,
  inspectGuardrailsLive,
  scanDuplicates,
  scanCrawlerNow,
  exportUKA,
  setActiveSchemaState,
  dispatchUiCommand,
  getStoredRole,
} from '../api/client';
import './MetaAgentWidget.css';

const ROUTE_CONTEXT = {
  '/': {
    title: 'Knowledge Agent Chat',
    welcome:
      'Active on **Knowledge Agent Chat**. Ask for a guided walkthrough, switch models/skills, start a new session, export `.uka`, or switch schemas.',
    pills: [
      'Walk me through this page',
      'Start a new chat session',
      'Export current session as .uka',
    ],
    quickActions: [
      { id: 'walkthrough', label: 'Walkthrough', icon: Compass, action_type: 'start_walkthrough' },
      { id: 'new_chat', label: 'New Chat', icon: MessageSquarePlus, action_type: 'new_chat' },
      { id: 'export_uka', label: 'Export .uka', icon: Download, action_type: 'export_uka' },
    ],
    walkthrough: [
      { title: '1. Sessions & UKA Sidebar', detail: 'Switch threads, click New Session, or import `.uka` bundles via drag-and-drop.' },
      { title: '2. Smart Model & Skill Toolbar', detail: 'Select `Auto` for AI Economics routing or pick a domain skill from the top bar.' },
      { title: '3. Reasoning Trace & Export', detail: 'Inspect thought steps below replies or export active graph + vector context as `.uka`.' },
    ],
  },
  '/ingest': {
    title: 'Ingestion & Crawler',
    welcome:
      'Active on **Data Ingestion**. Ask about supported multimodal formats (`.pdf`, `.pptx`, `.png`, `.mp3`, `.mp4`, `.csv`) or scan `data/incoming/`.',
    pills: [
      'Walk me through ingestion & crawler',
      'Which multimodal file formats are supported?',
      'Scan crawler directory now',
    ],
    quickActions: [
      { id: 'walkthrough', label: 'Walkthrough', icon: Compass, action_type: 'start_walkthrough' },
      { id: 'scan_crawler', label: 'Scan Crawler', icon: FolderSync, action_type: 'scan_crawler', requires_admin: true },
    ],
    walkthrough: [
      { title: '1. Multimodal Dropzone', detail: 'Upload PDF, DOCX, PPTX, PNG/JPEG, MP3/WAV, MP4, or CSV/JSON files.' },
      { title: '2. Watchdog Directory (`data/incoming/`)', detail: '24/7 crawler auto-detects, validates integrity, and tags domain schemas.' },
      { title: '3. Live Activity Feed', detail: 'Monitor chunk extraction counts or pause/resume background scanning.' },
    ],
  },
  '/library': {
    title: 'Knowledge Library',
    welcome:
      'Active on **Knowledge Library**. Inspect ingested documents, chunk counts, and extracted entities mapped into Neo4j & Qdrant.',
    pills: [
      'Walk me through Knowledge Library',
      'Open Knowledge Agent Chat',
      'Go to Data Ingestion',
    ],
    quickActions: [
      { id: 'walkthrough', label: 'Walkthrough', icon: Compass, action_type: 'start_walkthrough' },
      { id: 'open_chat', label: 'Open Chat', icon: MessageSquarePlus, action_type: 'navigate', params: { route: '/' } },
    ],
    walkthrough: [
      { title: '1. Document Inventory', detail: 'Review all ingested sources alongside chunk & entity statistics.' },
      { title: '2. Graph & Vector Provenance', detail: 'Verify which ontology entities each uploaded artifact generated.' },
    ],
  },
  '/alerts': {
    title: 'Standing Alerts',
    welcome:
      'Active on **Proactive Alerts**. Ask me to filter alerts (e.g. `"Show critical unread alerts"`), switch to Standing Rules, or create a rule.',
    pills: [
      'Show critical unread alerts',
      'Create a new standing alert rule',
      'Walk me through standing alerts',
    ],
    quickActions: [
      { id: 'filter_crit', label: 'Critical Unread', icon: SlidersHorizontal, action_type: 'set_filters', params: { route: '/alerts', tab: 'feed', status: 'unread', severity: 'CRITICAL' } },
      { id: 'open_rules', label: 'Standing Rules', icon: Shield, action_type: 'navigate', params: { route: '/alerts', tab: 'rules' } },
    ],
    walkthrough: [
      { title: '1. Severity & Status Filters', detail: 'Filter triggered events by `unread`/`read` status and `CRITICAL`/`WARNING`/`INFO` severity.' },
      { title: '2. Standing Rules Tab', detail: 'Enable, disable, or inspect threshold and Cypher graph pattern rules.' },
      { title: '3. Rule Creation & Webhooks', detail: 'Admins can create live rules with optional webhook alerts dispatched on ingestion.' },
    ],
  },
  '/monitoring': {
    title: 'AI Economics & Telemetry',
    welcome:
      'Active on **AI Economics & Telemetry**. Ask me to filter logs by model (`gemini-2.5-flash`), smart-routed status, or search term.',
    pills: [
      'Filter telemetry for gemini-2.5-flash',
      'Show smart routed telemetry only',
      'Walk me through AI Economics',
    ],
    quickActions: [
      { id: 'smart_only', label: 'Smart Routed', icon: SlidersHorizontal, action_type: 'set_filters', params: { route: '/monitoring', smart_routed: 'true' } },
      { id: 'walkthrough', label: 'Walkthrough', icon: Compass, action_type: 'start_walkthrough' },
    ],
    walkthrough: [
      { title: '1. Cost & Savings KPIs', detail: 'Track total USD spend alongside smart-routing savings percentage.' },
      { title: '2. Telemetry Filters', detail: 'Slice request logs by model, explicit vs smart-routed mode, or prompt query.' },
      { title: '3. Compliance Exports', detail: 'Download filtered audit trails directly as CSV or Excel.' },
    ],
  },
  '/diagnostics': {
    title: 'System Diagnostics',
    welcome:
      'Active on **System Diagnostics**. Inspect runtime Gateway, Guardrails, and Memory engine states across the platform.',
    pills: [
      'Summarize current system health',
      'Open Admin Guardrails tab',
      'Toggle guardrails strict compliance mode',
    ],
    quickActions: [
      { id: 'open_admin', label: 'Admin Hub', icon: Shield, action_type: 'navigate', params: { route: '/admin', tab: 'guardrails' } },
      { id: 'toggle_strict', label: 'Toggle Guardrails', icon: SlidersHorizontal, action_type: 'toggle_guardrails', requires_admin: true },
    ],
    walkthrough: [
      { title: '1. Runtime Health Snapshot', detail: 'Verify active ontology domain, memory counts, and gateway/guardrails defaults.' },
    ],
  },
  '/admin': {
    title: 'Admin Governance Hub',
    welcome:
      'Active on **Admin Hub**. Ask me to open any tab (`Ontology Evolution`, `Self-Healing Graph`, `Gateway`), inspect PII, or toggle strict compliance.',
    pills: [
      'Open Ontology Evolution tab',
      'Scan duplicate graph nodes',
      'Walk me through Admin Hub tabs',
    ],
    quickActions: [
      { id: 'evo_tab', label: 'Evolution Tab', icon: GitBranch, action_type: 'navigate', params: { route: '/admin', tab: 'evolution' } },
      { id: 'reconcile_scan', label: 'Scan Duplicates', icon: FolderSync, action_type: 'run_reconcile_scan' },
    ],
    walkthrough: [
      { title: '1. Guardrails & Live PII Inspector', detail: 'Pick HealthTech/FinTech/GDPR presets, tune Zero-Shot thresholds, and simulate RBAC masking.' },
      { title: '2. Gateway & Active Schema Tabs', detail: 'Configure rate limits/failover and inspect current YAML entities & relationships.' },
      { title: '3. Evolution & Self-Healing Tabs', detail: 'Review YAML schema diffs for 1-click hot reload or merge duplicate Neo4j graph nodes.' },
    ],
  },
};

function getRouteMeta(pathname) {
  const clean = (pathname || '/').replace(/\/+$/, '') || '/';
  return { route: ROUTE_CONTEXT[clean] ? clean : '/', ...(ROUTE_CONTEXT[clean] || ROUTE_CONTEXT['/']) };
}

export default function MetaAgentWidget({
  activeSchema = 'healthtech',
  schemas = ['healthtech', 'fintech', 'edtech', 'enterprise_ops'],
  onSchemaChange,
  unreadAlerts = 0,
}) {
  const location = useLocation();
  const navigate = useNavigate();
  const routeMeta = getRouteMeta(location.pathname);

  const [isOpen, setIsOpen] = useState(false);
  const [input, setInput] = useState('');
  const [loading, setLoading] = useState(false);
  const [actionStatus, setActionStatus] = useState(null);
  const [walkthrough, setWalkthrough] = useState(null); // { title, steps, index }
  const [messages, setMessages] = useState([]);

  const launcherRef = useRef(null);
  const panelRef = useRef(null);
  const messagesEndRef = useRef(null);
  const inputId = useId();
  const titleId = useId();

  const role = getStoredRole() || 'demo';
  const isAdmin = role === 'admin';

  // Seed or update route-aware briefing banner when opened or route changes
  useEffect(() => {
    const meta = getRouteMeta(location.pathname);
    setMessages(prev => {
      if (prev.length === 0) {
        return [
          {
            id: `welcome-${meta.route}`,
            role: 'assistant',
            routeContext: meta.route,
            content: meta.welcome,
            pills: meta.pills,
            actions: [],
          },
        ];
      }
      const last = prev[prev.length - 1];
      if (last?.routeContext === meta.route) return prev;
      return [
        ...prev,
        {
          id: `ctx-${meta.route}-${Date.now()}`,
          role: 'assistant',
          routeContext: meta.route,
          content: `Switched view to **${meta.title}** (\`${meta.route}\`).${
            unreadAlerts > 0 && meta.route === '/alerts'
              ? ` Currently **${unreadAlerts} unread alert(s)**.`
              : ''
          }`,
          pills: meta.pills,
          actions: [],
        },
      ];
    });
  }, [location.pathname, unreadAlerts]);

  // Close on Escape when panel is open and return focus to launcher button
  useEffect(() => {
    if (!isOpen) return;
    const onKeyDown = (e) => {
      if (e.key === 'Escape') {
        setIsOpen(false);
        requestAnimationFrame(() => launcherRef.current?.focus());
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [isOpen]);

  useEffect(() => {
    if (isOpen) {
      messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
    }
  }, [messages, isOpen, walkthrough]);

  const appendAssistantMessage = (content, extra = {}) => {
    setMessages(prev => [
      ...prev,
      {
        id: `msg-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
        role: 'assistant',
        content,
        pills: extra.pills || routeMeta.pills,
        actions: extra.actions || [],
      },
    ]);
  };

  const executeAction = async (action) => {
    const type = action.action_type;
    const params = action.params || {};

    if (action.requires_admin && !isAdmin) {
      const deniedMsg = `Admin privileges required for **${action.label}**. Currently signed in as \`${role}\`.`;
      setActionStatus({ ok: false, text: 'Admin access required' });
      appendAssistantMessage(deniedMsg);
      return;
    }

    setActionStatus({ ok: true, text: `Running ${action.label}...` });

    try {
      if (type === 'start_walkthrough') {
        const meta = getRouteMeta(params.route || location.pathname);
        if (params.route && params.route !== routeMeta.route) {
          navigate(params.route);
        }
        setWalkthrough({
          title: meta.title,
          steps: meta.walkthrough || [],
          index: 0,
        });
        setActionStatus({ ok: true, text: `Started ${meta.title} walkthrough` });
        return;
      }

      if (type === 'switch_schema') {
        const nextSchema = params.schema;
        if (!nextSchema) throw new Error('Target schema missing');
        setActiveSchemaState(nextSchema);
        onSchemaChange?.(nextSchema);
        setActionStatus({ ok: true, text: `Schema set to ${nextSchema}` });
        appendAssistantMessage(`Active schema switched to **\`${nextSchema}\`**. New queries and uploads will now use this domain ontology.`);
        return;
      }

      if (type === 'navigate' || type === 'set_filters' || type === 'open_alert_rule_modal') {
        const targetRoute = params.route || routeMeta.route;
        const cmd = { type, ...params, route: targetRoute };
        dispatchUiCommand(cmd);
        if (targetRoute !== routeMeta.route) {
          navigate(targetRoute);
        }
        setActionStatus({ ok: true, text: action.label });
        appendAssistantMessage(`Applied UI update: **${action.label}** on \`${targetRoute}\`.`);
        return;
      }

      if (type === 'inspect_pii') {
        const res = await inspectGuardrailsLive(
          params.text || '',
          params.domain || activeSchema,
          params.user_role || 'viewer'
        );
        const found = (res.findings || []).map(f => `${f.entity_type} (${f.score})`).join(', ') || 'None';
        setActionStatus({ ok: true, text: `PII scan complete (${res.tokens_created || 0} masked)` });
        appendAssistantMessage(
          `**Live PII Inspection (\`${params.user_role || 'viewer'}\`):**\n` +
          `- **Masked:** \`${res.masked_text}\`\n` +
          `- **Detected:** ${found}\n` +
          `- **Unmask Decision:** \`${res.unmask_decision?.action || 'MASK'}\` — ${res.unmask_decision?.reason || ''}`
        );
        return;
      }

      if (type === 'run_reconcile_scan') {
        dispatchUiCommand({ type: 'navigate', route: '/admin', tab: 'reconciliation' });
        if (routeMeta.route !== '/admin') navigate('/admin');
        const scanRes = await scanDuplicates(null, params.threshold || 0.85);
        const count = scanRes?.count ?? scanRes?.candidates?.length ?? 0;
        setActionStatus({ ok: true, text: `Found ${count} duplicate candidate(s)` });
        appendAssistantMessage(`Opened **Self-Healing Graph** tab and scanned entities: found **${count} duplicate merge candidate(s)**.`);
        return;
      }

      if (type === 'new_chat') {
        localStorage.removeItem('ckp_active_session_id');
        if (location.pathname !== '/') {
          navigate('/');
        }
        window.dispatchEvent(new CustomEvent('ckp:new_chat'));
        setActionStatus({ ok: true, text: 'New chat session created' });
        appendAssistantMessage('Started a **new Knowledge Agent session** on `/` with an empty context window.');
        return;
      }

      if (type === 'export_uka') {
        const sid = localStorage.getItem('ckp_active_session_id');
        if (!sid) {
          setActionStatus({ ok: false, text: 'No active session to export yet' });
          appendAssistantMessage('No active chat session ID found yet. Send at least one message in **Chat** first, then export `.uka`.');
          return;
        }
        await exportUKA(sid);
        setActionStatus({ ok: true, text: `Exported ${sid.slice(0, 8)}.uka` });
        appendAssistantMessage(`Triggered **Universal Knowledge Artifact (\`.uka\`)** download for session \`${sid}\`.`);
        return;
      }

      if (type === 'scan_crawler') {
        const res = await scanCrawlerNow();
        window.dispatchEvent(new CustomEvent('ckp:crawler_updated'));
        const scanned = res?.files_queued ?? res?.scanned_files ?? res?.new_files ?? res?.status ?? 'complete';
        setActionStatus({ ok: true, text: 'Crawler directory scanned' });
        appendAssistantMessage(`Triggered **autonomous crawler scan** (${String(scanned)} queued). Check the Ingest feed for live status.`);
        return;
      }

      if (type === 'toggle_guardrails') {
        const res = await toggleGuardrailsRuntime({
          strict_compliance_mode: params.strict_compliance_mode ?? null,
        });
        const strict = res?.guardrails?.strict_compliance_mode;
        window.dispatchEvent(new CustomEvent('ckp:guardrails_updated', { detail: res?.guardrails }));
        setActionStatus({ ok: true, text: `Strict Compliance: ${strict ? 'ON' : 'OFF'}` });
        appendAssistantMessage(
          `Updated runtime guardrails: **Strict Compliance Mode** is now **${strict ? 'ENABLED' : 'STANDARD'}** (domain: \`${res?.guardrails?.active_domain || activeSchema}\`).`
        );
        return;
      }
    } catch (err) {
      setActionStatus({ ok: false, text: err.message || 'Action failed' });
      appendAssistantMessage(`Could not complete **${action.label}**: ${err.message}`);
    }
  };

  const handleSend = async (overrideText = null) => {
    const text = (overrideText !== null ? overrideText : input).trim();
    if (!text || loading) return;

    if (overrideText === null) setInput('');
    setActionStatus(null);
    setMessages(prev => [
      ...prev,
      { id: `u-${Date.now()}`, role: 'user', content: text },
    ]);
    setLoading(true);

    try {
      const res = await askMetaAgent(
        text,
        routeMeta.route,
        activeSchema,
        localStorage.getItem('ckp_active_session_id'),
        { role, unread_alerts: unreadAlerts }
      );
      if (Array.isArray(res.walkthrough_steps) && res.walkthrough_steps.length > 0) {
        setWalkthrough({
          title: res.route_title || routeMeta.title,
          steps: res.walkthrough_steps,
          index: 0,
        });
      }
      appendAssistantMessage(res.reply, {
        pills: res.suggestion_pills?.length ? res.suggestion_pills : routeMeta.pills,
        actions: res.suggested_actions || [],
      });
    } catch {
      appendAssistantMessage(
        `Currently viewing **${routeMeta.title}** (\`${routeMeta.route}\`) with schema \`${activeSchema}\`. Use the quick actions above or verify backend connectivity on \`localhost:8000\`.`
      );
    } finally {
      setLoading(false);
    }
  };

  const latestAssistant = [...messages].reverse().find(m => m.role === 'assistant');
  const activePills = latestAssistant?.pills || routeMeta.pills;

  return (
    <div className="meta-agent-root">
      {isOpen && (
        <aside
          ref={panelRef}
          className="meta-agent-panel glass-card"
          aria-label="UKA Meta Agent Assistant"
          aria-labelledby={titleId}
        >
          {/* Header */}
          <div className="meta-agent-header">
            <div className="meta-agent-brand">
              <div className="meta-agent-avatar" aria-hidden="true">
                <Sparkles size={16} />
              </div>
              <div>
                <h3 id={titleId} className="meta-agent-title">UKA Meta Agent</h3>
                <div className="meta-agent-subtitle">
                  <span className="meta-route-dot" aria-hidden="true" />
                  <span>{routeMeta.title}</span>
                </div>
              </div>
            </div>
            <button
              type="button"
              className="meta-icon-btn"
              onClick={() => {
                setIsOpen(false);
                requestAnimationFrame(() => launcherRef.current?.focus());
              }}
              aria-label="Close Meta Agent assistant"
            >
              <Minimize2 size={15} />
            </button>
          </div>

          {/* Active Schema Switcher & Quick Action Bar */}
          <div className="meta-agent-toolbar">
            <div className="meta-schema-control">
              <Layers size={13} aria-hidden="true" />
              <label className="visually-hidden" htmlFor={`${inputId}-schema`}>
                Switch Active Schema
              </label>
              <select
                id={`${inputId}-schema`}
                className="meta-schema-select"
                value={activeSchema}
                onChange={(e) =>
                  executeAction({
                    action_type: 'switch_schema',
                    label: `Switch Schema → ${e.target.value}`,
                    params: { schema: e.target.value },
                  })
                }
              >
                {schemas.map(s => (
                  <option key={s} value={s}>{s}</option>
                ))}
              </select>
            </div>

            <div className="meta-quick-actions">
              {routeMeta.quickActions.map(qa => {
                const IconComp = qa.icon;
                return (
                  <button
                    key={qa.id}
                    type="button"
                    className="meta-quick-btn"
                    onClick={() => executeAction(qa)}
                    title={qa.requires_admin && !isAdmin ? 'Admin role required' : qa.label}
                  >
                    <IconComp size={13} aria-hidden="true" />
                    <span>{qa.label}</span>
                  </button>
                );
              })}
            </div>
          </div>

          {/* Interactive Walkthrough Stepper */}
          {walkthrough && walkthrough.steps?.length > 0 && (
            <div className="meta-walkthrough-card">
              <div className="meta-walkthrough-top">
                <span className="meta-walkthrough-badge">
                  Step {walkthrough.index + 1} / {walkthrough.steps.length}
                </span>
                <button
                  type="button"
                  className="meta-walkthrough-close"
                  onClick={() => setWalkthrough(null)}
                  aria-label="Close walkthrough"
                >
                  <X size={13} />
                </button>
              </div>
              <div className="meta-walkthrough-title">
                {walkthrough.steps[walkthrough.index]?.title}
              </div>
              <p className="meta-walkthrough-desc">
                {walkthrough.steps[walkthrough.index]?.detail}
              </p>
              <div className="meta-walkthrough-nav">
                <button
                  type="button"
                  className="meta-quick-btn"
                  disabled={walkthrough.index === 0}
                  onClick={() => setWalkthrough(w => ({ ...w, index: Math.max(0, w.index - 1) }))}
                >
                  Back
                </button>
                {walkthrough.index < walkthrough.steps.length - 1 ? (
                  <button
                    type="button"
                    className="meta-exec-btn"
                    onClick={() => setWalkthrough(w => ({ ...w, index: w.index + 1 }))}
                  >
                    Next Step <ChevronRight size={12} />
                  </button>
                ) : (
                  <button
                    type="button"
                    className="meta-exec-btn"
                    onClick={() => setWalkthrough(null)}
                  >
                    Done <CheckCircle2 size={12} />
                  </button>
                )}
              </div>
            </div>
          )}

          {/* Action Feedback Toast */}
          {actionStatus && (
            <div className={`meta-action-banner ${actionStatus.ok ? 'ok' : 'err'}`} role="status">
              {actionStatus.ok ? <CheckCircle2 size={13} /> : <AlertCircle size={13} />}
              <span>{actionStatus.text}</span>
            </div>
          )}

          {/* Conversation Feed */}
          <div className="meta-agent-messages" aria-live="polite">
            {messages.map(msg => (
              <div key={msg.id} className={`meta-msg ${msg.role}`}>
                <div className="meta-msg-bubble">
                  <ReactMarkdown>{msg.content}</ReactMarkdown>
                </div>
                {msg.actions && msg.actions.length > 0 && (
                  <div className="meta-msg-actions">
                    {msg.actions.map((act, idx) => (
                      <button
                        key={`${msg.id}-act-${idx}`}
                        type="button"
                        className="meta-exec-btn"
                        onClick={() => executeAction(act)}
                      >
                        <ChevronRight size={13} aria-hidden="true" />
                        <span>{act.label}</span>
                      </button>
                    ))}
                  </div>
                )}
              </div>
            ))}

            {loading && (
              <div className="meta-msg assistant">
                <div className="meta-msg-bubble meta-loading">
                  <Loader2 size={14} className="meta-spin" aria-hidden="true" />
                  <span>Planning workflow...</span>
                </div>
              </div>
            )}
            <div ref={messagesEndRef} />
          </div>

          {/* Context-Aware Suggestion Pills */}
          {activePills && activePills.length > 0 && (
            <div className="meta-pills-bar" aria-label="Suggested questions and workflows">
              {activePills.map((pill, idx) => (
                <button
                  key={`${routeMeta.route}-pill-${idx}`}
                  type="button"
                  className="meta-pill-chip"
                  onClick={() => handleSend(pill)}
                >
                  {pill}
                </button>
              ))}
            </div>
          )}

          {/* Input Bar */}
          <form
            className="meta-agent-input-row"
            onSubmit={(e) => {
              e.preventDefault();
              handleSend();
            }}
          >
            <label htmlFor={inputId} className="visually-hidden">
              Ask UKA Meta Agent
            </label>
            <input
              id={inputId}
              type="text"
              className="meta-agent-input"
              placeholder="Ask or command (e.g. 'show critical alerts')..."
              value={input}
              onChange={(e) => setInput(e.target.value)}
              disabled={loading}
            />
            <button
              type="submit"
              className="meta-send-btn"
              disabled={loading || !input.trim()}
              aria-label="Send message to Meta Agent"
            >
              <Send size={15} />
            </button>
          </form>
        </aside>
      )}

      {/* Floating Launcher Button */}
      <button
        ref={launcherRef}
        type="button"
        className={`meta-agent-fab ${isOpen ? 'open' : ''}`}
        onClick={() => setIsOpen(prev => !prev)}
        aria-expanded={isOpen}
        aria-label={isOpen ? 'Collapse UKA Meta Agent' : 'Open UKA Meta Agent'}
      >
        {isOpen ? <X size={20} /> : <Sparkles size={20} />}
        {!isOpen && <span className="meta-fab-label">Meta Agent</span>}
      </button>
    </div>
  );
}
