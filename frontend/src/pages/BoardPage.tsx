/** Board Page (§5.2–5.4, §16.1, §16.4, E1): 5+1 dynamic swimlanes with Icon/Text display mode support. */

import React, { useEffect, useState } from 'react';
import {
  Archive,
  CheckCircle2,
  CheckSquare,
  Clock,
  Inbox as InboxIcon,
  Lock,
  MessageSquare,
  Microscope,
  Paperclip,
  PauseCircle,
  RefreshCw,
  Scale,
  Search,
  UserCheck,
  Users,
  Wrench,
} from 'lucide-react';
import { api, ApiError, type CardSummary, type CardTypeConfig, type PolicyTagConfig } from '../lib/api';
import {
  DEFAULT_CARD_TYPES,
  formatRemainingMinutes,
  PRIORITY_META,
  resolveCardTypeLabel,
  SWIMLANES,
} from '../lib/format';
import type { UiMode } from '../lib/prefs';
import { PreemptionDialog, type PreemptionPromptState } from '../components/PreemptionDialog';

const LANE_ICONS: Record<string, React.ReactNode> = {
  pending: <InboxIcon size={15} />,
  researching: <Microscope size={15} />,
  waiting_second_opinion: <Users size={15} />,
  reviewing: <Scale size={15} />,
  resolved_pending_review: <CheckSquare size={15} />,
  archived: <Archive size={15} />,
};

export const BoardPage: React.FC<{
  uiMode: UiMode;
  policyTags?: PolicyTagConfig[];
  cardTypes?: CardTypeConfig[];
  onOpenCard: (cardId: string) => void;
  onNotify: (msg: string, tone?: 'normal' | 'gold' | 'danger') => void;
}> = ({ uiMode, policyTags = [], cardTypes, onOpenCard, onNotify }) => {
  const [cards, setCards] = useState<CardSummary[]>([]);
  const [knownTags, setKnownTags] = useState<string[]>([]);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState('');
  const [typeFilter, setTypeFilter] = useState('');
  const [execFilter, setExecFilter] = useState<'' | 'research' | 'task'>('');
  const [ctxOnlyFilter, setCtxOnlyFilter] = useState(false);
  const [tagFilter, setTagFilter] = useState('');
  const [showArchived, setShowArchived] = useState(false);
  const [dragCardId, setDragCardId] = useState<string | null>(null);
  const [preemptPrompt, setPreemptPrompt] = useState<PreemptionPromptState | null>(null);

  const isIcon = uiMode === 'icon';
  const effectiveTypes = cardTypes && cardTypes.length > 0 ? cardTypes : DEFAULT_CARD_TYPES;

  const loadCards = async () => {
    setLoading(true);
    try {
      const res = await api.listCards({
        search: search.trim() || undefined,
        card_type: typeFilter || undefined,
        execution_mode: execFilter || undefined,
        include_owner_context: ctxOnlyFilter ? true : undefined,
        tag: tagFilter.trim() || undefined,
        include_archived: true,
      });
      setCards(res.cards);
      const discovered = Array.from(
        new Set(res.cards.flatMap((c) => c.tags.map((t) => t.trim().toLowerCase())).filter(Boolean)),
      );
      if (discovered.length > 0) {
        setKnownTags((prev) => Array.from(new Set([...prev, ...discovered])));
      }
    } catch (e) {
      onNotify(e instanceof Error ? e.message : '加载看板失败', 'danger');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadCards();
  }, [typeFilter, execFilter, ctxOnlyFilter, tagFilter]);

  useEffect(() => {
    const timer = setInterval(() => {
      void loadCards();
    }, 30000);
    return () => clearInterval(timer);
  }, [search, typeFilter, execFilter, ctxOnlyFilter, tagFilter]);

  const handleDropOnLane = async (targetLane: string) => {
    if (!dragCardId) return;
    const card = cards.find((c) => c.id === dragCardId);
    setDragCardId(null);
    if (!card || card.swimlane === targetLane) return;

    if (targetLane === 'archived') {
      const doArchive = async (confirm: boolean) => {
        try {
          await api.archiveCard(card.id, confirm);
          setPreemptPrompt(null);
          onNotify('卡片已归档', 'gold');
          void loadCards();
        } catch (err) {
          if (err instanceof ApiError && err.code === 'PREEMPTION_CONFIRMATION_REQUIRED') {
            setPreemptPrompt({
              title: `归档「${card.title || card.id}」`,
              description: '归档将终止当前活动轮次并取消未完成工作项。',
              activeLeases: (err.details.active_leases as CardSummary['badges']['active_researchers']) || [],
              incompleteCount: Number(err.details.incomplete_work_item_count || 0),
              onConfirm: () => doArchive(true),
            });
          } else {
            onNotify(err instanceof Error ? err.message : '归档失败', 'danger');
          }
        }
      };
      await doArchive(false);
      return;
    }

    if (card.archived && targetLane !== 'archived') {
      try {
        await api.unarchiveCard(card.id);
        onNotify('已取消归档', 'gold');
        void loadCards();
      } catch (err) {
        onNotify(err instanceof Error ? err.message : '取消归档失败', 'danger');
      }
      return;
    }

    if (targetLane === 'pending' && card.swimlane === 'resolved_pending_review') {
      const doReopen = async (confirm: boolean) => {
        try {
          await api.reopenAutoResearch(card.id, confirm);
          setPreemptPrompt(null);
          onNotify('已重新开启自动研究', 'gold');
          void loadCards();
        } catch (err) {
          if (err instanceof ApiError && err.code === 'PREEMPTION_CONFIRMATION_REQUIRED') {
            setPreemptPrompt({
              title: '重新开启自动研究',
              description: '将替换当前活动轮次。',
              activeLeases: (err.details.active_leases as CardSummary['badges']['active_researchers']) || [],
              incompleteCount: Number(err.details.incomplete_work_item_count || 0),
              onConfirm: () => doReopen(true),
            });
          } else {
            onNotify(err instanceof Error ? err.message : '操作失败', 'danger');
          }
        }
      };
      await doReopen(false);
      return;
    }

    onNotify('泳道由轮次与租约状态动态计算，请在卡片详情中操作', 'normal');
  };

  const visibleLanes = showArchived ? SWIMLANES : SWIMLANES.filter((l) => l.id !== 'archived');
  const archivedCount = cards.filter((c) => c.swimlane === 'archived').length;
  const policyTagSet = new Set(policyTags.map((p) => p.tag.toLowerCase()));
  const extraBoardTags = knownTags.filter((t) => !policyTagSet.has(t)).slice(0, 12);
  const hasAnyFilter = Boolean(search.trim() || typeFilter || execFilter || ctxOnlyFilter || tagFilter.trim());

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
      {/* Filter Control Strip */}
      <div className="ak-panel" style={{ padding: '10px 14px', display: 'flex', flexDirection: 'column', gap: 10 }}>
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, alignItems: 'center' }}>
          <div style={{ position: 'relative', flex: '1 1 220px', maxWidth: 360 }}>
            <input
              className="ak-input"
              style={{ paddingLeft: 32 }}
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') void loadCards();
              }}
              placeholder="搜索标题、内容、回复、标签..."
            />
            <Search
              size={14}
              style={{ position: 'absolute', left: 10, top: 11, color: 'var(--ak-ink-disabled)', pointerEvents: 'none' }}
            />
          </div>

          <select
            className="ak-select"
            style={{ width: 126 }}
            value={typeFilter}
            onChange={(e) => setTypeFilter(e.target.value)}
          >
            <option value="">全部分类</option>
            {effectiveTypes.map((ct) => (
              <option key={ct.key} value={ct.key}>
                {ct.label}
              </option>
            ))}
          </select>

          <input
            className="ak-input"
            style={{ width: 140 }}
            value={tagFilter}
            onChange={(e) => setTagFilter(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter') void loadCards();
            }}
            placeholder="#标签筛选"
          />

          <button
            type="button"
            className="ak-btn ak-btn-compact-primary"
            title="刷新看板"
            onClick={() => void loadCards()}
          >
            <RefreshCw size={13} />
            {!isIcon && '刷新'}
          </button>

          {hasAnyFilter && (
            <button
              type="button"
              className="ak-btn ak-btn-black"
              style={{ height: 30, fontSize: 12 }}
              onClick={() => {
                setSearch('');
                setTypeFilter('');
                setExecFilter('');
                setCtxOnlyFilter(false);
                setTagFilter('');
              }}
            >
              重置筛选
            </button>
          )}

          <span style={{ flex: 1 }} />

          <button
            type="button"
            className="ak-chip"
            data-state={showArchived ? 'selected' : 'unselected'}
            title="显示或隐藏已归档卡片"
            onClick={() => setShowArchived((v) => !v)}
          >
            <Archive size={13} />
            {!isIcon && '已归档'} ({archivedCount})
          </button>
        </div>

        {/* Dynamic Quick-Filter Chips */}
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, alignItems: 'center' }}>
          <button
            type="button"
            className="ak-chip"
            style={{ height: 24, fontSize: 11.5 }}
            data-state={execFilter === 'research' ? 'selected' : 'unselected'}
            onClick={() => setExecFilter((v) => (v === 'research' ? '' : 'research'))}
          >
            调研/Spec
          </button>
          <button
            type="button"
            className="ak-chip"
            style={{ height: 24, fontSize: 11.5 }}
            data-state={execFilter === 'task' ? 'selected' : 'unselected'}
            onClick={() => setExecFilter((v) => (v === 'task' ? '' : 'task'))}
          >
            <Wrench size={11} /> 执行任务
          </button>
          <button
            type="button"
            className="ak-chip"
            style={{ height: 24, fontSize: 11.5 }}
            data-state={ctxOnlyFilter ? 'on' : 'off'}
            onClick={() => setCtxOnlyFilter((v) => !v)}
          >
            <UserCheck size={11} /> 带个人上下文
          </button>

          {policyTags.map((pt) => {
            const active = tagFilter.toLowerCase() === pt.tag.toLowerCase();
            return (
              <button
                key={pt.tag}
                type="button"
                className="ak-chip"
                style={{ height: 24, fontSize: 11.5 }}
                data-state={active ? 'selected' : 'unselected'}
                title={pt.description || pt.directive || `#${pt.tag}`}
                onClick={() => setTagFilter((cur) => (cur.toLowerCase() === pt.tag.toLowerCase() ? '' : pt.tag))}
              >
                {pt.label}
              </button>
            );
          })}

          {extraBoardTags.map((t) => {
            const active = tagFilter.toLowerCase() === t;
            return (
              <button
                key={t}
                type="button"
                className="ak-chip"
                style={{ height: 24, fontSize: 11.5 }}
                data-state={active ? 'selected' : 'unselected'}
                onClick={() => setTagFilter((cur) => (cur.toLowerCase() === t ? '' : t))}
              >
                #{t}
              </button>
            );
          })}
        </div>
      </div>

      {/* Dynamic Swimlane Columns */}
      <div className="ak-board-grid">
        {visibleLanes.map((lane) => {
          const laneCards = cards.filter((c) => c.swimlane === lane.id);
          return (
            <div
              key={lane.id}
              className="ak-lane"
              onDragOver={(e) => e.preventDefault()}
              onDrop={() => void handleDropOnLane(lane.id)}
            >
              <div className="ak-lane-header">
                <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                  <div className="ak-lane-accent" style={{ background: lane.tierColor }} />
                  <span style={{ color: lane.tierColor, display: 'inline-flex' }}>
                    {LANE_ICONS[lane.id]}
                  </span>
                  <div>
                    <div style={{ fontSize: 14, fontWeight: 700, lineHeight: 1.2 }}>{lane.label}</div>
                    {!isIcon && <div className="t-caption">{lane.en}</div>}
                  </div>
                </div>
                <span className="ak-currency-chip" style={{ height: 24, fontSize: 13 }}>
                  {laneCards.length}
                </span>
              </div>

              <div className="ak-lane-body">
                {loading && laneCards.length === 0 ? (
                  <div className="t-caption" style={{ padding: 12 }}>
                    LOADING...
                  </div>
                ) : laneCards.length === 0 ? (
                  <div className="t-caption" style={{ padding: '12px 4px' }}>
                    {lane.hint}
                  </div>
                ) : (
                  laneCards.map((card) => {
                    const pri = card.priority ? PRIORITY_META[card.priority] : null;
                    return (
                      <div
                        key={card.id}
                        className="ak-card-tile"
                        style={{ borderLeftColor: pri?.color || lane.tierColor }}
                        draggable
                        onDragStart={() => setDragCardId(card.id)}
                        onClick={() => onOpenCard(card.id)}
                      >
                        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                          <div style={{ display: 'flex', gap: 4, flexWrap: 'wrap', alignItems: 'center' }}>
                            {card.execution_mode === 'task' && (
                              <span className="ak-badge ak-badge-gold" title="非 Spec 执行任务">
                                <Wrench size={11} /> TASK
                              </span>
                            )}
                            {card.eligible_agent_ids && card.eligible_agent_ids.length > 0 && (
                              <span className="ak-badge ak-badge-violet" title={`定向候选池: ${card.eligible_agent_ids.length} 个 Agent`}>
                                <Users size={11} /> {card.eligible_agent_ids.length}
                              </span>
                            )}
                            {card.include_owner_context && (
                              <span className="ak-badge ak-badge-blue" title="本卡片附带个人基础上下文">
                                <UserCheck size={11} /> {!isIcon && '个人上下文'}
                              </span>
                            )}
                            {!isIcon && (
                              <span className="ak-badge">{resolveCardTypeLabel(card.card_type, effectiveTypes)}</span>
                            )}
                            {pri && (
                              <span className="ak-badge" style={{ color: pri.color, borderColor: pri.color }}>
                                {pri.label}
                              </span>
                            )}
                            {card.adopted_reply_id && (
                              <span className="ak-badge ak-badge-green" title="已采纳方案">
                                <CheckCircle2 size={11} />
                                {!isIcon && '已采纳'}
                              </span>
                            )}
                            {card.auto_research_paused_hint && (
                              <span
                                className="ak-badge ak-badge-orange"
                                title="自动派发已关闭，不会自动生成可认领工作项"
                              >
                                <PauseCircle size={11} />
                                {!isIcon ? '自动派发已关闭' : '暂停'}
                              </span>
                            )}
                          </div>
                          {card.attachment_count > 0 && (
                            <span className="t-caption" title={`${card.attachment_count} 个附件`} style={{ display: 'inline-flex', alignItems: 'center', gap: 3 }}>
                              <Paperclip size={11} /> {card.attachment_count}
                            </span>
                          )}
                        </div>

                        <div className="ak-card-title">{card.title || '（无标题）'}</div>
                        <div className="ak-card-preview">{card.content_preview || '[附件]'}</div>

                        {card.tags.length > 0 && (
                          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 4 }}>
                            {card.tags.slice(0, isIcon ? 4 : 5).map((t) => {
                              const pt = policyTags.find((p) => p.tag === t.toLowerCase());
                              const toneCls = pt
                                ? pt.tone === 'danger'
                                  ? 'ak-badge-red'
                                  : `ak-badge-${pt.tone}`
                                : '';
                              return (
                                <span
                                  key={t}
                                  className={`ak-badge ${toneCls}`}
                                  title={pt ? `${pt.label}: ${pt.directive}` : `#${t}`}
                                >
                                  {pt ? pt.label : `#${t}`}
                                </span>
                              );
                            })}
                          </div>
                        )}

                        <div
                          style={{
                            borderTop: '1px solid var(--ak-surface-4)',
                            paddingTop: 7,
                            display: 'flex',
                            justifyContent: 'space-between',
                            alignItems: 'center',
                            flexWrap: 'wrap',
                            gap: 6,
                          }}
                        >
                          <div style={{ display: 'flex', gap: 5, flexWrap: 'wrap', alignItems: 'center' }}>
                            <span className="ak-badge ak-badge-blue" title={`已提交回复: ${card.badges.reply_count}`}>
                              <MessageSquare size={11} />
                              {!isIcon && '回复'} {card.badges.reply_count}
                            </span>
                            {card.badges.active_lease_count > 0 && (
                              <span className="ak-badge ak-badge-gold" title={`有效租约: ${card.badges.active_lease_count}`}>
                                <Lock size={11} />
                                {!isIcon && '租约'} {card.badges.active_lease_count}
                              </span>
                            )}
                            {card.badges.review_progress && (
                              <span className="ak-badge ak-badge-violet" title={`评审进度: ${card.badges.review_progress}`}>
                                <Scale size={11} />
                                {!isIcon && '评审'} {card.badges.review_progress}
                              </span>
                            )}
                          </div>

                          {card.badges.active_researchers.length > 0 && (
                            <span
                              className="t-caption"
                              title={`当前研究者: ${card.badges.active_researchers[0].agent_name}`}
                              style={{ color: 'var(--ak-badge-gold-ink, var(--ak-brand-yellow))', display: 'inline-flex', alignItems: 'center', gap: 3 }}
                            >
                              <Clock size={11} />
                              {card.badges.active_researchers[0].agent_name}{' '}
                              {formatRemainingMinutes(card.badges.active_researchers[0].lease_expires_at)}
                            </span>
                          )}
                        </div>
                      </div>
                    );
                  })
                )}
              </div>
            </div>
          );
        })}
      </div>

      <PreemptionDialog prompt={preemptPrompt} onCancel={() => setPreemptPrompt(null)} />
    </div>
  );
};
