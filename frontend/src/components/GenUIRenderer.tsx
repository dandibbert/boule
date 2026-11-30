/** Milestone B GenUI Renderer (§12): Strictly 4 registered declarative components + safe fallback. */

import React from 'react';

const MAX_JSON_BYTES = 16384;
const ALLOWED_TYPES = new Set(['metric_grid', 'comparison', 'bar_chart', 'callout']);

interface GenUIBase {
  version?: number;
  type?: string;
  title?: string;
  fallback?: string;
  [key: string]: unknown;
}

export function downgradeGenUIToMarkdown(rawJson: string): string {
  try {
    const obj = JSON.parse(rawJson) as GenUIBase;
    if (typeof obj.fallback === 'string' && obj.fallback.trim()) {
      return obj.title ? `**${obj.title}**\n\n${obj.fallback}` : obj.fallback;
    }
    if (obj.type === 'metric_grid' && Array.isArray(obj.items)) {
      const lines = obj.items.map(
        (it: Record<string, unknown>) =>
          `- **${String(it.label ?? '')}**: ${String(it.value ?? '')}${it.delta ? ` (${String(it.delta)})` : ''}`,
      );
      return `${obj.title ? `### ${obj.title}\n\n` : ''}${lines.join('\n')}`;
    }
    if (obj.type === 'comparison' && Array.isArray(obj.columns) && Array.isArray(obj.rows)) {
      const cols = obj.columns.map(String);
      const header = `| 维度 | ${cols.join(' | ')} |`;
      const sep = `| --- | ${cols.map(() => '---').join(' | ')} |`;
      const body = obj.rows
        .map((r: Record<string, unknown>) => {
          const vals = Array.isArray(r.values) ? r.values.map(String) : [];
          return `| ${String(r.criterion ?? '')} | ${vals.join(' | ')} |`;
        })
        .join('\n');
      return `${obj.title ? `### ${obj.title}\n\n` : ''}${header}\n${sep}\n${body}`;
    }
    if (obj.type === 'bar_chart' && Array.isArray(obj.data)) {
      const unit = obj.unit ? String(obj.unit) : '';
      const lines = obj.data.map(
        (d: Record<string, unknown>) => `- **${String(d.label ?? '')}**: ${String(d.value ?? 0)}${unit}`,
      );
      return `${obj.title ? `### ${obj.title}\n\n` : ''}${lines.join('\n')}`;
    }
    if (obj.type === 'callout') {
      return `> **${String(obj.title || obj.tone || 'NOTE')}**: ${String(obj.body || '')}`;
    }
  } catch {
    // fall through
  }
  return `\`\`\`json\n${rawJson}\n\`\`\``;
}

export const GenUIRenderer: React.FC<{ rawJson: string }> = ({ rawJson }) => {
  if (rawJson.length > MAX_JSON_BYTES) {
    return (
      <div className="ak-genui-block">
        <div className="t-caption">GENUI BLOCK EXCEEDED SIZE LIMIT — FALLBACK SOURCE</div>
        <pre>
          <code>{rawJson.slice(0, 1200)}...</code>
        </pre>
      </div>
    );
  }

  let parsed: GenUIBase;
  try {
    const val = JSON.parse(rawJson);
    if (!val || typeof val !== 'object' || Array.isArray(val)) {
      throw new Error('Root must be a JSON object');
    }
    parsed = val as GenUIBase;
  } catch {
    return (
      <div className="ak-genui-block">
        <div className="t-caption">INVALID GENUI JSON — RAW SOURCE</div>
        <pre>
          <code>{rawJson}</code>
        </pre>
      </div>
    );
  }

  const type = String(parsed.type || '');
  if (!ALLOWED_TYPES.has(type)) {
    return (
      <div className="ak-genui-block">
        <div className="ak-genui-title">
          <span>{parsed.title || `未注册组件: ${type || 'UNKNOWN'}`}</span>
          <span className="ak-badge">FALLBACK</span>
        </div>
        {typeof parsed.fallback === 'string' && parsed.fallback.trim() ? (
          <div style={{ whiteSpace: 'pre-wrap', fontSize: 14 }}>{parsed.fallback}</div>
        ) : (
          <pre>
            <code>{rawJson}</code>
          </pre>
        )}
      </div>
    );
  }

  if (type === 'metric_grid') {
    const items = Array.isArray(parsed.items) ? parsed.items.slice(0, 24) : [];
    return (
      <div className="ak-genui-block">
        {parsed.title && (
          <div className="ak-genui-title">
            <span>{String(parsed.title)}</span>
            <span className="ak-badge ak-badge-blue">METRIC GRID</span>
          </div>
        )}
        <div className="ak-genui-metric-grid">
          {items.map((it: Record<string, unknown>, idx: number) => {
            const tone = String(it.tone || 'neutral');
            const colorMap: Record<string, string> = {
              positive: 'var(--ak-accent-green)',
              warning: 'var(--ak-brand-yellow)',
              danger: 'var(--ak-danger-red)',
              neutral: 'var(--ak-currency-blue)',
            };
            return (
              <div className="ak-genui-metric" key={idx}>
                <div className="t-caption">{String(it.label ?? '')}</div>
                <div
                  className="ak-genui-metric-val"
                  style={{ color: colorMap[tone] || 'var(--ak-currency-blue)' }}
                >
                  {String(it.value ?? '—')}
                </div>
                {it.delta !== undefined && it.delta !== null && (
                  <div className="t-caption" style={{ marginTop: 4 }}>
                    {String(it.delta)}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      </div>
    );
  }

  if (type === 'comparison') {
    const columns = Array.isArray(parsed.columns) ? parsed.columns.map(String).slice(0, 10) : [];
    const rows = Array.isArray(parsed.rows) ? parsed.rows.slice(0, 40) : [];
    return (
      <div className="ak-genui-block">
        {parsed.title && (
          <div className="ak-genui-title">
            <span>{String(parsed.title)}</span>
            <span className="ak-badge ak-badge-gold">COMPARISON</span>
          </div>
        )}
        <div style={{ overflowX: 'auto' }}>
          <table>
            <thead>
              <tr>
                <th>维度</th>
                {columns.map((c, i) => (
                  <th key={i}>{c}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((r: Record<string, unknown>, i: number) => {
                const vals = Array.isArray(r.values) ? r.values : [];
                return (
                  <tr key={i}>
                    <td style={{ fontWeight: 600 }}>{String(r.criterion ?? '')}</td>
                    {columns.map((_, ci) => (
                      <td key={ci}>{String(vals[ci] ?? '—')}</td>
                    ))}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>
    );
  }

  if (type === 'bar_chart') {
    const data = Array.isArray(parsed.data) ? parsed.data.slice(0, 24) : [];
    const unit = parsed.unit ? String(parsed.unit) : '';
    const maxVal = Math.max(
      1,
      ...data.map((d: Record<string, unknown>) => Math.abs(Number(d.value) || 0)),
    );
    return (
      <div className="ak-genui-block">
        {parsed.title && (
          <div className="ak-genui-title">
            <span>{String(parsed.title)}</span>
            <span className="ak-badge ak-badge-gold">BAR CHART</span>
          </div>
        )}
        <div>
          {data.map((d: Record<string, unknown>, idx: number) => {
            const num = Number(d.value) || 0;
            const pct = Math.min(100, Math.max(0, (Math.abs(num) / maxVal) * 100));
            return (
              <div className="ak-genui-bar-row" key={idx}>
                <div style={{ fontSize: 13, color: 'var(--ak-ink-light-2)' }}>
                  {String(d.label ?? '')}
                </div>
                <div className="ak-progress-track">
                  <div className="ak-progress-fill" style={{ width: `${pct}%` }} />
                </div>
                <div className="t-tech" style={{ textAlign: 'right', fontSize: 14 }}>
                  {num}
                  {unit}
                </div>
              </div>
            );
          })}
        </div>
      </div>
    );
  }

  // callout
  const tone = ['info', 'warning', 'danger', 'success'].includes(String(parsed.tone || ''))
    ? String(parsed.tone)
    : 'info';
  return (
    <div className="ak-genui-block" style={{ padding: 0, overflow: 'hidden' }}>
      <div className="ak-genui-callout" data-tone={tone}>
        {parsed.title && (
          <div style={{ fontWeight: 700, marginBottom: 6, fontSize: 15 }}>
            {String(parsed.title)}
          </div>
        )}
        <div style={{ whiteSpace: 'pre-wrap', fontSize: 14, color: 'var(--ak-ink-light-2)' }}>
          {String(parsed.body ?? parsed.fallback ?? '')}
        </div>
      </div>
    </div>
  );
};
