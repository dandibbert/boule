/** Client-side Export Pipeline (§13): Markdown (native/compatible/handoff), TXT, Offline HTML, Segmented PNG/JPEG Long-Image, and Browser Print PDF. */

import { toJpeg, toPng } from 'html-to-image';
import { marked } from 'marked';
import DOMPurify from 'dompurify';
import katex from 'katex';
import type { CardDetail, ReplyItem } from './api';
import { downgradeGenUIToMarkdown } from '../components/GenUIRenderer';
import { formatTime, REPLY_KIND_LABELS } from './format';

export type ExportScope =
  | 'adopted'
  | 'single_reply'
  | 'selected_replies'
  | 'round'
  | 'original'
  | 'full_card';

export type MarkdownVariant = 'native' | 'compatible' | 'agent_handoff';

export interface ExportOptions {
  scope: ExportScope;
  selectedReplyIds: string[];
  selectedRoundId?: string;
  markdownVariant: MarkdownVariant;
  theme: 'dark' | 'light';
  width: 750 | 1080 | 1440 | 1920;
  imageFormat: 'png' | 'jpeg';
  includeOriginal: boolean;
  showAgentMeta: boolean;
  includeSources: boolean;
  showBrand: boolean;
}

export interface BuiltExportDoc {
  title: string;
  markdown: string;
  referencedAssets: { asset_id: string; filename: string; url: string }[];
}

function downgradeGenUIBlocks(md: string): string {
  return md.replace(/```genui\s*\n([\s\S]*?)```/gi, (_m, raw: string) =>
    downgradeGenUIToMarkdown(raw.trim()),
  );
}

function resolveRepliesForScope(card: CardDetail, opts: ExportOptions): ReplyItem[] {
  if (opts.scope === 'original') return [];
  if (opts.scope === 'adopted') {
    if (!card.adopted_reply_id) return [];
    const hit = card.replies.find((r) => r.id === card.adopted_reply_id);
    return hit ? [hit] : [];
  }
  if (opts.scope === 'single_reply' || opts.scope === 'selected_replies') {
    const idSet = new Set(opts.selectedReplyIds);
    return card.replies.filter((r) => idSet.has(r.id));
  }
  if (opts.scope === 'round' && opts.selectedRoundId) {
    return card.replies.filter((r) => r.round_id === opts.selectedRoundId);
  }
  return card.replies;
}

export function buildExportMarkdown(card: CardDetail, opts: ExportOptions): BuiltExportDoc {
  const title = card.title || `卡片 ${card.id.slice(0, 10)}`;
  const replies = resolveRepliesForScope(card, opts);
  const sections: string[] = [];
  const assetMap = new Map<string, { asset_id: string; filename: string; url: string }>();

  const collectAssets = (items: { asset_id: string; filename: string; url: string }[]) => {
    for (const a of items) {
      if (!assetMap.has(a.asset_id)) {
        assetMap.set(a.asset_id, a);
      }
    }
  };

  const latestRev = card.revisions[0];
  if (opts.markdownVariant === 'agent_handoff') {
    sections.push(`# AGENT HANDOFF // ${title}\n`);
    sections.push(`> Source Card: \`${card.id}\` | Exported: ${new Date().toISOString()}\n`);
    sections.push(`## 1. Original Requirement\n\n${card.current_content}`);
    if (latestRev) collectAssets(latestRev.attachments);

    const grantableNotes = card.owner_notes.filter((n) => n.visibility === 'grantable' && n.is_latest);
    if (grantableNotes.length > 0) {
      sections.push(
        `## 2. Owner Constraints & Notes\n\n${grantableNotes
          .map((n) => `### ${n.title || '补充约束'}\n\n${n.content}`)
          .join('\n\n')}`,
      );
    }

    const adopted =
      replies.length > 0
        ? replies
        : card.adopted_reply_id
          ? card.replies.filter((r) => r.id === card.adopted_reply_id)
          : [];
    if (adopted.length > 0) {
      sections.push(
        `## 3. Adopted Proposal / Spec\n\n${adopted
          .map((r) => {
            collectAssets(r.attachments);
            const sourcesBlock =
              r.sources.length > 0 ? `\n\n### References\n${r.sources.map((s) => `- ${s}`).join('\n')}` : '';
            return `### ${r.title || REPLY_KIND_LABELS[r.kind] || r.kind}\n\n${r.content}${sourcesBlock}`;
          })
          .join('\n\n---\n\n')}`,
      );
    }
  } else {
    sections.push(`# ${title}`);
    if (opts.includeOriginal || opts.scope === 'original' || opts.scope === 'full_card') {
      sections.push(`## 原始需求\n\n${card.current_content}`);
      if (latestRev) collectAssets(latestRev.attachments);
    }
    for (const r of replies) {
      collectAssets(r.attachments);
      const header = r.title || `${REPLY_KIND_LABELS[r.kind] || r.kind} #${r.round_num}`;
      const meta = opts.showAgentMeta
        ? `> Agent: ${r.agent_name} · 轮次 R${r.round_num} · 时间: ${formatTime(r.created_at)}\n\n`
        : '';
      let body = r.content;
      if (opts.markdownVariant === 'compatible') {
        body = downgradeGenUIBlocks(body);
      }
      const sources =
        opts.includeSources && r.sources.length > 0
          ? `\n\n**参考来源**\n${r.sources.map((s) => `- ${s}`).join('\n')}`
          : '';
      sections.push(`## ${header}\n\n${meta}${body}${sources}`);
    }
  }

  let markdown = sections.join('\n\n---\n\n');
  if (opts.markdownVariant === 'compatible') {
    markdown = downgradeGenUIBlocks(markdown);
  }
  return {
    title,
    markdown,
    referencedAssets: Array.from(assetMap.values()),
  };
}

export function markdownToPlainText(md: string): string {
  return md
    .replace(/```genui\s*\n([\s\S]*?)```/gi, (_m, raw: string) => downgradeGenUIToMarkdown(raw.trim()))
    .replace(/```[\w-]*\n([\s\S]*?)```/g, '$1')
    .replace(/!\[([^\]]*)\]\([^)]+\)/g, '[图片: $1]')
    .replace(/\[([^\]]+)\]\(([^)]+)\)/g, '$1 ($2)')
    .replace(/^#{1,6}\s+/gm, '')
    .replace(/[*_`~>]/g, '')
    .replace(/\n{3,}/g, '\n\n')
    .trim();
}

function downloadBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}

export function downloadTextFile(text: string, filename: string, mime = 'text/plain;charset=utf-8'): void {
  downloadBlob(new Blob([text], { type: mime }), filename);
}

/** §13.4 Unified Export Preprocessing:
 * Fetch authenticated internal /api/assets/... images with session cookie and embed as data URLs.
 * Never leaks session cookies, tokens, or private URLs into exported files (§13.6).
 */
async function blobToDataUrl(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(blob);
  });
}

async function renderExportHtmlFragment(markdown: string, theme: 'dark' | 'light'): Promise<string> {
  // Downgrade genui blocks cleanly into HTML tables/blocks and render Mermaid + KaTeX
  let md = downgradeGenUIBlocks(markdown);

  // Render Mermaid blocks to inline SVG
  const mermaidBlocks: { key: string; code: string }[] = [];
  md = md.replace(/```mermaid\s*\n([\s\S]*?)```/gi, (_m, code: string) => {
    const key = `@@EXPORT_MMD_${mermaidBlocks.length}@@`;
    mermaidBlocks.push({ key, code: code.trim() });
    return key;
  });

  // Render KaTeX math
  md = md.replace(/\$\$([\s\S]+?)\$\$/g, (_m, expr: string) =>
    katex.renderToString(expr.trim(), { displayMode: true, throwOnError: false }),
  );
  md = md.replace(/(^|[^\\$])\$([^\s$][^$\n]*?[^\s$\\]|[^\s$\\])\$/g, (_m, pre: string, expr: string) =>
    `${pre}${katex.renderToString(expr.trim(), { displayMode: false, throwOnError: false })}`,
  );

  let html = marked.parse(md, { gfm: true, breaks: true }) as string;

  if (mermaidBlocks.length > 0) {
    try {
      const mermaidMod = await import('mermaid');
      const mermaid = mermaidMod.default;
      mermaid.initialize({
        startOnLoad: false,
        securityLevel: 'strict',
        theme: theme === 'light' ? 'default' : 'dark',
      });
      for (let i = 0; i < mermaidBlocks.length; i++) {
        const b = mermaidBlocks[i];
        try {
          const { svg } = await mermaid.render(`exp_mmd_${Date.now()}_${i}`, b.code);
          html = html.replace(b.key, `<div class="exp-mmd">${svg}</div>`);
        } catch {
          html = html.replace(b.key, `<pre><code>${b.code}</code></pre>`);
        }
      }
    } catch {
      for (const b of mermaidBlocks) {
        html = html.replace(b.key, `<pre><code>${b.code}</code></pre>`);
      }
    }
  }

  const sanitized = DOMPurify.sanitize(html, {
    ADD_TAGS: ['svg', 'g', 'path', 'rect', 'circle', 'line', 'polygon', 'polyline', 'text', 'tspan', 'marker', 'defs', 'style', 'foreignObject'],
    ADD_ATTR: ['viewBox', 'd', 'fill', 'stroke', 'stroke-width', 'x', 'y', 'width', 'height', 'transform', 'class', 'style', 'marker-end'],
    FORBID_TAGS: ['script', 'iframe', 'object', 'embed'],
  });

  // Parse DOM & inline authenticated internal images as data URLs (§13.4)
  const parser = new DOMParser();
  const doc = parser.parseFromString(`<div>${sanitized}</div>`, 'text/html');
  const root = doc.body.firstElementChild as HTMLElement;

  const imgs = Array.from(root.querySelectorAll('img'));
  for (const img of imgs) {
    const src = (img.getAttribute('src') || '').trim();
    if (/^\/api\/assets\/ast_[0-9a-f]{32}$/.test(src)) {
      try {
        const resp = await fetch(src, { credentials: 'include' });
        if (resp.ok) {
          const blob = await resp.blob();
          const dataUrl = await blobToDataUrl(blob);
          img.setAttribute('src', dataUrl);
          continue;
        }
      } catch {
        // fall through to placeholder
      }
      const placeholder = doc.createElement('div');
      placeholder.className = 'exp-missing';
      placeholder.textContent = `[图片不可访问: ${img.getAttribute('alt') || src}]`;
      img.replaceWith(placeholder);
    } else if (!src.startsWith('data:image/')) {
      // Never embed untrusted external image URLs in offline export
      const placeholder = doc.createElement('div');
      placeholder.className = 'exp-missing';
      placeholder.textContent = `[外部图片已跳过: ${img.getAttribute('alt') || src}]`;
      img.replaceWith(placeholder);
    }
  }

  return root.innerHTML;
}

function buildStandaloneCss(theme: 'dark' | 'light'): string {
  const dark = theme === 'dark';
  return `
    body { margin: 0; padding: 36px 28px; background: ${dark ? '#000000' : '#F4F4F2'}; color: ${dark ? '#FEFEFE' : '#1B1B1B'}; font-family: 'Noto Sans SC', -apple-system, BlinkMacSystemFont, sans-serif; line-height: 1.7; }
    .exp-shell { max-width: 920px; margin: 0 auto; background: ${dark ? '#202020' : '#FFFFFF'}; border: 1px solid ${dark ? '#555555' : '#CCCCCC'}; border-top: 4px solid #0098DC; padding: 32px; }
    h1 { font-size: 24px; border-bottom: 1px solid ${dark ? '#555555' : '#DDDDDD'}; padding-bottom: 8px; margin-top: 0; }
    h2 { font-size: 19px; border-left: 4px solid #0098DC; padding-left: 10px; margin-top: 28px; }
    blockquote { margin: 14px 0; padding: 10px 14px; background: ${dark ? '#1B1B1B' : '#F0F0EC'}; border-left: 3px solid #FED800; }
    pre { background: ${dark ? '#141516' : '#F2F2EE'}; border: 1px solid ${dark ? '#434343' : '#CCCCCC'}; padding: 12px; overflow-x: auto; font-size: 13px; }
    code { font-family: ui-monospace, Menlo, Consolas, monospace; font-size: 13px; }
    table { width: 100%; border-collapse: collapse; margin: 14px 0; font-size: 14px; }
    th, td { border: 1px solid ${dark ? '#555555' : '#CCCCCC'}; padding: 8px 10px; text-align: left; }
    th { background: ${dark ? '#1B1B1B' : '#EAEAE6'}; }
    img { max-width: 100%; height: auto; display: block; margin: 12px 0; border: 1px solid ${dark ? '#555555' : '#CCCCCC'}; }
    .exp-mmd { background: ${dark ? '#1B1B1B' : '#FAFAFA'}; padding: 14px; margin: 14px 0; border: 1px solid ${dark ? '#434343' : '#CCCCCC'}; }
    .exp-mmd svg { max-width: 100%; height: auto; }
    .exp-missing { padding: 8px 12px; border: 1px solid #FE7800; color: #FE7800; font-size: 13px; margin: 10px 0; }
    .exp-brand { margin-top: 28px; padding-top: 12px; border-top: 1px solid ${dark ? '#555555' : '#DDDDDD'}; font-size: 11px; letter-spacing: 0.08em; color: #898989; }
  `;
}

export async function exportStandaloneHtml(card: CardDetail, opts: ExportOptions): Promise<void> {
  const built = buildExportMarkdown(card, opts);
  const bodyHtml = await renderExportHtmlFragment(built.markdown, opts.theme);
  const brandFooter = opts.showBrand
    ? `<div class="exp-brand">BOULE // ΒΟΥΛΗ PROBOULEUMA EXPORT · ${new Date().toISOString()}</div>`
    : '';
  const fullHtml = `<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>${built.title.replace(/</g, '&lt;')}</title>
  <style>${buildStandaloneCss(opts.theme)}</style>
</head>
<body>
  <article class="exp-shell">
    ${bodyHtml}
    ${brandFooter}
  </article>
</body>
</html>`;
  const slug = built.title.replace(/[^\w\u4e00-\u9fa5-]+/g, '_').slice(0, 48) || 'boule-export';
  downloadTextFile(fullHtml, `${slug}.html`, 'text/html;charset=utf-8');
}

/** §13.5 Client-side Long-Image Export (750 / 1080 / 1440 / 1920 px, PNG/JPEG, automatic segmentation for tall docs). */
export async function exportLongImage(
  card: CardDetail,
  opts: ExportOptions,
): Promise<{ parts: number }> {
  const built = buildExportMarkdown(card, opts);
  const bodyHtml = await renderExportHtmlFragment(built.markdown, opts.theme);
  const dark = opts.theme === 'dark';

  // Mount isolated offscreen container (zero UI buttons or nav chrome, §13.5)
  const host = document.createElement('div');
  host.style.position = 'fixed';
  host.style.left = '-99999px';
  host.style.top = '0';
  host.style.width = `${opts.width}px`;
  host.style.background = dark ? '#000000' : '#F4F4F2';
  host.style.color = dark ? '#FEFEFE' : '#1B1B1B';
  host.style.padding = '36px';
  host.style.zIndex = '-1';

  const styleEl = document.createElement('style');
  styleEl.textContent = buildStandaloneCss(opts.theme);
  host.appendChild(styleEl);

  const shell = document.createElement('article');
  shell.className = 'exp-shell';
  shell.style.maxWidth = 'none';
  shell.innerHTML =
    bodyHtml +
    (opts.showBrand
      ? `<div class="exp-brand">BOULE // ΒΟΥΛΗ PROBOULEUMA · ${new Date().toLocaleDateString('zh-CN')}</div>`
      : '');
  host.appendChild(shell);
  document.body.appendChild(host);

  try {
    // Wait for fonts & decoded inline images (§13.4 step 6)
    if (document.fonts?.ready) {
      await document.fonts.ready;
    }
    const imgs = Array.from(shell.querySelectorAll('img'));
    await Promise.all(
      imgs.map((img) =>
        img.decode ? img.decode().catch(() => undefined) : Promise.resolve(),
      ),
    );

    const slug = built.title.replace(/[^\w\u4e00-\u9fa5-]+/g, '_').slice(0, 48) || 'boule-export';
    const ext = opts.imageFormat === 'jpeg' ? 'jpg' : 'png';
    const MAX_SLICE_HEIGHT = 5800; // Safe across iOS Safari & desktop canvas limits (§13.5)
    const totalHeight = host.scrollHeight;

    const renderNode = async (el: HTMLElement, suffix: string) => {
      const renderFn = opts.imageFormat === 'jpeg' ? toJpeg : toPng;
      const dataUrl = await renderFn(el, {
        width: opts.width,
        pixelRatio: opts.width >= 1440 ? 1 : 1.5,
        backgroundColor: dark ? '#000000' : '#F4F4F2',
        quality: 0.92,
      });
      const resp = await fetch(dataUrl);
      const blob = await resp.blob();
      downloadBlob(blob, `${slug}${suffix}.${ext}`);
    };

    if (totalHeight <= MAX_SLICE_HEIGHT) {
      await renderNode(host, '');
      return { parts: 1 };
    }

    // Segment tall documents by top-level children so no content is silently clipped (§13.5)
    const children = Array.from(shell.children);
    const chunks: HTMLElement[][] = [];
    let currentChunk: HTMLElement[] = [];
    let currentH = 0;

    for (const child of children) {
      const el = child as HTMLElement;
      const h = el.offsetHeight + 16;
      if (currentChunk.length > 0 && currentH + h > MAX_SLICE_HEIGHT) {
        chunks.push(currentChunk);
        currentChunk = [];
        currentH = 0;
      }
      currentChunk.push(el);
      currentH += h;
    }
    if (currentChunk.length > 0) chunks.push(currentChunk);

    for (let i = 0; i < chunks.length; i++) {
      const segHost = document.createElement('div');
      segHost.style.position = 'fixed';
      segHost.style.left = '-99999px';
      segHost.style.top = '0';
      segHost.style.width = `${opts.width}px`;
      segHost.style.background = dark ? '#000000' : '#F4F4F2';
      segHost.style.color = dark ? '#FEFEFE' : '#1B1B1B';
      segHost.style.padding = '36px';
      const segStyle = document.createElement('style');
      segStyle.textContent = buildStandaloneCss(opts.theme);
      segHost.appendChild(segStyle);

      const segShell = document.createElement('article');
      segShell.className = 'exp-shell';
      segShell.style.maxWidth = 'none';
      for (const node of chunks[i]) {
        segShell.appendChild(node.cloneNode(true));
      }
      const pager = document.createElement('div');
      pager.className = 'exp-brand';
      pager.textContent = `PAGE ${i + 1} / ${chunks.length}`;
      segShell.appendChild(pager);
      segHost.appendChild(segShell);
      document.body.appendChild(segHost);
      try {
        await renderNode(segHost, `_part${i + 1}`);
      } finally {
        segHost.remove();
      }
    }
    return { parts: chunks.length };
  } finally {
    host.remove();
  }
}
