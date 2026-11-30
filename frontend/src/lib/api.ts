/** Typed REST API client with automatic CSRF header injection & machine-readable error parsing. */

export interface ApiErrorPayload {
  code: string;
  message: string;
  details?: Record<string, unknown>;
}

export class ApiError extends Error {
  code: string;
  status: number;
  details: Record<string, unknown>;

  constructor(status: number, payload: ApiErrorPayload) {
    super(payload.message || 'Request failed');
    this.status = status;
    this.code = payload.code || 'UNKNOWN_ERROR';
    this.details = payload.details || {};
  }
}

let csrfToken: string | null = null;

export function setCsrfToken(token: string | null): void {
  csrfToken = token;
}

export function getCsrfToken(): string | null {
  return csrfToken;
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const method = (init.method || 'GET').toUpperCase();
  const headers = new Headers(init.headers || {});
  if (method !== 'GET' && method !== 'HEAD' && csrfToken) {
    headers.set('X-CSRF-Token', csrfToken);
  }
  if (init.body && !(init.body instanceof FormData) && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }

  const resp = await fetch(path, {
    ...init,
    credentials: 'include',
    headers,
  });

  if (!resp.ok) {
    let payload: ApiErrorPayload = {
      code: `HTTP_${resp.status}`,
      message: resp.statusText || 'Request failed',
    };
    try {
      const json = await resp.json();
      if (json?.error) {
        payload = json.error;
      } else if (json?.detail) {
        payload = { code: 'HTTP_ERROR', message: String(json.detail) };
      }
    } catch {
      // ignore non-json error body
    }
    throw new ApiError(resp.status, payload);
  }
  return (await resp.json()) as T;
}

export interface AuthStatus {
  initialized: boolean;
  authenticated: boolean;
  username: string | null;
  csrf_token: string | null;
}

export interface ActiveResearcher {
  agent_id: string;
  agent_name: string;
  work_item_id: string;
  lease_expires_at: string;
}

export type BadgeTone = 'blue' | 'gold' | 'orange' | 'danger' | 'violet' | 'green';

export interface AgentTagPreset {
  tag: string;
  label: string;
  description: string;
  tone: BadgeTone;
}

export interface CardTypeConfig {
  key: string;
  label: string;
  tone: BadgeTone;
}

export interface PolicyTagConfig {
  tag: string;
  label: string;
  description: string;
  require_agent_tags: string[];
  exclude_agent_tags: string[];
  exclude_envs: ('local' | 'cloud')[];
  directive: string;
  auto_execution_mode?: 'research' | 'task' | null;
  auto_include_owner_context?: boolean;
  tone: BadgeTone;
}

export interface CardSummary {
  id: string;
  title: string;
  card_type: string;
  execution_mode: 'research' | 'task';
  eligible_agent_ids: string[];
  include_owner_context?: boolean;
  tags: string[];
  priority: 'low' | 'medium' | 'high' | 'critical' | null;
  auto_research_enabled: boolean;
  auto_review_limit_override: number | null;
  force_second_opinion_override: boolean | null;
  adopted_reply_id: string | null;
  archived: boolean;
  archived_at: string | null;
  current_revision_id: string;
  current_version_num: number;
  content_preview: string;
  content_length: number;
  attachment_count: number;
  swimlane:
    | 'pending'
    | 'researching'
    | 'waiting_second_opinion'
    | 'reviewing'
    | 'resolved_pending_review'
    | 'archived';
  auto_research_paused_hint: boolean;
  total_reply_count: number;
  active_round: {
    id: string;
    round_num: number;
    is_auto: boolean;
    mode: 'blind_research' | 'competition' | 'review' | 'synthesis';
    valid_reply_count: number;
    effective_auto_review_limit: number | null;
    effective_force_second_opinion: boolean;
    completed_work_items: number;
    total_work_items: number;
  } | null;
  badges: {
    active_researchers: ActiveResearcher[];
    active_lease_count: number;
    soft_expired_count: number;
    reply_count: number;
    review_progress: string | null;
    earliest_lease_expires_at: string | null;
  };
  created_at: string;
  updated_at: string;
}

export interface AttachmentItem {
  asset_id: string;
  filename: string;
  mime_type: string;
  size_bytes: number;
  reference_kind?: string;
  source_entity_type?: string | null;
  source_entity_id?: string | null;
  url: string;
}

export interface CardRevision {
  id: string;
  version_num: number;
  content: string;
  created_at: string;
  attachments: AttachmentItem[];
}

export interface OwnerNote {
  id: string;
  note_group_id: string;
  version_num: number;
  visibility: 'grantable' | 'private_forever';
  title: string;
  content: string;
  is_latest: boolean;
  created_at: string;
  attachments: AttachmentItem[];
}

export interface WorkItemInfo {
  id: string;
  kind: 'free' | 'assigned';
  assigned_agent_id: string | null;
  assigned_agent_name: string | null;
  status: 'available' | 'claimed' | 'completed' | 'cancelled';
  logical_state: 'available' | 'claimed' | 'soft_expired' | 'completed' | 'cancelled';
  claimed_by_agent_id: string | null;
  claimed_agent_name: string | null;
  lease_expires_at: string | null;
  created_at: string;
  completed_at: string | null;
  cancelled_at: string | null;
}

export interface RoundInfo {
  id: string;
  round_num: number;
  is_auto: boolean;
  mode: 'blind_research' | 'competition' | 'review' | 'synthesis';
  card_revision_id: string;
  instructions: string;
  context_snapshot: {
    card_revision_id?: string;
    reply_ids?: string[];
    owner_note_ids?: string[];
    asset_ids?: string[];
  };
  participants: string[];
  effective_auto_review_limit: number | null;
  effective_force_second_opinion: boolean;
  valid_reply_count: number;
  status: 'active' | 'completed' | 'cancelled';
  end_reason: string | null;
  created_at: string;
  ended_at: string | null;
  work_items: WorkItemInfo[];
}

export interface ReplyItem {
  id: string;
  work_item_id: string;
  round_id: string;
  round_num: number;
  round_mode: string;
  card_id: string;
  agent_id: string;
  agent_name: string;
  title: string;
  content: string;
  kind: 'solution' | 'spec' | 'research' | 'review' | 'synthesis';
  confidence: 'high' | 'need_second_opinion' | null;
  uncertainties: string[];
  sources: string[];
  suggested_card_title: string | null;
  suggested_card_type: string | null;
  suggested_tags: string[] | null;
  attachments: AttachmentItem[];
  created_at: string;
}

export interface GrantItem {
  id: string;
  card_id: string;
  agent_id: string;
  agent_name: string;
  target_type: 'reply' | 'owner_note' | 'card_revision';
  target_id: string;
  round_id: string | null;
  granted_at: string;
  revoked_at: string | null;
}

export interface CardDetail extends CardSummary {
  current_content: string;
  revisions: CardRevision[];
  owner_notes: OwnerNote[];
  rounds: RoundInfo[];
  replies: ReplyItem[];
  grants: GrantItem[];
  preemption_info: {
    active_round_id: string;
    is_auto: boolean;
    mode: string;
    incomplete_work_item_count: number;
    active_lease_count: number;
    active_leases: ActiveResearcher[];
  } | null;
}

export interface AgentItem {
  id: string;
  name: string;
  description: string;
  model_info: string;
  harness_info: string;
  runtime_env: 'local' | 'cloud';
  agent_tags?: string[];
  specialties: string[];
  enabled: boolean;
  last_seen_at: string | null;
  active_claims: {
    work_item_id: string;
    card_id: string;
    round_id: string;
    kind: string;
    lease_expires_at: string;
  }[];
  reply_count: number;
  credentials: {
    id: string;
    token_prefix: string;
    label: string;
    created_at: string;
    revoked_at: string | null;
    last_used_at: string | null;
  }[];
  oauth_tokens?: {
    id: string;
    client_id: string;
    client_name: string;
    access_token_prefix: string;
    scope: string;
    access_expires_at: string;
    created_at: string;
    revoked_at: string | null;
    last_used_at: string | null;
  }[];
  issued_token?: { credential_id: string; token: string };
  created_at: string;
  updated_at: string;
}

export interface GlobalSettings {
  auto_review_limit: number | null;
  force_second_opinion: boolean;
  default_lease_minutes: number;
  agent_auto_claim_limit: number;
  max_attachment_bytes: number;
  temp_attachment_ttl_days: number;
  reading_theme: 'dark' | 'light';
  export_prefs: {
    theme: 'dark' | 'light';
    width: 750 | 1080 | 1440 | 1920;
    format: 'png' | 'jpeg';
    include_original: boolean;
    show_agent_meta: boolean;
    include_sources: boolean;
    show_brand: boolean;
  };
  agent_tag_presets?: AgentTagPreset[];
  card_types?: CardTypeConfig[];
  policy_tags?: PolicyTagConfig[];
  owner_context_profile?: string;
  default_include_owner_context?: boolean;
}

export interface UploadedAsset {
  asset_id: string;
  filename: string;
  mime_type: string;
  size_bytes: number;
  status: string;
  expires_at: string;
  url: string;
  markdown: string;
}

export interface AgentEnrollmentItem {
  id: string;
  user_code: string;
  proposed_name: string;
  description: string;
  model_info: string;
  harness_info: string;
  runtime_env: 'local' | 'cloud';
  specialties: string[];
  client_ip: string;
  status: 'pending' | 'approved' | 'denied' | 'consumed' | 'expired';
  approved_agent_id: string | null;
  approved_agent_name: string | null;
  created_at: string;
  expires_at: string;
  decided_at: string | null;
  consumed_at: string | null;
}

export const api = {
  // Auth
  authStatus: () => request<AuthStatus>('/api/auth/status'),
  setupOwner: (username: string, password: string) =>
    request<{ authenticated: boolean; username: string; csrf_token: string }>('/api/auth/setup', {
      method: 'POST',
      body: JSON.stringify({ username, password }),
    }),
  loginOwner: (username: string, password: string) =>
    request<{ authenticated: boolean; username: string; csrf_token: string }>('/api/auth/login', {
      method: 'POST',
      body: JSON.stringify({ username, password }),
    }),
  logoutOwner: () => request<{ ok: boolean }>('/api/auth/logout', { method: 'POST' }),

  // Cards
  listCards: (params?: {
    search?: string;
    swimlane?: string;
    tag?: string;
    card_type?: string;
    execution_mode?: string;
    include_owner_context?: boolean;
    include_archived?: boolean;
  }) => {
    const qs = new URLSearchParams();
    if (params?.search) qs.set('search', params.search);
    if (params?.swimlane) qs.set('swimlane', params.swimlane);
    if (params?.tag) qs.set('tag', params.tag);
    if (params?.card_type) qs.set('card_type', params.card_type);
    if (params?.execution_mode) qs.set('execution_mode', params.execution_mode);
    if (params?.include_owner_context !== undefined) {
      qs.set('include_owner_context', String(params.include_owner_context));
    }
    if (params?.include_archived !== undefined) qs.set('include_archived', String(params.include_archived));
    const q = qs.toString();
    return request<{ cards: CardSummary[] }>(`/api/owner/cards${q ? `?${q}` : ''}`);
  },
  createCard: (payload: {
    title?: string;
    content?: string;
    card_type?: string;
    execution_mode?: 'research' | 'task';
    eligible_agent_ids?: string[];
    include_owner_context?: boolean;
    tags?: string[];
    priority?: string | null;
    auto_research_enabled?: boolean;
    auto_review_limit_override?: number | null;
    force_second_opinion_override?: boolean | null;
    attachments?: string[];
  }) =>
    request<{ card: CardSummary }>('/api/owner/cards', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  getCard: (cardId: string) => request<{ card: CardDetail }>(`/api/owner/cards/${cardId}`),
  updateCard: (cardId: string, payload: Record<string, unknown>) =>
    request<{ card: CardDetail }>(`/api/owner/cards/${cardId}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),
  archiveCard: (cardId: string, confirm_preemption = false) =>
    request<{ card: CardSummary }>(`/api/owner/cards/${cardId}/archive`, {
      method: 'POST',
      body: JSON.stringify({ confirm_preemption }),
    }),
  unarchiveCard: (cardId: string) =>
    request<{ card: CardSummary }>(`/api/owner/cards/${cardId}/unarchive`, { method: 'POST' }),
  deleteCard: (cardId: string, confirm_preemption = false) =>
    request<{ ok: boolean }>(`/api/owner/cards/${cardId}?confirm_preemption=${confirm_preemption}`, {
      method: 'DELETE',
    }),
  adoptReply: (cardId: string, reply_id: string | null) =>
    request<{ card: CardDetail }>(`/api/owner/cards/${cardId}/adopt`, {
      method: 'POST',
      body: JSON.stringify({ reply_id }),
    }),
  applySuggestions: (
    cardId: string,
    payload: { reply_id: string; apply_title?: boolean; apply_type?: boolean; apply_tags?: boolean },
  ) =>
    request<{ card: CardDetail }>(`/api/owner/cards/${cardId}/apply-suggestions`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  // Notes
  createNote: (cardId: string, payload: { title: string; content: string; visibility: 'grantable' | 'private_forever'; attachments?: string[] }) =>
    request<{ note: OwnerNote }>(`/api/owner/cards/${cardId}/notes`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  updateNote: (noteId: string, payload: { title?: string; content: string; attachments?: string[] }) =>
    request<{ note: OwnerNote }>(`/api/owner/notes/${noteId}`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    }),

  // Rounds & Work Items
  startManualRound: (
    cardId: string,
    payload: {
      mode: string;
      participant_agent_ids: string[];
      shared_reply_ids?: string[];
      shared_note_ids?: string[];
      instructions?: string;
      confirm_preemption?: boolean;
    },
  ) =>
    request<{ round: unknown; card: CardDetail }>(`/api/owner/cards/${cardId}/rounds/manual`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  reopenAutoResearch: (cardId: string, confirm_preemption = false, instructions = '') =>
    request<{ card: CardDetail }>(`/api/owner/cards/${cardId}/auto-research/reopen`, {
      method: 'POST',
      body: JSON.stringify({ confirm_preemption, instructions }),
    }),
  stopAutoResearch: (cardId: string, confirm_preemption = false) =>
    request<{ card: CardDetail }>(`/api/owner/cards/${cardId}/auto-research/stop`, {
      method: 'POST',
      body: JSON.stringify({ confirm_preemption }),
    }),
  updateActiveRoundLimit: (cardId: string, new_limit: number | null, confirm_preemption = false) =>
    request<{ card: CardDetail }>(`/api/owner/cards/${cardId}/auto-research/active-limit`, {
      method: 'PATCH',
      body: JSON.stringify({ new_limit, confirm_preemption }),
    }),
  closeRound: (roundId: string, confirm_preemption = false) =>
    request<{ round_id: string }>(`/api/owner/rounds/${roundId}/close`, {
      method: 'POST',
      body: JSON.stringify({ confirm_preemption }),
    }),
  appendWorkItem: (roundId: string, agent_id: string) =>
    request<{ work_item_id: string }>(`/api/owner/rounds/${roundId}/work-items`, {
      method: 'POST',
      body: JSON.stringify({ agent_id }),
    }),
  forceReleaseWorkItem: (workItemId: string) =>
    request<{ work_item_id: string }>(`/api/owner/work-items/${workItemId}/force-release`, {
      method: 'POST',
    }),
  cancelWorkItem: (workItemId: string) =>
    request<{ work_item_id: string }>(`/api/owner/work-items/${workItemId}/cancel`, {
      method: 'POST',
    }),

  // Grants
  batchGrant: (
    cardId: string,
    payload: {
      agent_ids: string[];
      reply_ids?: string[];
      round_ids?: string[];
      owner_note_ids?: string[];
      include_card_revision?: boolean;
    },
  ) =>
    request<{ created_count: number }>(`/api/owner/cards/${cardId}/grants`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  revokeGrant: (grantId: string) =>
    request<{ cancelled_work_item_ids: string[]; closed_round_ids: string[] }>(
      `/api/owner/grants/${grantId}/revoke`,
      { method: 'POST' },
    ),

  // Agents
  listAgents: () => request<{ agents: AgentItem[] }>('/api/owner/agents'),
  createAgent: (payload: {
    name: string;
    description?: string;
    model_info?: string;
    harness_info?: string;
    runtime_env?: 'local' | 'cloud';
    agent_tags?: string[];
    specialties?: string[];
  }) =>
    request<{ agent: AgentItem }>('/api/owner/agents', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  updateAgent: (agentId: string, payload: Record<string, unknown>) =>
    request<{ agent: AgentItem }>(`/api/owner/agents/${agentId}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),
  createAgentCredential: (agentId: string, label: string) =>
    request<{ credential_id: string; token: string; token_prefix: string }>(
      `/api/owner/agents/${agentId}/credentials`,
      { method: 'POST', body: JSON.stringify({ label }) },
    ),
  rotateAgentCredential: (agentId: string, label: string) =>
    request<{ credential_id: string; token: string; token_prefix: string }>(
      `/api/owner/agents/${agentId}/credentials/rotate`,
      { method: 'POST', body: JSON.stringify({ label }) },
    ),
  revokeAgentCredential: (agentId: string, credentialId: string) =>
    request<{ ok: boolean }>(`/api/owner/agents/${agentId}/credentials/${credentialId}`, {
      method: 'DELETE',
    }),

  // Assets
  uploadAsset: (file: File) => {
    const fd = new FormData();
    fd.append('file', file);
    return request<UploadedAsset>('/api/assets/upload', { method: 'POST', body: fd });
  },
  touchAssets: (asset_ids: string[]) =>
    request<{
      touched: { asset_id: string; expires_at: string }[];
      expired: string[];
      persistent: string[];
      missing: string[];
    }>('/api/assets/touch', {
      method: 'POST',
      body: JSON.stringify({ asset_ids }),
    }),

  // Settings & Maintenance
  getSettings: () =>
    request<{
      settings: GlobalSettings;
      storage: {
        db_bytes: number;
        persistent_asset_bytes: number;
        temp_asset_bytes: number;
        total_asset_bytes: number;
        persistent_asset_count: number;
        temp_asset_count: number;
        max_total_storage_bytes: number;
      };
      backups: { backup_name: string; db_bytes: number; created_at: string }[];
    }>('/api/owner/settings'),
  updateSettings: (payload: Partial<GlobalSettings>) =>
    request<{ settings: GlobalSettings }>('/api/owner/settings', {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),
  cleanupAssets: () =>
    request<{ result: Record<string, number> }>('/api/owner/maintenance/cleanup-assets', {
      method: 'POST',
    }),
  createBackup: () =>
    request<{ backup: { backup_name: string; asset_files_copied: number }; backups: { backup_name: string; db_bytes: number; created_at: string }[] }>(
      '/api/owner/maintenance/backup',
      { method: 'POST' },
    ),
  listShortcutTokens: () =>
    request<{ tokens: { id: string; label: string; token_prefix: string; created_at: string; revoked_at: string | null; last_used_at: string | null }[] }>(
      '/api/owner/shortcut-tokens',
    ),
  createShortcutToken: (label: string) =>
    request<{ id: string; label: string; token: string; token_prefix: string }>(
      '/api/owner/shortcut-tokens',
      { method: 'POST', body: JSON.stringify({ label }) },
    ),
  revokeShortcutToken: (id: string) =>
    request<{ ok: boolean }>(`/api/owner/shortcut-tokens/${id}`, { method: 'DELETE' }),

  // OAuth 2.1 for Web Agents
  oauthAuthorizeInfo: (queryString: string) =>
    request<{
      client_id: string;
      client_name: string;
      redirect_uri: string;
      redirect_host: string;
      scope: string;
      state: string | null;
      resource: string | null;
      code_challenge: string;
      code_challenge_method: string;
    }>(`/api/oauth/authorize-info${queryString}`),
  oauthApprove: (payload: {
    client_id: string;
    redirect_uri: string;
    code_challenge: string;
    code_challenge_method: string;
    scope: string;
    state: string | null;
    resource: string | null;
    decision: 'approve' | 'deny';
    agent_id?: string | null;
    new_agent_name?: string | null;
  }) =>
    request<{ redirect_to: string; agent_id?: string }>('/api/oauth/approve', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  revokeOAuthToken: (tokenId: string) =>
    request<{ ok: boolean }>(`/api/owner/oauth-tokens/${tokenId}`, { method: 'DELETE' }),

  // Agent Self-Enrollment & Hosted Skill
  listEnrollments: () =>
    request<{ enrollments: AgentEnrollmentItem[]; pending_count: number }>('/api/owner/enrollments'),
  getEnrollmentByCode: (userCode: string) =>
    request<{ enrollment: AgentEnrollmentItem }>(`/api/owner/enrollments/by-code/${encodeURIComponent(userCode)}`),
  decideEnrollment: (
    enrollmentId: string,
    payload: {
      decision: 'approve' | 'deny';
      bind_mode?: 'new' | 'existing';
      agent_id?: string | null;
      name?: string | null;
      runtime_env?: 'local' | 'cloud' | null;
    },
  ) =>
    request<{ enrollment: AgentEnrollmentItem }>(`/api/owner/enrollments/${enrollmentId}/decision`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  fetchSkillMarkdown: async () => {
    const res = await fetch('/skill.md', { cache: 'no-cache' });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return res.text();
  },
};
