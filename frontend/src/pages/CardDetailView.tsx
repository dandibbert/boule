/** Card Detail Workspace (§16.2–16.4): Functional terminology + Icon/Text display mode support. */

import React, { useEffect, useState } from 'react';
import {
  Archive,
  ArrowLeft,
  Bot,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Columns2,
  Copy,
  Download,
  Edit3,
  Eye,
  FileText,
  KeyRound,
  Lock,
  MessageSquare,
  Play,
  Plus,
  Share2,
  ShieldAlert,
  Sparkles,
  Square,
  StickyNote,
  Trash2,
  Unlock,
  UserCheck,
  Users,
  Wrench,
  X,
} from 'lucide-react';
import {
  api,
  ApiError,
  type AgentItem,
  type CardDetail,
  type CardTypeConfig,
  type GlobalSettings,
  type PolicyTagConfig,
  type ReplyItem,
} from '../lib/api';
import {
  DEFAULT_CARD_TYPES,
  formatRemainingMinutes,
  formatTime,
  PRIORITY_META,
  REPLY_KIND_LABELS,
  resolveCardTypeLabel,
  REVIEW_MODE_LABELS,
  SWIMLANES,
} from '../lib/format';
import type { UiMode } from '../lib/prefs';
import { MarkdownRenderer } from '../components/MarkdownRenderer';
import { MarkdownEditor } from '../components/MarkdownEditor';
import { ExportModal } from '../components/ExportModal';
import { PreemptionDialog, type PreemptionPromptState } from '../components/PreemptionDialog';

export const CardDetailView: React.FC<{
  cardId: string;
  uiMode: UiMode;
  policyTags?: PolicyTagConfig[];
  cardTypes?: CardTypeConfig[];
  ownerContextProfile?: string;
  exportPrefs?: GlobalSettings['export_prefs'];
  onBack: () => void;
  onNotify: (msg: string, tone?: 'normal' | 'gold' | 'danger') => void;
}> = ({ cardId, uiMode, policyTags = [], cardTypes, ownerContextProfile = '', exportPrefs, onBack, onNotify }) => {
  const effectiveTypes = cardTypes && cardTypes.length > 0 ? cardTypes : DEFAULT_CARD_TYPES;
  const [card, setCard] = useState<CardDetail | null>(null);
  const [showOwnerCtxPreview, setShowOwnerCtxPreview] = useState(false);
  const [collapsedOriginal, setCollapsedOriginal] = useState(false);
  const [collapsedReplies, setCollapsedReplies] = useState<Record<string, boolean>>({});
  const [agents, setAgents] = useState<AgentItem[]>([]);
  const [loading, setLoading] = useState(true);

  const [selectedRevId, setSelectedRevId] = useState<string>('');
  const [editingCard, setEditingCard] = useState(false);
  const [editTitle, setEditTitle] = useState('');
  const [editContent, setEditContent] = useState('');
  const [editType, setEditType] = useState('unclassified');
  const [editExecMode, setEditExecMode] = useState<'research' | 'task'>('research');
  const [editPool, setEditPool] = useState<string[]>([]);
  const [editTags, setEditTags] = useState('');
  const [editPriority, setEditPriority] = useState('');

  const [compareMode, setCompareMode] = useState(false);
  const [primaryReplyId, setPrimaryReplyId] = useState<string>('');
  const [secondaryReplyId, setSecondaryReplyId] = useState<string>('');

  const [noteTitle, setNoteTitle] = useState('');
  const [noteContent, setNoteContent] = useState('');
  const [noteVis, setNoteVis] = useState<'private_forever' | 'grantable'>('private_forever');
  const [showNoteForm, setShowNoteForm] = useState(false);

  const [showReviewModal, setShowReviewModal] = useState(false);
  const [revMode, setRevMode] = useState<'blind_research' | 'competition' | 'review' | 'synthesis'>('competition');
  const [revParticipants, setRevParticipants] = useState<string[]>([]);
  const [revSharedReplies, setRevSharedReplies] = useState<string[]>([]);
  const [revSharedNotes, setRevSharedNotes] = useState<string[]>([]);
  const [revInstructions, setRevInstructions] = useState('');

  const [showGrantModal, setShowGrantModal] = useState(false);
  const [grantAgents, setGrantAgents] = useState<string[]>([]);
  const [grantReplies, setGrantReplies] = useState<string[]>([]);
  const [grantNotes, setGrantNotes] = useState<string[]>([]);

  const [exportState, setExportState] = useState<{ open: boolean; replyId?: string }>({ open: false });
  const [preemptPrompt, setPreemptPrompt] = useState<PreemptionPromptState | null>(null);
  const [appendAgentId, setAppendAgentId] = useState('');

  const isIcon = uiMode === 'icon';

  const loadAll = async () => {
    setLoading(true);
    try {
      const [cRes, aRes] = await Promise.all([api.getCard(cardId), api.listAgents()]);
      const c = cRes.card;
      setCard(c);
      setAgents(aRes.agents);
      setSelectedRevId((prev) => prev || c.current_revision_id);
      if (c.replies.length > 0) {
        const chosenPrimary =
          primaryReplyId && c.replies.some((r) => r.id === primaryReplyId)
            ? primaryReplyId
            : c.adopted_reply_id || c.replies[0].id;
        setPrimaryReplyId(chosenPrimary);
        if (c.replies.length > 1) {
          const fallbackSecond =
            c.replies.find((r) => r.id !== chosenPrimary)?.id || c.replies[0].id;
          setSecondaryReplyId((prev) =>
            prev && prev !== chosenPrimary && c.replies.some((r) => r.id === prev)
              ? prev
              : fallbackSecond,
          );
        }
      }
    } catch (e) {
      onNotify(e instanceof Error ? e.message : '加载卡片详情失败', 'danger');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadAll();
  }, [cardId]);

  const withPreemptionGuard = async (
    title: string,
    description: string,
    fn: (confirm: boolean) => Promise<void>,
  ) => {
    try {
      await fn(false);
    } catch (err) {
      if (err instanceof ApiError && err.code === 'PREEMPTION_CONFIRMATION_REQUIRED') {
        setPreemptPrompt({
          title,
          description,
          activeLeases: (err.details.active_leases as CardDetail['badges']['active_researchers']) || [],
          incompleteCount: Number(err.details.incomplete_work_item_count || 0),
          onConfirm: async () => {
            try {
              await fn(true);
              setPreemptPrompt(null);
            } catch (e2) {
              onNotify(e2 instanceof Error ? e2.message : '操作失败', 'danger');
            }
          },
        });
      } else {
        onNotify(err instanceof Error ? err.message : '操作失败', 'danger');
      }
    }
  };

  if (loading || !card) {
    return (
      <div className="ak-panel" style={{ padding: 24 }}>
        <div className="t-label">LOADING...</div>
      </div>
    );
  }

  const lane = SWIMLANES.find((l) => l.id === card.swimlane);
  const currentRev = card.revisions.find((r) => r.id === selectedRevId) || card.revisions[0];
  const grantableNotes = card.owner_notes.filter((n) => n.visibility === 'grantable');
  const activeAgents = agents.filter((a) => a.enabled);
  const activeRound = card.rounds.find((r) => r.status === 'active') || null;
  const primaryReply = card.replies.find((r) => r.id === primaryReplyId) || card.replies[0] || null;
  const secondaryReply = card.replies.find((r) => r.id === secondaryReplyId) || card.replies[1] || null;

  const openEditCard = () => {
    setEditTitle(card.title);
    setEditContent(card.current_content);
    setEditType(card.card_type);
    setEditExecMode(card.execution_mode || 'research');
    setEditPool(card.eligible_agent_ids || []);
    setEditTags(card.tags.join(', '));
    setEditPriority(card.priority || '');
    setEditingCard(true);
  };

  const handleSaveCardEdit = async () => {
    try {
      await api.updateCard(card.id, {
        title: editTitle,
        content: editContent !== card.current_content ? editContent : undefined,
        card_type: editType,
        execution_mode: editExecMode,
        eligible_agent_ids: editPool,
        tags: editTags
          .split(/[,，]/)
          .map((s) => s.trim())
          .filter(Boolean),
        priority: editPriority || null,
        clear_priority: !editPriority,
      });
      setEditingCard(false);
      onNotify('卡片已更新', 'gold');
      await loadAll();
    } catch (e) {
      onNotify(e instanceof Error ? e.message : '更新失败', 'danger');
    }
  };

  const handleAddNote = async () => {
    if (!noteContent.trim()) return;
    try {
      await api.createNote(card.id, {
        title: noteTitle,
        content: noteContent,
        visibility: noteVis,
      });
      setNoteTitle('');
      setNoteContent('');
      setShowNoteForm(false);
      onNotify(noteVis === 'private_forever' ? '已保存永久私有笔记' : '已保存可授权补充意见', 'gold');
      await loadAll();
    } catch (e) {
      onNotify(e instanceof Error ? e.message : '保存笔记失败', 'danger');
    }
  };

  const handleLaunchManualRound = async () => {
    if (revParticipants.length === 0) {
      onNotify('请至少选择一个 Agent', 'danger');
      return;
    }
    await withPreemptionGuard(
      `发起${REVIEW_MODE_LABELS[revMode].zh}`,
      '同一卡片同时仅允许一个活动轮次。确认后将取消旧轮次未完成工作项并保留全部已提交回复。',
      async (confirm) => {
        await api.startManualRound(card.id, {
          mode: revMode,
          participant_agent_ids: revParticipants,
          shared_reply_ids: revMode === 'blind_research' ? [] : revSharedReplies,
          shared_note_ids: revSharedNotes,
          instructions: revInstructions,
          confirm_preemption: confirm,
        });
        setShowReviewModal(false);
        setRevInstructions('');
        onNotify(`已发起${REVIEW_MODE_LABELS[revMode].zh}轮次`, 'gold');
        await loadAll();
      },
    );
  };

  const handleBatchGrant = async () => {
    if (grantAgents.length === 0) {
      onNotify('请至少选择一个目标 Agent', 'danger');
      return;
    }
    try {
      const res = await api.batchGrant(card.id, {
        agent_ids: grantAgents,
        reply_ids: grantReplies,
        owner_note_ids: grantNotes,
        include_card_revision: true,
      });
      setShowGrantModal(false);
      onNotify(`已开放 ${res.created_count} 项只读上下文权限`, 'gold');
      await loadAll();
    } catch (e) {
      onNotify(e instanceof Error ? e.message : '授权失败', 'danger');
    }
  };

  const toggleReplyCollapsed = (replyId: string) => {
    setCollapsedReplies((prev) => ({ ...prev, [replyId]: !prev[replyId] }));
  };

  const renderReplyPanel = (reply: ReplyItem, compact = false) => {
    const isAdopted = card.adopted_reply_id === reply.id;
    const isCollapsed = Boolean(collapsedReplies[reply.id]);
    const hasSuggestions = Boolean(
      reply.suggested_card_title || reply.suggested_card_type || (reply.suggested_tags && reply.suggested_tags.length > 0),
    );
    const plainPreview = (reply.content || '')
      .replace(/```[\s\S]*?```/g, '[代码块]')
      .replace(/[#>*`_\[\]]/g, ' ')
      .replace(/\s+/g, ' ')
      .trim()
      .slice(0, 140);

    return (
      <div
        key={reply.id}
        id={`reply-panel-${reply.id}`}
        className="ak-panel"
        style={{
          padding: 0,
          borderColor: isAdopted ? 'var(--ak-confirm-gold)' : 'var(--ak-hairline)',
          borderTopWidth: isAdopted ? 4 : 1,
        }}
      >
        <div
          className="ak-dock-top"
          style={{
            background: 'var(--ak-panel-deep)',
            padding: '12px 16px',
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'flex-start',
            flexWrap: 'wrap',
            gap: 10,
          }}
        >
          <div
            role="button"
            tabIndex={0}
            style={{ cursor: 'pointer', flex: '1 1 240px', minWidth: 0 }}
            title={isCollapsed ? '点击展开回复全文' : '点击折叠回复正文'}
            onClick={() => toggleReplyCollapsed(reply.id)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' || e.key === ' ') {
                e.preventDefault();
                toggleReplyCollapsed(reply.id);
              }
            }}
          >
            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', alignItems: 'center' }}>
              <span className="ak-badge ak-badge-blue">R{reply.round_num}</span>
              <span className="ak-badge">{REPLY_KIND_LABELS[reply.kind] || reply.kind}</span>
              <span className="ak-badge ak-badge-gold">
                <Bot size={11} /> {reply.agent_name}
              </span>
              {reply.confidence && (
                <span className={`ak-badge ${reply.confidence === 'high' ? 'ak-badge-green' : 'ak-badge-orange'}`}>
                  {reply.confidence === 'high' ? '高置信' : '需第二意见'}
                </span>
              )}
              {isAdopted && (
                <span className="ak-badge ak-badge-green">
                  <CheckCircle2 size={11} /> 已采纳
                </span>
              )}
            </div>
            <div style={{ fontSize: 16, fontWeight: 700, marginTop: 6 }}>
              {reply.title || `${reply.agent_name} · ${REPLY_KIND_LABELS[reply.kind] || '回复'}`}
            </div>
            <div className="t-caption" style={{ marginTop: 2 }}>
              {formatTime(reply.created_at)} · {reply.content.length} 字
              {isCollapsed ? ' · 已折叠' : ''}
            </div>
          </div>

          <div className="no-print" style={{ display: 'flex', gap: 5, flexWrap: 'wrap' }}>
            <button
              type="button"
              className="ak-btn ak-btn-compact"
              title={isCollapsed ? '展开回复' : '折叠回复'}
              onClick={() => toggleReplyCollapsed(reply.id)}
            >
              {isCollapsed ? <ChevronDown size={13} /> : <ChevronUp size={13} />}
              {!isIcon && (isCollapsed ? '展开' : '折叠')}
            </button>
            <button
              type="button"
              className="ak-btn ak-btn-compact"
              title="复制 Markdown"
              onClick={async () => {
                await navigator.clipboard.writeText(reply.content);
                onNotify('已复制 Markdown', 'normal');
              }}
            >
              <Copy size={13} /> {!isIcon && '复制'}
            </button>
            <button
              type="button"
              className="ak-btn ak-btn-compact"
              title="导出此回复"
              onClick={() => setExportState({ open: true, replyId: reply.id })}
            >
              <Download size={13} /> {!isIcon && '导出'}
            </button>
            <button
              type="button"
              className={`ak-btn ${isAdopted ? 'ak-btn-compact' : 'ak-btn-compact-confirm'}`}
              title={isAdopted ? '取消采纳' : '采纳此方案'}
              onClick={async () => {
                await api.adoptReply(card.id, isAdopted ? null : reply.id);
                onNotify(isAdopted ? '已取消采纳' : '已采纳此方案', 'gold');
                await loadAll();
              }}
            >
              <CheckCircle2 size={13} /> {!isIcon && (isAdopted ? '取消采纳' : '采纳')}
            </button>
          </div>
        </div>

        {isCollapsed ? (
          <div
            className="no-print"
            style={{
              padding: '10px 16px',
              display: 'flex',
              justifyContent: 'space-between',
              alignItems: 'center',
              gap: 12,
              cursor: 'pointer',
              color: 'var(--ak-ink-light-2)',
              fontSize: 13,
            }}
            onClick={() => toggleReplyCollapsed(reply.id)}
          >
            <span
              style={{
                overflow: 'hidden',
                textOverflow: 'ellipsis',
                whiteSpace: 'nowrap',
                flex: 1,
                minWidth: 0,
              }}
            >
              {plainPreview || '（空白回复）'}
              {reply.content.length > 140 ? '…' : ''}
            </span>
            <span className="t-caption" style={{ flexShrink: 0, color: 'var(--ak-currency-blue)' }}>
              点击展开全文
            </span>
          </div>
        ) : (
          <div style={{ padding: compact ? 14 : 18 }}>
            {hasSuggestions && (
              <div
                className="ak-surface-2 no-print"
                style={{
                  marginBottom: 14,
                  display: 'flex',
                  justifyContent: 'space-between',
                  alignItems: 'center',
                  gap: 10,
                  flexWrap: 'wrap',
                }}
              >
                <div style={{ fontSize: 13 }}>
                  <Sparkles size={14} style={{ verticalAlign: 'middle', marginRight: 6, color: 'var(--ak-brand-yellow)' }} />
                  <strong>Agent 建议：</strong>
                  {reply.suggested_card_title && <span>标题「{reply.suggested_card_title}」 </span>}
                  {reply.suggested_card_type && (
                    <span>分类「{resolveCardTypeLabel(reply.suggested_card_type, effectiveTypes)}」 </span>
                  )}
                  {reply.suggested_tags && reply.suggested_tags.length > 0 && (
                    <span>标签 [{reply.suggested_tags.join(', ')}]</span>
                  )}
                </div>
                <button
                  type="button"
                  className="ak-btn ak-btn-compact-primary"
                  onClick={async () => {
                    await api.applySuggestions(card.id, { reply_id: reply.id });
                    onNotify('已应用 Agent 建议', 'gold');
                    await loadAll();
                  }}
                >
                  应用建议
                </button>
              </div>
            )}

            <MarkdownRenderer content={reply.content} />

            {reply.uncertainties.length > 0 && (
              <div className="ak-panel-deep" style={{ marginTop: 14, borderLeft: '3px solid var(--ak-upgrade-orange)' }}>
                <div className="t-caption" style={{ color: 'var(--ak-upgrade-orange)', marginBottom: 6 }}>
                  不确定事项
                </div>
                <ul style={{ margin: 0, paddingLeft: 18, fontSize: 13 }}>
                  {reply.uncertainties.map((u, i) => (
                    <li key={i}>{u}</li>
                  ))}
                </ul>
              </div>
            )}

            {reply.sources.length > 0 && (
              <div className="ak-panel-deep" style={{ marginTop: 10 }}>
                <div className="t-caption" style={{ marginBottom: 6 }}>
                  参考来源
                </div>
                <ul style={{ margin: 0, paddingLeft: 18, fontSize: 13 }}>
                  {reply.sources.map((s, i) => (
                    <li key={i} style={{ wordBreak: 'break-all' }}>
                      {s.startsWith('http') ? (
                        <a href={s} target="_blank" rel="noopener noreferrer" style={{ color: 'var(--ak-currency-blue)' }}>
                          {s}
                        </a>
                      ) : (
                        s
                      )}
                    </li>
                  ))}
                </ul>
              </div>
            )}

            {reply.attachments.length > 0 && (
              <div style={{ marginTop: 12, display: 'flex', flexWrap: 'wrap', gap: 6 }}>
                {reply.attachments.map((a) => (
                  <a key={a.asset_id} href={a.url} download={a.filename} className="ak-badge ak-badge-blue">
                    <Download size={11} /> {a.filename} {a.reference_kind === 'reused' ? '(复用)' : ''}
                  </a>
                ))}
              </div>
            )}

            {reply.content.length > 400 && (
              <div className="no-print" style={{ marginTop: 14, paddingTop: 10, borderTop: '1px solid var(--ak-hairline)', display: 'flex', justifyContent: 'flex-end' }}>
                <button
                  type="button"
                  className="ak-btn ak-btn-black"
                  style={{ height: 26, fontSize: 12 }}
                  onClick={() => {
                    toggleReplyCollapsed(reply.id);
                    document.getElementById(`reply-panel-${reply.id}`)?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
                  }}
                >
                  <ChevronUp size={13} /> 收起此回复
                </button>
              </div>
            )}
          </div>
        )}
      </div>
    );
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
      {/* Top Action Bar */}
      <div className="ak-panel no-print" style={{ padding: '10px 16px', display: 'flex', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', gap: 10 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
          <button type="button" className="ak-btn ak-btn-black" title="返回看板" onClick={onBack}>
            <ArrowLeft size={14} /> {!isIcon && '返回'}
          </button>
          <span
            className="ak-badge"
            style={{
              borderColor: lane?.tierColor || 'var(--ak-primary)',
              color: lane?.tierColor || 'var(--ak-ink)',
            }}
          >
            {lane?.label || card.swimlane}
          </span>
          {card.execution_mode === 'task' && (
            <span className="ak-badge ak-badge-gold">
              <Wrench size={11} /> 执行任务
            </span>
          )}
          {card.eligible_agent_ids && card.eligible_agent_ids.length > 0 && (
            <span className="ak-badge ak-badge-violet">
              <Users size={11} /> 定向池 ({card.eligible_agent_ids.length})
            </span>
          )}
          <button
            type="button"
            className="ak-chip"
            style={{ height: 24, fontSize: 11, padding: '0 8px' }}
            data-state={card.include_owner_context ? 'on' : 'off'}
            title={
              card.include_owner_context
                ? '已开启：认领本卡片的 Agent 会收到你的个人基础上下文（点击关闭）'
                : '已关闭：认领本卡片的 Agent 不会收到你的个人基础上下文（点击开启）'
            }
            onClick={async () => {
              try {
                const next = !card.include_owner_context;
                await api.updateCard(card.id, { include_owner_context: next });
                onNotify(next ? '已为本卡片开启个人基础上下文' : '已为本卡片关闭个人基础上下文', next ? 'gold' : 'normal');
                await loadAll();
              } catch (e) {
                onNotify(e instanceof Error ? e.message : '切换失败', 'danger');
              }
            }}
          >
            <UserCheck size={11} /> {card.include_owner_context ? '个人上下文: 开' : '个人上下文: 关'}
          </button>
          <span className="ak-badge">{resolveCardTypeLabel(card.card_type, effectiveTypes)}</span>
          {card.priority && PRIORITY_META[card.priority] && (
            <span className="ak-badge" style={{ color: PRIORITY_META[card.priority].color }}>
              {PRIORITY_META[card.priority].label}
            </span>
          )}
        </div>

        <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
          <button
            type="button"
            className="ak-btn ak-btn-compact-primary"
            title="发起评审 / 竞稿 / 综合"
            onClick={() => setShowReviewModal(true)}
          >
            <Play size={13} /> {!isIcon ? '发起评审' : '评审'}
          </button>
          <button
            type="button"
            className="ak-btn ak-btn-compact"
            title="开放只读上下文权限"
            onClick={() => setShowGrantModal(true)}
          >
            <Share2 size={13} /> {!isIcon && '开放上下文'}
          </button>
          {card.auto_research_enabled ? (
            <button
              type="button"
              className="ak-btn ak-btn-compact"
              title="停止自动研究"
              onClick={() =>
                void withPreemptionGuard(
                  '停止自动研究',
                  '将取消当前活动自动轮次中未完成的工作项，不影响人工评审与已提交回复。',
                  async (confirm) => {
                    await api.stopAutoResearch(card.id, confirm);
                    onNotify('已停止自动研究', 'normal');
                    await loadAll();
                  },
                )
              }
            >
              <Square size={12} /> {!isIcon && '停止自动'}
            </button>
          ) : (
            <button
              type="button"
              className="ak-btn ak-btn-compact-primary"
              title="重新开启自动研究"
              onClick={() =>
                void withPreemptionGuard(
                  '重新开启自动研究',
                  '将创建新的自动独立研究轮次。',
                  async (confirm) => {
                    await api.reopenAutoResearch(card.id, confirm);
                    onNotify('已重新开启自动研究', 'gold');
                    await loadAll();
                  },
                )
              }
            >
              <Play size={12} /> {!isIcon && '重开自动'}
            </button>
          )}
          <button
            type="button"
            className="ak-btn ak-btn-compact-confirm"
            title="导出 Markdown / HTML / 长图 / PDF"
            onClick={() => setExportState({ open: true })}
          >
            <Download size={13} /> {!isIcon && '导出'}
          </button>
          {card.archived ? (
            <button
              type="button"
              className="ak-btn ak-btn-compact"
              title="取消归档"
              onClick={async () => {
                await api.unarchiveCard(card.id);
                onNotify('已取消归档', 'gold');
                await loadAll();
              }}
            >
              <Archive size={13} /> {!isIcon && '恢复'}
            </button>
          ) : (
            <button
              type="button"
              className="ak-btn ak-btn-compact"
              title="归档卡片"
              onClick={() =>
                void withPreemptionGuard(
                  '归档卡片',
                  '归档后将终止活动轮次，所有历史研究成果完整保留。',
                  async (confirm) => {
                    await api.archiveCard(card.id, confirm);
                    onNotify('卡片已归档', 'gold');
                    await loadAll();
                  },
                )
              }
            >
              <Archive size={13} /> {!isIcon && '归档'}
            </button>
          )}
          <button
            type="button"
            className="ak-btn ak-btn-compact-danger"
            title="删除卡片"
            onClick={() => {
              if (!window.confirm('确认永久删除此卡片及全部回复？此操作不可撤销。')) return;
              void withPreemptionGuard(
                '删除卡片',
                '存在活动工作项或有效租约，确认后将立即终止并删除。',
                async (confirm) => {
                  await api.deleteCard(card.id, confirm);
                  onNotify('卡片已删除', 'normal');
                  onBack();
                },
              );
            }}
          >
            <Trash2 size={13} />
          </button>
        </div>
      </div>

      {/* Main Layout */}
      <div className="ak-detail-layout">
        <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
          {/* Original Requirement */}
          <div className="ak-panel ak-plate" style={{ padding: 0 }}>
            <div
              className="ak-dock-top"
              style={{
                background: 'var(--ak-panel-deep)',
                padding: '12px 18px',
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'center',
                flexWrap: 'wrap',
                gap: 10,
              }}
            >
              <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                <FileText size={18} color="var(--ak-primary)" />
                <h1 style={{ margin: 0, fontSize: 20 }}>{card.title || '（无标题）'}</h1>
              </div>

              <div className="no-print" style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
                {card.revisions.length > 1 && (
                  <select
                    className="ak-select"
                    style={{ width: 130, height: 30, fontSize: 12 }}
                    value={currentRev?.id || ''}
                    onChange={(e) => setSelectedRevId(e.target.value)}
                  >
                    {card.revisions.map((r) => (
                      <option key={r.id} value={r.id}>
                        v{r.version_num} ({formatTime(r.created_at)})
                      </option>
                    ))}
                  </select>
                )}
                <button
                  type="button"
                  className="ak-btn ak-btn-compact"
                  title={collapsedOriginal ? '展开需求正文' : '折叠需求正文'}
                  onClick={() => setCollapsedOriginal((v) => !v)}
                >
                  {collapsedOriginal ? <ChevronDown size={13} /> : <ChevronUp size={13} />}
                  {!isIcon && (collapsedOriginal ? '展开' : '折叠')}
                </button>
                <button type="button" className="ak-btn ak-btn-compact" title="编辑原始内容" onClick={() => { setCollapsedOriginal(false); openEditCard(); }}>
                  <Edit3 size={13} /> {!isIcon && '编辑'}
                </button>
              </div>
            </div>

            {!collapsedOriginal || editingCard ? (
            <div style={{ padding: 18 }}>
              {editingCard ? (
                <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
                  <input className="ak-input" value={editTitle} onChange={(e) => setEditTitle(e.target.value)} placeholder="标题" />
                  <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(140px, 1fr))', gap: 8 }}>
                    <select className="ak-select" value={editExecMode} onChange={(e) => setEditExecMode(e.target.value as 'research' | 'task')}>
                      <option value="research">调研/Spec 模式</option>
                      <option value="task">执行任务模式</option>
                    </select>
                    <select className="ak-select" value={editType} onChange={(e) => setEditType(e.target.value)}>
                      {effectiveTypes.map((ct) => (
                        <option key={ct.key} value={ct.key}>
                          {ct.label}
                        </option>
                      ))}
                      {!effectiveTypes.some((ct) => ct.key === editType) && (
                        <option value={editType}>{editType}</option>
                      )}
                    </select>
                    <select className="ak-select" value={editPriority} onChange={(e) => setEditPriority(e.target.value)}>
                      <option value="">不指定优先级</option>
                      <option value="low">LOW</option>
                      <option value="medium">MED</option>
                      <option value="high">HIGH</option>
                      <option value="critical">CRIT</option>
                    </select>
                    <input className="ak-input" value={editTags} onChange={(e) => setEditTags(e.target.value)} placeholder="标签，逗号分隔" />
                  </div>
                  {activeAgents.length > 0 && (
                    <div>
                      <span className="ak-field-label">定向候选池（留空 = 不限个体）</span>
                      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
                        {activeAgents.map((a) => {
                          const sel = editPool.includes(a.id);
                          const aTags = a.agent_tags && a.agent_tags.length > 0 ? a.agent_tags : [a.runtime_env];
                          return (
                            <button
                              key={a.id}
                              type="button"
                              className="ak-chip"
                              style={{ height: 26, fontSize: 12 }}
                              data-state={sel ? 'selected' : 'unselected'}
                              onClick={() =>
                                setEditPool((prev) => (sel ? prev.filter((x) => x !== a.id) : [...prev, a.id]))
                              }
                            >
                              {a.name} [{aTags.join(', ')}]
                            </button>
                          );
                        })}
                      </div>
                    </div>
                  )}
                  <MarkdownEditor value={editContent} onChange={setEditContent} minHeight={200} onNotify={onNotify} />
                  <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
                    <button type="button" className="ak-btn ak-btn-compact" onClick={() => setEditingCard(false)}>
                      取消
                    </button>
                    <button type="button" className="ak-btn ak-btn-compact-confirm" onClick={() => void handleSaveCardEdit()}>
                      保存
                    </button>
                  </div>
                </div>
              ) : (
                <>
                  {card.tags.length > 0 && (
                    <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginBottom: 12 }}>
                      {card.tags.map((t) => {
                        const pt = policyTags.find((p) => p.tag === t.toLowerCase());
                        const cls = pt
                          ? pt.tone === 'danger'
                            ? 'ak-badge-red'
                            : `ak-badge-${pt.tone}`
                          : 'ak-badge-blue';
                        return (
                          <span key={t} className={`ak-badge ${cls}`} title={pt?.directive || `#${t}`}>
                            {pt ? pt.label : `#${t}`}
                          </span>
                        );
                      })}
                    </div>
                  )}
                  {policyTags.some((pt) => card.tags.map((t) => t.toLowerCase()).includes(pt.tag)) && (
                    <div className="ak-panel-deep" style={{ marginBottom: 12, padding: '8px 12px', fontSize: 12 }}>
                      <div className="t-caption" style={{ marginBottom: 4 }}>
                        生效的路由规则与自动注入指令：
                      </div>
                      {policyTags
                        .filter((pt) => card.tags.map((t) => t.toLowerCase()).includes(pt.tag))
                        .map((pt) => (
                          <div key={pt.tag} style={{ color: 'var(--ak-ink-light-2)', marginTop: 4 }}>
                            • <strong>{pt.label}</strong>
                            {pt.require_agent_tags?.length > 0 && ` [需具备: ${pt.require_agent_tags.join(', ')}]`}
                            {pt.exclude_agent_tags?.length > 0 && ` [排除: ${pt.exclude_agent_tags.join(', ')}]`}
                            {pt.directive ? ` — ${pt.directive}` : ''}
                          </div>
                        ))}
                    </div>
                  )}
                  {card.include_owner_context && (
                    <div
                      className="ak-panel-deep"
                      style={{
                        marginBottom: 12,
                        padding: '8px 12px',
                        fontSize: 12,
                        borderLeft: '3px solid var(--ak-primary)',
                      }}
                    >
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
                        <span className="t-caption" style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}>
                          <UserCheck size={12} color="var(--ak-primary)" />
                          {ownerContextProfile.trim()
                            ? '本卡片已开启「个人基础上下文」自动注入（仅认领本卡的 Agent 可见）'
                            : '本卡片已开启「个人基础上下文」，但「设置」中尚未填写内容'}
                        </span>
                        {ownerContextProfile.trim() && (
                          <button
                            type="button"
                            className="ak-btn ak-btn-black"
                            style={{ height: 22, fontSize: 11, padding: '0 8px' }}
                            onClick={() => setShowOwnerCtxPreview((v) => !v)}
                          >
                            {showOwnerCtxPreview ? '收起预览' : '预览注入内容'}
                          </button>
                        )}
                      </div>
                      {showOwnerCtxPreview && ownerContextProfile.trim() && (
                        <pre
                          className="t-mono"
                          style={{
                            margin: '8px 0 0',
                            padding: 8,
                            background: 'var(--ak-surface-3)',
                            borderRadius: 4,
                            whiteSpace: 'pre-wrap',
                            wordBreak: 'break-word',
                            fontSize: 11.5,
                            color: 'var(--ak-ink-light-2)',
                          }}
                        >
                          {ownerContextProfile}
                        </pre>
                      )}
                    </div>
                  )}
                  <MarkdownRenderer content={currentRev?.content || ''} />
                  {currentRev && currentRev.attachments.length > 0 && (
                    <div style={{ marginTop: 12, display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                      {currentRev.attachments.map((a) => (
                        <a key={a.asset_id} href={a.url} download={a.filename} className="ak-badge ak-badge-blue">
                          <Download size={11} /> {a.filename}
                        </a>
                      ))}
                    </div>
                  )}
                </>
              )}
            </div>
            ) : (
              <div
                className="no-print"
                style={{
                  padding: '10px 18px',
                  display: 'flex',
                  justifyContent: 'space-between',
                  alignItems: 'center',
                  gap: 12,
                  cursor: 'pointer',
                  fontSize: 13,
                  color: 'var(--ak-ink-light-2)',
                }}
                onClick={() => setCollapsedOriginal(false)}
              >
                <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', flex: 1, minWidth: 0 }}>
                  {(currentRev?.content || '').replace(/\s+/g, ' ').trim().slice(0, 120) || '（无正文）'}
                </span>
                <span className="t-caption" style={{ flexShrink: 0, color: 'var(--ak-currency-blue)' }}>
                  点击展开需求正文
                </span>
              </div>
            )}
          </div>

          {/* Replies & Comparison */}
          <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
            <div className="ak-panel no-print" style={{ padding: '10px 16px', display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 10 }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                <MessageSquare size={15} color="var(--ak-primary)" />
                <span className="t-label">Agent 回复 ({card.replies.length})</span>
              </div>
              {card.replies.length > 0 && (
                <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', alignItems: 'center' }}>
                  {(() => {
                    const visibleIds = compareMode
                      ? [primaryReply?.id, secondaryReply?.id].filter((id): id is string => Boolean(id))
                      : primaryReply
                        ? [primaryReply.id]
                        : [];
                    const allCollapsed = visibleIds.length > 0 && visibleIds.every((id) => collapsedReplies[id]);
                    return (
                      <button
                        type="button"
                        className="ak-chip"
                        data-state={allCollapsed ? 'selected' : 'unselected'}
                        title={allCollapsed ? '展开所有回复正文' : '一键折叠所有回复正文'}
                        onClick={() => {
                          const nextState: Record<string, boolean> = { ...collapsedReplies };
                          for (const r of card.replies) {
                            nextState[r.id] = !allCollapsed;
                          }
                          setCollapsedReplies(nextState);
                        }}
                      >
                        {allCollapsed ? <ChevronDown size={13} /> : <ChevronUp size={13} />}
                        {!isIcon && (allCollapsed ? '展开回复' : '折叠回复')}
                      </button>
                    );
                  })()}
                  {card.replies.length >= 2 && (
                    <>
                      <button
                        type="button"
                        className="ak-chip"
                        data-state={!compareMode ? 'selected' : 'unselected'}
                        title="单栏阅读"
                        onClick={() => setCompareMode(false)}
                      >
                        <Eye size={13} /> {!isIcon && '单栏'}
                      </button>
                      <button
                        type="button"
                        className="ak-chip"
                        data-state={compareMode ? 'selected' : 'unselected'}
                        title="双栏并排对比"
                        onClick={() => setCompareMode(true)}
                      >
                        <Columns2 size={13} /> {!isIcon && '双栏对比'}
                      </button>
                    </>
                  )}
                </div>
              )}
            </div>

            {card.replies.length === 0 ? (
              <div className="ak-panel-deep" style={{ padding: 24, textAlign: 'center' }}>
                <div className="t-label">暂无 Agent 回复</div>
                <div className="t-caption" style={{ marginTop: 6 }}>
                  {card.auto_research_paused_hint
                    ? '自动研究已关闭，可点击上方重开自动研究或发起人工评审。'
                    : '工作项已就绪，等待 Agent 自主认领研究。'}
                </div>
              </div>
            ) : compareMode && card.replies.length >= 2 ? (
              <>
                <div className="ak-split-2 no-print">
                  <select
                    className="ak-select"
                    value={primaryReply?.id || ''}
                    onChange={(e) => setPrimaryReplyId(e.target.value)}
                  >
                    {card.replies.map((r) => (
                      <option key={r.id} value={r.id}>
                        左: [R{r.round_num}] {r.agent_name} — {r.title || REPLY_KIND_LABELS[r.kind]}
                      </option>
                    ))}
                  </select>
                  <select
                    className="ak-select"
                    value={secondaryReply?.id || ''}
                    onChange={(e) => setSecondaryReplyId(e.target.value)}
                  >
                    {card.replies.map((r) => (
                      <option key={r.id} value={r.id}>
                        右: [R{r.round_num}] {r.agent_name} — {r.title || REPLY_KIND_LABELS[r.kind]}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="ak-split-2">
                  {primaryReply && renderReplyPanel(primaryReply, true)}
                  {secondaryReply && renderReplyPanel(secondaryReply, true)}
                </div>
              </>
            ) : (
              <>
                {card.replies.length > 1 && (
                  <div className="no-print" style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                    {card.replies.map((r) => (
                      <button
                        key={r.id}
                        type="button"
                        className="ak-chip"
                        data-state={primaryReply?.id === r.id ? 'selected' : 'unselected'}
                        onClick={() => setPrimaryReplyId(r.id)}
                      >
                        R{r.round_num} · {r.agent_name} ({REPLY_KIND_LABELS[r.kind]})
                        {card.adopted_reply_id === r.id ? ' ✓' : ''}
                      </button>
                    ))}
                  </div>
                )}
                {primaryReply && renderReplyPanel(primaryReply)}
              </>
            )}
          </div>
        </div>

        {/* Right Sidebar */}
        <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }} className="no-print">
          {/* Rounds & Work Items */}
          <div className="ak-panel" style={{ padding: 14 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 10 }}>
              <span className="t-label" style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                <Bot size={14} color="var(--ak-primary)" /> 轮次与工作项
              </span>
              {activeRound && (
                <button
                  type="button"
                  className="ak-btn ak-btn-compact-danger"
                  title="提前结束当前轮次"
                  onClick={() =>
                    void withPreemptionGuard(
                      '提前结束轮次',
                      '将取消本轮剩余未完成工作项并进入待审核。',
                      async (confirm) => {
                        await api.closeRound(activeRound.id, confirm);
                        onNotify('已结束轮次', 'normal');
                        await loadAll();
                      },
                    )
                  }
                >
                  结束轮次
                </button>
              )}
            </div>

            {activeRound && !activeRound.is_auto && activeAgents.length > 0 && (
              <div style={{ display: 'flex', gap: 6, marginBottom: 10 }}>
                <select
                  className="ak-select"
                  style={{ height: 30, fontSize: 12 }}
                  value={appendAgentId}
                  onChange={(e) => setAppendAgentId(e.target.value)}
                >
                  <option value="">追加 Agent...</option>
                  {activeAgents.map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.name}
                    </option>
                  ))}
                </select>
                <button
                  type="button"
                  className="ak-btn ak-btn-compact-primary"
                  disabled={!appendAgentId}
                  onClick={async () => {
                    await api.appendWorkItem(activeRound.id, appendAgentId);
                    setAppendAgentId('');
                    onNotify('已追加工作项', 'gold');
                    await loadAll();
                  }}
                >
                  <Plus size={13} />
                </button>
              </div>
            )}

            <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              {card.rounds.length === 0 ? (
                <div className="t-caption">暂无轮次</div>
              ) : (
                card.rounds.map((rd) => (
                  <div key={rd.id} className="ak-panel-deep" style={{ padding: 10 }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
                      <div style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
                        <span className="ak-badge ak-badge-blue">R{rd.round_num}</span>
                        <span style={{ fontSize: 13, fontWeight: 700 }}>
                          {REVIEW_MODE_LABELS[rd.mode]?.zh || rd.mode}
                        </span>
                      </div>
                      <span className={`ak-badge ${rd.status === 'active' ? 'ak-badge-gold' : ''}`}>
                        {rd.status.toUpperCase()}
                      </span>
                    </div>

                    {rd.instructions && (
                      <div style={{ fontSize: 12, color: 'var(--ak-ink-light-1)', marginBottom: 6 }}>
                        指令: {rd.instructions}
                      </div>
                    )}

                    <div style={{ display: 'flex', flexDirection: 'column', gap: 5 }}>
                      {rd.work_items.map((w) => (
                        <div
                          key={w.id}
                          style={{
                            background: 'var(--ak-surface-3)',
                            border: '1px solid var(--ak-surface-4)',
                            padding: '6px 8px',
                            fontSize: 12,
                            display: 'flex',
                            justifyContent: 'space-between',
                            alignItems: 'center',
                            gap: 6,
                          }}
                        >
                          <div>
                            <span style={{ fontWeight: 600 }}>
                              {w.kind === 'assigned' ? w.assigned_agent_name || w.assigned_agent_id : '自由认领'}
                            </span>
                            {w.claimed_agent_name && (
                              <span style={{ color: 'var(--ak-currency-blue)', marginLeft: 6 }}>
                                [{w.claimed_agent_name}]
                              </span>
                            )}
                            <div className="t-caption">
                              {w.logical_state}
                              {w.lease_expires_at && w.status === 'claimed'
                                ? ` · ${formatRemainingMinutes(w.lease_expires_at)}`
                                : ''}
                            </div>
                          </div>

                          {(w.status === 'available' || w.status === 'claimed') && (
                            <div style={{ display: 'flex', gap: 4 }}>
                              {w.status === 'claimed' && (
                                <button
                                  type="button"
                                  className="ak-btn ak-btn-black"
                                  style={{ height: 24, fontSize: 11 }}
                                  onClick={async () => {
                                    await api.forceReleaseWorkItem(w.id);
                                    onNotify('已强制释放（旧租约硬失效）', 'normal');
                                    await loadAll();
                                  }}
                                >
                                  强释
                                </button>
                              )}
                              <button
                                type="button"
                                className="ak-btn ak-btn-compact-danger"
                                style={{ height: 24, fontSize: 11 }}
                                onClick={async () => {
                                  await api.cancelWorkItem(w.id);
                                  onNotify('已取消工作项', 'normal');
                                  await loadAll();
                                }}
                              >
                                取消
                              </button>
                            </div>
                          )}
                        </div>
                      ))}
                    </div>
                  </div>
                ))
              )}
            </div>
          </div>

          {/* Owner Notes */}
          <div className="ak-panel" style={{ padding: 14 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 10 }}>
              <span className="t-label" style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                <StickyNote size={14} color="var(--ak-primary)" /> 笔记与补充
              </span>
              <button
                type="button"
                className="ak-btn ak-btn-compact-primary"
                title="新增笔记"
                onClick={() => setShowNoteForm((v) => !v)}
              >
                <Plus size={13} /> {!isIcon && '新增'}
              </button>
            </div>

            {showNoteForm && (
              <div className="ak-panel-deep" style={{ marginBottom: 10, display: 'flex', flexDirection: 'column', gap: 8 }}>
                <div style={{ display: 'flex', gap: 6 }}>
                  <button
                    type="button"
                    className="ak-chip"
                    data-state={noteVis === 'private_forever' ? 'selected' : 'unselected'}
                    onClick={() => setNoteVis('private_forever')}
                  >
                    <Lock size={12} /> 永久私有
                  </button>
                  <button
                    type="button"
                    className="ak-chip"
                    data-state={noteVis === 'grantable' ? 'selected' : 'unselected'}
                    onClick={() => setNoteVis('grantable')}
                  >
                    <Unlock size={12} /> 可授权
                  </button>
                </div>
                <input
                  className="ak-input"
                  value={noteTitle}
                  onChange={(e) => setNoteTitle(e.target.value)}
                  placeholder="标题（可选）"
                />
                <textarea
                  className="ak-textarea"
                  style={{ minHeight: 80 }}
                  value={noteContent}
                  onChange={(e) => setNoteContent(e.target.value)}
                  placeholder={noteVis === 'private_forever' ? '仅本人可见，不可对外授权...' : '可在评审或授权中开放给指定 Agent...'}
                />
                <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 6 }}>
                  <button type="button" className="ak-btn ak-btn-compact" onClick={() => setShowNoteForm(false)}>
                    取消
                  </button>
                  <button type="button" className="ak-btn ak-btn-compact-confirm" onClick={() => void handleAddNote()}>
                    保存
                  </button>
                </div>
              </div>
            )}

            <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              {card.owner_notes.filter((n) => n.is_latest).length === 0 ? (
                <div className="t-caption">暂无笔记</div>
              ) : (
                card.owner_notes
                  .filter((n) => n.is_latest)
                  .map((n) => (
                    <div
                      key={n.id}
                      className="ak-panel-deep"
                      style={{
                        padding: 10,
                        borderLeft: `3px solid ${n.visibility === 'private_forever' ? 'var(--ak-danger-red)' : 'var(--ak-primary)'}`,
                      }}
                    >
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 4 }}>
                        <span style={{ fontSize: 13, fontWeight: 700 }}>{n.title || '笔记'}</span>
                        <span className={`ak-badge ${n.visibility === 'private_forever' ? 'ak-badge-red' : 'ak-badge-blue'}`}>
                          {n.visibility === 'private_forever' ? '私有' : '可授权'} v{n.version_num}
                        </span>
                      </div>
                      <div style={{ fontSize: 13, whiteSpace: 'pre-wrap', color: 'var(--ak-ink-light-2)' }}>
                        {n.content}
                      </div>
                    </div>
                  ))
              )}
            </div>
          </div>

          {/* Context Grants */}
          <div className="ak-panel" style={{ padding: 14 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 10 }}>
              <span className="t-label" style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                <KeyRound size={14} color="var(--ak-primary)" /> 权限管理
              </span>
              <span className="t-caption">有效 {card.grants.filter((g) => !g.revoked_at).length}</span>
            </div>

            {card.grants.length === 0 ? (
              <div className="t-caption">默认盲审隔离中</div>
            ) : (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                {card.grants.slice(0, 12).map((g) => (
                  <div
                    key={g.id}
                    className="ak-panel-deep"
                    style={{
                      padding: '8px 10px',
                      display: 'flex',
                      justifyContent: 'space-between',
                      alignItems: 'center',
                      gap: 8,
                      opacity: g.revoked_at ? 0.5 : 1,
                    }}
                  >
                    <div style={{ fontSize: 12 }}>
                      <strong>{g.agent_name}</strong> · {g.target_type}
                    </div>
                    {g.revoked_at ? (
                      <span className="ak-badge">已撤销</span>
                    ) : (
                      <button
                        type="button"
                        className="ak-btn ak-btn-compact-danger"
                        style={{ height: 24, fontSize: 11 }}
                        title="撤销此授权"
                        onClick={async () => {
                          const res = await api.revokeGrant(g.id);
                          onNotify(
                            res.cancelled_work_item_ids.length > 0
                              ? `已撤销权限并取消 ${res.cancelled_work_item_ids.length} 个工作项`
                              : '已撤销权限',
                            'normal',
                          );
                          await loadAll();
                        }}
                      >
                        <ShieldAlert size={11} /> {!isIcon && '撤销'}
                      </button>
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      </div>

      {/* Manual Review Modal */}
      {showReviewModal && (
        <div className="ak-modal-backdrop" onClick={() => setShowReviewModal(false)}>
          <div className="ak-dialog" onClick={(e) => e.stopPropagation()}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 14 }}>
              <h3 style={{ margin: 0, fontSize: 18 }}>发起人工评审 / 竞稿 / 综合</h3>
              <button type="button" className="ak-btn ak-btn-black" onClick={() => setShowReviewModal(false)}>
                <X size={15} />
              </button>
            </div>

            <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
              <div>
                <span className="ak-field-label">评审模式</span>
                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8 }}>
                  {(['blind_research', 'competition', 'review', 'synthesis'] as const).map((m) => (
                    <button
                      key={m}
                      type="button"
                      className="ak-panel-deep"
                      style={{
                        textAlign: 'left',
                        cursor: 'pointer',
                        borderColor: revMode === m ? 'var(--ak-primary)' : 'var(--ak-surface-4)',
                        background: revMode === m ? 'var(--ak-surface-3)' : 'var(--ak-panel-deep)',
                        color: 'var(--ak-ink)',
                      }}
                      onClick={() => setRevMode(m)}
                    >
                      <div style={{ fontWeight: 700, fontSize: 14 }}>{REVIEW_MODE_LABELS[m].zh}</div>
                      <div className="t-caption" style={{ marginTop: 2 }}>
                        {REVIEW_MODE_LABELS[m].desc}
                      </div>
                    </button>
                  ))}
                </div>
              </div>

              <div>
                <span className="ak-field-label">参与 Agent</span>
                {activeAgents.length === 0 ? (
                  <div className="t-caption">暂无可用 Agent，请先在 Agents 页面添加。</div>
                ) : (
                  <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
                    {activeAgents.map((a) => {
                      const sel = revParticipants.includes(a.id);
                      return (
                        <button
                          key={a.id}
                          type="button"
                          className="ak-chip"
                          data-state={sel ? 'selected' : 'unselected'}
                          onClick={() =>
                            setRevParticipants((prev) =>
                              sel ? prev.filter((x) => x !== a.id) : [...prev, a.id],
                            )
                          }
                        >
                          {a.name}
                        </button>
                      );
                    })}
                  </div>
                )}
              </div>

              {revMode !== 'blind_research' && card.replies.length > 0 && (
                <div>
                  <span className="ak-field-label">开放的历史回复</span>
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                    {card.replies.map((r) => (
                      <label key={r.id} style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 13 }}>
                        <input
                          type="checkbox"
                          checked={revSharedReplies.includes(r.id)}
                          onChange={() =>
                            setRevSharedReplies((prev) =>
                              prev.includes(r.id) ? prev.filter((x) => x !== r.id) : [...prev, r.id],
                            )
                          }
                        />
                        <span>
                          [R{r.round_num}] {r.agent_name} — {r.title || REPLY_KIND_LABELS[r.kind]}
                        </span>
                      </label>
                    ))}
                  </div>
                </div>
              )}

              {grantableNotes.length > 0 && (
                <div>
                  <span className="ak-field-label">开放的可授权笔记</span>
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                    {grantableNotes.map((n) => (
                      <label key={n.id} style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 13 }}>
                        <input
                          type="checkbox"
                          checked={revSharedNotes.includes(n.id)}
                          onChange={() =>
                            setRevSharedNotes((prev) =>
                              prev.includes(n.id) ? prev.filter((x) => x !== n.id) : [...prev, n.id],
                            )
                          }
                        />
                        <span>
                          {n.title || '补充意见'} (v{n.version_num})
                        </span>
                      </label>
                    ))}
                  </div>
                </div>
              )}

              <div>
                <span className="ak-field-label">补充指令</span>
                <textarea
                  className="ak-textarea"
                  style={{ minHeight: 80 }}
                  value={revInstructions}
                  onChange={(e) => setRevInstructions(e.target.value)}
                  placeholder="本轮研究重点或评审要求..."
                />
              </div>

              <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 10 }}>
                <button type="button" className="ak-btn ak-btn-secondary" onClick={() => setShowReviewModal(false)}>
                  取消
                </button>
                <button type="button" className="ak-btn ak-btn-confirm" onClick={() => void handleLaunchManualRound()}>
                  发起轮次
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Batch Grant Modal */}
      {showGrantModal && (
        <div className="ak-modal-backdrop" onClick={() => setShowGrantModal(false)}>
          <div className="ak-dialog" onClick={(e) => e.stopPropagation()}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 14 }}>
              <h3 style={{ margin: 0, fontSize: 18 }}>开放只读上下文（不创建任务）</h3>
              <button type="button" className="ak-btn ak-btn-black" onClick={() => setShowGrantModal(false)}>
                <X size={15} />
              </button>
            </div>

            <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
              <div>
                <span className="ak-field-label">目标 Agent</span>
                <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
                  {agents.map((a) => {
                    const sel = grantAgents.includes(a.id);
                    return (
                      <button
                        key={a.id}
                        type="button"
                        className="ak-chip"
                        data-state={sel ? 'selected' : 'unselected'}
                        onClick={() =>
                          setGrantAgents((prev) =>
                            sel ? prev.filter((x) => x !== a.id) : [...prev, a.id],
                          )
                        }
                      >
                        {a.name}
                      </button>
                    );
                  })}
                </div>
              </div>

              {card.replies.length > 0 && (
                <div>
                  <span className="ak-field-label">历史回复</span>
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                    {card.replies.map((r) => (
                      <label key={r.id} style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 13 }}>
                        <input
                          type="checkbox"
                          checked={grantReplies.includes(r.id)}
                          onChange={() =>
                            setGrantReplies((prev) =>
                              prev.includes(r.id) ? prev.filter((x) => x !== r.id) : [...prev, r.id],
                            )
                          }
                        />
                        <span>
                          [R{r.round_num}] {r.agent_name} — {r.title || REPLY_KIND_LABELS[r.kind]}
                        </span>
                      </label>
                    ))}
                  </div>
                </div>
              )}

              {grantableNotes.length > 0 && (
                <div>
                  <span className="ak-field-label">可授权笔记</span>
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                    {grantableNotes.map((n) => (
                      <label key={n.id} style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 13 }}>
                        <input
                          type="checkbox"
                          checked={grantNotes.includes(n.id)}
                          onChange={() =>
                            setGrantNotes((prev) =>
                              prev.includes(n.id) ? prev.filter((x) => x !== n.id) : [...prev, n.id],
                            )
                          }
                        />
                        <span>
                          {n.title || '补充意见'} (v{n.version_num})
                        </span>
                      </label>
                    ))}
                  </div>
                </div>
              )}

              <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 10 }}>
                <button type="button" className="ak-btn ak-btn-secondary" onClick={() => setShowGrantModal(false)}>
                  取消
                </button>
                <button type="button" className="ak-btn ak-btn-primary" onClick={() => void handleBatchGrant()}>
                  授予只读权限
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {exportState.open && (
        <ExportModal
          card={card}
          defaultPrefs={exportPrefs}
          initialReplyId={exportState.replyId}
          onClose={() => setExportState({ open: false })}
          onNotify={onNotify}
        />
      )}

      <PreemptionDialog prompt={preemptPrompt} onCancel={() => setPreemptPrompt(null)} />
    </div>
  );
};
