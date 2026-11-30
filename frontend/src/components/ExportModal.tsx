/** Export Modal (§13): Scope, Markdown variants, TXT, Offline HTML, Segmented Long Image, Print PDF, System Share. */

import React, { useState } from 'react';
import { Copy, Download, FileCode, Image as ImageIcon, Printer, Share2, X } from 'lucide-react';
import type { CardDetail, GlobalSettings } from '../lib/api';
import {
  buildExportMarkdown,
  downloadTextFile,
  exportLongImage,
  exportStandaloneHtml,
  markdownToPlainText,
  type ExportOptions,
  type ExportScope,
  type MarkdownVariant,
} from '../lib/export';
import { REPLY_KIND_LABELS } from '../lib/format';

export const ExportModal: React.FC<{
  card: CardDetail;
  defaultPrefs?: GlobalSettings['export_prefs'];
  initialReplyId?: string;
  onClose: () => void;
  onNotify: (msg: string, tone?: 'normal' | 'gold' | 'danger') => void;
}> = ({ card, defaultPrefs, initialReplyId, onClose, onNotify }) => {
  const defaultScope: ExportScope = initialReplyId
    ? 'single_reply'
    : card.adopted_reply_id
      ? 'adopted'
      : card.replies.length > 0
        ? 'full_card'
        : 'original';

  const [scope, setScope] = useState<ExportScope>(defaultScope);
  const [selectedReplyIds, setSelectedReplyIds] = useState<string[]>(
    initialReplyId ? [initialReplyId] : card.adopted_reply_id ? [card.adopted_reply_id] : [],
  );
  const [selectedRoundId, setSelectedRoundId] = useState<string>(card.rounds[0]?.id || '');
  const [markdownVariant, setMarkdownVariant] = useState<MarkdownVariant>('native');
  const [theme, setTheme] = useState<'dark' | 'light'>(defaultPrefs?.theme || 'dark');
  const [width, setWidth] = useState<750 | 1080 | 1440 | 1920>(defaultPrefs?.width || 1080);
  const [imageFormat, setImageFormat] = useState<'png' | 'jpeg'>(defaultPrefs?.format || 'png');
  const [includeOriginal, setIncludeOriginal] = useState(defaultPrefs?.include_original ?? true);
  const [showAgentMeta, setShowAgentMeta] = useState(defaultPrefs?.show_agent_meta ?? true);
  const [includeSources, setIncludeSources] = useState(defaultPrefs?.include_sources ?? true);
  const [showBrand, setShowBrand] = useState(defaultPrefs?.show_brand ?? false);
  const [busy, setBusy] = useState(false);

  const opts: ExportOptions = {
    scope,
    selectedReplyIds,
    selectedRoundId,
    markdownVariant,
    theme,
    width,
    imageFormat,
    includeOriginal,
    showAgentMeta,
    includeSources,
    showBrand,
  };

  const built = buildExportMarkdown(card, opts);
  const slug = (built.title || 'boule').replace(/[^\w\u4e00-\u9fa5-]+/g, '_').slice(0, 48);

  const toggleReply = (id: string) => {
    setSelectedReplyIds((prev) =>
      prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id],
    );
  };

  const handleCopyMd = async () => {
    await navigator.clipboard.writeText(built.markdown);
    onNotify('已复制 Markdown 到剪贴板', 'gold');
  };

  const handleDownloadMd = () => {
    downloadTextFile(built.markdown, `${slug}.md`, 'text/markdown;charset=utf-8');
    onNotify('已导出 Markdown 文件', 'gold');
  };

  const handleDownloadTxt = () => {
    downloadTextFile(markdownToPlainText(built.markdown), `${slug}.txt`, 'text/plain;charset=utf-8');
    onNotify('已导出纯文本 TXT', 'gold');
  };

  const handleDownloadHtml = async () => {
    setBusy(true);
    try {
      await exportStandaloneHtml(card, opts);
      onNotify('已导出可离线阅读的独立 HTML', 'gold');
    } catch (e) {
      onNotify(e instanceof Error ? e.message : 'HTML 导出失败', 'danger');
    } finally {
      setBusy(false);
    }
  };

  const handleDownloadImage = async () => {
    setBusy(true);
    try {
      const { parts } = await exportLongImage(card, opts);
      onNotify(parts > 1 ? `超长文档已自动分段导出为 ${parts} 张图片` : '长图导出完成', 'gold');
    } catch (e) {
      onNotify(e instanceof Error ? e.message : '长图渲染失败', 'danger');
    } finally {
      setBusy(false);
    }
  };

  const handleShare = async () => {
    if (!navigator.share) {
      await handleCopyMd();
      return;
    }
    try {
      await navigator.share({ title: built.title, text: built.markdown });
    } catch {
      // user cancelled
    }
  };

  return (
    <div className="ak-modal-backdrop no-print" onClick={onClose}>
      <div className="ak-dialog ak-dialog-gold" onClick={(e) => e.stopPropagation()}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 16 }}>
          <div>
            <div className="t-caption">CLIENT-SIDE EXPORT</div>
            <h2 style={{ margin: '4px 0 0', fontSize: 20 }}>导出文档</h2>
          </div>
          <button type="button" className="ak-btn ak-btn-black" onClick={onClose}>
            <X size={16} />
          </button>
        </div>

        {/* Scope selector */}
        <div style={{ marginBottom: 16 }}>
          <span className="ak-field-label">导出范围</span>
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
            {(
              [
                ['adopted', '最终采纳方案'],
                ['single_reply', '单份/多份选定方案'],
                ['round', '指定轮次'],
                ['original', '仅原始需求'],
                ['full_card', '完整卡片'],
              ] as [ExportScope, string][]
            ).map(([val, label]) => (
              <button
                key={val}
                type="button"
                className="ak-chip"
                data-state={scope === val ? 'selected' : 'unselected'}
                disabled={val === 'adopted' && !card.adopted_reply_id}
                onClick={() => setScope(val)}
              >
                {label}
              </button>
            ))}
          </div>
        </div>

        {(scope === 'single_reply' || scope === 'selected_replies') && (
          <div className="ak-panel-deep" style={{ marginBottom: 14 }}>
            <span className="ak-field-label">选择包含的回复</span>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
              {card.replies.map((r) => (
                <label key={r.id} style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 14, cursor: 'pointer' }}>
                  <input
                    type="checkbox"
                    checked={selectedReplyIds.includes(r.id)}
                    onChange={() => toggleReply(r.id)}
                  />
                  <span>
                    [R{r.round_num} · {REPLY_KIND_LABELS[r.kind] || r.kind}] {r.title || r.agent_name} ({r.agent_name})
                  </span>
                </label>
              ))}
            </div>
          </div>
        )}

        {scope === 'round' && (
          <div style={{ marginBottom: 14 }}>
            <span className="ak-field-label">选择轮次</span>
            <select
              className="ak-select"
              value={selectedRoundId}
              onChange={(e) => setSelectedRoundId(e.target.value)}
            >
              {card.rounds.map((rd) => (
                <option key={rd.id} value={rd.id}>
                  Round #{rd.round_num} ({rd.mode} / {rd.valid_reply_count} 回复)
                </option>
              ))}
            </select>
          </div>
        )}

        {/* Markdown variant */}
        <div style={{ marginBottom: 14 }}>
          <span className="ak-field-label">MARKDOWN 模式</span>
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
            {(
              [
                ['native', '原生 Markdown'],
                ['compatible', '兼容 Markdown (降级 GenUI)'],
                ['agent_handoff', 'Agent Handoff 交付包'],
              ] as [MarkdownVariant, string][]
            ).map(([v, label]) => (
              <button
                key={v}
                type="button"
                className="ak-chip"
                data-state={markdownVariant === v ? 'selected' : 'unselected'}
                onClick={() => setMarkdownVariant(v)}
              >
                {label}
              </button>
            ))}
          </div>
        </div>

        {/* Visual / Long Image options */}
        <div className="ak-panel-deep" style={{ marginBottom: 16 }}>
          <span className="ak-field-label">HTML & 长图参数</span>
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 10, marginBottom: 10 }}>
            <div style={{ display: 'flex', gap: 4 }}>
              {(['dark', 'light'] as const).map((t) => (
                <button
                  key={t}
                  type="button"
                  className="ak-chip"
                  data-state={theme === t ? 'selected' : 'unselected'}
                  onClick={() => setTheme(t)}
                >
                  {t === 'dark' ? '深色终端' : '浅色档案'}
                </button>
              ))}
            </div>
            <div style={{ display: 'flex', gap: 4 }}>
              {([750, 1080, 1440, 1920] as const).map((w) => (
                <button
                  key={w}
                  type="button"
                  className="ak-chip"
                  data-state={width === w ? 'selected' : 'unselected'}
                  onClick={() => setWidth(w)}
                >
                  {w}px
                </button>
              ))}
            </div>
            <div style={{ display: 'flex', gap: 4 }}>
              {(['png', 'jpeg'] as const).map((fmt) => (
                <button
                  key={fmt}
                  type="button"
                  className="ak-chip"
                  data-state={imageFormat === fmt ? 'selected' : 'unselected'}
                  onClick={() => setImageFormat(fmt)}
                >
                  {fmt.toUpperCase()}
                </button>
              ))}
            </div>
          </div>

          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 14, fontSize: 13 }}>
            <label style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
              <input type="checkbox" checked={includeOriginal} onChange={(e) => setIncludeOriginal(e.target.checked)} />
              包含原始需求
            </label>
            <label style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
              <input type="checkbox" checked={showAgentMeta} onChange={(e) => setShowAgentMeta(e.target.checked)} />
              显示 Agent 与时间
            </label>
            <label style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
              <input type="checkbox" checked={includeSources} onChange={(e) => setIncludeSources(e.target.checked)} />
              包含参考来源
            </label>
            <label style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
              <input type="checkbox" checked={showBrand} onChange={(e) => setShowBrand(e.target.checked)} />
              附加 Boule 印记
            </label>
          </div>
        </div>

        {/* Referenced attachments warning (§13.3) */}
        {built.referencedAssets.length > 0 && (
          <div className="ak-surface-2" style={{ marginBottom: 16 }}>
            <div className="t-caption" style={{ color: 'var(--ak-brand-yellow)', marginBottom: 6 }}>
              附件依赖提醒 ({built.referencedAssets.length} 个文件) — HTML/长图将自动内嵌图片，Markdown 交付请注意附带以下文件：
            </div>
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
              {built.referencedAssets.map((a) => (
                <a key={a.asset_id} href={a.url} download={a.filename} className="ak-badge ak-badge-blue">
                  <Download size={12} /> {a.filename}
                </a>
              ))}
            </div>
          </div>
        )}

        {/* Action buttons */}
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
          <button type="button" className="ak-btn ak-btn-compact-confirm" onClick={handleCopyMd}>
            <Copy size={14} /> 复制 Markdown
          </button>
          <button type="button" className="ak-btn ak-btn-compact-primary" onClick={handleDownloadMd}>
            <Download size={14} /> 导出 .MD
          </button>
          <button type="button" className="ak-btn ak-btn-compact" onClick={handleDownloadTxt}>
            <Download size={14} /> 导出 .TXT
          </button>
          <button type="button" className="ak-btn ak-btn-compact-primary" disabled={busy} onClick={handleDownloadHtml}>
            <FileCode size={14} /> {busy ? '处理中...' : '离线 HTML'}
          </button>
          <button type="button" className="ak-btn ak-btn-compact-confirm" disabled={busy} onClick={handleDownloadImage}>
            <ImageIcon size={14} /> {busy ? '渲染中...' : `长图 (${imageFormat.toUpperCase()})`}
          </button>
          <button
            type="button"
            className="ak-btn ak-btn-compact"
            onClick={() => {
              onClose();
              setTimeout(() => window.print(), 150);
            }}
          >
            <Printer size={14} /> 打印 PDF
          </button>
          <button type="button" className="ak-btn ak-btn-compact" onClick={handleShare}>
            <Share2 size={14} /> 分享
          </button>
        </div>
      </div>
    </div>
  );
};
