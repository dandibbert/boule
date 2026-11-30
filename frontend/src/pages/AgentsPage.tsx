/** Agents Page (§3.2, §3.4, §16.5 + OAuth 2.1): CLI Bearer Tokens & Web Agent OAuth connections. */

import React, { useEffect, useState } from 'react';
import {
  Bot,
  CheckCircle2,
  Cloud,
  Copy,
  FileCode2,
  Globe,
  KeyRound,
  Laptop,
  Lock,
  MessageSquare,
  Plus,
  Power,
  RefreshCw,
  ShieldCheck,
  ShieldOff,
  Sparkles,
  Trash2,
  XCircle,
} from 'lucide-react';
import { api, type AgentEnrollmentItem, type AgentItem } from '../lib/api';
import { formatTime } from '../lib/format';
import type { UiMode } from '../lib/prefs';
import { buildAgentConnectPrompt } from './ConnectSkillPage';

export const AgentsPage: React.FC<{
  uiMode: UiMode;
  onNotify: (msg: string, tone?: 'normal' | 'gold' | 'danger') => void;
  onOpenConnect?: () => void;
  onOpenApprove?: (userCode: string) => void;
  onPendingCountChange?: (count: number) => void;
}> = ({ uiMode, onNotify, onOpenConnect, onOpenApprove, onPendingCountChange }) => {
  const [agents, setAgents] = useState<AgentItem[]>([]);
  const [enrollments, setEnrollments] = useState<AgentEnrollmentItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [showCreate, setShowCreate] = useState(false);
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [modelInfo, setModelInfo] = useState('');
  const [harnessInfo, setHarnessInfo] = useState('');
  const [runtimeEnv, setRuntimeEnv] = useState<'local' | 'cloud'>('local');
  const [specialties, setSpecialties] = useState('');
  const [freshToken, setFreshToken] = useState<{ agentName: string; token: string } | null>(null);

  const isIcon = uiMode === 'icon';
  const mcpUrl = `${window.location.origin}/mcp`;

  const load = async () => {
    setLoading(true);
    try {
      const [res, enrRes] = await Promise.all([api.listAgents(), api.listEnrollments()]);
      setAgents(res.agents);
      setEnrollments(enrRes.enrollments);
      onPendingCountChange?.(enrRes.pending_count);
    } catch (e) {
      onNotify(e instanceof Error ? e.message : '加载 Agent 列表失败', 'danger');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void load();
  }, []);

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim()) return;
    try {
      const res = await api.createAgent({
        name: name.trim(),
        description: description.trim(),
        model_info: modelInfo.trim(),
        harness_info: harnessInfo.trim(),
        runtime_env: runtimeEnv,
        specialties: specialties
          .split(/[,，]/)
          .map((s) => s.trim())
          .filter(Boolean),
      });
      if (res.agent.issued_token?.token) {
        setFreshToken({ agentName: res.agent.name, token: res.agent.issued_token.token });
      }
      setName('');
      setDescription('');
      setModelInfo('');
      setHarnessInfo('');
      setRuntimeEnv('local');
      setSpecialties('');
      setShowCreate(false);
      onNotify(`已添加 Agent「${res.agent.name}」并生成初始 Token`, 'gold');
      await load();
    } catch (err) {
      onNotify(err instanceof Error ? err.message : '创建失败', 'danger');
    }
  };

  const handleToggleEnabled = async (agent: AgentItem) => {
    if (
      agent.enabled &&
      !window.confirm(
        `禁用「${agent.name}」将立即拦截其所有调用（含 OAuth 会话），并使其名下有效租约硬失效。确认禁用？`,
      )
    ) {
      return;
    }
    try {
      await api.updateAgent(agent.id, { enabled: !agent.enabled });
      onNotify(agent.enabled ? `已禁用「${agent.name}」` : `已启用「${agent.name}」`, 'normal');
      await load();
    } catch (err) {
      onNotify(err instanceof Error ? err.message : '更新状态失败', 'danger');
    }
  };

  const handleRotate = async (agent: AgentItem) => {
    if (!window.confirm(`轮换「${agent.name}」的 Bearer Token 将撤销其全部旧静态凭据。确认继续？`)) return;
    try {
      const res = await api.rotateAgentCredential(agent.id, `Rotated ${new Date().toISOString().slice(0, 10)}`);
      setFreshToken({ agentName: agent.name, token: res.token });
      onNotify(`已为「${agent.name}」轮换 Token`, 'gold');
      await load();
    } catch (err) {
      onNotify(err instanceof Error ? err.message : '轮换失败', 'danger');
    }
  };

  const handleAddToken = async (agent: AgentItem) => {
    try {
      const res = await api.createAgentCredential(agent.id, `Key ${new Date().toISOString().slice(0, 10)}`);
      setFreshToken({ agentName: agent.name, token: res.token });
      onNotify(`已为「${agent.name}」新增 Token`, 'gold');
      await load();
    } catch (err) {
      onNotify(err instanceof Error ? err.message : '新增失败', 'danger');
    }
  };

  const handleRevokeCred = async (agentId: string, credId: string) => {
    try {
      await api.revokeAgentCredential(agentId, credId);
      onNotify('凭据已撤销', 'normal');
      await load();
    } catch (err) {
      onNotify(err instanceof Error ? err.message : '撤销失败', 'danger');
    }
  };

  const handleRevokeOAuth = async (tokenId: string) => {
    try {
      await api.revokeOAuthToken(tokenId);
      onNotify('OAuth 授权会话已撤销', 'normal');
      await load();
    } catch (err) {
      onNotify(err instanceof Error ? err.message : '撤销失败', 'danger');
    }
  };

  const handleQuickEnrollmentDecision = async (
    enr: AgentEnrollmentItem,
    decision: 'approve' | 'deny',
  ) => {
    try {
      await api.decideEnrollment(enr.id, {
        decision,
        bind_mode: decision === 'approve' ? 'new' : undefined,
        name: decision === 'approve' ? enr.proposed_name : null,
        runtime_env: decision === 'approve' ? enr.runtime_env : null,
      });
      onNotify(
        decision === 'approve'
          ? `已批准「${enr.proposed_name}」，Agent 将自动领取 Token`
          : `已拒绝「${enr.proposed_name}」的接入申请`,
        decision === 'approve' ? 'gold' : 'normal',
      );
      await load();
    } catch (err) {
      onNotify(err instanceof Error ? err.message : '审批操作失败', 'danger');
    }
  };

  const pendingEnrollments = enrollments.filter((e) => e.status === 'pending');

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
      {/* Header + One-Click Skill Onboarding & OAuth 2.1 Discovery Strip */}
      <div className="ak-panel ak-plate" style={{ padding: '14px 18px', display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 12 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
          <Bot size={20} color="var(--ak-primary)" />
          <div>
            <div style={{ fontSize: 17, fontWeight: 700 }}>Agent 管理</div>
            <div className="t-caption">支持在线 /skill.md 自助申请授权、Web Agent OAuth 2.1 与手动 Bearer Token</div>
          </div>
        </div>
        <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
          <div className="ak-panel-deep" style={{ padding: '4px 10px', display: 'inline-flex', alignItems: 'center', gap: 8, fontSize: 12 }}>
            <Globe size={13} color="var(--ak-currency-blue)" />
            <span className="t-mono">{mcpUrl}</span>
            <button
              type="button"
              className="ak-btn ak-btn-black"
              style={{ height: 22, padding: '0 6px' }}
              title="复制 MCP 接入地址（可直接粘贴到 Claude.ai / ChatGPT 等支持 OAuth 的 Web Agent）"
              onClick={async () => {
                await navigator.clipboard.writeText(mcpUrl);
                onNotify('已复制 MCP 地址（支持 OAuth 2.1 自动发现）', 'gold');
              }}
            >
              <Copy size={11} />
            </button>
          </div>
          <button
            type="button"
            className="ak-btn ak-btn-compact-primary"
            title="一键复制发给 Agent 的接入指令（含 /skill.md 地址，Agent 可自动配置并申请授权）"
            onClick={async () => {
              await navigator.clipboard.writeText(buildAgentConnectPrompt(window.location.origin));
              onNotify('已复制发给 Agent 的接入指令（直接粘贴给任意 Agent 即可）', 'gold');
            }}
          >
            <Sparkles size={13} /> {!isIcon ? '复制给 Agent 指令' : '接入指令'}
          </button>
          {onOpenConnect && (
            <button
              type="button"
              className="ak-btn ak-btn-compact"
              title="打开在线 Skill 接入引导页 (/connect)"
              onClick={onOpenConnect}
            >
              <FileCode2 size={13} /> {!isIcon ? 'Skill 页' : 'Skill'}
            </button>
          )}
          <button type="button" className="ak-btn ak-btn-compact" title="刷新" onClick={() => void load()}>
            <RefreshCw size={13} /> {!isIcon && '刷新'}
          </button>
          <button type="button" className="ak-btn ak-btn-compact-confirm" title="手动新建 Agent" onClick={() => setShowCreate((v) => !v)}>
            <Plus size={14} /> {!isIcon ? '手动添加' : '添加'}
          </button>
        </div>
      </div>

      {/* Pending Self-Enrollment Requests */}
      {pendingEnrollments.length > 0 && (
        <div
          className="ak-panel"
          style={{ borderTop: '4px solid var(--ak-confirm-gold)', display: 'flex', flexDirection: 'column', gap: 10 }}
        >
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <ShieldCheck size={16} color="var(--ak-confirm-gold)" />
              <span style={{ fontWeight: 700 }}>待审批的 Agent 自助接入申请 ({pendingEnrollments.length})</span>
            </div>
            <span className="t-caption">批准后 Agent 会自动领到一次性 Token，无需手动复制</span>
          </div>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
            {pendingEnrollments.map((enr) => (
              <div
                key={enr.id}
                className="ak-panel-deep"
                style={{
                  padding: '10px 12px',
                  display: 'flex',
                  justifyContent: 'space-between',
                  alignItems: 'center',
                  flexWrap: 'wrap',
                  gap: 10,
                }}
              >
                <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                    <span className="ak-badge ak-badge-gold t-mono">{enr.user_code}</span>
                    <span style={{ fontWeight: 700, fontSize: 14 }}>{enr.proposed_name}</span>
                    <span className={`ak-badge ${enr.runtime_env === 'cloud' ? 'ak-badge-gold' : 'ak-badge-blue'}`}>
                      {enr.runtime_env === 'cloud' ? <Cloud size={11} /> : <Laptop size={11} />}
                      {enr.runtime_env.toUpperCase()}
                    </span>
                  </div>
                  <div className="t-caption">
                    {enr.harness_info || 'CLI Agent'} · {enr.model_info || 'Model 未上报'}
                    {enr.description ? ` · ${enr.description}` : ''} · 过期 {formatTime(enr.expires_at)}
                  </div>
                </div>
                <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                  {onOpenApprove && (
                    <button
                      type="button"
                      className="ak-btn ak-btn-black"
                      style={{ height: 28, fontSize: 12 }}
                      onClick={() => onOpenApprove(enr.user_code)}
                    >
                      详细配置
                    </button>
                  )}
                  <button
                    type="button"
                    className="ak-btn ak-btn-black"
                    style={{ height: 28, fontSize: 12 }}
                    onClick={() => void handleQuickEnrollmentDecision(enr, 'deny')}
                  >
                    <XCircle size={13} /> 拒绝
                  </button>
                  <button
                    type="button"
                    className="ak-btn ak-btn-compact-confirm"
                    style={{ height: 28, fontSize: 12 }}
                    onClick={() => void handleQuickEnrollmentDecision(enr, 'approve')}
                  >
                    <CheckCircle2 size={13} /> 直接批准
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* One-time Token Reveal Banner */}
      {freshToken && (
        <div className="ak-panel" style={{ borderColor: 'var(--ak-confirm-gold)', borderTopWidth: 4, background: 'var(--ak-panel-deep)' }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
            <span style={{ fontWeight: 700, color: 'var(--ak-badge-gold-ink, var(--ak-brand-yellow))' }}>
              一次性 Token — {freshToken.agentName}（关闭后不再显示）
            </span>
            <button type="button" className="ak-btn ak-btn-black" onClick={() => setFreshToken(null)}>
              关闭
            </button>
          </div>
          <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
            <input className="ak-input t-mono" readOnly value={freshToken.token} style={{ fontSize: 13 }} />
            <button
              type="button"
              className="ak-btn ak-btn-compact-confirm"
              onClick={async () => {
                await navigator.clipboard.writeText(freshToken.token);
                onNotify('Token 已复制', 'gold');
              }}
            >
              <Copy size={13} /> 复制
            </button>
          </div>
        </div>
      )}

      {/* Create Agent Form */}
      {showCreate && (
        <form onSubmit={handleCreate} className="ak-panel" style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
          <div className="t-label">添加新 Agent</div>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))', gap: 10 }}>
            <div>
              <label className="ak-field-label">名称 *</label>
              <input className="ak-input" required value={name} onChange={(e) => setName(e.target.value)} placeholder="例如: Claude-Web / Codex-CLI" />
            </div>
            <div>
              <label className="ak-field-label">运行环境（用于禁止云端/本地优先过滤）</label>
              <select
                className="ak-select"
                value={runtimeEnv}
                onChange={(e) => setRuntimeEnv(e.target.value as 'local' | 'cloud')}
              >
                <option value="local">本地环境 (LOCAL)</option>
                <option value="cloud">云端环境 (CLOUD)</option>
              </select>
            </div>
            <div>
              <label className="ak-field-label">模型（可选）</label>
              <input className="ak-input" value={modelInfo} onChange={(e) => setModelInfo(e.target.value)} placeholder="Claude / GPT / Gemini" />
            </div>
            <div>
              <label className="ak-field-label">客户端 / Harness（可选）</label>
              <input className="ak-input" value={harnessInfo} onChange={(e) => setHarnessInfo(e.target.value)} placeholder="Claude.ai Web / Claude Code / Codex" />
            </div>
          </div>
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
            <div>
              <label className="ak-field-label">描述</label>
              <input className="ak-input" value={description} onChange={(e) => setDescription(e.target.value)} placeholder="擅长领域或用途" />
            </div>
            <div>
              <label className="ak-field-label">专长标签（逗号分隔）</label>
              <input className="ak-input" value={specialties} onChange={(e) => setSpecialties(e.target.value)} placeholder="architecture, sqlite, security" />
            </div>
          </div>
          <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
            <button type="button" className="ak-btn ak-btn-compact" onClick={() => setShowCreate(false)}>
              取消
            </button>
            <button type="submit" className="ak-btn ak-btn-compact-confirm">
              创建并生成 Token
            </button>
          </div>
        </form>
      )}

      {/* Agent Roster Grid */}
      {loading ? (
        <div className="t-caption">LOADING...</div>
      ) : agents.length === 0 ? (
        <div className="ak-panel-deep" style={{ padding: 28, textAlign: 'center' }}>
          <div className="t-label">暂无 Agent</div>
          <div className="t-caption" style={{ marginTop: 6 }}>
            点击「添加」生成 CLI Token，或在 Web Agent 中直接填入 {mcpUrl} 通过 OAuth 2.1 授权并自动绑定。
          </div>
        </div>
      ) : (
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(400px, 1fr))', gap: 14 }}>
          {agents.map((ag) => (
            <div
              key={ag.id}
              className="ak-panel"
              style={{
                padding: 0,
                borderLeft: `4px solid ${ag.enabled ? 'var(--ak-primary)' : 'var(--ak-ink-soft)'}`,
                opacity: ag.enabled ? 1 : 0.72,
              }}
            >
              <div
                className="ak-dock-top"
                style={{
                  background: 'var(--ak-panel-deep)',
                  padding: '12px 14px',
                  display: 'flex',
                  justifyContent: 'space-between',
                  alignItems: 'center',
                  gap: 10,
                }}
              >
                <div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                    <span style={{ fontSize: 15, fontWeight: 700 }}>{ag.name}</span>
                    <span className={`ak-badge ${ag.enabled ? 'ak-badge-green' : 'ak-badge-red'}`}>
                      {ag.enabled ? 'ON' : 'OFF'}
                    </span>
                    <button
                      type="button"
                      className={`ak-badge ${ag.runtime_env === 'cloud' ? 'ak-badge-violet' : 'ak-badge-blue'}`}
                      style={{ cursor: 'pointer' }}
                      title="点击切换本地 / 云端运行环境（影响「禁止云端」等策略标签过滤）"
                      onClick={async () => {
                        const nextEnv = ag.runtime_env === 'cloud' ? 'local' : 'cloud';
                        await api.updateAgent(ag.id, { runtime_env: nextEnv });
                        onNotify(`已将「${ag.name}」设为${nextEnv === 'cloud' ? '云端' : '本地'}环境`, 'normal');
                        await load();
                      }}
                    >
                      {ag.runtime_env === 'cloud' ? <Cloud size={11} /> : <Laptop size={11} />}
                      {ag.runtime_env === 'cloud' ? 'CLOUD' : 'LOCAL'}
                    </button>
                  </div>
                  <div className="t-caption" style={{ marginTop: 2 }}>
                    最近访问: {formatTime(ag.last_seen_at)}
                  </div>
                </div>

                <button
                  type="button"
                  className={`ak-btn ${ag.enabled ? 'ak-btn-compact-danger' : 'ak-btn-compact-primary'}`}
                  title={ag.enabled ? '禁用 Agent（同时撤销 OAuth 并硬失效租约）' : '启用 Agent'}
                  onClick={() => void handleToggleEnabled(ag)}
                >
                  {ag.enabled ? <ShieldOff size={13} /> : <Power size={13} />}
                  {!isIcon && (ag.enabled ? '禁用' : '启用')}
                </button>
              </div>

              <div style={{ padding: 14, display: 'flex', flexDirection: 'column', gap: 10 }}>
                {ag.description && <div style={{ fontSize: 13, color: 'var(--ak-ink-light-2)' }}>{ag.description}</div>}

                <div style={{ display: 'flex', flexWrap: 'wrap', gap: 5 }}>
                  {ag.model_info && <span className="ak-badge">{ag.model_info}</span>}
                  {ag.harness_info && <span className="ak-badge">{ag.harness_info}</span>}
                  <span className="ak-badge ak-badge-blue" title={`已提交回复: ${ag.reply_count}`}>
                    <MessageSquare size={11} /> {!isIcon && '回复'} {ag.reply_count}
                  </span>
                  <span className="ak-badge ak-badge-gold" title={`活跃租约: ${ag.active_claims.length}`}>
                    <Lock size={11} /> {!isIcon && '租约'} {ag.active_claims.length}
                  </span>
                  {ag.specialties.map((s) => (
                    <span key={s} className="ak-badge">
                      #{s}
                    </span>
                  ))}
                </div>

                {/* Static CLI Bearer Credentials */}
                <div className="ak-surface-2" style={{ padding: 10 }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
                    <span className="t-caption">
                      BEARER TOKENS ({ag.credentials.filter((c) => !c.revoked_at).length})
                    </span>
                    <div style={{ display: 'flex', gap: 4 }}>
                      <button type="button" className="ak-btn ak-btn-black" style={{ height: 24, fontSize: 11 }} title="新增 Token" onClick={() => void handleAddToken(ag)}>
                        <KeyRound size={11} /> {!isIcon && '新增'}
                      </button>
                      <button type="button" className="ak-btn ak-btn-black" style={{ height: 24, fontSize: 11 }} title="轮换全部 Token" onClick={() => void handleRotate(ag)}>
                        <RefreshCw size={11} /> {!isIcon && '轮换'}
                      </button>
                    </div>
                  </div>
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                    {ag.credentials.length === 0 ? (
                      <div className="t-caption">无静态 Token（仅通过 OAuth 接入）</div>
                    ) : (
                      ag.credentials.map((c) => (
                        <div
                          key={c.id}
                          style={{
                            display: 'flex',
                            justifyContent: 'space-between',
                            alignItems: 'center',
                            fontSize: 12,
                            opacity: c.revoked_at ? 0.45 : 1,
                          }}
                        >
                          <span className="t-mono">
                            {c.token_prefix}… <span className="t-caption">({c.label})</span>
                          </span>
                          {c.revoked_at ? (
                            <span className="t-caption">已撤销</span>
                          ) : (
                            <button
                              type="button"
                              className="ak-btn ak-btn-black"
                              style={{ height: 22, padding: '0 6px', fontSize: 11 }}
                              title="撤销此 Token"
                              onClick={() => void handleRevokeCred(ag.id, c.id)}
                            >
                              <Trash2 size={11} />
                            </button>
                          )}
                        </div>
                      ))
                    )}
                  </div>
                </div>

                {/* Active OAuth 2.1 Web Agent Sessions */}
                {ag.oauth_tokens && ag.oauth_tokens.length > 0 && (
                  <div className="ak-surface-2" style={{ padding: 10, borderColor: 'var(--ak-deep-blue)' }}>
                    <div className="t-caption" style={{ color: 'var(--ak-currency-blue)', marginBottom: 6 }}>
                      OAUTH 2.1 WEB SESSIONS ({ag.oauth_tokens.length})
                    </div>
                    {ag.oauth_tokens.map((ot) => (
                      <div
                        key={ot.id}
                        style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: 12, padding: '2px 0' }}
                      >
                        <span>
                          <Globe size={11} style={{ verticalAlign: 'middle', marginRight: 4 }} />
                          <strong>{ot.client_name}</strong>{' '}
                          <span className="t-mono t-caption">{ot.access_token_prefix}…</span>
                        </span>
                        <button
                          type="button"
                          className="ak-btn ak-btn-black"
                          style={{ height: 22, padding: '0 6px', fontSize: 11 }}
                          title="撤销此 OAuth 授权"
                          onClick={() => void handleRevokeOAuth(ot.id)}
                        >
                          <Trash2 size={11} />
                        </button>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
};
