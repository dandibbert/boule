/** Owner Login & First-Run Initialization Gate — Clean Functional Terminology. */

import React, { useState } from 'react';
import { KeyRound, LogIn, ShieldCheck } from 'lucide-react';
import { api, ApiError, setCsrfToken } from '../lib/api';

export const LoginPage: React.FC<{
  initialized: boolean;
  oauthPending?: boolean;
  approvalPending?: boolean;
  onAuthenticated: (username: string) => void;
}> = ({ initialized, oauthPending = false, approvalPending = false, onAuthenticated }) => {
  const [username, setUsername] = useState('owner');
  const [password, setPassword] = useState('');
  const [confirmPw, setConfirmPw] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    if (!initialized && password !== confirmPw) {
      setError('两次输入的密码不一致');
      return;
    }
    setBusy(true);
    try {
      const res = initialized
        ? await api.loginOwner(username, password)
        : await api.setupOwner(username, password);
      setCsrfToken(res.csrf_token);
      onAuthenticated(res.username);
    } catch (err) {
      if (err instanceof ApiError) {
        setError(err.message);
      } else {
        setError('登录失败，请检查账号密码');
      }
    } finally {
      setBusy(false);
    }
  };

  return (
    <div
      style={{
        minHeight: '100vh',
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'center',
        justifyContent: 'center',
        padding: 20,
      }}
    >
      <div className="ak-panel ak-plate" style={{ width: '100%', maxWidth: 440, padding: 0 }}>
        <div
          className="ak-dock-top"
          style={{
            background: 'var(--ak-panel-deep)',
            padding: '18px 24px',
            borderTop: '4px solid var(--ak-primary)',
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
            <div>
              <div className="t-display" style={{ fontSize: 26, letterSpacing: '0.14em' }}>
                BOULE
              </div>
              <div className="t-caption" style={{ marginTop: 4 }}>
                AI RESEARCH BOARD // 异步调研与方案看板
              </div>
            </div>
            <div className="ak-badge ak-badge-blue">RESEARCH ONLY</div>
          </div>
          {(oauthPending || approvalPending) && (
            <div
              className="ak-surface-2"
              style={{ marginTop: 12, padding: '8px 10px', fontSize: 13, borderLeft: '3px solid var(--ak-brand-yellow)' }}
            >
              {approvalPending
                ? '请先登录管理员账户，随后审批 Agent 的自助接入授权申请。'
                : '请先登录管理员账户，随后确认 Web Agent 的 OAuth 授权请求。'}
            </div>
          )}
        </div>

        <form onSubmit={handleSubmit} style={{ padding: 24, display: 'flex', flexDirection: 'column', gap: 15 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            {initialized ? (
              <KeyRound size={18} color="var(--ak-primary)" />
            ) : (
              <ShieldCheck size={18} color="var(--ak-confirm-gold)" />
            )}
            <span style={{ fontSize: 16, fontWeight: 700 }}>
              {initialized ? '管理员登录' : '初始化管理员账户'}
            </span>
          </div>

          <div>
            <label className="ak-field-label">用户名</label>
            <input
              className="ak-input"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              autoComplete="username"
              required
            />
          </div>

          <div>
            <label className="ak-field-label">
              {initialized ? '密码' : '设置密码（至少 8 位）'}
            </label>
            <input
              className="ak-input"
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              autoComplete={initialized ? 'current-password' : 'new-password'}
              minLength={8}
              required
            />
          </div>

          {!initialized && (
            <div>
              <label className="ak-field-label">确认密码</label>
              <input
                className="ak-input"
                type="password"
                value={confirmPw}
                onChange={(e) => setConfirmPw(e.target.value)}
                autoComplete="new-password"
                minLength={8}
                required
              />
            </div>
          )}

          {error && (
            <div className="ak-asset-expired-box" style={{ margin: 0 }}>
              {error}
            </div>
          )}

          <button
            type="submit"
            className={`ak-btn ${initialized ? 'ak-btn-primary' : 'ak-btn-confirm'}`}
            disabled={busy}
            style={{ width: '100%', marginTop: 4 }}
          >
            <LogIn size={16} />
            {busy ? '验证中...' : initialized ? '登录' : '完成初始化'}
          </button>
        </form>
      </div>
    </div>
  );
};
