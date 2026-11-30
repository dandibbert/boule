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
import { InboxPage } from './pages/InboxPage';
import { BoardPage } from './pages/BoardPage';
import { CardDetailView } from './pages/CardDetailView';
import { AgentsPage } from './pages/AgentsPage';
import { SettingsPage } from './pages/SettingsPage';
import { ToastLayer, type ToastItem } from './components/ToastLayer';

type NavTab = 'inbox' | 'board' | 'agents' | 'settings';

export const App: React.FC = () => {
  const [authLoading, setAuthLoading] = useState(true);
  const [initialized, setInitialized] = useState(true);
  const [username, setUsername] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState<NavTab>('board');
  const [selectedCardId, setSelectedCardId] = useState<string | null>(null);
  const [uiMode, setUiMode] = useState<UiMode>(() => loadUiMode());
  const [theme, setTheme] = useState<ThemeMode>(() => loadSavedTheme() || 'dark');
  const [globalSettings, setGlobalSettings] = useState<GlobalSettings | null>(null);
  const [toasts, setToasts] = useState<ToastItem[]>([]);
  const [isOAuthRoute, setIsOAuthRoute] = useState<boolean>(
    () => window.location.pathname === '/oauth/authorize',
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
          const sRes = await api.getSettings();
          setGlobalSettings(sRes.settings);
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
      const sRes = await api.getSettings();
      setGlobalSettings(sRes.settings);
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
  };

  if (authLoading) {
    return (
      <div style={{ minHeight: '100vh', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
        <div className="t-label">LOADING BOULE...</div>
      </div>
    );
  }

  if (!username) {
    return (
      <LoginPage
        initialized={initialized}
        oauthPending={isOAuthRoute}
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

  const isIcon = uiMode === 'icon';

  const navItems: { id: NavTab; idx: string; label: string; icon: React.ReactNode }[] = [
    { id: 'inbox', idx: '01', label: '录入', icon: <Inbox size={17} /> },
    { id: 'board', idx: '02', label: '看板', icon: <KanbanSquare size={17} /> },
    { id: 'agents', idx: '03', label: 'Agents', icon: <Bot size={17} /> },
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
              exportPrefs={globalSettings?.export_prefs}
              onBack={() => setSelectedCardId(null)}
              onNotify={notify}
            />
          ) : (
            <BoardPage
              uiMode={uiMode}
              policyTags={globalSettings?.policy_tags || []}
              onOpenCard={(id) => setSelectedCardId(id)}
              onNotify={notify}
            />
          ))}

        {activeTab === 'agents' && <AgentsPage uiMode={uiMode} onNotify={notify} />}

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
