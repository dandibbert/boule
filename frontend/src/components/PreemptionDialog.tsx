/** Explicit Owner Preemption Warning Dialog (§8.6). */

import React from 'react';
import { AlertTriangle } from 'lucide-react';
import type { ActiveResearcher } from '../lib/api';
import { formatRemainingMinutes } from '../lib/format';

export interface PreemptionPromptState {
  title: string;
  description: string;
  activeLeases: ActiveResearcher[];
  incompleteCount: number;
  onConfirm: () => Promise<void>;
}

export const PreemptionDialog: React.FC<{
  prompt: PreemptionPromptState | null;
  onCancel: () => void;
}> = ({ prompt, onCancel }) => {
  if (!prompt) return null;

  return (
    <div className="ak-modal-backdrop" onClick={onCancel}>
      <div className="ak-dialog ak-dialog-danger" onClick={(e) => e.stopPropagation()}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginBottom: 12 }}>
          <AlertTriangle size={22} color="var(--ak-danger-red)" />
          <div>
            <div className="t-caption" style={{ color: 'var(--ak-danger-red)' }}>
              PREEMPTION WARNING // 轮次抢占确认
            </div>
            <h3 style={{ margin: '2px 0 0', fontSize: 18 }}>{prompt.title}</h3>
          </div>
        </div>

        <p style={{ margin: '0 0 14px', fontSize: 14, color: 'var(--ak-ink-light-2)' }}>
          {prompt.description}
        </p>

        {prompt.activeLeases.length > 0 ? (
          <div className="ak-panel-deep" style={{ borderColor: 'var(--ak-danger-red)', marginBottom: 16 }}>
            <div style={{ fontSize: 13, fontWeight: 700, color: 'var(--ak-danger-red)', marginBottom: 8 }}>
              当前存在 {prompt.activeLeases.length} 个有效租约 — 抢占将立即取消未完成工作项并使租约硬失效，可能浪费 Agent 正在进行的研究：
            </div>
            {prompt.activeLeases.map((l) => (
              <div
                key={l.work_item_id}
                style={{ display: 'flex', justifyContent: 'space-between', fontSize: 13, padding: '4px 0' }}
              >
                <span>{l.agent_name || l.agent_id}</span>
                <span className="t-tech" style={{ color: 'var(--ak-brand-yellow)' }}>
                  {formatRemainingMinutes(l.lease_expires_at)}
                </span>
              </div>
            ))}
          </div>
        ) : (
          <div className="ak-panel-deep" style={{ marginBottom: 16, fontSize: 13 }}>
            本操作将关闭当前活动轮次并取消 {prompt.incompleteCount} 个未完成工作项。所有已提交的正式回复将被完整保留。
          </div>
        )}

        <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 10 }}>
          <button type="button" className="ak-btn ak-btn-secondary" onClick={onCancel}>
            暂不操作
          </button>
          <button
            type="button"
            className="ak-btn ak-btn-danger"
            onClick={() => {
              void prompt.onConfirm();
            }}
          >
            确认抢占并继续
          </button>
        </div>
      </div>
    </div>
  );
};
