/** Boule Main Application Shell — Functional Terminology + Icon/Text Mode + OAuth Consent Route. */

import React, { useCallback, useEffect, useState } from 'react';
import {
  Bot,
  Inbox,
  KanbanSquare,
  LayoutGrid,
  LogOut,
  Moon,
  SlidersHorizontal,
  Sun,
  Type,
} from 'lucide-react';
import { api, setCsrfToken, type GlobalSettings } from './lib/api';
import {
  loadSavedTheme,
  loadUiMode,
  saveTheme,
  saveUiMode,
  type ThemeMode,
  type UiMode,
} from './lib/prefs';
import { LoginPage } from './pages/LoginPage';
import { OAuthConsentPage } from './pages/OAuthConsentPage';
import { EnrollApprovePage } from './pages/EnrollApprovePage';
import { ConnectSkillPage } from './pages/ConnectSkillPage';
import { InboxPage } from './pages/InboxPage';
import { BoardPage } from './pages/BoardPage';
import { CardDetailView } from './pages/CardDetailView';
import { AgentsPage } from './pages/AgentsPage';
import { SettingsPage } from './pages/SettingsPage';
import { ToastLayer, type ToastItem } from './components/ToastLayer';

type NavTab = 'inbox' | 'board' | 'agents' | 'settings';

function parseApproveCode(pathname: string): string | null {
  const m = pathname.match(/^\/approve\/([A-Za-z0-9-]+)\/?$/);
  return m ? m[1] : null;
}

export const App: React.FC = () => {
  const [authLoading, setAuthLoading] = useState(true);
  const [initialized, setInitialized] = useState(true);
  const [username, setUsername] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState<NavTab>('board');
  const [selectedCardId, setSelectedCardId] = useState<string | null>(null);
  const [uiMode, setUiMode] = useState<UiMode>(() => loadUiMode());
  const [theme, setTheme] = useState<ThemeMode>(() => loadSavedTheme() || 'dark');
  const [globalSettings, setGlobalSettings] = useState<GlobalSettings | null>(null);
  const [pendingEnrollmentCount, setPendingEnrollmentCount] = useState(0);
  const [toasts, setToasts] = useState<ToastItem[]>([]);
  const [isOAuthRoute, setIsOAuthRoute] = useState<boolean>(
    () => window.location.pathname === '/oauth/authorize',
  );
  const [approveCode, setApproveCode] = useState<string | null>(() =>
    parseApproveCode(window.location.pathname),
  );
  const [isConnectRoute, setIsConnectRoute] = useState<boolean>(
    () => window.location.pathname === '/connect' || window.location.pathname === '/connect/',
  );

  const notify = useCallback((message: string, tone: 'normal' | 'gold' | 'danger' = 'normal') => {
    const id = Date.now() + Math.floor(Math.random() * 1000);
    setToasts((prev) => [...prev.slice(-3), { id, message, tone }]);
    setTimeout(() => {
      setToasts((prev) => prev.filter((t) => t.id !== id));
    }, 4500);
  }, []);

  const applyTheme = useCallback((next: ThemeMode) => {
    setTheme(next);
    saveTheme(next);
    document.documentElement.setAttribute('data-theme', next);
  }, []);

  const applyUiMode = useCallback((next: UiMode) => {
    setUiMode(next);
    saveUiMode(next);
  }, []);

  useEffect(() => {
    document.documentElement.setAttribute('data-theme', theme);
  }, [theme]);

  useEffect(() => {
    (async () => {
      try {
        const st = await api.authStatus();
        setInitialized(st.initialized);
        if (st.authenticated && st.username) {
          setCsrfToken(st.csrf_token);
          setUsername(st.username);
          const [sRes, enrRes] = await Promise.all([
            api.getSettings(),
            api.listEnrollments().catch(() => ({ enrollments: [], pending_count: 0 })),
          ]);
          setGlobalSettings(sRes.settings);
          setPendingEnrollmentCount(enrRes.pending_count);
          if (!loadSavedTheme()) {
            applyTheme(sRes.settings.reading_theme);
          }
        }
      } catch {
        // ignore startup check failure
      } finally {
        setAuthLoading(false);
      }
    })();
  }, [applyTheme]);

  const handleAuthenticated = async (user: string) => {
    setUsername(user);
    setInitialized(true);
    try {
      const [sRes, enrRes] = await Promise.all([
        api.getSettings(),
        api.listEnrollments().catch(() => ({ enrollments: [], pending_count: 0 })),
      ]);
      setGlobalSettings(sRes.settings);
      setPendingEnrollmentCount(enrRes.pending_count);
      if (!loadSavedTheme()) {
        applyTheme(sRes.settings.reading_theme);
      }
    } catch {
      // ignore
    }
  };

  const handleLogout = async () => {
    try {
      await api.logoutOwner();
    } catch {
      // ignore
    }
    setCsrfToken(null);
    setUsername(null);
    setSelectedCardId(null);
    setPendingEnrollmentCount(0);
  };

  if (authLoading) {
    return (
      <div style={{ minHeight: '100vh', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
        <div className="t-label">LOADING BOULE...</div>
      </div>
    );
  }

  if (isConnectRoute) {
    return (
      <ConnectSkillPage
        isAuthenticated={Boolean(username)}
        onBack={() => {
          window.history.replaceState({}, '', '/');
          setIsConnectRoute(false);
          if (username) setActiveTab('agents');
        }}
      />
    );
  }

  if (!username) {
    return (
      <LoginPage
        initialized={initialized}
        oauthPending={isOAuthRoute}
        approvalPending={Boolean(approveCode)}
        onAuthenticated={(u) => void handleAuthenticated(u)}
      />
    );
  }

  if (isOAuthRoute) {
    return (
      <OAuthConsentPage
        onCancelToApp={() => {
          window.history.replaceState({}, '', '/');
          setIsOAuthRoute(false);
        }}
      />
    );
  }

  if (approveCode) {
    return (
      <EnrollApprovePage
        userCode={approveCode}
        onDoneToApp={(openAgents) => {
          window.history.replaceState({}, '', '/');
          setApproveCode(null);
          if (openAgents) setActiveTab('agents');
          void api
            .listEnrollments()
            .then((r) => setPendingEnrollmentCount(r.pending_count))
            .catch(() => undefined);
        }}
      />
    );
  }

  const isIcon = uiMode === 'icon';

  const navItems: { id: NavTab; idx: string; label: string; icon: React.ReactNode; badge?: number }[] = [
    { id: 'inbox', idx: '01', label: '录入', icon: <Inbox size={17} /> },
    { id: 'board', idx: '02', label: '看板', icon: <KanbanSquare size={17} /> },
    { id: 'agents', idx: '03', label: 'Agents', icon: <Bot size={17} />, badge: pendingEnrollmentCount },
    { id: 'settings', idx: '04', label: '设置', icon: <SlidersHorizontal size={17} /> },
  ];

  return (
    <>
      <header className="ak-topbar no-print">
        <div className="ak-brand-cluster">
          <div className="ak-brand-emblem">B</div>
          <div className="ak-brand-title">
            <span className="ak-brand-name">BOULE</span>
            <span className="ak-brand-sub">AI RESEARCH BOARD</span>
          </div>
        </div>

        <nav className="ak-tabs" aria-label="主导航">
          {navItems.map((item) => (
            <button
              key={item.id}
              type="button"
              className="ak-tab"
              title={item.label}
              data-state={activeTab === item.id ? 'selected' : 'normal'}
              onClick={() => {
                setActiveTab(item.id);
                setSelectedCardId(null);
              }}
            >
              {item.icon}
              {!isIcon && <span className="ak-tab-index">{item.idx}</span>}
              {!isIcon && <span>{item.label}</span>}
              {item.badge && item.badge > 0 ? (
                <span className="ak-badge ak-badge-gold" style={{ minWidth: 18, height: 18, padding: '0 5px', fontSize: 11 }}>
                  {item.badge}
                </span>
              ) : null}
            </button>
          ))}
        </nav>

        <div className="ak-topbar-meta">
          {/* Icon vs Text Mode Switcher (persisted in localStorage) */}
          <button
            type="button"
            className="ak-btn ak-btn-black"
            title={isIcon ? '当前为图标版，点击切换文字版' : '当前为文字版，点击切换图标版'}
            onClick={() => applyUiMode(isIcon ? 'text' : 'icon')}
          >
            {isIcon ? <LayoutGrid size={14} color="var(--ak-currency-blue)" /> : <Type size={14} color="var(--ak-currency-blue)" />}
            <span>{isIcon ? '图标' : '文字'}</span>
          </button>

          <button
            type="button"
            className="ak-btn ak-btn-black"
            title="切换深/浅主题"
            onClick={() => applyTheme(theme === 'dark' ? 'light' : 'dark')}
          >
            {theme === 'dark' ? <Sun size={14} /> : <Moon size={14} />}
          </button>

          <button type="button" className="ak-btn ak-btn-black" title="退出登录" onClick={() => void handleLogout()}>
            <LogOut size={14} />
            {!isIcon && '登出'}
          </button>
        </div>
      </header>

      <div className="ak-telemetry-bar no-print">
        <div className="ak-telemetry-group">
          <span>
            <span className="ak-dot-live" />
            BOULE v1.2.1
          </span>
          <span>USER: {username.toUpperCase()}</span>
          <span>BLIND BY DEFAULT</span>
        </div>
        <div className="ak-telemetry-group">
          <span>RESEARCH ONLY · HUMAN IN CONTROL</span>
        </div>
      </div>

      <main className="ak-main">
        {activeTab === 'inbox' && (
          <InboxPage
            uiMode={uiMode}
            policyTags={globalSettings?.policy_tags || []}
            cardTypes={globalSettings?.card_types}
            ownerContextProfile={globalSettings?.owner_context_profile || ''}
            defaultIncludeOwnerContext={Boolean(globalSettings?.default_include_owner_context)}
            onOpenCard={(id) => {
              setSelectedCardId(id);
              setActiveTab('board');
            }}
            onNotify={notify}
          />
        )}

        {activeTab === 'board' &&
          (selectedCardId ? (
            <CardDetailView
              cardId={selectedCardId}
              uiMode={uiMode}
              policyTags={globalSettings?.policy_tags || []}
              cardTypes={globalSettings?.card_types}
              ownerContextProfile={globalSettings?.owner_context_profile || ''}
              exportPrefs={globalSettings?.export_prefs}
              onBack={() => setSelectedCardId(null)}
              onNotify={notify}
            />
          ) : (
            <BoardPage
              uiMode={uiMode}
              policyTags={globalSettings?.policy_tags || []}
              cardTypes={globalSettings?.card_types}
              onOpenCard={(id) => setSelectedCardId(id)}
              onNotify={notify}
            />
          ))}

        {activeTab === 'agents' && (
          <AgentsPage
            uiMode={uiMode}
            agentTagPresets={globalSettings?.agent_tag_presets}
            onNotify={notify}
            onOpenConnect={() => {
              window.history.pushState({}, '', '/connect');
              setIsConnectRoute(true);
            }}
            onOpenApprove={(code) => {
              window.history.pushState({}, '', `/approve/${code}`);
              setApproveCode(code);
            }}
            onPendingCountChange={setPendingEnrollmentCount}
          />
        )}

        {activeTab === 'settings' && (
          <SettingsPage
            uiMode={uiMode}
            onUiModeChange={applyUiMode}
            onThemeChange={applyTheme}
            onSettingsUpdated={setGlobalSettings}
            onNotify={notify}
          />
        )}
      </main>

      <ToastLayer
        toasts={toasts}
        onDismiss={(id) => setToasts((prev) => prev.filter((t) => t.id !== id))}
      />
    </>
  );
};
