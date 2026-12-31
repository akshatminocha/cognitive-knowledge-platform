import { useState, useEffect } from 'react';
import { NavLink } from 'react-router-dom';
import { MessageSquare, Upload, Library, Activity, Brain, ChevronLeft, ChevronRight, CheckCircle2, XCircle, Settings, BarChart3, LogOut, ShieldCheck, Eye, Bell, Clock } from 'lucide-react';
import { getHealth, getSchemas, logoutSession, getStoredRole, getStoredExpiry, clearAuth, getUnreadAlertsCount, getActiveSchema, setActiveSchemaState } from '../api/client';
import MetaAgentWidget from './MetaAgentWidget';
import './Layout.css';

const NAV_ITEMS = [
  { path: '/', icon: MessageSquare, label: 'Chat' },
  { path: '/ingest', icon: Upload, label: 'Ingest' },
  { path: '/library', icon: Library, label: 'Library' },
  { path: '/alerts', icon: Bell, label: 'Alerts', isAlerts: true },
  { path: '/monitoring', icon: BarChart3, label: 'Monitoring' },
  { path: '/diagnostics', icon: Activity, label: 'Diagnostics' },
  { path: '/admin', icon: Settings, label: 'Admin' },
];

export default function Layout({ children, quota, onLogout }) {
  const [collapsed, setCollapsed] = useState(false);
  const [health, setHealth] = useState({});
  const [schemas, setSchemas] = useState([]);
  const [activeSchema, setActiveSchema] = useState(getActiveSchema);
  const [unreadAlerts, setUnreadAlerts] = useState(0);
  const [secondsLeft, setSecondsLeft] = useState(null);

  const role = getStoredRole() || quota?.role || 'demo';
  const isAdmin = role === 'admin';
  const effectiveExpiresAt = quota?.expires_at || getStoredExpiry();

  useEffect(() => {
    if (!effectiveExpiresAt || isAdmin) {
      setSecondsLeft(null);
      return;
    }
    const updateCountdown = () => {
      const remaining = Math.max(0, Math.floor(effectiveExpiresAt - Date.now() / 1000));
      setSecondsLeft(remaining);
      if (remaining <= 0) {
        clearAuth();
        onLogout?.();
      }
    };
    updateCountdown();
    const timer = setInterval(updateCountdown, 1000);
    return () => clearInterval(timer);
  }, [effectiveExpiresAt, isAdmin, onLogout]);

  useEffect(() => {
    getHealth().then(setHealth);
    getSchemas().then(s => {
      setSchemas(s);
      if (s.length && !s.includes(getActiveSchema())) {
        setActiveSchema(s[0]);
        setActiveSchemaState(s[0]);
      }
    });

    const onSchemaChanged = (e) => {
      if (e?.detail?.schema) setActiveSchema(e.detail.schema);
    };
    window.addEventListener('ckp:schema_changed', onSchemaChanged);

    const fetchUnread = () => {
      getUnreadAlertsCount().then(d => {
        const count = typeof d === 'number' ? d : (d?.unread_count ?? 0);
        setUnreadAlerts(count);
      }).catch(() => {});
    };
    fetchUnread();

    const interval = setInterval(() => {
      getHealth().then(setHealth);
      fetchUnread();
    }, 15000);
    return () => {
      clearInterval(interval);
      window.removeEventListener('ckp:schema_changed', onSchemaChanged);
    };
  }, []);

  const isHealthy = health.status === 'healthy';

  const formatCountdown = (secs) => {
    if (secs === null || secs === undefined) return '';
    const m = Math.floor(secs / 60);
    const s = secs % 60;
    return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
  };

  const handleLogout = async () => {
    await logoutSession();
    onLogout?.();
  };

  return (
    <div className="layout">
      <aside className={`sidebar ${collapsed ? 'collapsed' : ''}`}>
        <div className="sidebar-header">
          <div className="sidebar-logo"><Brain size={32} className="text-primary" /></div>
          {!collapsed && (
            <div className="sidebar-title">
              <h1 className="gradient-text">CKP</h1>
              <span className="sidebar-subtitle">Cognitive Knowledge Platform</span>
            </div>
          )}
          <button className="sidebar-toggle" onClick={() => setCollapsed(!collapsed)} title={collapsed ? 'Expand' : 'Collapse'}>
            {collapsed ? <ChevronRight size={16} /> : <ChevronLeft size={16} />}
          </button>
        </div>

        {/* Access Role Badge */}
        {!collapsed && (
          <div className="sidebar-access-badge">
            <div className={`access-badge ${isAdmin ? 'admin' : 'demo'}`}>
              {isAdmin ? <ShieldCheck size={14} /> : <Eye size={14} />}
              <span className="badge-role">{isAdmin ? 'Admin Access' : 'Evaluator'}</span>
              {!isAdmin && quota && (
                <span className="badge-quota">
                  {Math.max(0, (quota.query_limit || 10) - (quota.queries_used || 0))}/{quota.query_limit || 10}
                </span>
              )}
              {!isAdmin && secondsLeft !== null && (
                <span className="badge-ttl" title="Session auto-expiry countdown">
                  <Clock size={11} /> {formatCountdown(secondsLeft)}
                </span>
              )}
            </div>
          </div>
        )}

        {!collapsed && (
          <div className="sidebar-schema">
            <label className="sidebar-label">Active Schema</label>
            <select
              value={activeSchema}
              onChange={e => {
                setActiveSchema(e.target.value);
                setActiveSchemaState(e.target.value);
              }}
              className="sidebar-select"
            >
              {schemas.map(s => <option key={s} value={s}>{s}</option>)}
            </select>
          </div>
        )}

        <nav className="sidebar-nav">
          {NAV_ITEMS.map(item => (
            <NavLink
              key={item.path}
              to={item.path}
              className={({ isActive }) => `nav-item ${isActive ? 'active' : ''}`}
              title={item.label}
            >
              <span className="nav-icon"><item.icon size={20} /></span>
              {!collapsed && <span className="nav-label">{item.label}</span>}
              {item.isAlerts && unreadAlerts > 0 && !collapsed && (
                <span className="nav-badge-pill">{unreadAlerts}</span>
              )}
              {item.isAlerts && unreadAlerts > 0 && collapsed && (
                <span className="nav-badge-dot" />
              )}
            </NavLink>
          ))}
        </nav>

        <div className="sidebar-footer">
          <div className="sidebar-status">
            {isHealthy ? <CheckCircle2 size={16} className="text-success" /> : <XCircle size={16} className="text-error" />}
            {!collapsed && (
              <span className={isHealthy ? 'text-success' : 'text-error'} style={{ fontWeight: 500, fontSize: '0.85rem' }}>
                {isHealthy ? 'System Online' : 'Unreachable'}
              </span>
            )}
          </div>

          {/* Logout button */}
          {!collapsed && (
            <button className="sidebar-logout" onClick={handleLogout} title="Logout">
              <LogOut size={14} />
              <span>Sign Out</span>
            </button>
          )}
          {collapsed && (
            <button className="sidebar-logout collapsed" onClick={handleLogout} title="Logout">
              <LogOut size={16} />
            </button>
          )}

          {!collapsed && (
            <div className="sidebar-version">
              <span className="sidebar-label">Version</span>
              <span style={{ color: 'var(--text-secondary)', fontWeight: 600, fontSize: '0.85rem' }}>
                v{health.version || '3.0.0'}
              </span>
            </div>
          )}
        </div>
      </aside>

      <main className={`main-content ${collapsed ? 'expanded' : ''}`}>
        {children}
      </main>

      <MetaAgentWidget
        activeSchema={activeSchema}
        schemas={schemas.length ? schemas : ['healthtech', 'fintech', 'edtech', 'enterprise_ops']}
        onSchemaChange={setActiveSchema}
        unreadAlerts={unreadAlerts}
      />
    </div>
  );
}
