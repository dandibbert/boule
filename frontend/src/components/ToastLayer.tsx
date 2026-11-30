/** Shared Arknights Float Toast Layer. */

import React from 'react';
import { X } from 'lucide-react';

export interface ToastItem {
  id: number;
  message: string;
  tone: 'normal' | 'gold' | 'danger';
}

export const ToastLayer: React.FC<{
  toasts: ToastItem[];
  onDismiss: (id: number) => void;
}> = ({ toasts, onDismiss }) => {
  if (!toasts.length) return null;
  return (
    <div className="ak-toast-stack no-print">
      {toasts.map((t) => (
        <div className="ak-toast" key={t.id} data-tone={t.tone}>
          <span>{t.message}</span>
          <button
            type="button"
            onClick={() => onDismiss(t.id)}
            style={{ background: 'none', border: 'none', color: 'var(--ak-ink-disabled)', cursor: 'pointer', padding: 2 }}
          >
            <X size={14} />
          </button>
        </div>
      ))}
    </div>
  );
};
