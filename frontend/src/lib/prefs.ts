/** Browser-persisted UI preferences (localStorage) for Icon/Text mode, Inbox Simple/Full mode, and Theme. */

export type UiMode = 'icon' | 'text';
export type InboxMode = 'simple' | 'full';
export type ThemeMode = 'dark' | 'light';

const KEY_UI_MODE = 'boule_ui_mode';
const KEY_INBOX_MODE = 'boule_inbox_mode';
const KEY_THEME = 'boule_theme';

export function loadUiMode(): UiMode {
  try {
    const v = localStorage.getItem(KEY_UI_MODE);
    if (v === 'icon' || v === 'text') return v;
  } catch {
    // ignore
  }
  return 'icon';
}

export function saveUiMode(mode: UiMode): void {
  try {
    localStorage.setItem(KEY_UI_MODE, mode);
  } catch {
    // ignore
  }
}

export function loadInboxMode(): InboxMode {
  try {
    const v = localStorage.getItem(KEY_INBOX_MODE);
    if (v === 'simple' || v === 'full') return v;
  } catch {
    // ignore
  }
  return 'simple';
}

export function saveInboxMode(mode: InboxMode): void {
  try {
    localStorage.setItem(KEY_INBOX_MODE, mode);
  } catch {
    // ignore
  }
}

export function loadSavedTheme(): ThemeMode | null {
  try {
    const v = localStorage.getItem(KEY_THEME);
    if (v === 'dark' || v === 'light') return v;
  } catch {
    // ignore
  }
  return null;
}

export function saveTheme(theme: ThemeMode): void {
  try {
    localStorage.setItem(KEY_THEME, theme);
  } catch {
    // ignore
  }
}
