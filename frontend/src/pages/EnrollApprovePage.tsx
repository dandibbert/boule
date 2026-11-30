/** Agent Self-Enrollment Owner Approval Page (/approve/:userCode). */

import React, { useEffect, useState } from 'react';
import {
  Bot,
  CheckCircle2,
  Cloud,
  Laptop,
  Plus,
  ShieldCheck,
  Terminal,
  XCircle,
} from 'lucide-react';
import { api, type AgentEnrollmentItem, type AgentItem } from '../lib/api';
import { formatTime } from '../lib/format';

export const EnrollApprovePage: React.FC<{
  userCode: string;
  onDoneToApp: (openAgents?: boolean) => void;
}> = ({ userCode, onDoneToApp }) => {
  const [item, setItem] = useState<AgentEnrollmentItem | null>(null);
  const [agents, setAgents] = useState<AgentItem[]>([]);
  const [bindMode, setBindMode] = useState<'new' | 'existing'>('new');
  const [selectedAgentId, setSelectedAgentId] = useState('');
  const [agentName, setAgentName] = useState('');
  const [runtimeEnv, setRuntimeEnv] = useState<'local' | 'cloud'>('local');
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [decided, setDecided] = useState<'approved' | 'denied' | null>(null);

  useEffect(() => {
    (async () => {
      setLoading(true);
      setError(null);
      try {
        const [enrRes, agRes] = await Promise.all([
          api.getEnrollmentByCode(userCode),
          api.listAgents(),
        ]);
        const e = enrRes.enrollment;
        setItem(e);
        setAgentName(e.proposed_name);
        setRuntimeEnv(e.runtime_env);
        const enabled = agRes.agents.filter((a) => a.enabled);
        setAgents(enabled);
        if (enabled.length > 0) {
          setSelectedAgentId(enabled[0].id);
        }
      } catch (err) {
        setError(err instanceof Error ? err.message : '未找到该授权申请或申请已失效');
      } finally {
        setLoading(false);
      }
    })();
  }, [userCode]);

  const handleDecision = async (decision: 'approve' | 'deny') => {
    if (!item) return;
    setBusy(true);
    setError(null);
    try {
      const res = await api.decideEnrollment(item.id, {
        decision,
        bind_mode: decision === 'approve' ? bindMode : undefined,
        agent_id: decision === 'approve' && bindMode === 'existing' ? selectedAgentId : null,
        name: decision === 'approve' && bindMode === 'new' ? agentName.trim() : null,
        runtime_env: decision === 'approve' && bindMode === 'new' ? runtimeEnv : null,
      });
      setItem(res.enrollment);
      setDecided(decision === 'approve' ? 'approved' : 'denied');
    } catch (err) {
      setError(err instanceof Error ? err.message : '审批操作失败');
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
      <div className="ak-panel ak-plate" style={{ width: '100%', maxWidth: 540, padding: 0 }}>
        <div
          className="ak-dock-top"
          style={{
            background: 'var(--ak-panel-deep)',
            padding: '18px 24px',
            borderTop: '4px solid var(--ak-confirm-gold)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            gap: 10,
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <ShieldCheck size={20} color="var(--ak-confirm-gold)" />
            <div>
              <div className="t-caption">AGENT SELF-ENROLLMENT // DEVICE PAIRING</div>
              <div style={{ fontSize: 18, fontWeight: 700 }}>Agent 接入授权审批</div>
            </div>
          </div>
          <span className="ak-badge ak-badge-gold t-mono">{item?.user_code || userCode.toUpperCase()}</span>
        </div>

        <div style={{ padding: 24, display: 'flex', flexDirection: 'column', gap: 16 }}>
          {loading ? (
            <div className="t-label">正在读取授权申请...</div>
          ) : error && !item ? (
            <>
              <div className="ak-asset-expired-box">{error}</div>
              <button type="button" className="ak-btn ak-btn-secondary" onClick={() => onDoneToApp(false)}>
                返回 Boule
              </button>
            </>
          ) : item ? (
            <>
              <div className="ak-panel-deep" style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8, flexWrap: 'wrap' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                    <Terminal size={16} color="var(--ak-currency-blue)" />
                    <span style={{ fontSize: 16, fontWeight: 700 }}>{item.proposed_name}</span>
                  </div>
                  <span className={`ak-badge ${item.runtime_env === 'cloud' ? 'ak-badge-gold' : 'ak-badge-blue'}`}>
                    {item.runtime_env === 'cloud' ? <Cloud size={11} /> : <Laptop size={11} />}
                    {item.runtime_env.toUpperCase()}
                  </span>
                </div>
                <div className="t-caption">
                  Harness: {item.harness_info || '未上报'} · 模型: {item.model_info || '未上报'}
                  {item.client_ip ? ` · 来源 IP: ${item.client_ip}` : ''}
                </div>
                {item.description && <div style={{ fontSize: 13 }}>{item.description}</div>}
                {item.specialties.length > 0 && (
                  <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
                    {item.specialties.map((s) => (
                      <span key={s} className="ak-tag">
                        #{s}
                      </span>
                    ))}
                  </div>
                )}
                <div className="t-caption">
                  申请时间: {formatTime(item.created_at)} · 过期时间: {formatTime(item.expires_at)}
                </div>
              </div>

              {decided === 'approved' || item.status === 'approved' || item.status === 'consumed' ? (
                <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
                  <div
                    className="ak-surface-2"
                    style={{ borderLeft: '3px solid var(--ak-confirm-gold)', padding: '12px 14px', fontSize: 14 }}
                  >
                    <div style={{ fontWeight: 700, marginBottom: 4 }}>
                      {item.status === 'consumed' ? '已完成授权并被 Agent 领取' : '已批准接入申请'}
                    </div>
                    <div className="t-caption">
                      绑定 Agent：{item.approved_agent_name || item.approved_agent_id}。
                      {item.status === 'consumed'
                        ? '该 Agent 已自动领取一次性 Token，现在可以直接使用 MCP。'
                        : '回到你的 Agent 终端，它将在几秒内自动轮询领取 Token 并完成 MCP 配置（无需手动复制）。'}
                    </div>
                  </div>
                  <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
                    <button type="button" className="ak-btn ak-btn-primary" onClick={() => onDoneToApp(true)}>
                      前往 Agent 管理
                    </button>
                  </div>
                </div>
              ) : decided === 'denied' || item.status === 'denied' || item.status === 'expired' ? (
                <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
                  <div className="ak-asset-expired-box">
                    此授权申请当前状态为「{item.status === 'expired' ? '已过期' : '已拒绝'}」，无法继续审批。
                  </div>
                  <div style={{ display: 'flex', justifyContent: 'flex-end' }}>
                    <button type="button" className="ak-btn ak-btn-secondary" onClick={() => onDoneToApp(true)}>
                      返回 Agent 管理
                    </button>
                  </div>
                </div>
              ) : (
                <>
                  <div>
                    <label className="ak-field-label">授权后绑定的 Agent 身份</label>
                    <div style={{ display: 'flex', gap: 8, marginBottom: 10 }}>
                      <button
                        type="button"
                        className="ak-chip"
                        data-state={bindMode === 'new' ? 'selected' : 'unselected'}
                        onClick={() => setBindMode('new')}
                      >
                        <Plus size={13} /> 新建并授权 Agent
                      </button>
                      <button
                        type="button"
                        className="ak-chip"
                        data-state={bindMode === 'existing' ? 'selected' : 'unselected'}
                        disabled={agents.length === 0}
                        onClick={() => setBindMode('existing')}
                      >
                        <Bot size={13} /> 绑定到已有 Agent
                      </button>
                    </div>

                    {bindMode === 'new' ? (
                      <div style={{ display: 'grid', gridTemplateColumns: '1fr 160px', gap: 8 }}>
                        <div>
                          <label className="ak-field-label">Agent 名称</label>
                          <input
                            className="ak-input"
                            value={agentName}
                            onChange={(e) => setAgentName(e.target.value)}
                            placeholder="例如 Hermes-Bero"
                          />
                        </div>
                        <div>
                          <label className="ak-field-label">核定运行环境</label>
                          <select
                            className="ak-select"
                            value={runtimeEnv}
                            onChange={(e) => setRuntimeEnv(e.target.value as 'local' | 'cloud')}
                          >
                            <option value="local">本地 (LOCAL)</option>
                            <option value="cloud">云端 (CLOUD)</option>
                          </select>
                        </div>
                      </div>
                    ) : (
                      <select
                        className="ak-select"
                        value={selectedAgentId}
                        onChange={(e) => setSelectedAgentId(e.target.value)}
                      >
                        {agents.map((a) => (
                          <option key={a.id} value={a.id}>
                            {a.name} [{a.runtime_env.toUpperCase()}] ({a.harness_info || a.id.slice(0, 10)})
                          </option>
                        ))}
                      </select>
                    )}
                  </div>

                  {error && <div className="ak-asset-expired-box">{error}</div>}

                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: 4, gap: 10 }}>
                    <button type="button" className="ak-btn ak-btn-black" onClick={() => onDoneToApp(false)}>
                      暂不处理
                    </button>
                    <div style={{ display: 'flex', gap: 10 }}>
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
                        disabled={busy || (bindMode === 'new' && !agentName.trim())}
                        onClick={() => void handleDecision('approve')}
                      >
                        <CheckCircle2 size={16} /> {busy ? '处理中...' : '批准授权'}
                      </button>
                    </div>
                  </div>
                </>
              )}
            </>
          ) : null}
        </div>
      </div>
    </div>
  );
};
