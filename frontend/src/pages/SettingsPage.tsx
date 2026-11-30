/** Settings Page (§16.6): Research & lease config, browser UI preferences, storage, backups, and iOS Shortcuts. */

import React, { useEffect, useState } from 'react';
import {
  Bot,
  Copy,
  Database,
  FolderKanban,
  HardDrive,
  KeyRound,
  LayoutGrid,
  Plus,
  Save,
  SlidersHorizontal,
  Tag,
  Trash2,
  Type,
  UserCheck,
} from 'lucide-react';
import {
  api,
  type AgentTagPreset,
  type BadgeTone,
  type CardTypeConfig,
  type GlobalSettings,
  type PolicyTagConfig,
} from '../lib/api';
import { formatBytes, formatTime, resolveToneBadgeClass } from '../lib/format';
import { loadInboxMode, saveInboxMode, type InboxMode, type UiMode } from '../lib/prefs';

const TONE_OPTIONS: { value: BadgeTone; label: string }[] = [
  { value: 'blue', label: '蓝' },
  { value: 'gold', label: '金' },
  { value: 'green', label: '绿' },
  { value: 'violet', label: '紫' },
  { value: 'orange', label: '橙' },
  { value: 'danger', label: '红' },
];

export const SettingsPage: React.FC<{
  uiMode: UiMode;
  onUiModeChange: (m: UiMode) => void;
  onThemeChange: (theme: 'dark' | 'light') => void;
  onSettingsUpdated: (s: GlobalSettings) => void;
  onNotify: (msg: string, tone?: 'normal' | 'gold' | 'danger') => void;
}> = ({ uiMode, onUiModeChange, onThemeChange, onSettingsUpdated, onNotify }) => {
  const [settings, setSettings] = useState<GlobalSettings | null>(null);
  const [unlimitedCap, setUnlimitedCap] = useState(false);
  const [inboxMode, setInboxMode] = useState<InboxMode>(() => loadInboxMode());
  const [storage, setStorage] = useState<{
    db_bytes: number;
    persistent_asset_bytes: number;
    temp_asset_bytes: number;
    total_asset_bytes: number;
    persistent_asset_count: number;
    temp_asset_count: number;
    max_total_storage_bytes: number;
  } | null>(null);
  const [backups, setBackups] = useState<{ backup_name: string; db_bytes: number; created_at: string }[]>([]);
  const [shortcuts, setShortcuts] = useState<
    { id: string; label: string; token_prefix: string; created_at: string; revoked_at: string | null; last_used_at: string | null }[]
  >([]);
  const [newShortcutLabel, setNewShortcutLabel] = useState('iOS Shortcut');
  const [freshShortcutToken, setFreshShortcutToken] = useState<string | null>(null);

  // Agent tag preset form
  const [newAtTag, setNewAtTag] = useState('');
  const [newAtLabel, setNewAtLabel] = useState('');
  const [newAtTone, setNewAtTone] = useState<BadgeTone>('blue');

  // Card type form
  const [newCtKey, setNewCtKey] = useState('');
  const [newCtLabel, setNewCtLabel] = useState('');
  const [newCtTone, setNewCtTone] = useState<BadgeTone>('blue');

  // Policy tag rule form
  const [newPtTag, setNewPtTag] = useState('');
  const [newPtLabel, setNewPtLabel] = useState('');
  const [newPtTone, setNewPtTone] = useState<BadgeTone>('blue');
  const [newPtReq, setNewPtReq] = useState<string[]>([]);
  const [newPtExcl, setNewPtExcl] = useState<string[]>([]);
  const [newPtAutoTask, setNewPtAutoTask] = useState(false);
  const [newPtAutoCtx, setNewPtAutoCtx] = useState(false);
  const [newPtDirective, setNewPtDirective] = useState('');
  const [saving, setSaving] = useState(false);

  const load = async () => {
    try {
      const [sRes, scRes] = await Promise.all([api.getSettings(), api.listShortcutTokens()]);
      setSettings(sRes.settings);
      setUnlimitedCap(sRes.settings.auto_review_limit === null);
      setStorage(sRes.storage);
      setBackups(sRes.backups);
      setShortcuts(scRes.tokens);
    } catch (e) {
      onNotify(e instanceof Error ? e.message : '加载设置失败', 'danger');
    }
  };

  useEffect(() => {
    void load();
  }, []);

  if (!settings || !storage) {
    return (
      <div className="ak-panel" style={{ padding: 24 }}>
        <div className="t-label">LOADING...</div>
      </div>
    );
  }

  const handleSave = async () => {
    setSaving(true);
    try {
      const payload: Partial<GlobalSettings> = {
        ...settings,
        auto_review_limit: unlimitedCap ? null : Math.max(1, Number(settings.auto_review_limit || 2)),
      };
      const res = await api.updateSettings(payload);
      setSettings(res.settings);
      onThemeChange(res.settings.reading_theme);
      onSettingsUpdated(res.settings);
      onNotify('系统设置已保存', 'gold');
    } catch (e) {
      onNotify(e instanceof Error ? e.message : '保存设置失败', 'danger');
    } finally {
      setSaving(false);
    }
  };

  const usedPct = Math.min(
    100,
    Math.round(((storage.db_bytes + storage.total_asset_bytes) / Math.max(1, storage.max_total_storage_bytes)) * 100),
  );

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
      <div className="ak-panel ak-plate" style={{ padding: '14px 18px', display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 12 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
          <SlidersHorizontal size={20} color="var(--ak-primary)" />
          <div>
            <div style={{ fontSize: 17, fontWeight: 700 }}>系统设置</div>
            <div className="t-caption">研究流转规则、界面偏好、存储清理、在线备份与快捷指令</div>
          </div>
        </div>
        <button type="button" className="ak-btn ak-btn-confirm" disabled={saving} onClick={() => void handleSave()}>
          <Save size={16} /> {saving ? '保存中...' : '保存设置'}
        </button>
      </div>

      <div className="ak-split-2">
        {/* Left: Research & UI Preferences */}
        <div className="ak-panel" style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
          <div className="t-label">研究与租约规则</div>

          <div>
            <label className="ak-field-label">默认自动征询上限</label>
            <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
              <input
                className="ak-input"
                type="number"
                min={1}
                disabled={unlimitedCap}
                value={settings.auto_review_limit ?? 2}
                onChange={(e) =>
                  setSettings({ ...settings, auto_review_limit: Math.max(1, Number(e.target.value) || 1) })
                }
              />
              <button
                type="button"
                className="ak-chip"
                data-state={unlimitedCap ? 'on' : 'off'}
                onClick={() => setUnlimitedCap((v) => !v)}
              >
                不设上限: {unlimitedCap ? '开' : '关'}
              </button>
            </div>
          </div>

          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 10 }}>
            <div>
              <div style={{ fontSize: 14, fontWeight: 600 }}>默认强制第二意见</div>
              <div className="t-caption">要求征询上限 ≥ 2；首次高置信度后仍征询第二份独立回复</div>
            </div>
            <button
              type="button"
              className="ak-chip"
              data-state={settings.force_second_opinion ? 'on' : 'off'}
              onClick={() => setSettings({ ...settings, force_second_opinion: !settings.force_second_opinion })}
            >
              {settings.force_second_opinion ? '开启' : '关闭'}
            </button>
          </div>

          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
            <div>
              <label className="ak-field-label">默认租约时间（分钟）</label>
              <input
                className="ak-input"
                type="number"
                min={1}
                max={1440}
                value={settings.default_lease_minutes}
                onChange={(e) =>
                  setSettings({ ...settings, default_lease_minutes: Math.max(1, Number(e.target.value) || 30) })
                }
              />
            </div>
            <div>
              <label className="ak-field-label">单 Agent 自动认领上限</label>
              <input
                className="ak-input"
                type="number"
                min={1}
                max={50}
                value={settings.agent_auto_claim_limit}
                onChange={(e) =>
                  setSettings({ ...settings, agent_auto_claim_limit: Math.max(1, Number(e.target.value) || 1) })
                }
              />
            </div>
          </div>

          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
            <div>
              <label className="ak-field-label">单附件上限（MB）</label>
              <input
                className="ak-input"
                type="number"
                min={1}
                max={25}
                value={Math.round(settings.max_attachment_bytes / (1024 * 1024))}
                onChange={(e) =>
                  setSettings({
                    ...settings,
                    max_attachment_bytes: Math.max(1, Math.min(25, Number(e.target.value) || 10)) * 1024 * 1024,
                  })
                }
              />
            </div>
            <div>
              <label className="ak-field-label">临时附件 TTL（天）</label>
              <input
                className="ak-input"
                type="number"
                min={1}
                max={90}
                value={settings.temp_attachment_ttl_days}
                onChange={(e) =>
                  setSettings({ ...settings, temp_attachment_ttl_days: Math.max(1, Number(e.target.value) || 7) })
                }
              />
            </div>
          </div>

          <hr className="ak-divider" style={{ margin: '4px 0' }} />

          <div className="t-label">界面显示偏好（浏览器自动记忆）</div>

          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 14 }}>
            <div>
              <label className="ak-field-label">按钮与标签模式</label>
              <div style={{ display: 'flex', gap: 6 }}>
                <button
                  type="button"
                  className="ak-chip"
                  data-state={uiMode === 'icon' ? 'selected' : 'unselected'}
                  onClick={() => onUiModeChange('icon')}
                >
                  <LayoutGrid size={13} /> 图标版
                </button>
                <button
                  type="button"
                  className="ak-chip"
                  data-state={uiMode === 'text' ? 'selected' : 'unselected'}
                  onClick={() => onUiModeChange('text')}
                >
                  <Type size={13} /> 文字版
                </button>
              </div>
            </div>

            <div>
              <label className="ak-field-label">默认录入模式</label>
              <div style={{ display: 'flex', gap: 6 }}>
                <button
                  type="button"
                  className="ak-chip"
                  data-state={inboxMode === 'simple' ? 'selected' : 'unselected'}
                  onClick={() => {
                    setInboxMode('simple');
                    saveInboxMode('simple');
                  }}
                >
                  简易纯输入框
                </button>
                <button
                  type="button"
                  className="ak-chip"
                  data-state={inboxMode === 'full' ? 'selected' : 'unselected'}
                  onClick={() => {
                    setInboxMode('full');
                    saveInboxMode('full');
                  }}
                >
                  完整编辑
                </button>
              </div>
            </div>

            <div>
              <label className="ak-field-label">阅读主题</label>
              <div style={{ display: 'flex', gap: 6 }}>
                <button
                  type="button"
                  className="ak-chip"
                  data-state={settings.reading_theme === 'dark' ? 'selected' : 'unselected'}
                  onClick={() => {
                    setSettings({ ...settings, reading_theme: 'dark' });
                    onThemeChange('dark');
                  }}
                >
                  深色
                </button>
                <button
                  type="button"
                  className="ak-chip"
                  data-state={settings.reading_theme === 'light' ? 'selected' : 'unselected'}
                  onClick={() => {
                    setSettings({ ...settings, reading_theme: 'light' });
                    onThemeChange('light');
                  }}
                >
                  浅色
                </button>
              </div>
            </div>
          </div>
        </div>

        {/* Right: Storage, Backup & Shortcuts */}
        <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
          <div className="ak-panel" style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
              <span className="t-label">
                <HardDrive size={14} style={{ verticalAlign: 'middle', marginRight: 6 }} />
                存储与备份
              </span>
              <span className="t-tech" style={{ color: 'var(--ak-badge-gold-ink, var(--ak-brand-yellow))' }}>
                {usedPct}%
              </span>
            </div>

            <div className="ak-progress-track">
              <div className="ak-progress-fill" style={{ width: `${Math.max(2, usedPct)}%` }} />
            </div>

            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', gap: 8 }}>
              <div className="ak-panel-deep" style={{ padding: 10 }}>
                <div className="t-caption">SQLITE WAL</div>
                <div className="t-tech" style={{ fontSize: 16, color: 'var(--ak-currency-blue)' }}>
                  {formatBytes(storage.db_bytes)}
                </div>
              </div>
              <div className="ak-panel-deep" style={{ padding: 10 }}>
                <div className="t-caption">正式附件 ({storage.persistent_asset_count})</div>
                <div className="t-tech" style={{ fontSize: 16, color: 'var(--ak-currency-blue)' }}>
                  {formatBytes(storage.persistent_asset_bytes)}
                </div>
              </div>
              <div className="ak-panel-deep" style={{ padding: 10 }}>
                <div className="t-caption">临时暂存 ({storage.temp_asset_count})</div>
                <div className="t-tech" style={{ fontSize: 16, color: 'var(--ak-badge-gold-ink, var(--ak-brand-yellow))' }}>
                  {formatBytes(storage.temp_asset_bytes)}
                </div>
              </div>
            </div>

            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
              <button
                type="button"
                className="ak-btn ak-btn-compact"
                onClick={async () => {
                  const res = await api.cleanupAssets();
                  onNotify(`清理完成：过期 ${res.result.expired_marked}，孤立文件 ${res.result.orphan_files_deleted}`, 'normal');
                  await load();
                }}
              >
                <Trash2 size={13} /> 清理过期附件
              </button>
              <button
                type="button"
                className="ak-btn ak-btn-compact-primary"
                onClick={async () => {
                  const res = await api.createBackup();
                  setBackups(res.backups);
                  onNotify(`在线备份完成: ${res.backup.backup_name}`, 'gold');
                }}
              >
                <Database size={13} /> 执行在线备份
              </button>
            </div>

            {backups.length > 0 && (
              <div className="ak-panel-deep" style={{ padding: 10 }}>
                <div className="t-caption" style={{ marginBottom: 6 }}>
                  最近备份（backups/）
                </div>
                {backups.slice(0, 5).map((b) => (
                  <div key={b.backup_name} style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12, padding: '2px 0' }}>
                    <span className="t-mono">{b.backup_name}</span>
                    <span className="t-caption">{formatBytes(b.db_bytes)}</span>
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className="ak-panel" style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
            <div className="t-label">
              <KeyRound size={14} style={{ verticalAlign: 'middle', marginRight: 6 }} />
              iOS 快捷指令录入凭据
            </div>
            <div className="t-caption">
              POST {window.location.origin}/api/shortcuts/inbox（仅可创建卡片，与 Agent 权限隔离）
            </div>

            <div style={{ display: 'flex', gap: 6 }}>
              <input
                className="ak-input"
                value={newShortcutLabel}
                onChange={(e) => setNewShortcutLabel(e.target.value)}
                placeholder="标签"
              />
              <button
                type="button"
                className="ak-btn ak-btn-compact-confirm"
                onClick={async () => {
                  const res = await api.createShortcutToken(newShortcutLabel);
                  setFreshShortcutToken(res.token);
                  onNotify('快捷指令 Token 已生成（仅显示一次）', 'gold');
                  await load();
                }}
              >
                生成
              </button>
            </div>

            {freshShortcutToken && (
              <div className="ak-panel-deep" style={{ borderColor: 'var(--ak-confirm-gold)', display: 'flex', gap: 6, alignItems: 'center' }}>
                <input className="ak-input t-mono" readOnly value={freshShortcutToken} style={{ fontSize: 12 }} />
                <button
                  type="button"
                  className="ak-btn ak-btn-compact-confirm"
                  onClick={async () => {
                    await navigator.clipboard.writeText(freshShortcutToken);
                    onNotify('已复制 Token', 'gold');
                  }}
                >
                  <Copy size={12} />
                </button>
              </div>
            )}

            {shortcuts.map((s) => (
              <div
                key={s.id}
                style={{
                  display: 'flex',
                  justifyContent: 'space-between',
                  alignItems: 'center',
                  fontSize: 12,
                  opacity: s.revoked_at ? 0.45 : 1,
                }}
              >
                <span className="t-mono">
                  {s.token_prefix}… · {s.label} <span className="t-caption">({formatTime(s.last_used_at)})</span>
                </span>
                {s.revoked_at ? (
                  <span className="t-caption">已撤销</span>
                ) : (
                  <button
                    type="button"
                    className="ak-btn ak-btn-black"
                    style={{ height: 24, fontSize: 11 }}
                    onClick={async () => {
                      await api.revokeShortcutToken(s.id);
                      onNotify('已撤销', 'normal');
                      await load();
                    }}
                  >
                    撤销
                  </button>
                )}
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* Owner Baseline Context Profile (per-card opt-in/opt-out) */}
      <div className="ak-panel" style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 10 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <UserCheck size={16} color="var(--ak-primary)" />
            <div>
              <div style={{ fontSize: 15, fontWeight: 700 }}>关于我的基础上下文（Owner Context Profile）</div>
              <div className="t-caption">
                填写你的 GitHub 账号、常用 Fork/仓库、技术栈、服务器环境或习惯偏好；开启了「个人上下文」开关的卡片会自动把此段内容注入给 Agent。
              </div>
            </div>
          </div>
          <button
            type="button"
            className="ak-chip"
            data-state={settings.default_include_owner_context ? 'on' : 'off'}
            title="控制新建卡片（含简易录入与快捷指令）是否默认开启个人上下文；每张卡片仍可单独开关"
            onClick={() =>
              setSettings({
                ...settings,
                default_include_owner_context: !settings.default_include_owner_context,
              })
            }
          >
            新建卡片默认附带: {settings.default_include_owner_context ? '开' : '关'}
          </button>
        </div>

        <textarea
          className="ak-textarea"
          rows={6}
          value={settings.owner_context_profile || ''}
          onChange={(e) => setSettings({ ...settings, owner_context_profile: e.target.value })}
          placeholder={`示例（支持 Markdown）：\n- GitHub 账号：https://github.com/dandibbert\n- 重点维护的 Fork：xxx/repo-a、xxx/repo-b\n- 常用服务器与技术栈：Linux VPS (Bero), Python/FastAPI, TypeScript/React, SQLite\n- 回答偏好：中文为主，先给结论和行动建议，不要过度设计`}
        />

        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 8 }}>
          <span className="t-caption">
            安全提示：请勿在此填写密码、API Key 或敏感私钥。修改后请点击右上角「保存设置」。
          </span>
          <span className="t-mono t-caption">{(settings.owner_context_profile || '').length} / 16000</span>
        </div>
      </div>

      {/* Agent Tag Presets + Custom Card Types (2-column responsive grid) */}
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(340px, 1fr))', gap: 16 }}>
        {/* Agent Tag Presets */}
        <div className="ak-panel" style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
            <span className="t-label">
              <Bot size={14} style={{ verticalAlign: 'middle', marginRight: 6 }} />
              Agent 标签库（如 local / cloud / bero / gpu）
            </span>
            <span className="t-caption">{(settings.agent_tag_presets || []).length} 项</span>
          </div>
          <div className="t-caption">
            定义后可在「Agent 管理」直接点选，也可用于下方策略标签的必选/排除路由规则。
          </div>

          <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
            {(settings.agent_tag_presets || []).map((preset: AgentTagPreset, idx: number) => (
              <div
                key={preset.tag}
                className="ak-panel-deep"
                style={{ padding: '6px 10px', display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}
              >
                <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                  <span className={`ak-badge ${resolveToneBadgeClass(preset.tone)}`}>{preset.label}</span>
                  <span className="t-mono t-caption">#{preset.tag}</span>
                </div>
                <button
                  type="button"
                  className="ak-btn ak-btn-black"
                  style={{ height: 24, fontSize: 11 }}
                  title="删除此 Agent 标签预设"
                  onClick={() =>
                    setSettings({
                      ...settings,
                      agent_tag_presets: (settings.agent_tag_presets || []).filter((_, i) => i !== idx),
                    })
                  }
                >
                  <Trash2 size={11} />
                </button>
              </div>
            ))}
          </div>

          <div className="ak-surface-2" style={{ display: 'flex', flexWrap: 'wrap', gap: 6, alignItems: 'center' }}>
            <input
              className="ak-input"
              style={{ flex: '1 1 95px' }}
              value={newAtTag}
              onChange={(e) => setNewAtTag(e.target.value)}
              placeholder="英文标识 如 bero"
            />
            <input
              className="ak-input"
              style={{ flex: '1 1 95px' }}
              value={newAtLabel}
              onChange={(e) => setNewAtLabel(e.target.value)}
              placeholder="显示名 如 Bero节点"
            />
            <select
              className="ak-select"
              style={{ width: 66 }}
              value={newAtTone}
              onChange={(e) => setNewAtTone(e.target.value as BadgeTone)}
            >
              {TONE_OPTIONS.map((o) => (
                <option key={o.value} value={o.value}>
                  {o.label}
                </option>
              ))}
            </select>
            <button
              type="button"
              className="ak-btn ak-btn-compact-primary"
              onClick={() => {
                const t = newAtTag.trim().toLowerCase().replace(/\s+/g, '-');
                const l = newAtLabel.trim();
                if (!t || !l) {
                  onNotify('请填写 Agent 标签标识与显示名', 'danger');
                  return;
                }
                if ((settings.agent_tag_presets || []).some((p) => p.tag === t)) {
                  onNotify(`Agent 标签「${t}」已存在`, 'danger');
                  return;
                }
                setSettings({
                  ...settings,
                  agent_tag_presets: [
                    ...(settings.agent_tag_presets || []),
                    { tag: t, label: l, description: l, tone: newAtTone },
                  ],
                });
                setNewAtTag('');
                setNewAtLabel('');
                onNotify('已添加 Agent 标签，点击右上角「保存设置」生效', 'normal');
              }}
            >
              <Plus size={13} /> 新增
            </button>
          </div>
        </div>

        {/* Custom Card Types */}
        <div className="ak-panel" style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
            <span className="t-label">
              <FolderKanban size={14} style={{ verticalAlign: 'middle', marginRight: 6 }} />
              卡片分类列表（录入台 & 看板筛选实时同步）
            </span>
            <span className="t-caption">{(settings.card_types || []).length} 项</span>
          </div>
          <div className="t-caption">
            可自由改名或新增自定义分类（例如 日常巡检、Bug、架构、资料整理）。
          </div>

          <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
            {(settings.card_types || []).map((ct: CardTypeConfig, idx: number) => (
              <div
                key={ct.key}
                className="ak-panel-deep"
                style={{ padding: '6px 10px', display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}
              >
                <div style={{ display: 'flex', alignItems: 'center', gap: 8, flex: 1 }}>
                  <input
                    className="ak-input"
                    style={{ height: 26, fontSize: 12, maxWidth: 150 }}
                    value={ct.label}
                    onChange={(e) => {
                      const copy = [...(settings.card_types || [])];
                      copy[idx] = { ...copy[idx], label: e.target.value };
                      setSettings({ ...settings, card_types: copy });
                    }}
                  />
                  <span className="t-mono t-caption">{ct.key}</span>
                </div>
                <button
                  type="button"
                  className="ak-btn ak-btn-black"
                  style={{ height: 24, fontSize: 11 }}
                  disabled={(settings.card_types || []).length <= 1}
                  title="删除此分类（至少保留 1 个分类）"
                  onClick={() =>
                    setSettings({
                      ...settings,
                      card_types: (settings.card_types || []).filter((_, i) => i !== idx),
                    })
                  }
                >
                  <Trash2 size={11} />
                </button>
              </div>
            ))}
          </div>

          <div className="ak-surface-2" style={{ display: 'flex', flexWrap: 'wrap', gap: 6, alignItems: 'center' }}>
            <input
              className="ak-input"
              style={{ flex: '1 1 95px' }}
              value={newCtKey}
              onChange={(e) => setNewCtKey(e.target.value)}
              placeholder="英文 key 如 patrol"
            />
            <input
              className="ak-input"
              style={{ flex: '1 1 95px' }}
              value={newCtLabel}
              onChange={(e) => setNewCtLabel(e.target.value)}
              placeholder="显示名 如 日常巡检"
            />
            <select
              className="ak-select"
              style={{ width: 66 }}
              value={newCtTone}
              onChange={(e) => setNewCtTone(e.target.value as BadgeTone)}
            >
              {TONE_OPTIONS.map((o) => (
                <option key={o.value} value={o.value}>
                  {o.label}
                </option>
              ))}
            </select>
            <button
              type="button"
              className="ak-btn ak-btn-compact-primary"
              onClick={() => {
                const k = newCtKey.trim().toLowerCase().replace(/\s+/g, '_');
                const l = newCtLabel.trim();
                if (!k || !l) {
                  onNotify('请填写分类 key 与显示名', 'danger');
                  return;
                }
                if ((settings.card_types || []).some((c) => c.key === k)) {
                  onNotify(`分类「${k}」已存在`, 'danger');
                  return;
                }
                setSettings({
                  ...settings,
                  card_types: [...(settings.card_types || []), { key: k, label: l, tone: newCtTone }],
                });
                setNewCtKey('');
                setNewCtLabel('');
                onNotify('已添加卡片分类，点击右上角「保存设置」生效', 'normal');
              }}
            >
              <Plus size={13} /> 新增
            </button>
          </div>
        </div>
      </div>

      {/* Customizable Policy Tags & Unified Routing Rule Engine */}
      <div className="ak-panel" style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 8 }}>
          <span className="t-label">
            <Tag size={14} style={{ verticalAlign: 'middle', marginRight: 6 }} />
            任务策略标签与路由规则引擎（录入台 & 看板筛选自动同步，改完点右上角「保存设置」）
          </span>
          <span className="t-caption">共 {(settings.policy_tags || []).length} 条规则</span>
        </div>

        <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
          {(settings.policy_tags || []).map((pt: PolicyTagConfig, idx: number) => {
            const presetPool = Array.from(
              new Set([
                ...(settings.agent_tag_presets || []).map((p) => p.tag),
                ...(pt.require_agent_tags || []),
                ...(pt.exclude_agent_tags || []),
              ]),
            );
            const toggleRuleTag = (field: 'require_agent_tags' | 'exclude_agent_tags', tagVal: string) => {
              const copy = [...(settings.policy_tags || [])];
              const cur = copy[idx][field] || [];
              const next = cur.includes(tagVal) ? cur.filter((x) => x !== tagVal) : [...cur, tagVal];
              const updated: PolicyTagConfig = { ...copy[idx], [field]: next };
              if (field === 'exclude_agent_tags') {
                updated.exclude_envs = next.filter((x): x is 'local' | 'cloud' => x === 'local' || x === 'cloud');
              }
              copy[idx] = updated;
              setSettings({ ...settings, policy_tags: copy });
            };

            return (
              <div key={pt.tag} className="ak-panel-deep" style={{ padding: 12, display: 'flex', flexDirection: 'column', gap: 8 }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                    <span className={`ak-badge ${resolveToneBadgeClass(pt.tone)}`}>{pt.label}</span>
                    <span className="t-mono t-caption">#{pt.tag}</span>
                    <button
                      type="button"
                      className="ak-chip"
                      style={{ height: 22, fontSize: 11 }}
                      data-state={pt.auto_execution_mode === 'task' ? 'selected' : 'unselected'}
                      title="在录入台勾选此标签时，自动切换到「执行任务」模式"
                      onClick={() => {
                        const copy = [...(settings.policy_tags || [])];
                        copy[idx] = {
                          ...copy[idx],
                          auto_execution_mode: pt.auto_execution_mode === 'task' ? null : 'task',
                        };
                        setSettings({ ...settings, policy_tags: copy });
                      }}
                    >
                      联动: 执行任务
                    </button>
                    <button
                      type="button"
                      className="ak-chip"
                      style={{ height: 22, fontSize: 11 }}
                      data-state={pt.auto_include_owner_context ? 'on' : 'off'}
                      title="在录入台勾选此标签时，自动开启「个人基础上下文」"
                      onClick={() => {
                        const copy = [...(settings.policy_tags || [])];
                        copy[idx] = {
                          ...copy[idx],
                          auto_include_owner_context: !pt.auto_include_owner_context,
                        };
                        setSettings({ ...settings, policy_tags: copy });
                      }}
                    >
                      联动: 个人上下文
                    </button>
                  </div>
                  <button
                    type="button"
                    className="ak-btn ak-btn-black"
                    style={{ height: 24, fontSize: 11 }}
                    title="删除此策略标签"
                    onClick={() =>
                      setSettings({
                        ...settings,
                        policy_tags: (settings.policy_tags || []).filter((_, i) => i !== idx),
                      })
                    }
                  >
                    <Trash2 size={11} />
                  </button>
                </div>

                {/* Routing Rule Matchers */}
                <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                  <div style={{ display: 'flex', flexWrap: 'wrap', gap: 5, alignItems: 'center' }}>
                    <span className="t-caption" style={{ minWidth: 92 }}>必须具备标签:</span>
                    {presetPool.map((t) => {
                      const active = (pt.require_agent_tags || []).includes(t);
                      return (
                        <button
                          key={`req-${t}`}
                          type="button"
                          className="ak-chip"
                          style={{ height: 22, fontSize: 11 }}
                          data-state={active ? 'selected' : 'unselected'}
                          onClick={() => toggleRuleTag('require_agent_tags', t)}
                        >
                          {t}
                        </button>
                      );
                    })}
                  </div>
                  <div style={{ display: 'flex', flexWrap: 'wrap', gap: 5, alignItems: 'center' }}>
                    <span className="t-caption" style={{ minWidth: 92 }}>排除 Agent 标签:</span>
                    {presetPool.map((t) => {
                      const active = (pt.exclude_agent_tags || []).includes(t);
                      return (
                        <button
                          key={`excl-${t}`}
                          type="button"
                          className="ak-chip"
                          style={{ height: 22, fontSize: 11 }}
                          data-state={active ? 'selected' : 'unselected'}
                          onClick={() => toggleRuleTag('exclude_agent_tags', t)}
                        >
                          {t}
                        </button>
                      );
                    })}
                  </div>
                </div>

                <input
                  className="ak-input"
                  style={{ fontSize: 12, height: 32 }}
                  value={pt.directive}
                  onChange={(e) => {
                    const copy = [...(settings.policy_tags || [])];
                    copy[idx] = { ...copy[idx], directive: e.target.value };
                    setSettings({ ...settings, policy_tags: copy });
                  }}
                  placeholder="自动注入到 Agent 上下文 instructions 中的约束指令..."
                />
              </div>
            );
          })}
        </div>

        {/* Add New Custom Policy Tag Rule */}
        <div className="ak-surface-2" style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
          <div className="t-caption">新增自定义策略标签规则：</div>
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, alignItems: 'center' }}>
            <input
              className="ak-input"
              style={{ flex: '1 1 120px', maxWidth: 160 }}
              value={newPtTag}
              onChange={(e) => setNewPtTag(e.target.value)}
              placeholder="tag 英文标识 如 bero-ops"
            />
            <input
              className="ak-input"
              style={{ flex: '1 1 120px', maxWidth: 160 }}
              value={newPtLabel}
              onChange={(e) => setNewPtLabel(e.target.value)}
              placeholder="显示名称 如 Bero 运维"
            />
            <select
              className="ak-select"
              style={{ width: 68 }}
              value={newPtTone}
              onChange={(e) => setNewPtTone(e.target.value as BadgeTone)}
            >
              {TONE_OPTIONS.map((o) => (
                <option key={o.value} value={o.value}>
                  {o.label}
                </option>
              ))}
            </select>
            <button
              type="button"
              className="ak-chip"
              style={{ height: 28, fontSize: 11.5 }}
              data-state={newPtAutoTask ? 'selected' : 'unselected'}
              onClick={() => setNewPtAutoTask((v) => !v)}
            >
              自动切执行任务
            </button>
            <button
              type="button"
              className="ak-chip"
              style={{ height: 28, fontSize: 11.5 }}
              data-state={newPtAutoCtx ? 'on' : 'off'}
              onClick={() => setNewPtAutoCtx((v) => !v)}
            >
              自动开个人上下文
            </button>
          </div>

          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 5, alignItems: 'center' }}>
            <span className="t-caption" style={{ minWidth: 92 }}>必须具备标签:</span>
            {(settings.agent_tag_presets || []).map((p) => {
              const active = newPtReq.includes(p.tag);
              return (
                <button
                  key={`new-req-${p.tag}`}
                  type="button"
                  className="ak-chip"
                  style={{ height: 22, fontSize: 11 }}
                  data-state={active ? 'selected' : 'unselected'}
                  onClick={() => setNewPtReq((prev) => (active ? prev.filter((x) => x !== p.tag) : [...prev, p.tag]))}
                >
                  {p.label} ({p.tag})
                </button>
              );
            })}
          </div>
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 5, alignItems: 'center' }}>
            <span className="t-caption" style={{ minWidth: 92 }}>排除 Agent 标签:</span>
            {(settings.agent_tag_presets || []).map((p) => {
              const active = newPtExcl.includes(p.tag);
              return (
                <button
                  key={`new-excl-${p.tag}`}
                  type="button"
                  className="ak-chip"
                  style={{ height: 22, fontSize: 11 }}
                  data-state={active ? 'selected' : 'unselected'}
                  onClick={() => setNewPtExcl((prev) => (active ? prev.filter((x) => x !== p.tag) : [...prev, p.tag]))}
                >
                  {p.label} ({p.tag})
                </button>
              );
            })}
          </div>

          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, alignItems: 'center' }}>
            <input
              className="ak-input"
              style={{ flex: '1 1 260px' }}
              value={newPtDirective}
              onChange={(e) => setNewPtDirective(e.target.value)}
              placeholder="自动注入给 Agent 的指令文本（可留空）..."
            />
            <button
              type="button"
              className="ak-btn ak-btn-compact-primary"
              onClick={() => {
                const t = newPtTag.trim().toLowerCase().replace(/\s+/g, '-');
                const l = newPtLabel.trim();
                if (!t || !l) {
                  onNotify('请填写 tag 标识与显示名称', 'danger');
                  return;
                }
                if ((settings.policy_tags || []).some((p) => p.tag === t)) {
                  onNotify(`策略标签「${t}」已存在`, 'danger');
                  return;
                }
                const nextList: PolicyTagConfig[] = [
                  ...(settings.policy_tags || []),
                  {
                    tag: t,
                    label: l,
                    description: l,
                    require_agent_tags: newPtReq,
                    exclude_agent_tags: newPtExcl,
                    exclude_envs: newPtExcl.filter((x): x is 'local' | 'cloud' => x === 'local' || x === 'cloud'),
                    directive: newPtDirective.trim(),
                    auto_execution_mode: newPtAutoTask ? 'task' : null,
                    auto_include_owner_context: newPtAutoCtx,
                    tone: newPtTone,
                  },
                ];
                setSettings({ ...settings, policy_tags: nextList });
                setNewPtTag('');
                setNewPtLabel('');
                setNewPtReq([]);
                setNewPtExcl([]);
                setNewPtAutoTask(false);
                setNewPtAutoCtx(false);
                setNewPtDirective('');
                onNotify('已添加策略标签规则，点击右上角「保存设置」生效', 'normal');
              }}
            >
              <Plus size={13} /> 新增规则
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};
