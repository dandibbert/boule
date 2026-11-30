/** OAuth 2.1 Owner Consent Page (/oauth/authorize) — Binds Web MCP Agent to a Boule Agent identity. */

import React, { useEffect, useState } from 'react';
import { Bot, CheckCircle2, Globe, Plus, ShieldCheck, XCircle } from 'lucide-react';
import { api, type AgentItem } from '../lib/api';

export const OAuthConsentPage: React.FC<{
  onCancelToApp: () => void;
}> = ({ onCancelToApp }) => {
  const [info, setInfo] = useState<{
    client_id: string;
    client_name: string;
    redirect_uri: string;
    redirect_host: string;
    scope: string;
    state: string | null;
    resource: string | null;
    code_challenge: string;
    code_challenge_method: string;
  } | null>(null);
  const [agents, setAgents] = useState<AgentItem[]>([]);
  const [bindMode, setBindMode] = useState<'existing' | 'new'>('existing');
  const [selectedAgentId, setSelectedAgentId] = useState('');
  const [newAgentName, setNewAgentName] = useState('');
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    (async () => {
      try {
        const [reqInfo, agRes] = await Promise.all([
          api.oauthAuthorizeInfo(window.location.search),
          api.listAgents(),
        ]);
        setInfo(reqInfo);
        const enabled = agRes.agents.filter((a) => a.enabled);
        setAgents(enabled);
        if (enabled.length > 0) {
          setSelectedAgentId(enabled[0].id);
          setBindMode('existing');
        } else {
          setBindMode('new');
          setNewAgentName(reqInfo.client_name || 'Web-Agent');
        }
      } catch (err) {
        setError(err instanceof Error ? err.message : '无效的 OAuth 授权请求');
      } finally {
        setLoading(false);
      }
    })();
  }, []);

  const handleDecision = async (decision: 'approve' | 'deny') => {
    if (!info) return;
    setBusy(true);
    setError(null);
    try {
      const res = await api.oauthApprove({
        client_id: info.client_id,
        redirect_uri: info.redirect_uri,
        code_challenge: info.code_challenge,
        code_challenge_method: info.code_challenge_method,
        scope: info.scope,
        state: info.state,
        resource: info.resource,
        decision,
        agent_id: decision === 'approve' && bindMode === 'existing' ? selectedAgentId : null,
        new_agent_name: decision === 'approve' && bindMode === 'new' ? newAgentName : null,
      });
      window.location.assign(res.redirect_to);
    } catch (err) {
      setError(err instanceof Error ? err.message : '授权操作失败');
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
      <div className="ak-panel ak-plate" style={{ width: '100%', maxWidth: 520, padding: 0 }}>
        <div
          className="ak-dock-top"
          style={{
            background: 'var(--ak-panel-deep)',
            padding: '18px 24px',
            borderTop: '4px solid var(--ak-confirm-gold)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <ShieldCheck size={20} color="var(--ak-confirm-gold)" />
            <div>
              <div className="t-caption">OAUTH 2.1 // MCP ACCESS</div>
              <div style={{ fontSize: 18, fontWeight: 700 }}>Web Agent 授权确认</div>
            </div>
          </div>
          <span className="ak-badge ak-badge-gold">PKCE S256</span>
        </div>

        <div style={{ padding: 24, display: 'flex', flexDirection: 'column', gap: 16 }}>
          {loading ? (
            <div className="t-label">正在校验授权请求...</div>
          ) : error && !info ? (
            <>
              <div className="ak-asset-expired-box">{error}</div>
              <button type="button" className="ak-btn ak-btn-secondary" onClick={onCancelToApp}>
                返回 Boule
              </button>
            </>
          ) : info ? (
            <>
              <div className="ak-panel-deep" style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                  <Globe size={16} color="var(--ak-currency-blue)" />
                  <span style={{ fontSize: 16, fontWeight: 700 }}>{info.client_name}</span>
                </div>
                <div className="t-caption">回调域: {info.redirect_host}</div>
                <div className="t-caption">请求权限范围: {info.scope}（仅研究任务发现、认领与提交回复，无管理员权限）</div>
              </div>

              <div>
                <label className="ak-field-label">绑定 Agent 身份（用于盲审隔离、租约与权限控制）</label>
                <div style={{ display: 'flex', gap: 8, marginBottom: 10 }}>
                  <button
                    type="button"
                    className="ak-chip"
                    data-state={bindMode === 'existing' ? 'selected' : 'unselected'}
                    disabled={agents.length === 0}
                    onClick={() => setBindMode('existing')}
                  >
                    <Bot size={13} /> 绑定已有 Agent
                  </button>
                  <button
                    type="button"
                    className="ak-chip"
                    data-state={bindMode === 'new' ? 'selected' : 'unselected'}
                    onClick={() => {
                      setBindMode('new');
                      if (!newAgentName) setNewAgentName(info.client_name || 'Web-Agent');
                    }}
                  >
                    <Plus size={13} /> 新建并绑定 Agent
                  </button>
                </div>

                {bindMode === 'existing' ? (
                  <select
                    className="ak-select"
                    value={selectedAgentId}
                    onChange={(e) => setSelectedAgentId(e.target.value)}
                  >
                    {agents.map((a) => (
                      <option key={a.id} value={a.id}>
                        {a.name} ({a.harness_info || a.id.slice(0, 10)})
                      </option>
                    ))}
                  </select>
                ) : (
                  <input
                    className="ak-input"
                    value={newAgentName}
                    onChange={(e) => setNewAgentName(e.target.value)}
                    placeholder="输入新 Agent 名称，例如 Claude-Web"
                  />
                )}
              </div>

              {error && <div className="ak-asset-expired-box">{error}</div>}

              <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 10, marginTop: 4 }}>
                <button
                  type="button"
                  className="ak-btn ak-btn-secondary"
                  disabled={busy}
                  onClick={() => void handleDecision('deny')}
                >
                  <XCircle size={16} /> 拒绝
                </button>
                <button
                  type="button"
                  className="ak-btn ak-btn-confirm"
                  disabled={busy}
                  onClick={() => void handleDecision('approve')}
                >
                  <CheckCircle2 size={16} /> {busy ? '处理中...' : '批准授权'}
                </button>
              </div>
            </>
          ) : null}
        </div>
      </div>
    </div>
  );
};
