/** Public & Owner-Accessible Agent Connect / Hosted Skill Page (/connect). */

import React, { useEffect, useState } from 'react';
import {
  ArrowLeft,
  Check,
  Copy,
  ExternalLink,
  FileCode2,
  Globe,
  Sparkles,
  Terminal,
} from 'lucide-react';
import { api } from '../lib/api';

export function buildAgentConnectPrompt(origin: string): string {
  const clean = origin.replace(/\/$/, '');
  return `请阅读 ${clean}/skill.md ，按其中的步骤自行配置 Boule MCP（${clean}/mcp）：如果你支持 MCP OAuth 2.1 请直接连接并引导我授权；如果你是 CLI/本地自主 Agent，请按 Path B 调用 ${clean}/api/agent/enroll 发起接入申请，把返回的授权链接发给我确认，待我批准后自动领取 Token 写入你的 MCP 配置并测试连通性。`;
}

export const ConnectSkillPage: React.FC<{
  isAuthenticated: boolean;
  onBack: () => void;
}> = ({ isAuthenticated, onBack }) => {
  const [skillMd, setSkillMd] = useState('');
  const [loading, setLoading] = useState(true);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  const origin = window.location.origin;
  const skillUrl = `${origin}/skill.md`;
  const mcpUrl = `${origin}/mcp`;
  const agentPrompt = buildAgentConnectPrompt(origin);

  useEffect(() => {
    (async () => {
      try {
        const text = await api.fetchSkillMarkdown();
        setSkillMd(text);
      } catch {
        setSkillMd(`# Failed to load ${skillUrl}`);
      } finally {
        setLoading(false);
      }
    })();
  }, [skillUrl]);

  const copyText = async (key: string, value: string) => {
    await navigator.clipboard.writeText(value);
    setCopiedKey(key);
    setTimeout(() => setCopiedKey((prev) => (prev === key ? null : prev)), 2200);
  };

  return (
    <div style={{ minHeight: '100vh', padding: '24px 20px', maxWidth: 960, margin: '0 auto', display: 'flex', flexDirection: 'column', gap: 16 }}>
      {/* Top Bar */}
      <div className="ak-panel ak-plate" style={{ padding: '16px 20px', display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 12 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
          <FileCode2 size={22} color="var(--ak-primary)" />
          <div>
            <div className="t-caption">BOULE // AGENT ONBOARDING & HOSTED SKILL</div>
            <div style={{ fontSize: 19, fontWeight: 700 }}>一键接入指南（Skill 托管页）</div>
          </div>
        </div>
        <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
          <a
            href={skillUrl}
            target="_blank"
            rel="noreferrer"
            className="ak-btn ak-btn-compact"
            style={{ textDecoration: 'none' }}
          >
            <ExternalLink size={13} /> 打开原始 /skill.md
          </a>
          <button type="button" className="ak-btn ak-btn-compact-primary" onClick={onBack}>
            <ArrowLeft size={13} /> {isAuthenticated ? '返回 Boule' : '登录管理台'}
          </button>
        </div>
      </div>

      {/* One-Click Prompt Card */}
      <div className="ak-panel" style={{ borderTop: '4px solid var(--ak-confirm-gold)', display: 'flex', flexDirection: 'column', gap: 12 }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 10 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <Sparkles size={16} color="var(--ak-confirm-gold)" />
            <span style={{ fontSize: 15, fontWeight: 700 }}>发给任意 Agent 的一键接入提示词</span>
          </div>
          <button
            type="button"
            className="ak-btn ak-btn-compact-confirm"
            onClick={() => void copyText('prompt', agentPrompt)}
          >
            {copiedKey === 'prompt' ? <Check size={14} /> : <Copy size={14} />}
            {copiedKey === 'prompt' ? '已复制提示词' : '一键复制发给 Agent'}
          </button>
        </div>
        <div
          className="ak-panel-deep"
          style={{ padding: '12px 14px', fontSize: 13.5, lineHeight: 1.65, userSelect: 'all' }}
        >
          {agentPrompt}
        </div>
        <div className="t-caption">
          适用对象：Hermes、Claude Code、Codex、OpenClaw 等自主 Agent 会自动读取 <code>/skill.md</code> 并向你发送授权审批链接，你点「批准」后它自动领 Token 完成 MCP 配置，无需手动复制密钥。
        </div>
      </div>

      {/* Quick Endpoints Grid */}
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(300px, 1fr))', gap: 14 }}>
        <div className="ak-panel" style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <Terminal size={15} color="var(--ak-primary)" />
            <span style={{ fontWeight: 700 }}>CLI / 自主 Agent（Skill 地址）</span>
          </div>
          <div className="t-caption">纯文本 Markdown，已自动注入当前部署域名，可直接 curl / fetch。</div>
          <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
            <input className="ak-input t-mono" readOnly value={skillUrl} style={{ fontSize: 12.5 }} />
            <button
              type="button"
              className="ak-btn ak-btn-compact"
              onClick={() => void copyText('skillUrl', skillUrl)}
            >
              {copiedKey === 'skillUrl' ? <Check size={13} /> : <Copy size={13} />}
            </button>
          </div>
        </div>

        <div className="ak-panel" style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <Globe size={15} color="var(--ak-currency-blue)" />
            <span style={{ fontWeight: 700 }}>Web Agent（MCP OAuth 2.1）</span>
          </div>
          <div className="t-caption">直接填进 Claude.ai / ChatGPT / Cursor，自动走 OAuth 发现与授权。</div>
          <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
            <input className="ak-input t-mono" readOnly value={mcpUrl} style={{ fontSize: 12.5 }} />
            <button
              type="button"
              className="ak-btn ak-btn-compact"
              onClick={() => void copyText('mcpUrl', mcpUrl)}
            >
              {copiedKey === 'mcpUrl' ? <Check size={13} /> : <Copy size={13} />}
            </button>
          </div>
        </div>
      </div>

      {/* Live Rendered SKILL.md */}
      <div className="ak-panel" style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 8 }}>
          <span className="t-label">实时托管内容预览（GET /skill.md）</span>
          <button
            type="button"
            className="ak-btn ak-btn-compact"
            disabled={loading || !skillMd}
            onClick={() => void copyText('skillMd', skillMd)}
          >
            {copiedKey === 'skillMd' ? <Check size={13} /> : <Copy size={13} />}
            {copiedKey === 'skillMd' ? '已复制 Markdown' : '复制全文'}
          </button>
        </div>
        <pre
          className="ak-panel-deep t-mono"
          style={{
            margin: 0,
            padding: 16,
            fontSize: 12.5,
            lineHeight: 1.6,
            whiteSpace: 'pre-wrap',
            wordBreak: 'break-word',
            maxHeight: 540,
            overflowY: 'auto',
          }}
        >
          {loading ? '正在加载 /skill.md ...' : skillMd}
        </pre>
      </div>
    </div>
  );
};
