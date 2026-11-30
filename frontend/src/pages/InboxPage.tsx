/** Inbox Page (§5.1, §10.2, §11.3): Simple (single pure input) & Full modes persisted in localStorage, IndexedDB auto-drafts, temp asset touch. */

import React, { useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  Bot,
  CheckCircle2,
  FilePlus2,
  Image as ImageIcon,
  Maximize2,
  Minimize2,
  Repeat,
  RotateCcw,
  Send,
} from 'lucide-react';
import { api, type CardSummary } from '../lib/api';
import { clearDraft, extractAssetIds, loadDraft, saveDraft } from '../lib/drafts';
import { CARD_TYPE_LABELS, formatTime, SWIMLANES } from '../lib/format';
import { loadInboxMode, saveInboxMode, type InboxMode, type UiMode } from '../lib/prefs';
import { MarkdownEditor } from '../components/MarkdownEditor';

const DRAFT_KEY = 'inbox_primary';

export const InboxPage: React.FC<{
  uiMode: UiMode;
  onOpenCard: (cardId: string) => void;
  onNotify: (msg: string, tone?: 'normal' | 'gold' | 'danger') => void;
}> = ({ uiMode, onOpenCard, onNotify }) => {
  const [inboxMode, setInboxMode] = useState<InboxMode>(() => loadInboxMode());
  const [title, setTitle] = useState('');
  const [content, setContent] = useState('');
  const [cardType, setCardType] = useState<'unclassified' | 'question' | 'requirement' | 'idea'>('unclassified');
  const [tagInput, setTagInput] = useState('');
  const [priority, setPriority] = useState<string>('');
  const [autoResearch, setAutoResearch] = useState(true);
  const [continuousMode, setContinuousMode] = useState(true);
  const [uploadedAssets, setUploadedAssets] = useState<string[]>([]);
  const [expiredAssets, setExpiredAssets] = useState<string[]>([]);
  const [draftSavedAt, setDraftSavedAt] = useState<number | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [recentCards, setRecentCards] = useState<CardSummary[]>([]);
  const simpleFileRef = useRef<HTMLInputElement | null>(null);

  const isIcon = uiMode === 'icon';

  const switchInboxMode = (next: InboxMode) => {
    setInboxMode(next);
    saveInboxMode(next);
  };

  const refreshRecent = async () => {
    try {
      const res = await api.listCards({ include_archived: false });
      setRecentCards(res.cards.slice(0, 6));
    } catch {
      // ignore
    }
  };

  useEffect(() => {
    void refreshRecent();
    (async () => {
      const draft = await loadDraft(DRAFT_KEY);
      if (!draft) return;
      setTitle(draft.title || '');
      setContent(draft.content || '');
      setCardType(draft.card_type || 'unclassified');
      setTagInput((draft.tags || []).join(', '));
      setPriority(draft.priority || '');
      setAutoResearch(draft.auto_research_enabled ?? true);
      setUploadedAssets(draft.asset_ids || []);
      setDraftSavedAt(draft.updated_at);

      const allIds = Array.from(new Set([...(draft.asset_ids || []), ...extractAssetIds(draft.content || '')]));
      if (allIds.length > 0) {
        try {
          const touchRes = await api.touchAssets(allIds);
          const bad = [...touchRes.expired, ...touchRes.missing];
          if (bad.length > 0) {
            setExpiredAssets(bad);
            onNotify(`草稿中有 ${bad.length} 个临时附件已过期，请重新上传或移除引用`, 'danger');
          } else if (touchRes.touched.length > 0) {
            onNotify(`已续期 ${touchRes.touched.length} 个临时附件`, 'normal');
          }
        } catch {
          // ignore
        }
      }
    })();
  }, []);

  useEffect(() => {
    const hasContent = Boolean(title.trim() || content.trim() || uploadedAssets.length);
    const timer = setTimeout(() => {
      if (!hasContent) return;
      const now = Date.now();
      void saveDraft({
        key: DRAFT_KEY,
        title,
        content,
        card_type: cardType,
        tags: tagInput
          .split(/[,，]/)
          .map((s) => s.trim())
          .filter(Boolean),
        priority,
        auto_research_enabled: autoResearch,
        asset_ids: uploadedAssets,
        updated_at: now,
      });
      setDraftSavedAt(now);
    }, 500);
    return () => clearTimeout(timer);
  }, [title, content, cardType, tagInput, priority, autoResearch, uploadedAssets]);

  useEffect(() => {
    if (expiredAssets.length === 0) return;
    const activeIds = new Set([...uploadedAssets, ...extractAssetIds(content)]);
    const remaining = expiredAssets.filter((id) => activeIds.has(id));
    if (remaining.length !== expiredAssets.length) {
      setExpiredAssets(remaining);
    }
  }, [content, uploadedAssets, expiredAssets]);

  const resetForm = async () => {
    setTitle('');
    setContent('');
    setCardType('unclassified');
    setTagInput('');
    setPriority('');
    setUploadedAssets([]);
    setExpiredAssets([]);
    setDraftSavedAt(null);
    await clearDraft(DRAFT_KEY);
  };

  const uploadSimpleFiles = async (files: FileList | File[]) => {
    const list = Array.from(files);
    if (!list.length) return;
    setUploading(true);
    try {
      let next = content;
      for (const f of list) {
        const res = await api.uploadAsset(f);
        setUploadedAssets((prev) => Array.from(new Set([...prev, res.asset_id])));
        next = next ? `${next}\n\n${res.markdown}` : res.markdown;
        onNotify(`已附加: ${res.filename}`, 'normal');
      }
      setContent(next);
    } catch (e) {
      onNotify(e instanceof Error ? e.message : '附件上传失败', 'danger');
    } finally {
      setUploading(false);
    }
  };

  const handleSubmit = async () => {
    const embedded = extractAssetIds(content);
    const allAssetIds = Array.from(new Set([...uploadedAssets, ...embedded]));

    const badReferenced = expiredAssets.filter((id) => allAssetIds.includes(id));
    if (badReferenced.length > 0) {
      onNotify(`存在 ${badReferenced.length} 个已过期临时附件引用，请先处理`, 'danger');
      return;
    }

    if (!content.trim() && allAssetIds.length === 0) {
      onNotify('请输入内容或附加文件', 'danger');
      return;
    }

    setSubmitting(true);
    try {
      const tags = tagInput
        .split(/[,，]/)
        .map((s) => s.trim())
        .filter(Boolean);
      const res = await api.createCard({
        title: inboxMode === 'full' ? title.trim() : '',
        content,
        card_type: inboxMode === 'full' ? cardType : 'unclassified',
        tags: inboxMode === 'full' ? tags : [],
        priority: inboxMode === 'full' ? priority || null : null,
        auto_research_enabled: autoResearch,
        attachments: allAssetIds,
      });
      await resetForm();
      await refreshRecent();
      onNotify(autoResearch ? '卡片已创建并开启自动研究' : '卡片已存入待处理', 'gold');
      if (!continuousMode) {
        onOpenCard(res.card.id);
      }
    } catch (e) {
      onNotify(e instanceof Error ? e.message : '创建失败', 'danger');
    } finally {
      setSubmitting(false);
    }
  };

  const removeExpiredReferences = () => {
    let next = content;
    for (const aid of expiredAssets) {
      next = next.replace(new RegExp(`!?\\[[^\\]]*\\]\\((?:/api/assets/|boule-asset://)${aid}\\)`, 'g'), '');
    }
    setContent(next);
    setUploadedAssets((prev) => prev.filter((id) => !expiredAssets.includes(id)));
    setExpiredAssets([]);
    onNotify('已移除过期附件引用', 'normal');
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
      <div
        className="ak-panel ak-plate"
        style={{
          padding: 0,
          maxWidth: inboxMode === 'simple' ? 840 : 'none',
          width: '100%',
          margin: inboxMode === 'simple' ? '0 auto' : 0,
        }}
      >
        <div
          className="ak-dock-top"
          style={{
            background: 'var(--ak-panel-deep)',
            padding: '12px 18px',
            display: 'flex',
            flexWrap: 'wrap',
            alignItems: 'center',
            justifyContent: 'space-between',
            gap: 10,
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <FilePlus2 size={18} color="var(--ak-primary)" />
            <span style={{ fontSize: 16, fontWeight: 700 }}>
              {inboxMode === 'simple' ? '快速录入' : '完整录入'}
            </span>
            {draftSavedAt && (
              <span className="ak-badge ak-badge-blue" title="本地草稿已自动保存至 IndexedDB">
                <CheckCircle2 size={12} />
                {!isIcon && ' 草稿 '}
                {new Date(draftSavedAt).toLocaleTimeString('zh-CN', { hour12: false })}
              </span>
            )}
          </div>

          <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
            {/* Simple vs Full Inbox Mode Switcher (persisted in localStorage) */}
            <button
              type="button"
              className="ak-chip"
              data-state={inboxMode === 'simple' ? 'selected' : 'unselected'}
              title="简易录入：仅保留一个纯输入框，零负担记录"
              onClick={() => switchInboxMode('simple')}
            >
              <Minimize2 size={13} /> 简易
            </button>
            <button
              type="button"
              className="ak-chip"
              data-state={inboxMode === 'full' ? 'selected' : 'unselected'}
              title="完整录入：自定义标题、类型、标签、优先级与双栏预览"
              onClick={() => switchInboxMode('full')}
            >
              <Maximize2 size={13} /> 完整
            </button>

            <button
              type="button"
              className="ak-chip"
              data-state={autoResearch ? 'on' : 'off'}
              title={autoResearch ? '自动研究：开启（创建后自动生成可认领工作项）' : '自动研究：关闭（仅记录，不生成工作项）'}
              onClick={() => setAutoResearch((v) => !v)}
            >
              <Bot size={13} />
              {!isIcon && (autoResearch ? '自动研究: 开' : '自动研究: 关')}
            </button>

            {inboxMode === 'full' && (
              <button
                type="button"
                className="ak-chip"
                data-state={continuousMode ? 'on' : 'off'}
                title={continuousMode ? '连续录入：提交后留在录入页' : '单次录入：提交后跳转卡片详情'}
                onClick={() => setContinuousMode((v) => !v)}
              >
                <Repeat size={13} />
                {!isIcon && (continuousMode ? '连续录入' : '跳至详情')}
              </button>
            )}
          </div>
        </div>

        <div style={{ padding: inboxMode === 'simple' ? 18 : 20, display: 'flex', flexDirection: 'column', gap: 12 }}>
          {expiredAssets.length > 0 && (
            <div className="ak-asset-expired-box" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                <AlertTriangle size={16} />
                <span>草稿中有 {expiredAssets.length} 个临时附件已过期</span>
              </div>
              <button type="button" className="ak-btn ak-btn-compact-danger" onClick={removeExpiredReferences}>
                清除过期引用
              </button>
            </div>
          )}

          {inboxMode === 'simple' ? (
            /* SIMPLE MODE: One clean, zero-pressure input box supporting image paste/drag & Ctrl+Enter */
            <>
              <div
                style={{
                  border: `1px solid ${dragging ? 'var(--ak-brand-yellow)' : 'var(--ak-hairline)'}`,
                  borderRadius: 5,
                  background: 'var(--ak-surface-3)',
                }}
                onDragOver={(e) => {
                  e.preventDefault();
                  setDragging(true);
                }}
                onDragLeave={() => setDragging(false)}
                onDrop={(e) => {
                  e.preventDefault();
                  setDragging(false);
                  if (e.dataTransfer.files?.length) void uploadSimpleFiles(e.dataTransfer.files);
                }}
              >
                <textarea
                  className="ak-textarea"
                  style={{
                    minHeight: 200,
                    border: 'none',
                    fontSize: 16,
                    padding: '16px 18px',
                    background: 'transparent',
                  }}
                  value={content}
                  onChange={(e) => setContent(e.target.value)}
                  onPaste={async (e) => {
                    const files = Array.from(e.clipboardData.items || [])
                      .filter((it) => it.kind === 'file')
                      .map((it) => it.getAsFile())
                      .filter(Boolean) as File[];
                    if (files.length > 0) {
                      e.preventDefault();
                      await uploadSimpleFiles(files);
                    }
                  }}
                  onKeyDown={(e) => {
                    if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') {
                      e.preventDefault();
                      void handleSubmit();
                    }
                  }}
                  placeholder="记下想法、问题或需求……支持直接粘贴截图、拖拽文件，Ctrl + Enter 提交"
                  autoFocus
                />
              </div>

              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
                <div style={{ display: 'flex', gap: 6 }}>
                  <button
                    type="button"
                    className="ak-btn ak-btn-compact"
                    title="上传图片或参考文件"
                    disabled={uploading}
                    onClick={() => simpleFileRef.current?.click()}
                  >
                    <ImageIcon size={14} />
                    {!isIcon && (uploading ? '上传中...' : '附件')}
                  </button>
                  <input
                    ref={simpleFileRef}
                    type="file"
                    multiple
                    accept="image/*,.pdf,.txt,.md,.csv,.json,.zip"
                    style={{ display: 'none' }}
                    onChange={(e) => {
                      if (e.target.files) {
                        void uploadSimpleFiles(e.target.files);
                        e.target.value = '';
                      }
                    }}
                  />
                  {content.trim() && (
                    <button
                      type="button"
                      className="ak-btn ak-btn-compact"
                      title="清空输入"
                      onClick={() => void resetForm()}
                    >
                      <RotateCcw size={14} />
                      {!isIcon && '清空'}
                    </button>
                  )}
                </div>

                <button
                  type="button"
                  className="ak-btn ak-btn-confirm"
                  style={{ height: 42 }}
                  disabled={submitting}
                  onClick={() => void handleSubmit()}
                >
                  <Send size={15} /> {submitting ? '提交中...' : '提交'}
                </button>
              </div>
            </>
          ) : (
            /* FULL MODE: Customizable metadata + split Markdown editor */
            <>
              <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 2fr) minmax(130px, 1fr) minmax(130px, 1fr)', gap: 10 }}>
                <div>
                  <label className="ak-field-label">标题（可选）</label>
                  <input
                    className="ak-input"
                    value={title}
                    onChange={(e) => setTitle(e.target.value)}
                    placeholder="可留空，后续由 Agent 提供建议"
                  />
                </div>
                <div>
                  <label className="ak-field-label">类型</label>
                  <select
                    className="ak-select"
                    value={cardType}
                    onChange={(e) => setCardType(e.target.value as typeof cardType)}
                  >
                    {Object.entries(CARD_TYPE_LABELS).map(([k, v]) => (
                      <option key={k} value={k}>
                        {v}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="ak-field-label">优先级</label>
                  <select className="ak-select" value={priority} onChange={(e) => setPriority(e.target.value)}>
                    <option value="">不指定</option>
                    <option value="low">LOW</option>
                    <option value="medium">MED</option>
                    <option value="high">HIGH</option>
                    <option value="critical">CRIT</option>
                  </select>
                </div>
              </div>

              <div>
                <label className="ak-field-label">标签（逗号分隔，可选）</label>
                <input
                  className="ak-input"
                  value={tagInput}
                  onChange={(e) => setTagInput(e.target.value)}
                  placeholder="例如: architecture, sqlite, mcp"
                />
              </div>

              <MarkdownEditor
                value={content}
                onChange={setContent}
                minHeight={230}
                expiredAssetIds={expiredAssets}
                onAssetUploaded={(aid) => setUploadedAssets((prev) => Array.from(new Set([...prev, aid])))}
                onSubmitShortcut={() => void handleSubmit()}
                onNotify={onNotify}
              />

              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 10 }}>
                <button type="button" className="ak-btn ak-btn-compact" title="清空草稿" onClick={() => void resetForm()}>
                  <RotateCcw size={14} /> {!isIcon && '清空草稿'}
                </button>
                <button
                  type="button"
                  className="ak-btn ak-btn-confirm"
                  disabled={submitting}
                  onClick={() => void handleSubmit()}
                >
                  <Send size={16} /> {submitting ? '提交中...' : '创建卡片'}
                </button>
              </div>
            </>
          )}
        </div>
      </div>

      {/* Recent cards quick jump */}
      <div
        className="ak-panel"
        style={{
          padding: 16,
          maxWidth: inboxMode === 'simple' ? 840 : 'none',
          width: '100%',
          margin: inboxMode === 'simple' ? '0 auto' : 0,
        }}
      >
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12 }}>
          <span className="t-label">RECENT // 最近创建</span>
          <span className="t-caption">{recentCards.length} 条</span>
        </div>
        {recentCards.length === 0 ? (
          <div className="t-caption" style={{ padding: '10px 0' }}>
            暂无卡片。创建后，已接入的 Agent 可自主发现并认领研究。
          </div>
        ) : (
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(240px, 1fr))', gap: 10 }}>
            {recentCards.map((c) => {
              const lane = SWIMLANES.find((l) => l.id === c.swimlane);
              return (
                <div
                  key={c.id}
                  className="ak-card-tile"
                  style={{ borderLeftColor: lane?.tierColor || 'var(--ak-primary)' }}
                  onClick={() => onOpenCard(c.id)}
                >
                  <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8 }}>
                    <span className="ak-badge">{lane?.label || c.swimlane}</span>
                    <span className="t-caption">{formatTime(c.updated_at)}</span>
                  </div>
                  <div className="ak-card-title">{c.title || '（无标题）'}</div>
                  <div className="ak-card-preview">{c.content_preview || '[附件]'}</div>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
};
