/** Functional domain labels, swimlane metadata, and Arknights tier colour mapping. */

export const SWIMLANES = [
  {
    id: 'pending',
    label: '待处理',
    en: 'PENDING',
    tierColor: 'var(--ak-tier-1)',
    hint: '等待 Agent 自主认领',
  },
  {
    id: 'researching',
    label: '研究中',
    en: 'RESEARCHING',
    tierColor: 'var(--ak-tier-3)',
    hint: '首次研究持有有效租约',
  },
  {
    id: 'waiting_second_opinion',
    label: '等待第二意见',
    en: '2ND OPINION',
    tierColor: 'var(--ak-tier-4)',
    hint: '已有独立回复，等待额外研究',
  },
  {
    id: 'reviewing',
    label: '评审中',
    en: 'REVIEWING',
    tierColor: 'var(--ak-tier-5)',
    hint: '人工评审 / 竞稿 / 综合进行中',
  },
  {
    id: 'resolved_pending_review',
    label: '待审核',
    en: 'TO REVIEW',
    tierColor: 'var(--ak-tier-6)',
    hint: '研究阶段结束，等待人工审核',
  },
  {
    id: 'archived',
    label: '已归档',
    en: 'ARCHIVED',
    tierColor: 'var(--ak-ink-muted)',
    hint: '已完成处理并归档',
  },
] as const;

export const CARD_TYPE_LABELS: Record<string, string> = {
  unclassified: '未分类',
  question: '疑问',
  requirement: '需求',
  idea: '想法',
};

export const DEFAULT_CARD_TYPES = [
  { key: 'unclassified', label: '未分类', tone: 'blue' as const },
  { key: 'question', label: '疑问', tone: 'violet' as const },
  { key: 'requirement', label: '需求', tone: 'gold' as const },
  { key: 'idea', label: '想法', tone: 'green' as const },
];

export function resolveCardTypeLabel(
  key: string,
  cardTypes?: { key: string; label: string }[],
): string {
  const found = cardTypes?.find((t) => t.key === key);
  if (found) return found.label;
  return CARD_TYPE_LABELS[key] || key;
}

export function resolveToneBadgeClass(tone?: string): string {
  if (!tone) return 'ak-badge-blue';
  if (tone === 'danger') return 'ak-badge-red';
  return `ak-badge-${tone}`;
}

export const PRIORITY_META: Record<string, { label: string; color: string }> = {
  low: { label: 'LOW', color: 'var(--ak-tier-2)' },
  medium: { label: 'MED', color: 'var(--ak-tier-3)' },
  high: { label: 'HIGH', color: 'var(--ak-tier-5)' },
  critical: { label: 'CRIT', color: 'var(--ak-tier-6)' },
};

export const REVIEW_MODE_LABELS: Record<string, { zh: string; en: string; desc: string }> = {
  blind_research: {
    zh: '独立盲审',
    en: 'BLIND RESEARCH',
    desc: '独立研究，不读取其他 Agent 回复',
  },
  competition: {
    zh: '竞稿迭代',
    en: 'COMPETITION',
    desc: '开放指定历史方案，本轮新增回复仍然密封',
  },
  review: {
    zh: '定向评审',
    en: 'REVIEW',
    desc: '针对指定方案开展核查与评审',
  },
  synthesis: {
    zh: '综合评估',
    en: 'SYNTHESIS',
    desc: '综合多份方案，比较风险成本并给出推荐 Spec',
  },
};

export const REPLY_KIND_LABELS: Record<string, string> = {
  solution: '方案',
  spec: 'Spec',
  research: '调研',
  review: '评审',
  synthesis: '综合',
};

export function formatTime(iso: string | null | undefined): string {
  if (!iso) return '—';
  try {
    const d = new Date(iso);
    return d.toLocaleString('zh-CN', {
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
      hour12: false,
    });
  } catch {
    return iso;
  }
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

export function formatRemainingMinutes(iso: string | null | undefined): string {
  if (!iso) return '';
  const diffMs = new Date(iso).getTime() - Date.now();
  const mins = Math.ceil(diffMs / 60000);
  if (mins <= 0) return '超时(宽限)';
  return `${mins}m`;
}
