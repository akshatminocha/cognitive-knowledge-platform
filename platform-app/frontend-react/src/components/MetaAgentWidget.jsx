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
} from 'lucide-react';
import {
  askMetaAgent,
  toggleGuardrailsRuntime,
  scanCrawlerNow,
  exportUKA,
  setActiveSchemaState,
  getStoredRole,
} from '../api/client';
import './MetaAgentWidget.css';

const ROUTE_CONTEXT = {
  '/': {
    title: 'Knowledge Agent Chat',
    welcome:
      'Active on **Knowledge Agent Chat**. I can start a fresh session, export your active conversation as a verifiable `.uka` bundle, or switch your active ontology schema.',
    pills: [
      'Start a new chat session',
      'Export current session as .uka',
      'Explain how Hybrid GraphRAG routes queries',
    ],
    quickActions: [
      { id: 'new_chat', label: 'New Chat', icon: MessageSquarePlus, action_type: 'new_chat' },
      { id: 'export_uka', label: 'Export .uka', icon: Download, action_type: 'export_uka' },
    ],
  },
  '/ingest': {
    title: 'Ingestion & Crawler',
    welcome:
      'Active on **Data Ingestion**. Ask about supported multimodal formats (`.pdf`, `.pptx`, `.png`, `.mp3`, `.mp4`, `.csv`) or trigger the autonomous folder scanner.',
    pills: [
      'Which multimodal file formats are supported?',
      'What is the current crawler status?',
      'Scan crawler directory now',
    ],
    quickActions: [
      { id: 'scan_crawler', label: 'Scan Crawler', icon: FolderSync, action_type: 'scan_crawler', requires_admin: true },
      { id: 'new_chat', label: 'Ask in Chat', icon: MessageSquarePlus, action_type: 'navigate', params: { route: '/' } },
    ],
  },
  '/library': {
    title: 'Knowledge Library',
    welcome:
      'Active on **Knowledge Library**. Inspect ingested documents, chunk counts, and extracted entities mapped into Neo4j & Qdrant.',
    pills: [
      'Explain how entities link to .uka bundles',
      'Open Knowledge Agent Chat',
      'Go to Data Ingestion',
    ],
    quickActions: [
      { id: 'open_chat', label: 'Open Chat', icon: Compass, action_type: 'navigate', params: { route: '/' } },
      { id: 'open_ingest', label: 'Ingest Data', icon: FolderSync, action_type: 'navigate', params: { route: '/ingest' } },
    ],
  },
  '/alerts': {
    title: 'Standing Alerts',
    welcome:
      'Active on **Proactive Alerts**. Standing rules monitor newly ingested nodes for clinical/compliance threshold breaches and Cypher graph patterns.',
    pills: [
      'How many unread alerts exist right now?',
      'Explain property threshold vs Cypher alert rules',
      'Scan crawler to trigger rule evaluation',
    ],
    quickActions: [
      { id: 'scan_alerts', label: 'Scan Incoming', icon: FolderSync, action_type: 'scan_crawler', requires_admin: true },
      { id: 'open_admin', label: 'Governance Hub', icon: Shield, action_type: 'navigate', params: { route: '/admin' } },
    ],
  },
  '/monitoring': {
    title: 'AI Economics & Telemetry',
    welcome:
      'Active on **Observability & Monitoring**. Track live LLM spend, smart-routing cache savings, and per-request latency telemetry.',
    pills: [
      'Show live AI economics summary',
      'Explain Tier-1 vs Tier-2 smart routing',
      'Open Admin Gateway & Guardrails Hub',
    ],
    quickActions: [
      { id: 'open_admin', label: 'Admin Policies', icon: Shield, action_type: 'navigate', params: { route: '/admin' } },
      { id: 'open_diag', label: 'Diagnostics', icon: Compass, action_type: 'navigate', params: { route: '/diagnostics' } },
    ],
  },
  '/diagnostics': {
    title: 'System Diagnostics',
    welcome:
      'Active on **System Diagnostics**. Inspect runtime Gateway, Guardrails, and Memory engine states across the platform.',
    pills: [
      'Summarize current system health',
      'Check active guardrail status',
      'Open Admin Configuration Hub',
    ],
    quickActions: [
      { id: 'toggle_strict', label: 'Toggle Guardrails', icon: Shield, action_type: 'toggle_guardrails', requires_admin: true },
      { id: 'open_admin', label: 'Admin Hub', icon: Compass, action_type: 'navigate', params: { route: '/admin' } },
    ],
  },
  '/admin': {
    title: 'Admin Governance Hub',
    welcome:
      'Active on **Admin Hub**. Configure HealthTech HIPAA / FinTech PCI / GDPR presets, Zero-Shot NER auditing, PEP-PDP policies, and Dynamic Ontology Evolution.',
    pills: [
      'Explain PII masking and Zero-Shot NER audit',
      'Toggle guardrails strict compliance mode',
      'Explain Ontology Evolution vs Self-Healing Graph',
    ],
    quickActions: [
      { id: 'toggle_strict', label: 'Toggle Guardrails', icon: Shield, action_type: 'toggle_guardrails', requires_admin: true },
      { id: 'scan_crawler', label: 'Scan Crawler', icon: FolderSync, action_type: 'scan_crawler', requires_admin: true },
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
              ? ` There are currently **${unreadAlerts} unread alert(s)**.`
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
  }, [messages, isOpen]);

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
      const deniedMsg = `Admin privileges required for **${action.label}**. Currently authenticated as \`${role}\`.`;
      setActionStatus({ ok: false, text: 'Admin access required' });
      appendAssistantMessage(deniedMsg);
      return;
    }

    setActionStatus({ ok: true, text: `Running ${action.label}...` });

    try {
      if (type === 'switch_schema') {
        const nextSchema = params.schema;
        if (!nextSchema) throw new Error('Target schema missing');
        setActiveSchemaState(nextSchema);
        onSchemaChange?.(nextSchema);
        setActionStatus({ ok: true, text: `Schema set to ${nextSchema}` });
        appendAssistantMessage(`Active schema switched to **\`${nextSchema}\`**. New queries and uploads will use this domain ontology.`);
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
        const scanned = res?.scanned_files ?? res?.new_files ?? res?.status ?? 'complete';
        setActionStatus({ ok: true, text: 'Crawler directory scanned' });
        appendAssistantMessage(`Triggered **autonomous crawler scan** (${String(scanned)}). Check the Ingest feed for queued items.`);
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

      if (type === 'navigate' && params.route) {
        navigate(params.route);
        setActionStatus({ ok: true, text: `Navigated to ${params.route}` });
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
      appendAssistantMessage(res.reply, {
        pills: res.suggestion_pills?.length ? res.suggestion_pills : routeMeta.pills,
        actions: res.suggested_actions || [],
      });
    } catch {
      // Graceful offline/local fallback if backend is unavailable
      appendAssistantMessage(
        `Currently viewing **${routeMeta.title}** (\`${routeMeta.route}\`) with schema \`${activeSchema}\`. Use the quick actions above or check backend connectivity on \`localhost:8000\`.`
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
                  <span>Analyzing context...</span>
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
              placeholder={`Ask about ${routeMeta.title}...`}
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
