/** Secure client-side Markdown renderer: GFM + KaTeX + Mermaid + GenUI + External Image Block (§10.3, §11.7, §12). */

import React, { useEffect, useMemo, useRef, useState } from 'react';
import { marked } from 'marked';
import DOMPurify from 'dompurify';
import katex from 'katex';
import 'katex/dist/katex.min.css';
import { GenUIRenderer } from './GenUIRenderer';

const MAX_GENUI_BLOCKS = 12;

type Segment =
  | { kind: 'markdown'; text: string }
  | { kind: 'mermaid'; code: string }
  | { kind: 'genui'; raw: string };

function splitSpecialFences(src: string): Segment[] {
  const segments: Segment[] = [];
  const fenceRe = /```(mermaid|genui)\s*\n([\s\S]*?)```/gi;
  let lastIndex = 0;
  let genuiCount = 0;
  let match: RegExpExecArray | null;

  while ((match = fenceRe.exec(src)) !== null) {
    if (match.index > lastIndex) {
      segments.push({ kind: 'markdown', text: src.slice(lastIndex, match.index) });
    }
    const lang = match[1].toLowerCase();
    const body = match[2].trim();
    if (lang === 'mermaid') {
      segments.push({ kind: 'mermaid', code: body });
    } else if (lang === 'genui' && genuiCount < MAX_GENUI_BLOCKS) {
      genuiCount += 1;
      segments.push({ kind: 'genui', raw: body });
    } else {
      segments.push({ kind: 'markdown', text: match[0] });
    }
    lastIndex = fenceRe.lastIndex;
  }
  if (lastIndex < src.length) {
    segments.push({ kind: 'markdown', text: src.slice(lastIndex) });
  }
  return segments;
}

function renderLatexInHtml(mdText: string): string {
  // Protect fenced code blocks & inline code from math parsing
  const placeholders: string[] = [];
  const stash = (s: string) => {
    const idx = placeholders.length;
    placeholders.push(s);
    return `@@BOULE_CODE_${idx}@@`;
  };

  let safe = mdText.replace(/```[\s\S]*?```/g, stash).replace(/`[^`\n]+`/g, stash);

  // Block math $$...$$
  safe = safe.replace(/\$\$([\s\S]+?)\$\$/g, (_m, expr: string) => {
    try {
      const rendered = katex.renderToString(expr.trim(), {
        displayMode: true,
        throwOnError: false,
      });
      return stash(`<div class="ak-katex-block">${rendered}</div>`);
    } catch {
      return stash(`$$${expr}$$`);
    }
  });

  // Inline math $...$ (avoid currency like $100)
  safe = safe.replace(/(^|[^\\$])\$([^\s$][^$\n]*?[^\s$\\]|[^\s$\\])\$/g, (_m, pre: string, expr: string) => {
    try {
      const rendered = katex.renderToString(expr.trim(), {
        displayMode: false,
        throwOnError: false,
      });
      return `${pre}${stash(rendered)}`;
    } catch {
      return `${pre}$${expr}$`;
    }
  });

  // Normalize boule-asset:// to /api/assets/
  safe = safe.replace(/boule-asset:\/\/(ast_[0-9a-f]{32})/g, '/api/assets/$1');

  // Restore code blocks before marked parses markdown
  safe = safe.replace(/@@BOULE_CODE_(\d+)@@/g, (_m, idxStr: string) => placeholders[Number(idxStr)] ?? '');
  return safe;
}

function renderSafeHtml(mdText: string, expiredAssetIds?: Set<string>): string {
  const prepared = renderLatexInHtml(mdText);
  const rawHtml = marked.parse(prepared, { gfm: true, breaks: true }) as string;

  // Sanitize HTML strictly (§18 XSS defense)
  const clean = DOMPurify.sanitize(rawHtml, {
    ADD_TAGS: ['math', 'semantics', 'mrow', 'mi', 'mo', 'mn', 'msup', 'msub', 'mfrac', 'msqrt', 'mtext', 'annotation'],
    ADD_ATTR: ['class', 'style', 'aria-hidden', 'xmlns', 'encoding', 'target', 'rel'],
    FORBID_TAGS: ['script', 'iframe', 'object', 'embed', 'form'],
    FORBID_ATTR: ['onerror', 'onload', 'onclick', 'onmouseover'],
  });

  // Post-process DOM to block untrusted external images (§11.7) & flag expired temp assets (§11.3)
  const parser = new DOMParser();
  const doc = parser.parseFromString(`<div>${clean}</div>`, 'text/html');
  const root = doc.body.firstElementChild as HTMLElement;

  root.querySelectorAll('a').forEach((a) => {
    const href = a.getAttribute('href') || '';
    if (href.startsWith('http://') || href.startsWith('https://')) {
      a.setAttribute('target', '_blank');
      a.setAttribute('rel', 'noopener noreferrer');
    }
  });

  root.querySelectorAll('img').forEach((img) => {
    const src = (img.getAttribute('src') || '').trim();
    const alt = img.getAttribute('alt') || '图片';
    const internalMatch = src.match(/^\/api\/assets\/(ast_[0-9a-f]{32})$/);
    if (internalMatch) {
      const aid = internalMatch[1];
      if (expiredAssetIds && expiredAssetIds.has(aid)) {
        const notice = doc.createElement('div');
        notice.className = 'ak-asset-expired-box';
        notice.textContent = `⚠ 临时附件已过期 (${alt} / ${aid}) — 请重新上传或移除引用后再提交`;
        img.replaceWith(notice);
      }
      return;
    }
    if (src.startsWith('data:image/png') || src.startsWith('data:image/jpeg') || src.startsWith('data:image/webp') || src.startsWith('data:image/gif')) {
      return;
    }
    // §11.7 & §18: Do NOT auto-load untrusted external images / tracking pixels
    const blocked = doc.createElement('div');
    blocked.className = 'ak-ext-img-blocked';
    blocked.textContent = `已拦截外部图片以防追踪: ${alt} (${src.slice(0, 80)})`;
    img.replaceWith(blocked);
  });

  return root.innerHTML;
}

const MermaidBlock: React.FC<{ code: string }> = ({ code }) => {
  const [svg, setSvg] = useState<string>('');
  const [err, setErr] = useState<string | null>(null);
  const idRef = useRef(`mmd_${Math.random().toString(36).slice(2, 10)}`);

  useEffect(() => {
    let active = true;
    (async () => {
      try {
        const mermaidMod = await import('mermaid');
        const mermaid = mermaidMod.default;
        const isLight = document.documentElement.getAttribute('data-theme') === 'light';
        mermaid.initialize({
          startOnLoad: false,
          securityLevel: 'strict',
          theme: isLight ? 'default' : 'dark',
          themeVariables: isLight
            ? undefined
            : {
                primaryColor: '#313131',
                primaryTextColor: '#FEFEFE',
                primaryBorderColor: '#0098DC',
                lineColor: '#FED800',
                background: '#1B1B1B',
              },
        });
        const { svg: outSvg } = await mermaid.render(idRef.current, code);
        if (active) {
          setSvg(outSvg);
          setErr(null);
        }
      } catch (e) {
        if (active) {
          setErr(e instanceof Error ? e.message : 'Mermaid 渲染失败');
        }
      }
    })();
    return () => {
      active = false;
    };
  }, [code]);

  if (err) {
    return (
      <div className="ak-mermaid-box">
        <div className="t-caption" style={{ color: 'var(--ak-upgrade-orange)', marginBottom: 6 }}>
          MERMAID 降级源码 ({err})
        </div>
        <pre>
          <code>{code}</code>
        </pre>
      </div>
    );
  }

  return (
    <div
      className="ak-mermaid-box"
      data-mermaid-rendered="true"
      dangerouslySetInnerHTML={{ __html: svg }}
    />
  );
};

export const MarkdownRenderer: React.FC<{
  content: string;
  expiredAssetIds?: string[];
  className?: string;
}> = ({ content, expiredAssetIds, className = '' }) => {
  const expiredSet = useMemo(() => new Set(expiredAssetIds || []), [expiredAssetIds]);
  const segments = useMemo(() => splitSpecialFences(content || ''), [content]);

  return (
    <div className={`ak-md ${className}`}>
      {segments.map((seg, idx) => {
        if (seg.kind === 'mermaid') {
          return <MermaidBlock key={idx} code={seg.code} />;
        }
        if (seg.kind === 'genui') {
          return <GenUIRenderer key={idx} rawJson={seg.raw} />;
        }
        return (
          <div
            key={idx}
            dangerouslySetInnerHTML={{ __html: renderSafeHtml(seg.text, expiredSet) }}
          />
        );
      })}
    </div>
  );
};
