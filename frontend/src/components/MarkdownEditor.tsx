/** Markdown Source Editor with Formatting Toolbar, Live Split Preview, Image Paste/Drag, Rich-Text Paste->MD, and Undo/Redo (§10.2). */

import React, { useRef, useState } from 'react';
import {
  Bold,
  Code,
  Columns2,
  Eye,
  Heading2,
  Image as ImageIcon,
  Italic,
  Link2,
  List,
  ListChecks,
  Paperclip,
  PenLine,
  Quote,
  Redo2,
  Table,
  Undo2,
} from 'lucide-react';
import { api } from '../lib/api';
import { MarkdownRenderer } from './MarkdownRenderer';

interface MarkdownEditorProps {
  value: string;
  onChange: (next: string) => void;
  placeholder?: string;
  minHeight?: number;
  expiredAssetIds?: string[];
  onAssetUploaded?: (assetId: string) => void;
  onSubmitShortcut?: () => void;
  onNotify?: (msg: string, tone?: 'normal' | 'gold' | 'danger') => void;
}

function htmlToRoughMarkdown(html: string): string {
  const parser = new DOMParser();
  const doc = parser.parseFromString(html, 'text/html');
  function walk(node: Node): string {
    if (node.nodeType === Node.TEXT_NODE) return node.textContent || '';
    if (node.nodeType !== Node.ELEMENT_NODE) return '';
    const el = node as HTMLElement;
    const tag = el.tagName.toLowerCase();
    const inner = Array.from(el.childNodes).map(walk).join('');
    switch (tag) {
      case 'h1':
        return `\n# ${inner.trim()}\n\n`;
      case 'h2':
        return `\n## ${inner.trim()}\n\n`;
      case 'h3':
        return `\n### ${inner.trim()}\n\n`;
      case 'strong':
      case 'b':
        return `**${inner}**`;
      case 'em':
      case 'i':
        return `*${inner}*`;
      case 'code':
        return el.parentElement?.tagName.toLowerCase() === 'pre' ? inner : `\`${inner}\``;
      case 'pre':
        return `\n\`\`\`\n${inner.trim()}\n\`\`\`\n\n`;
      case 'blockquote':
        return `\n> ${inner.trim().replace(/\n/g, '\n> ')}\n\n`;
      case 'a': {
        const href = el.getAttribute('href') || '';
        return href ? `[${inner}](${href})` : inner;
      }
      case 'li':
        return `- ${inner.trim()}\n`;
      case 'ul':
      case 'ol':
        return `\n${inner}\n`;
      case 'br':
        return '\n';
      case 'p':
      case 'div':
        return `${inner.trim()}\n\n`;
      default:
        return inner;
    }
  }
  return walk(doc.body).replace(/\n{3,}/g, '\n\n').trim();
}

export const MarkdownEditor: React.FC<MarkdownEditorProps> = ({
  value,
  onChange,
  placeholder = '输入 Markdown 正文、粘贴截图或拖拽参考文件……',
  minHeight = 240,
  expiredAssetIds,
  onAssetUploaded,
  onSubmitShortcut,
  onNotify,
}) => {
  const [viewMode, setViewMode] = useState<'edit' | 'split' | 'preview'>('split');
  const [uploading, setUploading] = useState(false);
  const [dragging, setDragging] = useState(false);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const undoStackRef = useRef<string[]>([]);
  const redoStackRef = useRef<string[]>([]);

  const pushChange = (next: string) => {
    undoStackRef.current.push(value);
    if (undoStackRef.current.length > 60) undoStackRef.current.shift();
    redoStackRef.current = [];
    onChange(next);
  };

  const handleUndo = () => {
    const prev = undoStackRef.current.pop();
    if (prev !== undefined) {
      redoStackRef.current.push(value);
      onChange(prev);
    }
  };

  const handleRedo = () => {
    const next = redoStackRef.current.pop();
    if (next !== undefined) {
      undoStackRef.current.push(value);
      onChange(next);
    }
  };

  const wrapSelection = (before: string, after = '', fallbackText = '') => {
    const ta = textareaRef.current;
    if (!ta) {
      pushChange(value + before + fallbackText + after);
      return;
    }
    const start = ta.selectionStart;
    const end = ta.selectionEnd;
    const selected = value.slice(start, end) || fallbackText;
    const next = value.slice(0, start) + before + selected + after + value.slice(end);
    pushChange(next);
    requestAnimationFrame(() => {
      ta.focus();
      ta.setSelectionRange(start + before.length, start + before.length + selected.length);
    });
  };

  const uploadFiles = async (files: FileList | File[]) => {
    const list = Array.from(files);
    if (!list.length) return;
    setUploading(true);
    try {
      let current = value;
      for (const file of list) {
        const res = await api.uploadAsset(file);
        onAssetUploaded?.(res.asset_id);
        const ta = textareaRef.current;
        const snippet = `\n${res.markdown}\n`;
        if (ta) {
          const pos = ta.selectionStart ?? current.length;
          current = current.slice(0, pos) + snippet + current.slice(pos);
        } else {
          current = current + snippet;
        }
        onNotify?.(`已暂存附件: ${res.filename}`, 'normal');
      }
      pushChange(current);
    } catch (e) {
      onNotify?.(e instanceof Error ? e.message : '附件上传失败', 'danger');
    } finally {
      setUploading(false);
    }
  };

  const handlePaste = async (e: React.ClipboardEvent<HTMLTextAreaElement>) => {
    const items = Array.from(e.clipboardData.items || []);
    const fileItems = items.filter((it) => it.kind === 'file');
    if (fileItems.length > 0) {
      e.preventDefault();
      const files = fileItems.map((it) => it.getAsFile()).filter(Boolean) as File[];
      await uploadFiles(files);
      return;
    }
    // Rich text paste conversion (§10.2) when HTML has structural markup
    const html = e.clipboardData.getData('text/html');
    const plain = e.clipboardData.getData('text/plain');
    if (html && /<(h[1-3]|strong|b|em|ul|ol|li|pre|blockquote|a\s)/i.test(html) && !plain.includes('```')) {
      const converted = htmlToRoughMarkdown(html);
      if (converted && converted !== plain.trim()) {
        e.preventDefault();
        wrapSelection(converted, '', '');
      }
    }
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    const mod = e.metaKey || e.ctrlKey;
    if (!mod) return;
    if (e.key.toLowerCase() === 'b') {
      e.preventDefault();
      wrapSelection('**', '**', '加粗文本');
    } else if (e.key.toLowerCase() === 'i') {
      e.preventDefault();
      wrapSelection('*', '*', '斜体文本');
    } else if (e.key.toLowerCase() === 'z' && !e.shiftKey) {
      if (undoStackRef.current.length > 0) {
        e.preventDefault();
        handleUndo();
      }
    } else if ((e.key.toLowerCase() === 'z' && e.shiftKey) || e.key.toLowerCase() === 'y') {
      if (redoStackRef.current.length > 0) {
        e.preventDefault();
        handleRedo();
      }
    } else if (e.key === 'Enter' && onSubmitShortcut) {
      e.preventDefault();
      onSubmitShortcut();
    }
  };

  return (
    <div>
      <div className="ak-editor-toolbar">
        <button type="button" className="ak-tb-btn" title="标题" onClick={() => wrapSelection('\n## ', '', '二级标题')}>
          <Heading2 size={14} />
        </button>
        <button type="button" className="ak-tb-btn" title="加粗 (Ctrl+B)" onClick={() => wrapSelection('**', '**', '加粗')}>
          <Bold size={14} />
        </button>
        <button type="button" className="ak-tb-btn" title="斜体 (Ctrl+I)" onClick={() => wrapSelection('*', '*', '斜体')}>
          <Italic size={14} />
        </button>
        <button type="button" className="ak-tb-btn" title="无序列表" onClick={() => wrapSelection('\n- ', '', '列表项')}>
          <List size={14} />
        </button>
        <button type="button" className="ak-tb-btn" title="任务清单" onClick={() => wrapSelection('\n- [ ] ', '', '待核查项')}>
          <ListChecks size={14} />
        </button>
        <button type="button" className="ak-tb-btn" title="引用" onClick={() => wrapSelection('\n> ', '', '引用内容')}>
          <Quote size={14} />
        </button>
        <button type="button" className="ak-tb-btn" title="代码块" onClick={() => wrapSelection('\n```\n', '\n```\n', 'code')}>
          <Code size={14} />
        </button>
        <button
          type="button"
          className="ak-tb-btn"
          title="表格"
          onClick={() => wrapSelection('\n| 维度 | 方案 A | 方案 B |\n| --- | --- | --- |\n| 成本 | 低 | 中 |\n')}
        >
          <Table size={14} />
        </button>
        <button type="button" className="ak-tb-btn" title="链接" onClick={() => wrapSelection('[', '](https://)', '链接文字')}>
          <Link2 size={14} />
        </button>
        <button
          type="button"
          className="ak-tb-btn"
          title="上传图片或参考文件"
          onClick={() => fileInputRef.current?.click()}
          disabled={uploading}
        >
          {uploading ? <Paperclip size={14} /> : <ImageIcon size={14} />}
          <span>{uploading ? '上传中...' : '附件'}</span>
        </button>
        <input
          ref={fileInputRef}
          type="file"
          multiple
          accept="image/*,.pdf,.txt,.md,.csv,.json,.zip"
          style={{ display: 'none' }}
          onChange={(e) => {
            if (e.target.files) {
              void uploadFiles(e.target.files);
              e.target.value = '';
            }
          }}
        />

        <span style={{ flex: 1 }} />

        <button type="button" className="ak-tb-btn" title="撤销" onClick={handleUndo}>
          <Undo2 size={14} />
        </button>
        <button type="button" className="ak-tb-btn" title="重做" onClick={handleRedo}>
          <Redo2 size={14} />
        </button>
        <button
          type="button"
          className="ak-tb-btn"
          data-state={viewMode === 'edit' ? 'selected' : 'normal'}
          onClick={() => setViewMode('edit')}
        >
          <PenLine size={13} /> 源码
        </button>
        <button
          type="button"
          className="ak-tb-btn"
          data-state={viewMode === 'split' ? 'selected' : 'normal'}
          onClick={() => setViewMode('split')}
        >
          <Columns2 size={13} /> 双栏
        </button>
        <button
          type="button"
          className="ak-tb-btn"
          data-state={viewMode === 'preview' ? 'selected' : 'normal'}
          onClick={() => setViewMode('preview')}
        >
          <Eye size={13} /> 预览
        </button>
      </div>

      <div
        className={viewMode === 'split' ? 'ak-split-2' : ''}
        style={{
          gap: 0,
          border: `1px solid ${dragging ? 'var(--ak-brand-yellow)' : 'var(--ak-hairline)'}`,
          borderRadius: '0 0 5px 5px',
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
          if (e.dataTransfer.files?.length) {
            void uploadFiles(e.dataTransfer.files);
          }
        }}
      >
        {viewMode !== 'preview' && (
          <textarea
            ref={textareaRef}
            className="ak-textarea t-mono"
            style={{
              minHeight,
              border: 'none',
              borderRight: viewMode === 'split' ? '1px solid var(--ak-hairline)' : 'none',
              borderRadius: 0,
              fontSize: 14,
              background: 'var(--ak-surface-3)',
            }}
            value={value}
            onChange={(e) => pushChange(e.target.value)}
            onPaste={handlePaste}
            onKeyDown={handleKeyDown}
            placeholder={placeholder}
          />
        )}
        {viewMode !== 'edit' && (
          <div
            style={{
              minHeight,
              maxHeight: 540,
              overflowY: 'auto',
              padding: '14px 16px',
              background: 'var(--ak-doc-bg)',
            }}
          >
            {value.trim() ? (
              <MarkdownRenderer content={value} expiredAssetIds={expiredAssetIds} />
            ) : (
              <div className="t-caption" style={{ paddingTop: 12 }}>
                PREVIEW // 实时预览区域（支持 GFM、LaTeX、Mermaid 与声明式组件）
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
};
