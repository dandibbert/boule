/** IndexedDB client-side draft storage with temp-asset tracking & TTL touch (§5.1, §11.3). */

const DB_NAME = 'boule_drafts_v1';
const STORE_NAME = 'drafts';

export interface LocalDraft {
  key: string;
  title: string;
  content: string;
  card_type: 'unclassified' | 'question' | 'requirement' | 'idea';
  tags: string[];
  priority: string;
  auto_research_enabled: boolean;
  asset_ids: string[];
  updated_at: number;
}

const ASSET_ID_RE = /(?:\/api\/assets\/|boule-asset:\/\/)(ast_[0-9a-f]{32})/g;

export function extractAssetIds(markdown: string): string[] {
  const found = new Set<string>();
  let m: RegExpExecArray | null;
  const re = new RegExp(ASSET_ID_RE.source, 'g');
  while ((m = re.exec(markdown || '')) !== null) {
    found.add(m[1]);
  }
  return Array.from(found);
}

function openDb(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open(DB_NAME, 1);
    req.onupgradeneeded = () => {
      const db = req.result;
      if (!db.objectStoreNames.contains(STORE_NAME)) {
        db.createObjectStore(STORE_NAME, { keyPath: 'key' });
      }
    };
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}

export async function saveDraft(draft: LocalDraft): Promise<void> {
  try {
    const db = await openDb();
    await new Promise<void>((resolve, reject) => {
      const tx = db.transaction(STORE_NAME, 'readwrite');
      tx.objectStore(STORE_NAME).put(draft);
      tx.oncomplete = () => resolve();
      tx.onerror = () => reject(tx.error);
    });
    db.close();
  } catch {
    // Fallback to localStorage if IndexedDB is restricted
    try {
      localStorage.setItem(`boule_draft_${draft.key}`, JSON.stringify(draft));
    } catch {
      // ignore quota errors
    }
  }
}

export async function loadDraft(key: string): Promise<LocalDraft | null> {
  try {
    const db = await openDb();
    const res = await new Promise<LocalDraft | null>((resolve, reject) => {
      const tx = db.transaction(STORE_NAME, 'readonly');
      const req = tx.objectStore(STORE_NAME).get(key);
      req.onsuccess = () => resolve((req.result as LocalDraft) || null);
      req.onerror = () => reject(req.error);
    });
    db.close();
    if (res) return res;
  } catch {
    // fallback below
  }
  try {
    const raw = localStorage.getItem(`boule_draft_${key}`);
    return raw ? (JSON.parse(raw) as LocalDraft) : null;
  } catch {
    return null;
  }
}

export async function clearDraft(key: string): Promise<void> {
  try {
    const db = await openDb();
    await new Promise<void>((resolve, reject) => {
      const tx = db.transaction(STORE_NAME, 'readwrite');
      tx.objectStore(STORE_NAME).delete(key);
      tx.oncomplete = () => resolve();
      tx.onerror = () => reject(tx.error);
    });
    db.close();
  } catch {
    // ignore
  }
  try {
    localStorage.removeItem(`boule_draft_${key}`);
  } catch {
    // ignore
  }
}
