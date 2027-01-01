// src/api.ts
import { deletePath, type CheckinPage, type LedgerEntry, type LedgerPage } from './pages/connectionsLogic';
import type { CuriosityPage } from './components/curiosityCore';
import type { PeerNote } from './components/peerNotes';
import type { SessionCheck } from './utils/authReady';
import { IDLE_LIMIT_MS, isKeepaliveLine, readOrGiveUp } from './streamWatchdog';
import { ChatSendError, kindForStatus, safeDetail, toChatSendError } from './chatErrors';
import type { GuestAllowance } from './guestAllowanceLogic';
import type { ProviderAlertItem } from './components/providerAlertLogic';
import { SyncRequestError } from './localWorkspaceCore';
import { nameKnowledgeBases } from './pages/sonicHealthFormat';

declare global {
  interface Window {
    Clerk?: {
      session?: {
        getToken: () => Promise<string | null>;
      };
    };
  }
}
const isLocal = window.location.hostname === "localhost" || window.location.hostname === "127.0.0.1";
const VERIFY_TIMEOUT_MS = 25_000; // one try at confirming the session may wait this long on a server that is still waking up

export const BASE_URL = import.meta.env.VITE_API_BASE || 
  (window.location.hostname === 'localhost' || window.location.hostname === '127.0.0.1' 
    ? "http://localhost:8000" 
    : "https://saapp.onrender.com");

function getClerkPrimaryEmail(): string | null {
  const clerkUser = (window as any)?.Clerk?.user;
  const email = clerkUser?.primaryEmailAddress?.emailAddress || clerkUser?.emailAddresses?.[0]?.emailAddress;
  return typeof email === 'string' && email.trim() ? email.trim() : null;
}

export function getEmbeddedMode(): boolean {
  const hash = window.location.hash.includes('?') ? window.location.hash.split('?')[1] : '';
  const searchParams = new URLSearchParams(window.location.search || hash);
  return searchParams.get('mode') === 'embed' || window.location.href.includes('mode=embed');
}

/** An anonymous id for this browser, made on first use and kept in its storage: the server counts a guest's free demo turns per visitor with it (backend/utils/guest_limits.py). */
export function getVisitorId(): string {
  try {
    const saved = localStorage.getItem('guest_visitor_id');
    if (saved && /^[A-Za-z0-9-]{16,64}$/.test(saved)) return saved;
    const made = typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
      ? crypto.randomUUID()
      : `${Date.now().toString(16)}-${Math.random().toString(16).slice(2)}-${Math.random().toString(16).slice(2)}`;
    localStorage.setItem('guest_visitor_id', made);
    return made;
  } catch {
    return 'no-storage-' + Math.random().toString(16).slice(2).padEnd(12, '0');      // storage is blocked: a fresh id each time, so the server counts them by network address instead
  }
}

export function isGuestPrincipal(principal: string | null | undefined): boolean {
  return principal === 'guest' || principal === 'guest_bty';
}

export function getEffectivePrincipal(): string {
  const embeddedMode = getEmbeddedMode();
  const storedPrincipal = localStorage.getItem('principal');
  const clerkEmail = getClerkPrimaryEmail();
  const preferredPrincipal = clerkEmail || storedPrincipal || (embeddedMode ? 'guest_bty' : 'guest');
  const candidatePrincipal = embeddedMode ? 'guest_bty' : preferredPrincipal;

  if (isGuestPrincipal(candidatePrincipal)) {
    const guestToken = candidatePrincipal === 'guest_bty' ? 'guest-bty-token' : 'guest-sandbox-token';
    localStorage.setItem('guest_token', guestToken);
    localStorage.setItem('principal', candidatePrincipal);
    localStorage.setItem('x-user-id', candidatePrincipal);
    return candidatePrincipal;
  }

  if (clerkEmail && localStorage.getItem('principal') !== clerkEmail) {
    localStorage.setItem('principal', clerkEmail);
    localStorage.setItem('x-user-id', clerkEmail);
  }

  return (localStorage.getItem('principal') || candidatePrincipal).trim();
}

export interface ChatResponse {
  user: string;
  email: string;
  answer: string;
}

export interface MeResponse {
  username: string;
  email?: string | null;
  groups: string[];
}

/** What the server tells the browser about a user's own GitHub token: never the token itself. */
export interface GitHubTokenStatus {
  configured: boolean;
  last4: string | null;
  github_login: string | null;
}

async function readErrorDetail(res: Response, fallback: string): Promise<string> {
  try {
    const body = await res.json();
    if (typeof body?.detail === "string" && body.detail) return body.detail;
  } catch {
    // not JSON; use the generic message
  }
  return fallback;
}

export async function getGitHubToken(): Promise<GitHubTokenStatus> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/settings/github-token`, {
    headers: { ...authHeaders }
  });
  if (!res.ok) throw new Error(await readErrorDetail(res, "Failed to fetch GitHub token setting."));
  return res.json();
}

/** Saves a token (the server verifies it with GitHub first), or removes it when `token` is null. */
export async function updateGitHubToken(token: string | null): Promise<GitHubTokenStatus> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/settings/github-token`, {
    method: "PUT",
    headers: {
      "Content-Type": "application/json",
      ...authHeaders
    },
    body: JSON.stringify({ token })
  });
  if (!res.ok) throw new Error(await readErrorDetail(res, "Failed to update GitHub token setting."));
  return res.json();
}

/**
 * Security Helper: Generates authorization headers.
 * It checks if they are logged in as a guest, or requests a fresh JWT from Clerk's global instance.
 */
export const getAuthHeaders = async (): Promise<Record<string, string>> => {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
  };

  const principal = getEffectivePrincipal();

  let token: string | null | undefined = null;
  if (isGuestPrincipal(principal)) {
    token = principal === 'guest_bty' ? 'guest-bty-token' : 'guest-sandbox-token';
  } else {
    // The backend only trusts an email principal when it's backed by a verified Clerk JWT, so
    // wait for Clerk to finish loading rather than sending the email with no token. No guest_token
    // fallback here: a stale one from an earlier guest visit must not turn a signed-in user into the guest.
    token = await (await waitForClerk())?.session?.getToken();
  }

  if (token) {
    headers["Authorization"] = `Bearer ${token}`;
  }

  headers["X-Principal"] = principal;
  headers["x-user-id"] = principal;
  // The shared guest is many strangers on one account: this anonymous id (made once, kept in this browser, never linked to a person) lets the server give each visitor their own allowance of free demo turns.
  if (principal === 'guest') headers["x-visitor-id"] = getVisitorId();

  return headers;
};
/**
 * One try at confirming this browser is fully signed in: for a Clerk user, Clerk has loaded and has a session that can hand over a token;
 * for anyone, the server has accepted those credentials on a cheap authenticated call. 'retry' means "not yet" (Clerk still loading, no
 * token yet, the server still waking up or unreachable), 'denied' means Clerk has no session or the server refused the token. The page waits
 * on this before it lets anyone send anything (components/Layout.tsx, hooks/useAuthReady.ts), because a message sent before it is true goes
 * out with no usable login token and is refused.
 */
export async function verifySession(): Promise<SessionCheck> {
  const principal = getEffectivePrincipal();
  const headers: Record<string, string> = { "Content-Type": "application/json", "X-Principal": principal, "x-user-id": principal };
  if (isGuestPrincipal(principal)) {
    headers["Authorization"] = `Bearer ${principal === 'guest_bty' ? 'guest-bty-token' : 'guest-sandbox-token'}`;
  } else {
    const clerk = (window as any).Clerk;
    if (!clerk?.loaded) return 'retry'; // the script has not finished starting (slow on a phone)
    if (!clerk.session) return 'denied'; // loaded, and nobody is signed in
    const token = await clerk.session.getToken();
    if (!token) return 'retry';
    headers["Authorization"] = `Bearer ${token}`;
  }
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), VERIFY_TIMEOUT_MS); // a sleeping server can hold a request open for a long time
  try {
    const res = await fetch(`${BASE_URL}/api/affiliates?username=${encodeURIComponent(principal)}`, { headers, signal: controller.signal });
    if (res.ok) return 'ready';
    return res.status === 401 || res.status === 403 ? 'denied' : 'retry';
  } catch {
    return 'retry';
  } finally {
    clearTimeout(timer);
  }
}

/**
 * Fetch current principal from backend.
 */
export async function getMe(usernameHint?: string): Promise<MeResponse> {
  const authHeaders = await getAuthHeaders();
  const clerkEmail = getClerkPrimaryEmail();
  const hint = usernameHint || clerkEmail || (typeof window !== "undefined" ? (window as any).CURRENT_USER : undefined);
  if (hint) {
    authHeaders["x-user-id"] = hint;
    authHeaders["X-Principal"] = hint;
    if (hint.includes('@')) {
      localStorage.setItem('principal', hint);
      localStorage.setItem('x-user-id', hint);
    }
  }

  const res = await fetch(`${BASE_URL}/api/me`, { headers: authHeaders });
  if (!res.ok) {
    throw new Error("Failed to fetch /api/me");
  }
  return res.json();
}

async function waitForClerk(): Promise<any> {
  const clerk = (window as any).Clerk;
  // If Clerk already loaded a session or is done loading, return immediately
  if (clerk?.session || (clerk?.loaded && !clerk?.user)) return clerk;

  for (let i = 0; i < 20; i++) { // poll up to 20 times (2 seconds total)
    await new Promise((res) => setTimeout(res, 100));
    const currentClerk = (window as any).Clerk;
    if (currentClerk?.session || currentClerk?.loaded) {
      return currentClerk;
    }
  }
  return (window as any).Clerk;
}

export async function logLogin(): Promise<void> {
  try {
    const authHeaders = await getAuthHeaders();
    await fetch(`${BASE_URL}/api/log-login`, {
      method: "POST",
      headers: { ...authHeaders }
    });
  } catch (err) {
    console.error("Failed to transmit login log event:", err);
  }
}
export interface KnowledgeBase {
  id: string;
  display_name: string;
}

/**
 * Fetch accessible workspace claims
 */
export async function getAffiliates(username: string): Promise<KnowledgeBase[]> {
  const authHeaders = await getAuthHeaders();
  const response = await fetch(
    `${BASE_URL}/api/affiliates?username=${encodeURIComponent(username)}`,
    { headers: { ...authHeaders } }
  );

  if (!response.ok) {
    throw new Error("Could not load secure workspace claims.");
  }
  const data = await response.json();
  return nameKnowledgeBases(data.accessible_affiliates);
}

/**
 * Retrieve directory group list
 */
export async function getUserGroups(username: string): Promise<string[]> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/user/groups?username=${encodeURIComponent(username)}`, {
    headers: { ...authHeaders }
  });
  if (!res.ok) {
    throw new Error("Failed to retrieve directory authorization groups.");
  }
  console.log("successfully loaded user groups")
  const data = await res.json();
  return Array.isArray(data) ? data : (data.groups || []);
}

/**
 * Fetch vector document list for the space
 */
export async function getIngestedDocuments(username: string, affiliate: string): Promise<any[]> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(
    `${BASE_URL}/api/documents?affiliate=${encodeURIComponent(affiliate)}`,
    { headers: { ...authHeaders } }
  );
  if (!res.ok) throw new Error("Failed to fetch indexed document manifest.");
  return res.json();
}

/**
 * Execute secure files ingest pipeline
 */
export async function uploadDocuments(username: string, affiliate: string, files: FileList): Promise<any> {
  const formData = new FormData();
  Array.from(files).forEach((file) => formData.append("files", file));

  const authHeaders = await getAuthHeaders();
  delete authHeaders["Content-Type"]; // must let the browser set the multipart boundary

  const res = await fetch(
    `${BASE_URL}/api/upload?affiliate=${encodeURIComponent(affiliate)}`,
    {
      method: "POST",
      headers: { ...authHeaders },
      body: formData,
    }
  );

  if (!res.ok) {
    const errorData = await res.json().catch(() => ({}));
    throw new Error(errorData.detail || "Upload pipeline execution failed.");
  }
  return res.json();
}

/**
 * Purge a document from vector space
 */
export async function deleteDocument(username: string, affiliate: string, docId: string): Promise<any> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(
    `${BASE_URL}/api/documents/${docId}?affiliate=${encodeURIComponent(affiliate)}`,
    {
      method: "DELETE",
      headers: { ...authHeaders },
    }
  );
  if (!res.ok) throw new Error("Failed to purge document from vector space.");
  return res.json();
}

/**
 * Get / set the current user's RAG strictness mode ("strict" | "open")
 */
export async function getRagMode(): Promise<{ rag_mode: string }> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/settings/rag-mode`, {
    headers: { ...authHeaders }
  });
  if (!res.ok) throw new Error("Failed to fetch RAG mode setting.");
  return res.json();
}

export async function updateRagMode(ragMode: string): Promise<{ rag_mode: string }> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/settings/rag-mode`, {
    method: "PUT",
    headers: {
      "Content-Type": "application/json",
      ...authHeaders
    },
    body: JSON.stringify({ rag_mode: ragMode })
  });
  if (!res.ok) throw new Error("Failed to update RAG mode setting.");
  return res.json();
}

/**
 * Whether Sonic may start a conversation with something anchored to what you told it (off until turned on), and the
 * call that asks it, once you open an existing conversation, whether it has anything to say first.
 */
export async function getProactiveOpening(): Promise<{ enabled: boolean }> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/settings/proactive-opening`, { headers: { ...authHeaders } });
  if (!res.ok) throw new Error("Failed to fetch the message-first setting.");
  return res.json();
}

export async function updateProactiveOpening(enabled: boolean): Promise<{ enabled: boolean }> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/settings/proactive-opening`, {
    method: "PUT",
    headers: { "Content-Type": "application/json", ...authHeaders },
    body: JSON.stringify({ enabled })
  });
  if (!res.ok) throw new Error("Failed to update the message-first setting.");
  return res.json();
}

/**
 * Admin only: whether Sonic tells you about new production incidents (from errAgent) when you open a conversation. `available`
 * is false for everyone else and where errAgent reads aren't configured, so the menu item can stay hidden.
 */
export async function getOpsDigest(): Promise<{ enabled: boolean; available: boolean }> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/settings/ops-digest`, { headers: { ...authHeaders } });
  if (!res.ok) throw new Error("Failed to fetch the incident digest setting.");
  return res.json();
}

export async function updateOpsDigest(enabled: boolean): Promise<{ enabled: boolean; available: boolean }> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/settings/ops-digest`, {
    method: "PUT",
    headers: { "Content-Type": "application/json", ...authHeaders },
    body: JSON.stringify({ enabled })
  });
  if (!res.ok) throw new Error("Failed to update the incident digest setting.");
  return res.json();
}

export interface ReminderMessage {
  type: 'ai';
  content: string;
  sent_at?: string;
  reminder_id?: string;
  /** On the reply for a run they asked to have in the background (backend/services/background_runs.py). */
  task_job_id?: string;
}

export interface OpeningMessage {
  type: 'ai';
  content: string;
  sent_at?: string;
  initiated: true;
  letter_id?: string;      // set when the opener delivered a letter to later (backend/utils/letters.py)
  letter_kind?: string;
}

/** `returned` is the open page looking again, not a conversation being opened: only a same-day follow-up can answer that. */
export async function requestConversationOpening(sessionId: string, returned = false, signal?: AbortSignal): Promise<{ message: OpeningMessage | null }> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/chat/opening`, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...authHeaders },
    body: JSON.stringify(returned ? { session_id: sessionId, returned } : { session_id: sessionId }),
    signal
  });
  if (!res.ok) throw new Error("Failed to check for an opening message.");
  return res.json();
}

/** What the server says about this chat's reminders: one that is due now, ones posted lately (another page may have been handed them), and the seconds until the next when that is soon. */
export interface ReminderAnswer {
  message: ReminderMessage | null;
  recent?: ReminderMessage[];
  next_in?: number | null;
  /** This chat is waiting for a run they asked to have in the background, and the replies for runs posted lately (backend/services/background_runs.py). */
  running?: boolean;
  results?: ReminderMessage[];
}

/** Whether a reminder the person asked for is due in this chat (backend/services/reminder_service.py). */
export async function requestDueReminder(sessionId: string, hidden: boolean, signal?: AbortSignal): Promise<ReminderAnswer> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/reminders/due`, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...authHeaders },
    body: JSON.stringify({ session_id: sessionId, hidden }),
    signal
  });
  if (!res.ok) throw new Error("Failed to check for a reminder.");
  return res.json();
}

/**
 * Get / set the current user's deep thinking setting — lets the tool agent take more
 * ReAct steps (and reconsider a premature answer more than once) at the cost of latency.
 */
export async function getDeepThinking(): Promise<{ deep_thinking: boolean }> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/settings/deep-thinking`, {
    headers: { ...authHeaders }
  });
  if (!res.ok) throw new Error("Failed to fetch deep thinking setting.");
  return res.json();
}

export async function updateDeepThinking(deepThinking: boolean): Promise<{ deep_thinking: boolean }> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/settings/deep-thinking`, {
    method: "PUT",
    headers: {
      "Content-Type": "application/json",
      ...authHeaders
    },
    body: JSON.stringify({ deep_thinking: deepThinking })
  });
  if (!res.ok) throw new Error("Failed to update deep thinking setting.");
  return res.json();
}

/**
 * Which model does the tool agent's reasoning steps (reading code, searching, writing the code in its answer). The reply itself is written by Gemini either way,
 * so "claude" (Haiku), "sonnet" and "gpt" (GPT-5.4 mini) are the hybrid. `available` is false when there is nothing to choose beyond Gemini (no Claude and no GPT set up on the server, or a guest), and then the setting
 * isn't offered. `claude_available`, `sonnet_available` and `gpt_available` say which choices are: Claude needs a key, Sonnet also its price (it costs about 20 times as much), GPT a key and its price.
 */
export type ToolModel = 'gemini' | 'claude' | 'sonnet' | 'gpt';
export interface ToolModelSetting {
  tool_model: ToolModel;
  /** The person's own choice, or null when they never chose (the server's default applies). */
  choice: ToolModel | null;
  default: ToolModel;
  available: boolean;
  claude_available: boolean;
  sonnet_available: boolean;
  gpt_available: boolean;
}

/**
 * The BASE model: which model writes the reply the person reads. Gemini unless they chose GPT (GPT-5.4 mini) and the server offers it (`available`/`gpt_available`: a key and a price are configured, and the person is
 * not a guest). Inside a safety context the server uses Gemini, whatever this says, apart from the mildest ones for a Haiku choice where the server is switched on.
 */
export type ReplyModel = 'gemini' | 'gpt' | 'lite' | 'haiku' | 'auto';
export interface ReplyModelSetting {
  reply_model: ReplyModel;
  choice: ReplyModel | null;
  default: ReplyModel;
  available: boolean;
  gpt_available: boolean;
  /** Gemini flash-lite is offered (Gemini Lite, and Auto, which uses it). */
  lite_available: boolean;
  /** Claude Haiku is offered for replies (a Claude key and a price are configured; the replies go to Anthropic). */
  haiku_available: boolean;
  /** A guest: the choice is kept in the browser and sent with each message, because the guests share one settings record. */
  browser_only: boolean;
}

export async function getReplyModel(): Promise<ReplyModelSetting> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/settings/reply-model`, { headers: { ...authHeaders } });
  if (!res.ok) throw new Error("Failed to fetch the base model setting.");
  return res.json();
}

export async function updateReplyModel(replyModel: ReplyModel): Promise<ReplyModelSetting> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/settings/reply-model`, {
    method: "PUT",
    headers: { "Content-Type": "application/json", ...authHeaders },
    body: JSON.stringify({ reply_model: replyModel })
  });
  if (!res.ok) throw new Error("Failed to update the base model setting.");
  return res.json();
}

/**
 * The EXECUTE model: which model carries out an approved plan (Plan mode); the Tool model writes the plan. "same" (the default) means the Tool model. `choice` is what the person chose (null when nothing),
 * `execute_model` what is in effect: a choice that can no longer be offered shows as "same". `claude_available`, `sonnet_available` and `gpt_available` are the same flags as for the Tool model, and `available`
 * is false where there is nothing to choose beyond Gemini (no Claude and no GPT set up on the server, or a guest).
 */
export type ExecuteModel = 'same' | ToolModel;
export interface ExecuteModelSetting {
  execute_model: ExecuteModel;
  choice: ToolModel | null;
  default: 'same';
  available: boolean;
  claude_available: boolean;
  sonnet_available: boolean;
  gpt_available: boolean;
}

export async function getExecuteModel(): Promise<ExecuteModelSetting> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/settings/execute-model`, { headers: { ...authHeaders } });
  if (!res.ok) throw new Error("Failed to fetch the execute model setting.");
  return res.json();
}

export async function updateExecuteModel(executeModel: ExecuteModel): Promise<ExecuteModelSetting> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/settings/execute-model`, {
    method: "PUT",
    headers: { "Content-Type": "application/json", ...authHeaders },
    body: JSON.stringify({ execute_model: executeModel })
  });
  if (!res.ok) throw new Error("Failed to update the execute model setting.");
  return res.json();
}

export async function getToolModel(): Promise<ToolModelSetting> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/settings/tool-model`, { headers: { ...authHeaders } });
  if (!res.ok) throw new Error("Failed to fetch the code model setting.");
  return res.json();
}

export async function updateToolModel(toolModel: ToolModel): Promise<ToolModelSetting> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/settings/tool-model`, {
    method: "PUT",
    headers: { "Content-Type": "application/json", ...authHeaders },
    body: JSON.stringify({ tool_model: toolModel })
  });
  if (!res.ok) throw new Error("Failed to update the code model setting.");
  return res.json();
}

/**
 * Get / set the current user's pinned target repo ("owner/repo") — when set, tool_agent_node
 * uses it directly instead of guessing the repo from conversation text. null/"" clears the pin.
 */
export async function getTargetRepo(): Promise<{ target_repo: string | null }> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/settings/target-repo`, {
    headers: { ...authHeaders }
  });
  if (!res.ok) throw new Error("Failed to fetch target repo setting.");
  return res.json();
}

export async function updateTargetRepo(targetRepo: string | null): Promise<{ target_repo: string | null }> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/settings/target-repo`, {
    method: "PUT",
    headers: {
      "Content-Type": "application/json",
      ...authHeaders
    },
    body: JSON.stringify({ target_repo: targetRepo })
  });
  if (!res.ok) throw new Error("Failed to update target repo setting.");
  return res.json();
}

/**
 * Get / set the current user's target Google Doc — a generic "document SAAPP can append to
 * when asked" setting, not tied to any one purpose. Accepts either a raw Doc ID or a full
 * docs.google.com URL; the backend extracts the ID either way.
 */
export async function getTargetDoc(): Promise<{ target_doc_id: string | null }> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/settings/target-doc`, {
    headers: { ...authHeaders }
  });
  if (!res.ok) throw new Error("Failed to fetch target document setting.");
  return res.json();
}

export async function updateTargetDoc(docUrlOrId: string | null): Promise<{ target_doc_id: string | null; warning: string | null }> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/settings/target-doc`, {
    method: "PUT",
    headers: {
      "Content-Type": "application/json",
      ...authHeaders
    },
    body: JSON.stringify({ doc_url_or_id: docUrlOrId })
  });
  if (!res.ok) throw new Error("Failed to update target document setting.");
  return res.json();
}

/**
 * Get / set whether the current user has already dismissed the onboarding/help overlay —
 * drives whether it auto-shows on sign-in (see Layout.tsx).
 */
export async function getHasSeenHelp(): Promise<{ has_seen_help: boolean }> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/settings/has-seen-help`, {
    headers: { ...authHeaders }
  });
  if (!res.ok) throw new Error("Failed to fetch has-seen-help setting.");
  return res.json();
}

export async function updateHasSeenHelp(hasSeenHelp: boolean): Promise<{ has_seen_help: boolean }> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/settings/has-seen-help`, {
    method: "PUT",
    headers: {
      "Content-Type": "application/json",
      ...authHeaders
    },
    body: JSON.stringify({ has_seen_help: hasSeenHelp })
  });
  if (!res.ok) throw new Error("Failed to update has-seen-help setting.");
  return res.json();
}

/**
 * Get / set the current user's IANA timezone (e.g. "America/New_York") — used when the agent
 * schedules a Google Calendar event on the user's behalf.
 */
/** What a person tells Sonic about themselves (the "About you" card on the Account page; backend/utils/profile_utils.py). */
export interface UserProfile {
  name: string;
  pronouns: string;
  work?: string;
  interests: string[];
  style: { length: string; tone: string; humor: string; questions?: string };
  avoid: string[];
  offers: boolean;
  /** How often Sonic may bring something up on its own, from none to more (backend/utils/reach.py). `offers` is kept in step with it. */
  reach?: 'none' | 'low' | 'default' | 'more';
}

/** The server refused a value: which field, and the reason to show next to it. */
export class ProfileSaveError extends Error {
  readonly field: string;
  constructor(field: string, message: string) {
    super(message);
    this.name = 'ProfileSaveError';
    this.field = field;
  }
}

export async function getProfile(): Promise<UserProfile> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/settings/profile`, { headers: { ...authHeaders } });
  if (!res.ok) throw new Error("Failed to fetch your profile.");
  return res.json();
}

export async function updateProfile(profile: UserProfile): Promise<UserProfile> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/settings/profile`, {
    method: "PUT",
    headers: { "Content-Type": "application/json", ...authHeaders },
    body: JSON.stringify(profile),
  });
  if (res.status === 422) {
    let detail: { field?: string; message?: string } = {};
    try { detail = (await res.json())?.detail ?? {}; } catch { /* no JSON body */ }
    throw new ProfileSaveError(detail.field ?? '', detail.message ?? "That can't be saved.");
  }
  if (res.status === 403) throw new Error("Sign in to keep a profile.");
  if (!res.ok) throw new Error("Could not save your profile. Try again.");
  return res.json();
}

export async function getTimezone(): Promise<{ timezone: string }> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/settings/timezone`, {
    headers: { ...authHeaders }
  });
  if (!res.ok) throw new Error("Failed to fetch timezone setting.");
  return res.json();
}

export async function updateTimezone(timezone: string): Promise<{ timezone: string }> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/settings/timezone`, {
    method: "PUT",
    headers: {
      "Content-Type": "application/json",
      ...authHeaders
    },
    body: JSON.stringify({ timezone })
  });
  if (!res.ok) throw new Error("Failed to update timezone setting.");
  return res.json();
}

/**
 * Per-user Google Calendar connection (Integrations page) — the backend does the actual OAuth
 * code exchange server-side; the frontend only ever sees an authorization URL to navigate to and
 * a plain connected/disconnected status afterward.
 */
export interface CalendarConnectionStatus {
  connected: boolean;
  account_email: string | null;
  scopes: string[];
  connected_at: string | null;
}

export interface SonicProfile {
  tagline: string;
  into: string[];
  prefers: string[];
  wont: string[];
  voice: string;
  humor: string;
  interests: string[];
  note: string;
}

/** Sonic's character profile, for the help panel's About card. */
export async function getSonicProfile(): Promise<SonicProfile> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/sonic-profile`, { headers: { ...authHeaders } });
  if (!res.ok) throw new Error("Failed to fetch Sonic's profile.");
  return res.json();
}

// ---- Admin: Sonic Health (Global_Admins only; the server enforces it) ----

export interface ObservationEvidence {
  rate?: number | null;
  previous_rate?: number | null;
  denominator?: number | null;
  [key: string]: unknown;
}

export interface ObservationView {
  key: string;
  state: 'pending' | 'live' | 'expired' | 'retired';
  applies_to: string[];
  approved_text: string | null;
  approved_evidence: ObservationEvidence | null;
  approved_at: string | null;
  approved_by: string | null;
  proposed_text: string | null;
  proposed_evidence: ObservationEvidence | null;
  last_confirmed_at: string | null;
  expires_at: string | null;
}

export interface CountersSummary {
  days: number;
  totals: Record<string, number>;
  previous_totals: Record<string, number>;
  rates: Record<string, number | null>;
  previous_rates: Record<string, number | null>;
  change: Record<string, number | null>;
  /** The per-day counters the coding-loop charts draw (only those; days with none are left out). */
  daily?: Array<{ day: string; counts: Record<string, number> }>;
}

export interface SafetySummary {
  days: number;
  risk_raised: number;
  people_with_risk_raised: number;
  by_level: Record<string, number>;
  by_detector: Record<string, number>;
  per_day: Record<string, number>;
  risk_turns: number;
  reply_revised: number;
  revised_rate: number | null;
  line_in_reply: number;
  line_rate: number | null;
  last_resort_line: number;
  last_resort_rate: number | null;
  outage_fallbacks: number;
  ladder: Record<string, Record<string, number>>;
}

/** 'five' is the five-hour window that starts at the first use; 'my_day' / 'my_five' are one person's own limits. */
export type BudgetScope = 'day' | 'month' | 'five' | 'my_day' | 'my_five';

export interface BudgetDetail {
  scope: BudgetScope;
  unit: 'usd' | 'tokens';
  spent: number;
  limit: number;
  fraction: number;
}

/**
 * Where the usage budget stands (backend/utils/budget_guard.py). Everyone gets `level`, `message`, `paused` and `resets_at`; only an
 * admin also gets the amounts and percentages. `level` is "off" when no budget is configured.
 */
export interface BudgetView {
  level: 'off' | 'ok' | 'notice' | 'throttled' | 'blocked';
  message: string;
  paused: string[];
  resets_at: string | null;
  fraction?: number;
  scope?: BudgetScope;
  unit?: 'usd' | 'tokens';
  spent?: number;
  limit?: number;
  detail?: BudgetDetail[];
  unpriced_tokens?: number;
  /** Everyone: the limit in force is this person's own, not the shared one. */
  own_limit?: boolean;
  /** When chat is paused: one sentence saying a paid option is planned and not available yet (the server's words; absent when it is switched off). */
  upgrade_note?: string;
  /** Everyone with a limit of their own: how far along that limit is (0 to over 1), which one it is, and the level it is at. A percentage only: never an amount, never the shared budget. */
  own_fraction?: number;
  own_scope?: 'my_day' | 'my_five';
  /** When that own limit starts over (an ISO time). */
  own_resets_at?: string;
  own_level?: 'ok' | 'notice' | 'throttled' | 'blocked';
  /** Admins only: the shared budget has paused chat and +25% is on offer. */
  can_extend?: boolean;
  /** Admins only: how far the block line has already been raised (0.25 = +25%). */
  extended_by?: number;
  /** A person with a limit of their own who has reached the notice line may ask an admin for +25% on it. */
  can_request_increase?: boolean;
  /** Their own limit is currently raised by this much (0.25 = +25%) until the window or day ends. */
  own_extended_by?: number;
  /** Where their request for more stands: waiting for an admin, or declined for this period. */
  increase_request?: 'pending' | 'declined' | null;
  /** Admins only, whatever the budget says: a model provider is refusing Sonic's API key (backend/utils/provider_health.py). Empty or absent when every key is accepted. */
  provider_alerts?: ProviderAlertItem[];
}

export interface BudgetIncreaseRequest {
  id: string;
  user: string;
  scope: 'my_day' | 'my_five';
  status: 'pending' | 'approved' | 'declined';
  requested_at: string;
  until: string;
  unit?: 'usd' | 'tokens';
  spent?: number;
  limit?: number;
  fraction?: number;
  decided_by?: string;
  decided_at?: string;
  extra?: number;
}

export interface BudgetRequests {
  pending: BudgetIncreaseRequest[];
  recent: BudgetIncreaseRequest[];
}

/** Asks the admins to raise this person's own limit by 25% for the window or day that is furthest along. Returns the new budget view. */
export async function requestBudgetIncrease(): Promise<BudgetView> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/budget/request-increase`, { method: "POST", headers: { ...authHeaders } });
  if (!res.ok) {
    let detail = '';
    try { detail = (await res.json())?.detail ?? ''; } catch { /* no JSON body */ }
    throw new Error(typeof detail === 'string' && detail ? detail : `Could not send the request (${res.status}).`);
  }
  return res.json();
}

/** What the shared guest may still do today (backend/utils/guest_limits.py); {applies: false} for anyone else. */
export async function getGuestAllowance(): Promise<GuestAllowance> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/guest/allowance`, { headers: { ...authHeaders } });
  if (!res.ok) throw new Error("Failed to fetch the guest allowance.");
  return res.json();
}

/**
 * A guest presses a sign-up button: count which one (counts only; the server also notes how many free turns they had used), then take them to sign up. The count is sent with `keepalive` so it survives the page
 * leaving, and waited for at most a moment, so a slow or failed count can never get in the way of signing up.
 */
export async function guestSignUp(source: string): Promise<void> {
  try {
    const authHeaders = await getAuthHeaders();
    const sent = fetch(`${BASE_URL}/api/guest/signup-click`, {
      method: 'POST', keepalive: true, headers: { 'Content-Type': 'application/json', ...authHeaders }, body: JSON.stringify({ source }),
    }).catch(() => undefined);
    await Promise.race([sent, new Promise(resolve => setTimeout(resolve, 800))]);
  } catch {
    // not counted; signing up goes ahead regardless
  }
  await api.logout();
}

export async function getBudget(): Promise<BudgetView> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/budget`, { headers: { ...authHeaders } });
  if (!res.ok) throw new Error("Failed to fetch the usage budget.");
  return res.json();
}

/** Admins only: raises the block line of the shared budget that paused chat by another 25%, until that budget resets. Returns the new state. */
export async function extendBudget(): Promise<BudgetView> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/budget/extend`, { method: "POST", headers: { ...authHeaders } });
  if (!res.ok) {
    let detail = '';
    try { detail = (await res.json())?.detail ?? ''; } catch { /* no JSON body */ }
    throw new Error(typeof detail === 'string' && detail ? detail : `Could not extend the budget (${res.status}).`);
  }
  return res.json();
}

// ---- Billing (paid use; the endpoints answer 404 until the server switches billing on, backend/utils/credits.py) -------------------------------------------------

export interface BillingRow { kind: 'topup' | 'spend' | 'refund' | 'adjust' | string; usd: number; at: string | null; day: string | null; }

/** The person's own account: balance, today's paid use, the daily limit in force and the one they set, the fee rule, and recent rows. Amounts in dollars. */
export interface BillingView {
  enabled: boolean;
  balance_usd: number;
  paid: boolean;
  daily_ceiling_usd: number;
  own_ceiling_usd: number | null;
  spent_today_usd: number;
  min_topup_usd: number;
  fee_percent: number;
  fee_fixed_usd: number;
  frozen: boolean;
  topups_paused: boolean;
  can_top_up: boolean;
  recent: BillingRow[];
}

/** What a top-up costs: the credit asked for, the processing line, and the total charged to the card. */
export interface BillingQuote { credit_usd: number; fee_usd: number; total_usd: number; }

async function billingProblem(res: Response, fallback: string): Promise<Error> {
  let detail = '';
  try { detail = (await res.json())?.detail ?? ''; } catch { /* no JSON body */ }
  return new Error(typeof detail === 'string' && detail ? detail : `${fallback} (${res.status}).`);
}

/** The person's billing account, or null when billing is off on this server (a 404: nothing is shown at all). */
export async function getBilling(): Promise<BillingView | null> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/billing/me`, { headers: { ...authHeaders } });
  if (res.status === 404 || res.status === 403) return null;
  if (!res.ok) throw await billingProblem(res, 'Could not load billing');
  return res.json();
}

export async function getBillingQuote(amountUsd: number): Promise<BillingQuote> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/billing/quote?amount_usd=${encodeURIComponent(String(amountUsd))}`, { headers: { ...authHeaders } });
  if (!res.ok) throw await billingProblem(res, 'Could not price that');
  return res.json();
}

/** Starts a top-up and returns the payment provider's hosted page to send the person to (they never enter a card in this app). */
export async function startBillingCheckout(amountUsd: number): Promise<{ url: string } & BillingQuote> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/billing/checkout`, { method: 'POST', headers: { ...authHeaders, 'Content-Type': 'application/json' }, body: JSON.stringify({ amount_usd: amountUsd }) });
  if (!res.ok) throw await billingProblem(res, 'Could not start the payment');
  return res.json();
}

/** The person's own daily limit for paid use, lower than the server's; null clears it. */
export async function setBillingCeiling(dailyUsd: number | null): Promise<{ message: string; daily_ceiling_usd: number }> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/billing/ceiling`, { method: 'PUT', headers: { ...authHeaders, 'Content-Type': 'application/json' }, body: JSON.stringify({ daily_usd: dailyUsd }) });
  if (!res.ok) throw await billingProblem(res, 'Could not save that limit');
  return res.json();
}

export interface UsageRow {
  calls: number;
  input: number;
  output: number;
  /** Thinking tokens: a part of `output`, billed as output. */
  reasoning: number;
  /** Cached input tokens: a part of `input`, billed at a discount. */
  cached: number;
  /** Input tokens written to the prompt cache: a part of `input`, billed at a premium by Claude (1.25x). */
  cache_write: number;
  tokens: number;
  share: number | null;
  cache_rate: number | null;
  /** Share of `input` that was written to the cache (paid at a premium); high with a low cache_rate means caching is costing, not saving. */
  write_rate: number | null;
  thinking_rate: number | null;
  /** Estimated USD, or null when no price is configured for the model. */
  cost?: number | null;
  model?: string;
  label?: string;
}

/** Calls answered by a different model than the one the code asked for: "rerouted" (Google answering an older name with a newer
 * model) or "fallback" (the configured fallback answered because the primary failed). */
export interface UsageRoute {
  requested: string;
  served: string;
  kind: 'rerouted' | 'fallback';
  calls: number;
}

/** Averages for one kind of chat turn (backend/utils/llm_turns.py). Null when there were no turns of that kind. */
export interface TurnKindRow {
  turns: number;
  avg_calls: number | null;
  avg_input: number | null;
  avg_output: number | null;
  avg_reasoning: number | null;
}

/** How many model calls one chat turn makes, and how deep mode was switched on. Counts only. */
export interface TurnsSummary {
  turns: number;
  overall: TurnKindRow;
  plain: TurnKindRow;
  tool: TurnKindRow;
  /** Turns deep mode ran on; they are also counted in `tool`. */
  deep: TurnKindRow;
  histogram: { bucket: 'c1' | 'c2' | 'c3_4' | 'c5_8' | 'c9_plus'; turns: number }[];
  max_calls: number;
  /** What switched deep mode on: the user's setting, the audit-style wording of the message alone, or both. */
  deep_sources: { setting: number; audit: number; both: number };
  deep_share: number | null;
  /** Deep turns nobody asked for with the setting (older days only: the audit wording used to switch deep mode on). */
  deep_unasked: number;
  deep_suppressed: number;
  /** Turns whose wording was audit-style: a wider step budget on the normal model. */
  audit_wording_turns: number;
  /** Why turns went to the tool agent, biggest first: turns that had the reason, and turns that had it as their only reason. */
  /** `no_tools` / `alone_no_tools`: of those turns (and of the ones with this as their only reason), how many called no tool at all. */
  routing: { reason: string; turns: number; alone: number; no_tools?: number; alone_no_tools?: number }[];
  native_turns: number;
  /** How the tool agent's step loop went: turns that ran it, steps used on average, how they spread, and how many ran into the last step they were allowed (so the step budget may be too tight). */
  loop?: {
    turns: number;
    avg_steps: number | null;
    histogram: { bucket: string; turns: number }[];
    cap_hits: number;
    cap_hit_share: number | null;
    /** How tool turns ended: by the halfway step, later, or at the last step with a draft kept / with nothing written. */
    exits?: { early: number; late: number; cap_draft: number; cap_no_draft: number };
    /** Turns that reached a checkpoint (long budgets only), and whether they answered there or chose to keep working. */
    checkpoints?: { turns: number; answered: number; continued: number; acted?: number };
    /** Turns where the halfway nudge was shown, and how many of those ended up with a draft. */
    nudged?: number;
    nudged_drafted?: number;
    deep_turns: number;
    deep_cap_hits: number;
    deep_cap_hit_share: number | null;
  };
  blocked_turns: number;
  error_turns: number;
  /** Which tools the tool agent called, most-called first: calls, the turns that used it, and calls that came back as an error. */
  tools: { tool: string; calls: number; turns: number; errors: number }[];
  tool_calls_total: number;
  tool_errors_total: number;
}

/** One billing day for the Sonic Health chart. `cost` is null when no price is configured. */
export interface UsageDay {
  day: string;
  calls: number;
  input: number;
  output: number;
  tokens: number;
  cost: number | null;
  unpriced_tokens: number;
  turns: number;
  tool_turns: number;
  /** The part of `calls`, `tokens` and `cost` that came from a run of the evals (they are counted in the totals, so the app's own use is the difference). */
  eval_calls?: number;
  eval_tokens?: number;
  eval_cost?: number | null;
}

export interface UsageSummary {
  total: UsageRow;
  by_model: UsageRow[];
  by_label: UsageRow[];
  estimated_cost: number | null;
  unpriced_models: string[];
  priced: boolean;
  routes?: UsageRoute[];
  turns?: TurnsSummary;
  /** One row per billing day of the period, oldest first. */
  daily?: UsageDay[];
}

/** Feedback as the page counts it (counts only): see backend/utils/feedback_stats.py. */
export interface FeedbackSummary {
  period: {
    positive: number; negative: number; user_positive: number; user_negative: number; evaluator_negative: number;
    people: number; negative_share: number | null;
  };
  by_tag: { tag: string; count: number }[];
  daily: { day: string; positive: number; negative: number }[];
  /** Everything stored, which is what can still be shown to the model on a later question. */
  stored: {
    total: number; positive: number; negative: number; matchable: number; unmatchable: number; people: number;
    positives_old_rule_misread: number;
  };
  applied: { turns: number; share: number | null };
  /** People's thumbs by the voice that wrote the reply and by the voice examples and people notes it was shown (ids and labels only). Absent from an older server. */
  by_voice?: {
    stamped: number; unstamped: number;
    labels: { label: string; positive: number; negative: number }[];
    examples: { id: string; positive: number; negative: number }[];
    notes: { id: string; positive: number; negative: number }[];
    /** Thumbs-downs whose reason was about the voice itself, by the voice that wrote the reply. Absent from an older server. */
    reasons?: { label: string; repeated_me: number; nothing_new: number; didnt_attune: number }[];
    /** Thumbs by how much the turn mattered (safety, emotional, check-in, companion, identity, frustration, or none), whichever model wrote it. Absent from an older server. */
    stakes?: { label: string; positive: number; negative: number }[];
    /** Thumbs by whether a case from Sonic's own record was in the prompt ("offered") and used by the reply ("cited"), or not there ("none"). Absent from an older server. */
    record?: { label: string; positive: number; negative: number }[];
    /** Thumbs by the situation fact (an id) the reply was shown. Absent from an older server. */
    facts?: { id: string; positive: number; negative: number }[];
    /** Thumbs by the joke told in the reply (an id) or "none". Absent from an older server. */
    jokes?: { id: string; positive: number; negative: number }[];
  };
}

export interface GraphAffiliateRow {
  affiliate: string;
  documents: number;
  chunks: number;
  edges: number;
  documents_without_edges: number;
  missing: string[];
}

/** The knowledge graph retrieval reads, per knowledge base. */
export interface GraphSummary {
  edges_total: number;
  documents_total: number;
  documents_without_edges: number;
  by_affiliate: GraphAffiliateRow[];
}

/** One scheduled routine, its last run and when it is next due (backend/utils/routines.py). */
export interface RoutineRow {
  id: string;
  label: string;
  does: string;
  every_hours: number;
  uses_model: boolean;
  last: { status: 'ok' | 'attention' | 'failed' | 'skipped'; started_at: string; counts: Record<string, number>; result: string } | null;
  next_due_at: string | null;
}

/** One account's cost over the period, for the Sonic Health "Cost by person" table (counts and dollars only): see backend/utils/user_usage.py. */
export interface UserCostRow {
  user: string;
  /** "evals" is the runs of the evals and tests, listed beside the people but not a person; they have no turns. */
  kind?: 'person' | 'evals';
  cost: number;
  tokens: number;
  turns: number;
  calls: number;
  cost_per_turn: number | null;
  cost_per_active_day: number | null;
  active_days: number;
  share: number | null;
  /** One figure per billing day of the period, oldest first. */
  per_day: number[];
}

export interface UsersSummary {
  days: string[];
  people: number;
  /** False when no dollars were counted at all (no prices set): the page shows tokens instead. */
  priced: boolean;
  cost: number;
  tokens: number;
  rows: UserCostRow[];
  /** The accounts below the biggest ones shown. */
  others: { people: number; cost: number; tokens: number } | null;
  /** What the evals and tests cost in the period (also listed as a row), or null when none ran. */
  evals?: { cost: number; tokens: number; calls: number } | null;
  /** What the usage page estimates for the whole period, minus what is tied to accounts and to the evals: background jobs and anything with no account. */
  unattributed_cost?: number | null;
  /** For every day: who used it and what each cost against the day's whole total (the dashboard graph and the Usage table); null when no dollars were counted. */
  daily_people?: UsersDays | null;
}

export interface DayPerson {
  user: string;
  /** True for the admin looking at the page. */
  you: boolean;
  cost: number;
  tokens: number;
  calls: number;
  turns: number;
  /** Their share of the whole day's cost, or null when the day cost nothing. */
  share: number | null;
}

export interface DayBreakdown {
  day: string;
  /** The whole day's estimated cost (the usage page's own figure). */
  total: number;
  /** Everyone who used the day, biggest first (at most 60). */
  people: DayPerson[];
  more_people: number;
  /** The runs of the evals and tests that day; null when there were none. */
  evals: { cost: number; tokens: number; calls: number; share: number | null } | null;
  /** What no account owns (background jobs): the rest of the day's total; null when there is none. */
  background: { cost: number; share: number | null } | null;
}

export interface UsersDays {
  days: string[];
  /** The viewing admin's account id, or null. */
  viewer: string | null;
  by_day: DayBreakdown[];
}

/** One of Sonic's goals, how it is going, and whether its lever is approved and acting (backend/utils/goals.py). Counts only. */
export interface GoalView {
  id: string;
  title: string;
  statement: string;
  signal: string;
  /** null for a goal that is only measured: it has no lever, so nothing to approve. */
  lever: string | null;
  guardrail: string | null;
  measure_only: boolean;
  rate_label: string;
  sample_label: string;
  /** What the numbers cover, e.g. "Last 28 days" and "the 28 days before" (backend/components/sonic_goals.py). */
  window_label?: string;
  previous_window_label?: string;
  state: 'on_track' | 'drifting' | 'unproven' | 'not_enough_data';
  numbers: {
    taken: number;
    passed: number;
    sample: number;
    rate: number | null;
    previous_sample: number;
    previous_rate: number | null;
    made: number;
    held_back: number;
    people: { measured: number; stretched: number; any: number };
    /** Exact, admin-only sentences about the week's counts. */
    details: string[];
    /** Why a good-looking share is not being called on track (the numbers behind it cannot tell), in words. Empty when nothing is in the way. */
    unproven?: string[];
  };
  target_rate: number;
  min_sample: number;
  approval: { approved: boolean; by: string | null; at: string | null; stale: boolean };
  guardrail_tripped: boolean;
  lever_applies: boolean;
  revision: number;
}

/** What a "Source: Memory" citation opens: the notes that matched and the saved facts that relate (backend/utils/memory_sources.py). */
export interface MemorySources {
  notes: Array<{ text: string; when: string | null }>;
  facts: Array<{ id: string; text: string; category: string }>;
}

export interface SonicHealth {
  days: number;
  generated_at: string;
  safety: SafetySummary;
  counters: CountersSummary;
  observations: ObservationView[];
  usage?: UsageSummary;
  /** What each account cost; null when it could not be read. */
  users?: UsersSummary | null;
  budget?: BudgetView;
  /** null when that part could not be read. */
  feedback?: FeedbackSummary | null;
  graph?: GraphSummary | null;
  routines?: RoutineRow[] | null;
  /** Sonic's goals; null when they could not be read. */
  goals?: GoalView[] | null;
}

export interface ReflectionResult {
  proposed: string[];
  confirmed: string[];
  unsupported: string[];
}

async function adminRequest<T>(path: string, method: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE', body?: unknown): Promise<T> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}${path}`, {
    method,
    headers: { ...authHeaders, ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}) },
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  if (res.status === 403) throw new Error('Admins only.');
  if (!res.ok) {
    let detail = '';
    try { detail = (await res.json())?.detail ?? ''; } catch { /* no JSON body */ }
    throw new Error(typeof detail === 'string' && detail ? detail : `Request failed (${res.status}).`);
  }
  return res.json();
}

export function getBudgetRequests(): Promise<BudgetRequests> {
  return adminRequest<BudgetRequests>('/api/admin/budget/requests', 'GET');
}

export function decideBudgetRequest(id: string, decision: 'approve' | 'decline'): Promise<BudgetIncreaseRequest> {
  return adminRequest<BudgetIncreaseRequest>(`/api/admin/budget/requests/${encodeURIComponent(id)}/${decision}`, 'POST');
}

/** What is using the server's memory (backend/utils/server_memory.py). Every field can be null where the server cannot tell (a developer's machine). */
export interface ServerMemory {
  container: { limit_mb: number | null; used_mb: number | null; anon_mb: number | null; file_cache_mb: number | null; inactive_cache_mb: number | null; working_set_mb: number | null };
  process: { rss_mb: number | null; peak_rss_mb: number | null };
  held: { conversations_in_memory: number; messages_in_memory: number; folder_people: number; folder_files: number; folder_mb: number | null; temp_filesystem: string | null; temp_is_memory: boolean | null };
  sandbox: { headroom_now_mb: number | null; headroom_counting_cache_mb: number | null; need_warm_mb: number; need_cold_mb: number; compiled_cache_present: boolean; would_run_now: boolean | null; would_run_counting_cache: boolean | null };
  reclaimable_share_of_used: number | null;
}

/** Sonic's record of its own work (backend/utils/experience_capture.py): abstract dated notes, pending until approved. */
export interface ExperienceReflection { status: string; text: string; }
export interface ExperienceNote { id: string; on: string; kind: string; signal: string; area: string; what: string; status: string; count: number; reflection?: ExperienceReflection; /** the sentence a pattern note is matched by, and the template that wrote it (signal 'pattern') */ key?: string; template?: string; }
export interface RecordNote { id: string; on: string; kind: string; what: string; leaning: string; area: string; reflection: ExperienceReflection; }
export interface ExperiencesView {
  pending: ExperienceNote[]; approved: ExperienceNote[]; registry: RecordNote[];
  limits: { per_day: number; waiting: number; expires_days: number; reflections_at_once: number };
}

export function getExperiences(): Promise<ExperiencesView> {
  return adminRequest<ExperiencesView>('/api/admin/experiences', 'GET');
}
/** One voice example or situation fact for review (backend/utils/voice_review.py): what it says, whether it may be used now, the registry's own setting, whether a person overrode it here, and how often it was used in the last `days` days. */
export interface VoiceReviewItem { kind: 'example' | 'fact' | 'shape' | 'joke'; id: string; situation: string; asks: string[]; approved: boolean; default: boolean; decision: 'approved' | 'removed' | null; used: number; tone: string; text: string[]; }
export interface VoiceReviewView { items: VoiceReviewItem[]; days: number; }
export type VoiceReviewAction = 'approve' | 'remove' | 'reset';
export function getVoiceReview(): Promise<VoiceReviewView> {
  return adminRequest<VoiceReviewView>('/api/admin/voice-review', 'GET');
}
export function decideVoiceReview(kind: VoiceReviewItem['kind'], id: string, action: VoiceReviewAction): Promise<VoiceReviewView> {
  return adminRequest<VoiceReviewView>(`/api/admin/voice-review/${kind}/${encodeURIComponent(id)}/${action}`, 'POST');
}
/** A template for notes that code writes from a finished day's counters (backend/utils/pattern_notes.py): approved once, never note by note. */
export interface PatternTemplate { id: string; name: string; rule: string; key: string; careful: string; example: string; approved: boolean; approved_at?: string | null; notes: number; latest: string | null; }
export interface PatternTemplatesView { templates: PatternTemplate[]; limits: { per_week: number; recent_days: number; backfill: number }; }
export function getPatternTemplates(): Promise<PatternTemplatesView> {
  return adminRequest<PatternTemplatesView>('/api/admin/pattern-templates', 'GET');
}
export async function approvePatternTemplate(id: string): Promise<PatternTemplate[]> {
  return (await adminRequest<{ templates: PatternTemplate[] }>(`/api/admin/pattern-templates/${encodeURIComponent(id)}/approve`, 'POST')).templates;
}
export async function revokePatternTemplate(id: string): Promise<PatternTemplate[]> {
  return (await adminRequest<{ templates: PatternTemplate[] }>(`/api/admin/pattern-templates/${encodeURIComponent(id)}/revoke`, 'POST')).templates;
}
export function backfillPatternNotes(): Promise<{ written: number; capped: number; templates: PatternTemplate[] }> {
  return adminRequest<{ written: number; capped: number; templates: PatternTemplate[] }>('/api/admin/pattern-templates/backfill', 'POST');
}
export function approveExperience(id: string): Promise<ExperiencesView> {
  return adminRequest<ExperiencesView>(`/api/admin/experiences/${encodeURIComponent(id)}/approve`, 'POST');
}
export function editExperience(id: string, text: string): Promise<ExperiencesView> {
  return adminRequest<ExperiencesView>(`/api/admin/experiences/${encodeURIComponent(id)}`, 'PATCH', { text });
}
export function deleteExperience(id: string): Promise<ExperiencesView> {
  return adminRequest<ExperiencesView>(`/api/admin/experiences/${encodeURIComponent(id)}`, 'DELETE');
}

export function writeExperienceReflections(): Promise<{ pending: number; nothing: number; errors: number; view: ExperiencesView }> {
  return adminRequest('/api/admin/experiences/reflections/write', 'POST');
}
export function decideExperienceReflection(id: string, action: 'approve' | 'edit' | 'remove', text?: string): Promise<ExperiencesView> {
  return adminRequest<ExperiencesView>(`/api/admin/experiences/${encodeURIComponent(id)}/reflection`, 'POST', { action, text });
}

/** What kind of system Sonic is, from evidence (backend/utils/self_model.py). */
export interface SelfModelFact { key: string; text: string; }
export interface SelfModelStatement { id: string; text: string; status: string; cites: SelfModelFact[]; stale?: boolean; created_at?: string; }
export interface SelfModelView { facts: SelfModelFact[]; pending: SelfModelStatement[]; approved: SelfModelStatement[]; limits: { most: number; used: number }; }

export function getSelfModel(): Promise<SelfModelView> {
  return adminRequest<SelfModelView>('/api/admin/self-model', 'GET');
}
export function writeSelfModel(): Promise<{ stored?: number; dropped?: number; facts?: number; error?: boolean; view: SelfModelView }> {
  return adminRequest('/api/admin/self-model/write', 'POST');
}
export function approveSelfModelStatement(id: string): Promise<SelfModelView> {
  return adminRequest<SelfModelView>(`/api/admin/self-model/${encodeURIComponent(id)}/approve`, 'POST');
}
export function editSelfModelStatement(id: string, text: string): Promise<SelfModelView> {
  return adminRequest<SelfModelView>(`/api/admin/self-model/${encodeURIComponent(id)}`, 'PATCH', { text });
}
export function retireSelfModelStatement(id: string): Promise<SelfModelView> {
  return adminRequest<SelfModelView>(`/api/admin/self-model/${encodeURIComponent(id)}`, 'DELETE');
}

export interface HttpHost { host: string; note: string; added_by: string; added_at: string; }
export interface HttpHostsView { hosts: HttpHost[]; max: number; }
export function getHttpHosts(): Promise<HttpHostsView> {
  return adminRequest<HttpHostsView>('/api/admin/http-hosts', 'GET');
}
export function addHttpHost(host: string, note: string): Promise<HttpHost> {
  return adminRequest<HttpHost>('/api/admin/http-hosts', 'POST', { host, note });
}
export function removeHttpHost(host: string): Promise<{ removed: boolean }> {
  return adminRequest<{ removed: boolean }>(`/api/admin/http-hosts/${encodeURIComponent(host)}`, 'DELETE');
}

/** The person's own variables and saved requests for Sonic's request tool. A secret comes back by name and host only, never its value. */
export interface ApiVariable { name: string; secret: boolean; host?: string; value?: string; source: string; updated_at: string; }
export interface ApiSavedRequest { name: string; method: string; url: string; headers: string[]; body: string | null; checks: string[]; save: string[]; updated_at: string; }
export interface ApiWorkbench { variables: ApiVariable[]; saved: ApiSavedRequest[]; max_variables: number; max_saved: number; }
async function workbenchRequest<T>(path: string, method: 'GET' | 'PUT' | 'DELETE', body?: unknown): Promise<T> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}${path}`, {
    method,
    headers: { ...authHeaders, ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}) },
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  if (!res.ok) throw new Error(await readErrorDetail(res, `Request failed (${res.status}).`));
  return res.json();
}
export function getApiWorkbench(): Promise<ApiWorkbench> {
  return workbenchRequest<ApiWorkbench>('/api/settings/api-workbench', 'GET');
}
export function setApiVariable(name: string, value: string, secret: boolean, host: string): Promise<ApiVariable> {
  return workbenchRequest<ApiVariable>('/api/settings/api-variables', 'PUT', { name, value, secret, host });
}
export function removeApiVariable(name: string): Promise<{ removed: boolean }> {
  return workbenchRequest<{ removed: boolean }>(`/api/settings/api-variables/${encodeURIComponent(name)}`, 'DELETE');
}
export function removeApiSavedRequest(name: string): Promise<{ removed: boolean }> {
  return workbenchRequest<{ removed: boolean }>(`/api/settings/api-requests/${encodeURIComponent(name)}`, 'DELETE');
}

export function getServerMemory(): Promise<ServerMemory> {
  return adminRequest<ServerMemory>('/api/admin/server-memory', 'GET');
}

export function getSonicHealth(days: number): Promise<SonicHealth> {
  return adminRequest<SonicHealth>(`/api/admin/sonic-health?days=${encodeURIComponent(days)}`, 'GET');
}

/** Approves (or withdraws approval of) the current revision of one of Sonic's goals. Until approved, a goal is only measured. */
export function setGoalApproval(goalId: string, approved: boolean): Promise<{ goal: string; approval: GoalView['approval'] }> {
  return adminRequest(`/api/admin/goals/${encodeURIComponent(goalId)}/approval`, 'PUT', { approved });
}

export function approveObservation(key: string): Promise<{ observations: ObservationView[] }> {
  return adminRequest(`/api/admin/observations/${encodeURIComponent(key)}/approve`, 'POST');
}

export function retireObservation(key: string): Promise<{ observations: ObservationView[] }> {
  return adminRequest(`/api/admin/observations/${encodeURIComponent(key)}/retire`, 'POST');
}

export function runObservationReflection(days: number): Promise<{ result: ReflectionResult; observations: ObservationView[] }> {
  return adminRequest('/api/admin/observations/reflect', 'POST', { days });
}

export interface ShelfItem {
  key: string;
  url: string;
  domain: string;
  title: string;
  summary: string;
  topic: string;
  read_at: string;
  status: 'live' | 'removed';
  offered: number;
  /** What a system like Sonic takes from the piece: pending until an admin approves it, and only an approved one is ever said. */
  reflection?: { status: '' | 'pending' | 'approved' | 'none' | 'removed'; text: string };
}

export interface ReadingShelf {
  items: ShelfItem[];
  blocked_domains: string[];
  last_attempt_at: string | null;
  refresh_days: number;
  expires_after_days: number;
  topics: string[];
  offered_total: number;
  reflections_pending?: number;
  reflections_missing?: number;
  /** Only on a "search now": what that one search did. */
  result?: { status: 'added' | 'nothing' | 'skipped' | 'error'; topic?: string; domain?: string; reasons?: Record<string, number> };
}

/** What any signed-in person may see of Sonic's reading shelf: live items only, no admin fields. */
export interface PublicShelfItem {
  url: string;
  domain: string;
  title: string;
  summary: string;
  topic: string;
  read_at: string;
  /** An admin-approved takeaway, or an empty string. */
  reflection?: string;
}

export const getPublicReadingShelf = (): Promise<{ items: PublicShelfItem[]; topics: string[] }> =>
  taskRequest('/api/reading-shelf', {}, 'Failed to load what Sonic has been reading.');

export function getReadingShelf(): Promise<ReadingShelf> {
  return adminRequest<ReadingShelf>('/api/admin/reading-shelf', 'GET');
}

export function removeShelfItem(key: string, blockSource: boolean): Promise<ReadingShelf> {
  return adminRequest(`/api/admin/reading-shelf/${encodeURIComponent(key)}/remove`, 'POST', { block_source: blockSource });
}

export function unblockShelfSource(domain: string): Promise<ReadingShelf> {
  return adminRequest(`/api/admin/reading-shelf/blocked/${encodeURIComponent(domain)}`, 'DELETE');
}

export function writeShelfReflections(): Promise<ReadingShelf> {
  return adminRequest('/api/admin/reading-shelf/reflect', 'POST');
}

export function decideShelfReflection(key: string, action: 'approve' | 'edit' | 'remove', text?: string): Promise<ReadingShelf> {
  return adminRequest(`/api/admin/reading-shelf/${encodeURIComponent(key)}/reflection`, 'POST', { action, text });
}

export function refreshReadingShelf(): Promise<ReadingShelf> {
  return adminRequest('/api/admin/reading-shelf/refresh', 'POST');
}

/** A card of Sonic's own knowledge base that is live: written from a public page, approved by an admin, readable by every user's Sonic (backend/utils/knowledge_base.py). */
export interface LearnedCard {
  key: string;
  url: string;
  domain: string;
  title: string;
  kind: string;
  body: string;
  approved_at: string | null;
  expires_at: string | null;
  expired: boolean;
  /** How many times a search returned it to the model: what the ceiling's eviction reads. */
  uses: number;
  last_used_at: string | null;
}

/** A card Sonic proposed that nobody can read until an admin approves it. */
export interface PendingCard {
  key: string;
  url: string;
  domain: string;
  title: string;
  kind: string;
  body: string;
  proposed_at: string | null;
  /** Who asked Sonic to learn the page: a member (look hardest) or an admin. Never which person. */
  by?: 'admin' | 'member';
}

/** A page Sonic read on its own that an admin has not decided on (backend/utils/kb_candidates.py): its address, how many times it was read, and why learning it failed, if it did. Never who read it. */
export interface CandidatePage {
  key: string;
  url: string;
  domain: string;
  seen: number;
  first_seen: string | null;
  last_seen: string | null;
  problem?: string | null;
}

export interface LearnedKnowledge {
  live: LearnedCard[];
  pending: PendingCard[];
  candidates: CandidatePage[];
  tombstones: number;
  max_cards: number;
  proposals_left_today: number;
  member_proposals_per_day: number;
  min_score: number;
  expiry_days: Record<string, number>;
  worst_case_mb: number;
  never_used: number;
}

export function getLearnedKnowledge(): Promise<LearnedKnowledge> {
  return adminRequest<LearnedKnowledge>('/api/admin/knowledge', 'GET');
}

export function decideLearnedCard(key: string, action: 'approve' | 'reject' | 'remove'): Promise<LearnedKnowledge> {
  return adminRequest(`/api/admin/knowledge/${encodeURIComponent(key)}/${action}`, 'POST');
}

/** Learn runs the proposal on a page Sonic read (the card then WAITS for approval like any other); dismiss turns it away without fetching it. A page that cannot be learned is a 400 whose message says why. */
export function decideCandidate(key: string, action: 'learn' | 'dismiss'): Promise<LearnedKnowledge> {
  return adminRequest(`/api/admin/knowledge/candidates/${encodeURIComponent(key)}/${action}`, 'POST');
}

export interface OpsSuggestion {
  key: string;
  kind: 'recurring' | 'stale' | 'review';
  title: string;
  detail: string;
  /** A ready-made question for the chat box, or null when there is nothing to ask Sonic (the review happens on the page). */
  prompt: string | null;
}

export interface OpsSuggestions {
  suggestions: OpsSuggestion[];
  /** Whether errAgent could be read: "unavailable" means incident suggestions are missing, not that there are none. */
  incidents: 'ok' | 'not_configured' | 'unavailable';
  generated_at: string;
}

export function getOpsSuggestions(): Promise<OpsSuggestions> {
  return adminRequest<OpsSuggestions>('/api/admin/ops-suggestions', 'GET');
}

export function decideOpsSuggestion(key: string, decision: 'dismiss' | 'snooze'): Promise<{ hidden_until: string }> {
  return adminRequest(`/api/admin/ops-suggestions/${encodeURIComponent(key)}/${decision}`, 'POST');
}

/** Welcome-screen questions built from this person's own state (documents, integrations, repo) for one scope. */
export async function getExampleQuestions(affiliate: string): Promise<string[]> {
  return (await fetchExamplePayload(affiliate)).questions;
}

/** The labelled welcome cards. A server from before the cards existed sends only the plain list, which becomes unlabelled cards. */
export async function getExampleCards(affiliate: string): Promise<ExampleCard[]> {
  const { questions, cards } = await fetchExamplePayload(affiliate);
  return cards.length ? cards : questions.map(text => ({ text }));
}

/** A welcome card the server builds (backend/utils/example_questions.py). `prefill` leaves `prompt` in the message box to edit; `open` goes to the page at `path`; `demo` says the conversation works on the demo project; `kind` is counted when
 *  the card is pressed (a new-account card). */
export interface ExampleCard { text: string; label?: string; action?: 'attach' | 'open' | 'prefill'; prompt?: string; path?: string; demo?: boolean; kind?: string }

/** A press of a new-account welcome card, counted by kind (counts only: backend/utils/activation.py). Never throws and never waits: a card must work whether or not the count does. */
export function trackWelcomeCard(kind: string): void {
  void (async () => {
    try {
      const authHeaders = await getAuthHeaders();
      await fetch(`${BASE_URL}/api/welcome-click`, { method: 'POST', keepalive: true, headers: { 'Content-Type': 'application/json', ...authHeaders }, body: JSON.stringify({ kind }) });
    } catch {
      // not counted
    }
  })();
}

async function fetchExamplePayload(affiliate: string): Promise<{ questions: string[]; cards: ExampleCard[] }> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/example-questions?affiliate=${encodeURIComponent(affiliate)}`, {
    headers: { ...authHeaders }
  });
  if (!res.ok) throw new Error("Failed to fetch example questions.");
  const data = await res.json();
  const questions: string[] = Array.isArray(data?.questions) ? data.questions.filter((q: unknown) => typeof q === "string") : [];
  const cards = Array.isArray(data?.cards)
    ? data.cards
        .filter((c: unknown): c is { text: string; label?: unknown; action?: unknown; prompt?: unknown } => !!c && typeof (c as { text?: unknown }).text === "string")
        .map((c: { text: string; label?: unknown; action?: unknown; prompt?: unknown }): ExampleCard => {
          const card: ExampleCard = { text: c.text };
          if (typeof c.label === "string" && c.label) card.label = c.label;
          if (c.action === "attach") {
            card.action = "attach";
            if (typeof c.prompt === "string" && c.prompt) card.prompt = c.prompt;
          }
          return card;
        })
    : [];
  return { questions, cards };
}

export async function getCalendarStatus(): Promise<CalendarConnectionStatus> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/calendar/status`, {
    headers: { ...authHeaders }
  });
  if (!res.ok) throw new Error("Failed to fetch Google Calendar connection status.");
  return res.json();
}

export async function startCalendarConnection(returnTo: string): Promise<{ authorization_url: string }> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/calendar/connect/start?return_to=${encodeURIComponent(returnTo)}`, {
    method: "POST",
    headers: { ...authHeaders }
  });
  if (!res.ok) throw new Error("Failed to start Google Calendar connection.");
  return res.json();
}

export async function disconnectCalendar(): Promise<{ connected: boolean }> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/calendar/disconnect`, {
    method: "POST",
    headers: { ...authHeaders }
  });
  if (!res.ok) throw new Error("Failed to disconnect Google Calendar.");
  return res.json();
}

export async function getMicrosoftStatus(): Promise<CalendarConnectionStatus> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/microsoft/status`, { headers: { ...authHeaders } });
  if (!res.ok) throw new Error("Failed to fetch Microsoft connection status.");
  return res.json();
}

export async function startMicrosoftConnection(returnTo: string): Promise<{ authorization_url: string }> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/microsoft/connect/start?return_to=${encodeURIComponent(returnTo)}`, {
    method: "POST",
    headers: { ...authHeaders }
  });
  if (res.status === 503) throw new Error("Microsoft isn't set up on this server yet.");
  if (!res.ok) throw new Error("Failed to start Microsoft connection.");
  return res.json();
}

export async function disconnectMicrosoft(): Promise<{ connected: boolean }> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/microsoft/disconnect`, {
    method: "POST",
    headers: { ...authHeaders }
  });
  if (!res.ok) throw new Error("Failed to disconnect Microsoft.");
  return res.json();
}

/**
 * List the current user's conversation threads
 */
export interface ConversationSummary {
  session_id: string;
  title: string;
  updated_at: string;
}

export async function listConversations(): Promise<ConversationSummary[]> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/conversations`, {
    headers: { ...authHeaders }
  });
  if (!res.ok) {
    throw new Error("Failed to list conversations.");
  }
  return res.json();
}

export interface ConversationSearchResult {
  session_id: string;
  title: string;
  updated_at: string;
  /** Position of the newest matching message in the saved conversation. */
  seq: number;
  who: "you" | "sonic";
  snippet: string;
  /** How many messages in that conversation match. */
  count: number;
}

export interface ConversationSearchResponse {
  results: ConversationSearchResult[];
  /** Other conversations matched too, beyond the ones listed. */
  more: boolean;
  /** A search query ran out of time, so the list may be missing conversations. */
  timed_out: boolean;
}

/** The signed-in person's own conversations that contain `query`, each with the matching line. */
export async function searchConversations(query: string): Promise<ConversationSearchResponse> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/conversations/search?q=${encodeURIComponent(query)}`, {
    headers: { ...authHeaders }
  });
  if (!res.ok) {
    throw new Error("Failed to search conversations.");
  }
  return res.json();
}

/**
 * Editing a sent message, first half: cuts the conversation back to just before the person's `fromEnd`th-from-last message (0 = their last), which must carry `text`. The caller then sends the new
 * words as an ordinary message. Throws an Error whose message is the server's plain reason.
 */
export async function rewindConversation(sessionId: string, text: string, fromEnd: number): Promise<{ status: string; position: number; removed: number }> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/chat/rewind`, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...authHeaders },
    body: JSON.stringify({ session_id: sessionId, text, from_end: fromEnd })
  });
  if (!res.ok) {
    let detail = "";
    try { const body = await res.json(); detail = typeof body?.detail === "string" ? body.detail : ""; } catch { /* no body */ }
    throw new Error(detail || "Could not edit that message.");
  }
  return res.json();
}

export async function branchConversation(sessionId: string, text: string, fromEnd: number): Promise<{ status: string; session_id: string; title: string; copied: number; photos: number; dropped: number; documents: number }> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/chat/fork`, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...authHeaders },
    body: JSON.stringify({ session_id: sessionId, text, from_end: fromEnd })
  });
  if (!res.ok) {
    let detail = "";
    try { const body = await res.json(); detail = typeof body?.detail === "string" ? body.detail : ""; } catch { /* no body */ }
    throw new Error(detail || "Could not branch this conversation.");
  }
  return res.json();
}

export async function renameConversation(sessionId: string, title: string): Promise<{ status: string; title: string }> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/conversations/${encodeURIComponent(sessionId)}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json", ...authHeaders },
    body: JSON.stringify({ title })
  });
  if (!res.ok) {
    throw new Error("Failed to rename conversation.");
  }
  return res.json();
}

export interface ConversationPage {
  session_id: string;
  title: string;
  messages: any[];
  /** Index (in the full saved transcript) of the first message in this page; 0 means nothing earlier. */
  start: number;
  total: number;
  /** The Tokens card's figures (components/sessionColumnLogic.ts readTokenUsage), on the newest page of a signed-in person's conversation. */
  token_usage?: unknown;
}

/**
 * Fetch one page of a conversation thread — the newest `limit` messages by default, or the `limit`
 * messages just before index `before` to page backwards (pass the previous page's `start`).
 */
export async function getConversation(
  sessionId: string,
  opts: { limit?: number; before?: number } = {}
): Promise<ConversationPage> {
  const authHeaders = await getAuthHeaders();
  const params = new URLSearchParams();
  if (opts.limit !== undefined) params.set("limit", String(opts.limit));
  if (opts.before !== undefined) params.set("before", String(opts.before));
  const query = params.toString();
  const res = await fetch(`${BASE_URL}/api/conversations/${encodeURIComponent(sessionId)}${query ? `?${query}` : ""}`, {
    headers: { ...authHeaders }
  });
  if (!res.ok) {
    throw new Error("Failed to load conversation.");
  }
  return res.json();
}

/** What home Sonnet or Muse passed to Sonic that this chat shows. `watch` is true for someone who has either, so the page keeps asking. */
export async function getPeerNotes(sessionId: string): Promise<{ notes: PeerNote[]; watch: boolean }> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/conversations/${encodeURIComponent(sessionId)}/peer-notes`, { headers: { ...authHeaders } });
  if (!res.ok) throw new Error("Failed to load passed-on messages.");
  return res.json();
}

/**
 * Delete one conversation thread
 */
export async function deleteConversation(sessionId: string): Promise<any> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/conversations/${encodeURIComponent(sessionId)}`, {
    method: "DELETE",
    headers: { ...authHeaders }
  });
  if (!res.ok) {
    throw new Error("Failed to delete conversation.");
  }
  return res.json();
}

/**
 * List the current user's saved memory facts
 */
export interface UserFact {
  id: string;
  username: string;
  category: string;
  fact: string;
  source: "explicit" | "inferred" | "pattern" | "user_edit" | "safety_support";
  confidence: number;
  effective_confidence: number;
  created_at: string;
  updated_at: string;
  active: boolean;
  goal_status: string | null;
  last_nudged_at: string | null;
  /** The notes this one is bound to (about the same thing, like an employer and a project there). They are recalled together. */
  related_facts?: { id: string; fact: string }[];
  /** Which part of their life the note is about; null for one Sonic has not sorted yet. */
  domain?: MemoryDomain | null;
  /** The person set the domain themselves, so Sonic never changes it. */
  domain_locked?: boolean;
  /** Names this note shares with linked notes that are written two ways ("Ashlyn" / "Ashlynn"): Sonic treats them as one person and writes `shown_as`, unless the person says otherwise. */
  name_variants?: { names: string[]; shown_as: string }[];
}

export type MemoryDomain = "work" | "own" | "personal" | "general";

/** How many memory notes are waiting to be folded together and the number at which they are (the compaction meter; backend/utils/compaction_meter.py). Counts only. */
export async function getCompactionMeter(): Promise<{ uncompacted: number; threshold: number }> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/memory/compaction-meter`, { headers: { ...authHeaders } });
  if (!res.ok) throw new Error("Failed to load the compaction meter.");
  return res.json();
}

export async function listMemoryFacts(): Promise<UserFact[]> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/memory`, {
    headers: { ...authHeaders }
  });
  if (!res.ok) {
    throw new Error("Failed to load memory.");
  }
  return res.json();
}

/**
 * Delete one memory fact
 */
export async function deleteMemoryFact(factId: string): Promise<any> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/memory/${encodeURIComponent(factId)}`, {
    method: "DELETE",
    headers: { ...authHeaders }
  });
  if (!res.ok) {
    throw new Error("Failed to delete memory fact.");
  }
  return res.json();
}

/**
 * Rewrite one saved note (and optionally its category). Resolves to the note as the list shows it; throws an Error carrying the server's
 * plain-language reason when the text can't be saved (empty, too long, couldn't be embedded).
 */
export async function editMemoryFact(factId: string, fact: string, category?: string): Promise<UserFact> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/memory/${encodeURIComponent(factId)}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json", ...authHeaders },
    body: JSON.stringify(category ? { fact, category } : { fact })
  });
  if (!res.ok) {
    let reason = "Failed to save that memory.";
    try {
      const body = await res.json();
      if (res.status === 400 && typeof body?.detail === "string") reason = body.detail;
    } catch { /* keep the generic message */ }
    throw new Error(reason);
  }
  return res.json();
}

/** Files a note under another part of the person's life (work, their own projects, personal, general). Only the label changes: the wording stays as it is. */
export async function setMemoryDomain(factId: string, domain: MemoryDomain): Promise<UserFact> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/memory/${encodeURIComponent(factId)}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json", ...authHeaders },
    body: JSON.stringify({ domain })
  });
  if (!res.ok) {
    let reason = "Failed to change that.";
    try {
      const body = await res.json();
      if (res.status === 400 && typeof body?.detail === "string") reason = body.detail;
    } catch { /* keep the generic message */ }
    throw new Error(reason);
  }
  return res.json();
}

/** Says two spellings of a name are different people (or, with `different` false, takes that back): Sonic then never treats them as one. */
export async function setNameAlias(a: string, b: string, different = true): Promise<void> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/memory/name-aliases`, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...authHeaders },
    body: JSON.stringify({ a, b, different })
  });
  if (!res.ok) {
    let reason = "Failed to save that.";
    try {
      const body = await res.json();
      if (res.status === 400 && typeof body?.detail === "string") reason = body.detail;
    } catch { /* keep the generic message */ }
    throw new Error(reason);
  }
}

/** Says two notes do not belong together: the link between them is removed (both ways). */
export async function deleteMemoryLink(factId: string, otherId: string): Promise<void> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/memory/${encodeURIComponent(factId)}/links/${encodeURIComponent(otherId)}`, {
    method: "DELETE",
    headers: { ...authHeaders }
  });
  if (!res.ok) {
    throw new Error("Failed to remove that link.");
  }
}

/**
 * Things the user said are coming up, which Sonic may ask about once afterwards
 */
/** One detail of something coming up, with where Sonic got it. A detail that was never said is absent, which the page shows as "not known". */
export interface OpenLoopField {
  value: string | null;
  source: 'user' | 'assistant_confirmed' | 'calendar' | 'user_edit';
  /** How the detail is said ("7 PM (they said 7; PM assumed for a social plan)"). */
  display: string;
}

export interface OpenLoop {
  id: string;
  text: string;
  due_date: string; // YYYY-MM-DD, the user's own calendar day
  kind: string;
  status: string;
  fields?: { time?: OpenLoopField; with?: OpenLoopField; where?: OpenLoopField };
  /** When Sonic will look at it next and what it last decided, in words; absent when Sonic does not start conversations. */
  follow_up?: { next: string; last: string } | null;
  corrected_at?: string | null;
  confirmed_at?: string | null;
}

export async function listOpenLoops(): Promise<OpenLoop[]> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/open-loops`, { headers: { ...authHeaders } });
  if (!res.ok) {
    throw new Error("Failed to load upcoming items.");
  }
  return res.json();
}

export async function deleteOpenLoop(loopId: string): Promise<any> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/open-loops/${encodeURIComponent(loopId)}`, {
    method: "DELETE",
    headers: { ...authHeaders }
  });
  if (!res.ok) {
    throw new Error("Failed to remove that upcoming item.");
  }
  return res.json();
}

/** What the person may change about something coming up. An empty string for `time`, `with` or `where` clears it back to "not known"; `status` is "cancelled" or "open" (restore). */
export interface OpenLoopChanges {
  time?: string;
  with?: string;
  where?: string;
  due_date?: string;
  status?: 'cancelled' | 'open';
  confirm?: boolean;
}

/** Corrects something coming up. The server says why when it cannot keep a value (a street address, a link, "7" with no AM or PM, a day out of range). */
export async function updateOpenLoop(loopId: string, changes: OpenLoopChanges): Promise<OpenLoop> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/open-loops/${encodeURIComponent(loopId)}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json", ...authHeaders },
    body: JSON.stringify(changes)
  });
  if (!res.ok) {
    let reason = "Failed to save that change.";
    try {
      const body = await res.json();
      if (res.status === 400 && typeof body?.detail === "string") reason = body.detail;
    } catch { /* keep the generic message */ }
    throw new Error(reason);
  }
  return res.json();
}

export type TaskKind = 'research' | 'pr_review' | 'code_audit';

/** A task the person set up for Sonic to run on a schedule (a web search, or a read-only look at their own repository), and what it has found. */
export interface UserTask {
  id: string;
  kind: TaskKind;
  repo: string;
  title: string;
  topic: string;
  /** More searches this one task runs in the same run (up to 3), e.g. other job titles. */
  extra_topics: string[];
  details: string;
  cadence: 'daily' | 'weekly';
  hour: number;
  weekday: number | null;
  /** 0 = at the time chosen; 2 or 3 = sometime in that many hours from it, at a quiet moment. */
  window_hours: number;
  sources: string[];
  location: string;
  schedule: string;
  status: 'active' | 'paused';
  paused_because: string | null;
  next_run_at: string | null;
  last_run_at: string | null;
  last_status: string | null;
  waiting: number;
}

export interface TaskSpec {
  kind?: TaskKind;
  repo?: string;
  title: string;
  topic: string;
  extra_topics?: string[];
  details: string;
  cadence: 'daily' | 'weekly';
  hour: number;
  weekday: number;
  window_hours?: number;
  sources: string[];
  location: string;
}

export interface TaskResultItem {
  title: string;
  url: string;
  domain: string;
  note: string;
}

export interface TaskRun {
  id: string;
  task_id: string;
  status: 'ok' | 'nothing_new' | 'failed';
  trigger: 'scheduled' | 'manual';
  started_at: string | null;
  headline: string;
  items: TaskResultItem[];
  seen: boolean;
  /** Why the run landed when it did, written by the server from what it checked ("Ran at its scheduled time.", "Waited for you to be away for a while, ..."). */
  reason?: string;
  window?: { starts_at: string; ends_at: string } | null;
}

export interface TasksResponse {
  tasks: UserTask[];
  limits: {
    max_tasks: number; runs_per_day: number; runs_today: number; sources: string[]; source_labels: Record<string, string>;
    kinds?: TaskKind[]; kind_labels?: Record<string, string>; github_connected?: boolean;
  };
}

async function taskRequest<T>(path: string, init: RequestInit, fallback: string): Promise<T> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}${path}`, {
    ...init,
    headers: { ...(init.body ? { 'Content-Type': 'application/json' } : {}), ...authHeaders },
  });
  if (!res.ok) {
    throw new Error(await readErrorDetail(res, fallback));
  }
  return res.json();
}

export const listGithubNotices = (): Promise<{ notices: unknown[] }> => taskRequest('/api/github-notices', {}, 'Failed to load GitHub notices.');
export const dismissGithubNotice = (id: string): Promise<{ dismissed: boolean }> => taskRequest(`/api/github-notices/${encodeURIComponent(id)}`, { method: 'DELETE' }, 'Failed to dismiss that notice.');
/** A finding dismissed (or, with `undo`, brought back) on a pull request review card (POST /api/pr-review/dismiss): remembered for this person and repository, so a later review does not raise it again. */
export const dismissPrReviewFinding = (body: { repo: string; finding_id: string; undo: boolean }): Promise<{ ok: boolean }> =>
  taskRequest('/api/pr-review/dismiss', { method: 'POST', body: JSON.stringify(body) }, 'Could not save that.');
export const investigateGithubNotice = (id: string): Promise<{ ok: boolean; ask?: string; reason?: string }> => taskRequest(`/api/github-notices/${encodeURIComponent(id)}/investigate`, { method: 'POST' }, 'Failed to start that investigation.');
export const listGithubWatches = (): Promise<{ watches: unknown[] }> => taskRequest('/api/github-watches', {}, 'Failed to load the watched pull requests.');
export const stopGithubWatch = (id: string): Promise<{ stopped: boolean }> => taskRequest(`/api/github-watches/${encodeURIComponent(id)}`, { method: 'DELETE' }, 'Failed to stop watching that pull request.');

export const listTasks = (): Promise<TasksResponse> => taskRequest('/api/tasks', {}, 'Failed to load your tasks.');
export const createTask = (spec: TaskSpec): Promise<UserTask> =>
  taskRequest('/api/tasks', { method: 'POST', body: JSON.stringify(spec) }, 'Failed to create that task.');
export const updateTask = (id: string, changes: Partial<TaskSpec> & { status?: 'active' | 'paused' }): Promise<UserTask> =>
  taskRequest(`/api/tasks/${encodeURIComponent(id)}`, { method: 'PATCH', body: JSON.stringify(changes) }, 'Failed to update that task.');
export const deleteTask = (id: string): Promise<{ status: string }> =>
  taskRequest(`/api/tasks/${encodeURIComponent(id)}`, { method: 'DELETE' }, 'Failed to delete that task.');
export const listTaskRuns = (id: string): Promise<{ runs: TaskRun[] }> =>
  taskRequest(`/api/tasks/${encodeURIComponent(id)}/runs`, {}, 'Failed to load what that task found.');
export const markTaskSeen = (id: string): Promise<{ status: string }> =>
  taskRequest(`/api/tasks/${encodeURIComponent(id)}/seen`, { method: 'POST' }, 'Failed to update that task.');
export const runTaskNow = (id: string): Promise<{ status: string }> =>
  taskRequest(`/api/tasks/${encodeURIComponent(id)}/run`, { method: 'POST' }, 'Failed to start that task.');

/** Something Sonic looked into on its own (backend/utils/write_ups.py): each claim names the pages it came from. */
export interface WriteUp {
  id: string;
  title: string;
  quote: string;
  source?: string;      // 'said': the quote is their own words; otherwise a saved plan or goal
  points: { text: string; sources: { url: string; title: string; domain: string }[] }[];
  next_step: string;
  created_at: string;
  opened_at: string | null;
}
export interface WriteUpsResponse {
  write_ups: WriteUp[];
  last_look: { at: string; outcome: string; title: string; reason: string } | null;
  skipped?: { at: string; reason: string } | null;
}
export const listWriteUps = (): Promise<WriteUpsResponse> => taskRequest('/api/write-ups', {}, 'Failed to load what Sonic looked into.');
export const markWriteUpOpened = (id: string): Promise<{ status: string }> =>
  taskRequest(`/api/write-ups/${encodeURIComponent(id)}/opened`, { method: 'POST' }, 'Failed to update that write-up.');
export const deleteWriteUp = (id: string): Promise<{ status: string }> =>
  taskRequest(`/api/write-ups/${encodeURIComponent(id)}`, { method: 'DELETE' }, 'Failed to delete that write-up.');

/** A standing meeting the person has with Sonic (a weekly check-in), run as an agenda inside a chat. */
export interface Meeting {
  id: string;
  name: string;
  match: string;
  purpose: string;
  agenda: string[];
  cadence: 'none' | 'daily' | 'weekly';
  /** How firmly Sonic may push in this meeting; supportive is the original behaviour. */
  coaching: 'supportive' | 'balanced' | 'challenging';
  weekday: number | null;
  hour: number | null;
  minute: number | null;
  schedule: string;
  next_at: string | null;
  due_today: boolean;
  notes: number;
  last_held: string | null;
}

export interface MeetingSpec {
  name: string;
  match: string;
  purpose: string;
  agenda: string[];
  coaching?: 'supportive' | 'balanced' | 'challenging';
  cadence: 'none' | 'daily' | 'weekly';
  weekday: number;
  time: string; // HH:MM, used when there is a schedule
}

export interface MeetingNote {
  id: string;
  meeting_id: string;
  held_at: string | null;
  summary: string;
  decisions: string[];
  action_items: string[];
  automatic: boolean;
}

export interface MeetingsState {
  meetings: { id: string; name: string; due_today: boolean; schedule: string }[];
  active: { run_id: string; meeting_id: string; name: string } | null;
}

/** What the browser needs to bring a commit Sonic made on GitHub into the person's own repository (backend/services/git_import.py). */
export const getLocalGitBundle = (repo: string, commit: string, compareWith?: string | null): Promise<import('./localGit/importCommit').CommitBundle> =>
  taskRequest('/api/local-git/bundle', { method: 'POST', body: JSON.stringify({ repo, commit, compare_with: compareWith ?? null }) }, 'Failed to read that commit from GitHub.');

/** One line of a conversation's working notes. `by` says who wrote it; what the person wrote or edited is never changed by Sonic. */
export interface WorkingNoteItem { id: string; text: string; evidence: string; by: 'model' | 'person'; }
export interface WorkingNotes {
  goal: WorkingNoteItem | null;
  sections: { kind: string; label: string; items: WorkingNoteItem[] }[];
  empty: boolean;
}

export const getWorkingNotes = (sessionId: string): Promise<WorkingNotes> =>
  taskRequest(`/api/working-notes?session_id=${encodeURIComponent(sessionId)}`, {}, 'Failed to load the working notes.');
/** Edit one item (text), delete it (text null), or add one (itemId "new" with a kind). Returns the notes as they are now. */
export const editWorkingNote = (sessionId: string, itemId: string, text: string | null, kind?: string): Promise<WorkingNotes> =>
  taskRequest(`/api/working-notes?session_id=${encodeURIComponent(sessionId)}`, { method: 'PATCH', body: JSON.stringify({ item_id: itemId, text, kind }) }, 'Failed to change that note.');
export const clearWorkingNotes = (sessionId: string): Promise<{ status: string }> =>
  taskRequest(`/api/working-notes?session_id=${encodeURIComponent(sessionId)}`, { method: 'DELETE' }, 'Failed to clear the working notes.');

/** One line of a conversation's summary (backend/utils/conversation_summary.py). `by` says who wrote it; what the person wrote or edited is never changed by Sonic. */
export interface ConversationSummaryItem { id: string; text: string; evidence: string; by: 'model' | 'person'; }
export interface ConversationSummary {
  sections: { kind: string; label: string; items: ConversationSummaryItem[] }[];
  empty: boolean;
  folds: number;
  max_items: number;
  unfolded: number;
  fold_at: number;
  keep: number;
  /** Only on the answer to a compact request: whether anything was folded. */
  compacted?: boolean;
}

export const getConversationSummary = (sessionId: string): Promise<ConversationSummary> =>
  taskRequest(`/api/conversation-summary?session_id=${encodeURIComponent(sessionId)}`, {}, 'Failed to load the conversation summary.');
/** Edit one item (text), delete it (text null), or add one (itemId "new" with a kind). Returns the summary as it is now. */
export const editConversationSummary = (sessionId: string, itemId: string, text: string | null, kind?: string): Promise<ConversationSummary> =>
  taskRequest(`/api/conversation-summary?session_id=${encodeURIComponent(sessionId)}`, { method: 'PATCH', body: JSON.stringify({ item_id: itemId, text, kind }) }, 'Failed to change that item.');
export const clearConversationSummary = (sessionId: string): Promise<{ status: string }> =>
  taskRequest(`/api/conversation-summary?session_id=${encodeURIComponent(sessionId)}`, { method: 'DELETE' }, 'Failed to clear the summary.');
/** Folds the older part of the conversation into the summary now, whatever its size. */
export const compactConversationSummary = (sessionId: string): Promise<ConversationSummary> =>
  taskRequest(`/api/conversation-summary/compact?session_id=${encodeURIComponent(sessionId)}`, { method: 'POST' }, 'Failed to fold the conversation into a summary.');

/** Plan mode (backend/utils/code_plan.py): a plan the person approves before Sonic edits their folder. */
export interface CodePlanStep {
  id: string; text: string; files: string[]; status: 'todo' | 'done';
  closed?: string;      // Sonic closed it without an edit, and this is what it found (backend/utils/code_plan.py close_step)
  applied?: string[];   // the step's files that have had an edit applied so far
}
export interface CodePlan {
  state: 'proposed' | 'approved' | 'done';
  goal: string;
  files: { path: string; why: string; new?: boolean }[];
  steps: CodePlanStep[];
  tests: string[];
  unknowns: string[];
  revision: number;
  /** Turns in a row that carried out the plan and finished no step (0 from an older server). */
  stalled?: number;
}
export const getPlanMode = (): Promise<{ plan_mode: boolean }> => taskRequest('/api/settings/plan-mode', {}, 'Failed to load the plan setting.');
export const updatePlanMode = (planMode: boolean): Promise<{ plan_mode: boolean }> =>
  taskRequest('/api/settings/plan-mode', { method: 'PUT', body: JSON.stringify({ plan_mode: planMode }) }, 'Failed to update the plan setting.');
export const getCodePlan = (sessionId: string): Promise<{ plan: CodePlan | null }> =>
  taskRequest(`/api/code-plan?session_id=${encodeURIComponent(sessionId)}`, {}, 'Failed to load the plan.');
export const actOnCodePlan = (sessionId: string, action: 'approve' | 'cancel' | 'edit_step' | 'remove_step' | 'mark_done', stepId?: string, text?: string): Promise<{ plan: CodePlan | null }> =>
  taskRequest(`/api/code-plan?session_id=${encodeURIComponent(sessionId)}`, { method: 'PATCH', body: JSON.stringify({ action, step_id: stepId, text }) }, 'Failed to change the plan.');

/** The local runner (backend/utils/runner_jobs.py, runner/): a small program on the person's own machine that runs checks they approve on a card in the chat. */
export interface RunnerCheck { name: string; command: string; /** false when the runner could not find this check's program on its computer; missing from an older runner. */ ready?: boolean; }
/** What the person chose for one PROJECT of a runner: the checks turned off, and whether its checks run with a fake AI key (on until turned off). Names and a yes or no only; the page never supplies a command. */
export interface ProjectSettings { disabled: string[]; fake_keys: boolean; }
/** What the person chose for the runner (the computer) itself: whether it updates itself without a click (off until turned on). */
export interface RunnerSettings { auto_update: boolean; /** run command lines that only look around (git status, ls...) without a click on a card; off until turned on */ read_only_auto: boolean; /** run the check that fits a change right after it is applied, without a click; off until turned on */ after_edit_auto?: boolean; }
/** One project folder a runner serves: chosen on that computer, reported by the runner with its checks and a status code. */
export interface RunnerProject { id: string; name: string; status: string; checks: RunnerCheck[]; /** the servers this project can keep running, by name (npm run dev as dev) */ servers?: { name: string; command: string }[]; settings: ProjectSettings; }
/** A request to add a project: the page sends only the folder NAME, and the person chooses the folder in a window on their own computer. */
export type RunnerRequestState = 'waiting' | 'asked' | 'added' | 'shared' | 'declined' | 'no_picker' | 'error' | 'expired';
/** A request to add a project, or (kind 'files') to send a project's files to SAAPP so Sonic can read them: a window on the person's computer asks first. `project_id` is the runner's own id for the project. */
export interface RunnerRequest { id: string; name: string; state: RunnerRequestState; kind?: 'files' | 'sonnet'; project_id?: string; action?: HomeSonnetAction; }
/** What may be asked of home Sonnet on a runner (backend/utils/runner_jobs.py SONNET_ACTIONS), and how the runner says it stands there (runner/src/saapp_runner/home/manage.py). */
export type HomeSonnetAction = 'connect' | 'start' | 'stop' | 'forget';
export interface HomeSonnetReport { state: 'off' | 'installing' | 'asking' | 'running' | 'stopped' | 'needs_setup' | 'failed'; code: string; history: boolean; project: string; }
/** Whether this runner is older than the version the server wants, and whether a click on Update is still waiting for the runner to pick it up. */
export interface RunnerUpdate {
  wanted: string; available: boolean; pending: boolean;
  /** The runner said its update did not happen (its status says why), so the page stops saying "Updating...". */
  blocked?: boolean;
}
export interface RunnerInfo {
  id: string; name: string; created_at: string; version: string; settings: RunnerSettings; connected: boolean;
  /** The projects this computer's runner serves, and the recent requests to add one. */
  projects: RunnerProject[]; requests: RunnerRequest[];
  /** Whether this runner is new enough to run command lines. */
  commands?: boolean;
  /** The browser the runner found for looking at pages ('chrome', 'edge', 'chromium', 'custom'), or '' when it found none (or is too old to look). */
  browser?: string;
  /** Whether this runner can keep a server running and look at a page: new enough and a browser found. */
  looks?: boolean;
  /** Home Sonnet on this computer, or null/absent when its runner cannot run it (too old, or not Windows). */
  sonnet?: HomeSonnetReport | null;
  /** One code from a fixed list the runner reports about itself ('' from an older runner), and when it was last seen. */
  status: string; last_seen: string | null;
  /** 'service' when the runner started by itself at login, 'hand' when a person ran it, '' from an older runner. */
  launch: string;
  update: RunnerUpdate;
}
export type RunnerJobStatus = 'awaiting_approval' | 'approved' | 'running' | 'done' | 'cancelled' | 'expired' | 'failed';
export interface RunnerJob {
  id: string; runner_id: string | null; project_id?: string; project_name?: string; check: string; command_shown: string; files: string[]; status: RunnerJobStatus;
  created_at: string | null; expires_at: string | null; finished_at: string | null;
  exit_code: number | null; output_tail: string; truncated: boolean; timed_out: boolean; duration: number | null; error: string;
  /** 'command' for a command line Sonic asked to run (shown word for word in `command_shown`); a named check otherwise. */
  kind?: 'check' | 'command' | 'serve' | 'stop' | 'look' | 'http';
  /** For a command: read (only looks), run (runs a program) or change (changes files, the project or uses the network), and why. */
  command_class?: 'read' | 'run' | 'change' | ''; command_notes?: string[]; auto_approved?: boolean; needs_confirm?: boolean;
  /** A sentence Sonic printed on the card about what happens AFTER the command (a pull request opened once the push succeeds): part of what pressing Run approves. Never sent to the runner. */
  follow_up_text?: string;
  /** A server job (kind 'serve' or 'stop'): what the runner said about it. `session_looks_left` is how many looks the preview session still allows without a click (serve jobs only). */
  server?: { status?: string; name?: string; port?: number | null; exposed?: boolean }; session_looks_left?: number | null; /** true once the server of this session was stopped */ session_stopped?: boolean;
  /** A look (kind 'look'): the address, the window size, whether it rides on a preview session (no click), and what the runner read (the picture is fetched separately: see `getLookPicture`). */
  url?: string; device?: 'phone' | 'tablet' | 'desktop' | ''; session?: boolean; has_screenshot?: boolean; look?: LookFacts;
  /** A server card: the outside hosts its launch file lets its pages reach in this session, and whether the approval also lets Sonic click and type on them (runner 0.2.5+). A look: the steps asked for. */
  hosts?: string[]; can_act?: boolean; actions?: LookStep[];
  /** An API request to a server on the person's computer (kind 'http', Sonic's request tool): what came back. The full answer goes to Sonic, not the card. */
  http?: { status?: number; reason?: string; ms?: number; size?: number; truncated?: boolean };
}
export interface LookFacts {
  title?: string; final_url?: string; text?: string; text_cut?: boolean;
  /** The page had not finished loading when the look ran out of time: what was read may be blank or half drawn. */
  still_loading?: boolean; console?: string[]; failed?: string[]; blocked?: string[]; viewport?: number[]; layout_width?: number; scroll_width?: number;
  scroll_height?: number; overflow_x?: boolean; wide_elements?: { el: string; right: number; width: number }[]; viewport_meta?: boolean; device?: string; browser?: string;
  /** The steps done on the page before it was read, as the runner reported them. */
  actions?: { step: string; ok: boolean; note: string }[];
}
/** One step a look does on the page first (the runner's localpage.clean_actions). */
export interface LookStep { do: 'click' | 'type' | 'press' | 'wait'; find?: string; selector?: string; value?: string; key?: string; ms?: number; }
export interface RunnerScript { filename: string; text: string; }
export interface RunnerPairing {
  code: string; expires_at: string; version: string; install_configured: boolean; install_problem: string;
  scripts: { windows: RunnerScript; mac: RunnerScript; linux: RunnerScript } | null; commands: string[] | null;
}
export interface RunnerList { runners: RunnerInfo[]; limit: number; min_version: string; install: { configured: boolean; version: string }; }
export const listRunners = (): Promise<RunnerList> => taskRequest('/api/runner/runners', {}, 'Failed to load your runners.');
/** Asks a runner of yours to connect, start or stop home Sonnet. Connecting opens a window on that computer; nothing starts unless you say yes there. */
export const askRunnerSonnet = (id: string, action: HomeSonnetAction): Promise<{ id: string; action: HomeSonnetAction; state: string }> =>
  taskRequest(`/api/runner/runners/${encodeURIComponent(id)}/sonnet`, { method: 'POST', body: JSON.stringify({ action }) }, 'Could not ask that runner.');
export const createRunnerPairing = (name: string, folderName = ''): Promise<RunnerPairing> =>
  taskRequest('/api/runner/pairings', { method: 'POST', body: JSON.stringify({ name, folder_name: folderName }) }, 'Failed to make a pairing code.');
/** Saves a choice: a project's checks and fake-key setting (give `project_id`), or the runner's own `auto_update`. Anything left out is unchanged. */
export interface RunnerSettingsChange { project_id?: string; disabled?: string[]; fake_keys?: boolean; auto_update?: boolean; read_only_auto?: boolean; after_edit_auto?: boolean; }
export const updateRunnerSettings = (id: string, change: RunnerSettingsChange): Promise<{ settings: ProjectSettings & RunnerSettings }> =>
  taskRequest(`/api/runner/runners/${encodeURIComponent(id)}/settings`, { method: 'POST', body: JSON.stringify(change) }, 'Failed to save the runner settings.');
export const addRunnerProject = (id: string, name: string): Promise<{ request: RunnerRequest }> =>
  taskRequest(`/api/runner/runners/${encodeURIComponent(id)}/projects`, { method: 'POST', body: JSON.stringify({ name }) }, 'Failed to ask for that project.');
/** Asks one of the person's runners to send a project's files so Sonic can read them. Nothing is sent from here: a window on that computer asks first, and only a yes there starts it. */
export const shareRunnerFiles = (id: string, projectId: string): Promise<{ request: RunnerRequest }> =>
  taskRequest(`/api/runner/runners/${encodeURIComponent(id)}/share-files`, { method: 'POST', body: JSON.stringify({ project_id: projectId }) }, 'Failed to ask for the files.');
export const removeRunnerProject = (id: string, projectId: string): Promise<{ status: string }> =>
  taskRequest(`/api/runner/runners/${encodeURIComponent(id)}/projects/${encodeURIComponent(projectId)}`, { method: 'DELETE' }, 'Failed to remove that project.');
export const requestRunnerUpdate = (id: string): Promise<{ update: RunnerUpdate }> =>
  taskRequest(`/api/runner/runners/${encodeURIComponent(id)}/update`, { method: 'POST' }, 'Failed to ask the runner to update.');
export const removeRunner = (id: string): Promise<{ status: string }> =>
  taskRequest(`/api/runner/keys/${encodeURIComponent(id)}`, { method: 'DELETE' }, 'Failed to remove that runner.');
/**
 * The person's answer to a choice card (POST /api/chat/choice/{id}): an option by its position, or their own words. "recorded" means Sonic's turn was waiting and has the answer;
 * "no_waiter" means nobody is waiting any more (the turn timed out or ended); "invalid" is neither a valid option nor any words.
 */
export const answerChoice = (choiceId: string, answer: { index: number } | { other: string }): Promise<{ status: 'recorded' | 'no_waiter' | 'invalid' }> =>
  taskRequest(`/api/chat/choice/${encodeURIComponent(choiceId)}`, { method: 'POST', body: JSON.stringify(answer) }, 'Could not send your answer.');
/** Apply or Decline on a calendar-change card (backend/services/change_cards.py). Apply makes the Google call on the server; the answer says what happened ("expired": nobody was waiting, so nothing changed). */
export const decideChange = (proposalId: string, decision: 'apply' | 'decline'): Promise<{ status: 'applied' | 'declined' | 'failed' | 'expired' | 'invalid'; message?: string }> =>
  taskRequest(`/api/chat/change/${encodeURIComponent(proposalId)}/decision`, { method: 'POST', body: JSON.stringify({ decision }) }, 'Could not send that.');
export const getRunnerJob = (id: string): Promise<RunnerJob> => taskRequest(`/api/runner/jobs/${encodeURIComponent(id)}`, {}, 'Failed to load that check.');
/** One row of the Terminal card's history: a command job for this runner and project, newest first. output_tail is not in the list; fetch it with getRunnerJob when a row is opened. */
export interface CommandJobRow {
  id: string; command_shown: string; status: string; exit_code: number | null; duration: number | null; started_at: string | null; truncated: boolean;
  /** Ended by the runner's time limit; the kind of command ('read' | 'run' | 'change'); and whether Run needs the stronger confirmation. */
  timed_out?: boolean; command_class?: string; needs_confirm?: boolean;
}
/** The person types a command line in the Terminal card: it becomes a job on their own runner and project, waiting for Run (a refused line is a 422 with the reason). */
export const createRunnerCommand = (runnerId: string, projectId: string, line: string): Promise<RunnerJob> =>
  taskRequest('/api/runner/jobs', { method: 'POST', body: JSON.stringify({ runner_id: runnerId, project_id: projectId, line }) }, 'Failed to start that command.');
/** The Changes panel's read of the branch (backend/utils/branch_changes.py): what changed, or one file's lines. Returns the job to poll. */
export const readBranchChanges = (runnerId: string, projectId: string, want: { base: 'main' | 'master'; path?: string; isNew?: boolean }): Promise<RunnerJob> =>
  taskRequest('/api/runner/changes', { method: 'POST', body: JSON.stringify({ runner_id: runnerId, project_id: projectId, base: want.base, path: want.path ?? null, new: !!want.isNew }) }, 'Failed to read the changes.');
export const listCommandJobs = (runnerId: string, projectId: string): Promise<{ jobs: CommandJobRow[] }> =>
  taskRequest(`/api/runner/jobs?runner_id=${encodeURIComponent(runnerId)}&project_id=${encodeURIComponent(projectId)}`, {}, 'Failed to load the command history.');
/** Presses Run. A command that changes things needs `confirmed` too (the second, stronger confirmation on its card). */
export const approveRunnerJob = (id: string, confirmed = false): Promise<RunnerJob> =>
  taskRequest(`/api/runner/jobs/${encodeURIComponent(id)}/approve`, { method: 'POST', body: JSON.stringify({ confirmed }) }, 'Failed to run that check.');
/** The picture a look made, as a local address an <img> can show (the endpoint needs the login, which an <img> cannot send). Call URL.revokeObjectURL on it when done. */
export const getLookPicture = async (jobId: string): Promise<string> => {
  const headers = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/runner/jobs/${encodeURIComponent(jobId)}/screenshot`, { headers });
  if (!res.ok) throw new Error('The picture is not available.');
  return URL.createObjectURL(await res.blob());
};
/** Stops the project's server (and ends the preview session). No card is needed to end something the person started. */
/** Stops one of the project's servers by name (a project may keep several running), or all of them when no name is given. */
export const stopRunnerServer = (runnerId: string, projectId?: string, server?: string): Promise<RunnerJob> =>
  taskRequest(`/api/runner/runners/${encodeURIComponent(runnerId)}/stop-server`, { method: 'POST', body: JSON.stringify({ project_id: projectId ?? null, ...(server ? { server } : {}) }) }, 'Failed to stop the server.');
export const cancelRunnerJob = (id: string): Promise<RunnerJob> =>
  taskRequest(`/api/runner/jobs/${encodeURIComponent(id)}/cancel`, { method: 'POST' }, 'Failed to cancel that check.');

export const listMeetings = (): Promise<{ meetings: Meeting[]; limits: { max_meetings: number } }> => taskRequest('/api/meetings', {}, 'Failed to load your meetings.');
export const getMeetingsState = (sessionId: string): Promise<MeetingsState> =>
  taskRequest(`/api/meetings/state?session_id=${encodeURIComponent(sessionId)}`, {}, 'Failed to load your meetings.');
export const createMeeting = (spec: MeetingSpec): Promise<Meeting> =>
  taskRequest('/api/meetings', { method: 'POST', body: JSON.stringify(spec) }, 'Failed to create that meeting.');
export const updateMeeting = (id: string, changes: Partial<MeetingSpec>): Promise<Meeting> =>
  taskRequest(`/api/meetings/${encodeURIComponent(id)}`, { method: 'PATCH', body: JSON.stringify(changes) }, 'Failed to update that meeting.');
export const deleteMeeting = (id: string): Promise<{ status: string }> =>
  taskRequest(`/api/meetings/${encodeURIComponent(id)}`, { method: 'DELETE' }, 'Failed to delete that meeting.');
export const listMeetingNotes = (id: string): Promise<{ notes: MeetingNote[] }> =>
  taskRequest(`/api/meetings/${encodeURIComponent(id)}/notes`, {}, 'Failed to load the notes.');
export const updateMeetingNote = (noteId: string, changes: Partial<Pick<MeetingNote, 'summary' | 'decisions' | 'action_items'>>): Promise<MeetingNote> =>
  taskRequest(`/api/meetings/notes/${encodeURIComponent(noteId)}`, { method: 'PATCH', body: JSON.stringify(changes) }, 'Failed to update that note.');
export const deleteMeetingNote = (noteId: string): Promise<{ status: string }> =>
  taskRequest(`/api/meetings/notes/${encodeURIComponent(noteId)}`, { method: 'DELETE' }, 'Failed to delete that note.');
export const startMeeting = (id: string, sessionId: string): Promise<{ run_id: string; meeting_id: string }> =>
  taskRequest(`/api/meetings/${encodeURIComponent(id)}/start`, { method: 'POST', body: JSON.stringify({ session_id: sessionId }) }, 'Failed to start the meeting.');
export const endMeeting = (runId: string): Promise<{ status: string; note: MeetingNote | null; reason: string | null }> =>
  taskRequest(`/api/meetings/runs/${encodeURIComponent(runId)}/end`, { method: 'POST' }, 'Failed to end the meeting.');

/** What the person logs between office hours (backend/utils/progress_notes.py): Sonic lists the ones no meeting has covered yet when office hours starts. */
export type ProgressLabel = 'note' | 'win' | 'blocker';
export interface ProgressNote {
  id: string;
  meeting_id: string | null;
  text: string;
  label: ProgressLabel;
  day: string;
  at: string;
  source: 'chat' | 'page';
  /** True once that meeting's notes covered it. */
  covered: boolean;
}

/** Progress notes belong to one meeting each: these list and add to a single meeting's. */
export const listProgressNotes = (meetingId: string): Promise<{ notes: ProgressNote[]; limits: { max_text: number; max_per_day: number } }> =>
  taskRequest(`/api/meetings/${encodeURIComponent(meetingId)}/progress-notes`, {}, 'Failed to load your progress notes.');
export const addProgressNote = (meetingId: string, text: string, label: ProgressLabel): Promise<ProgressNote> =>
  taskRequest(`/api/meetings/${encodeURIComponent(meetingId)}/progress-notes`, { method: 'POST', body: JSON.stringify({ text, label }) }, 'Failed to save that note.');
export const updateProgressNote = (id: string, changes: Partial<Pick<ProgressNote, 'text' | 'label'>>): Promise<ProgressNote> =>
  taskRequest(`/api/progress-notes/${encodeURIComponent(id)}`, { method: 'PATCH', body: JSON.stringify(changes) }, 'Failed to update that note.');
export const deleteProgressNote = (id: string): Promise<{ status: string }> =>
  taskRequest(`/api/progress-notes/${encodeURIComponent(id)}`, { method: 'DELETE' }, 'Failed to delete that note.');

/** The person's three switches for calendar heads-ups (backend/utils/calendar_headsups.py), and what Sonic would mention. */
export interface HeadsUpSettings {
  enabled: boolean;
  include_health: boolean;
  discreet: boolean;
}

export interface HeadsUpItem {
  title: string;
  when: string;
  kind: string;
}

export const getCalendarHeadsUps = (): Promise<{ settings: HeadsUpSettings; connected: boolean }> => taskRequest('/api/calendar-headsups', {}, 'Failed to load these settings.');
export const putCalendarHeadsUps = (changes: Partial<HeadsUpSettings>): Promise<{ settings: HeadsUpSettings }> =>
  taskRequest('/api/calendar-headsups', { method: 'PUT', body: JSON.stringify(changes) }, 'Failed to save that.');
export const previewCalendarHeadsUps = (): Promise<{ items: HeadsUpItem[] }> => taskRequest('/api/calendar-headsups/preview', {}, 'Failed to look at your calendar.');

/** What Sonic keeps besides the facts the Memory page lists: notes from past conversations, archived copies of notes and facts, and reminders set. */
export interface MemoryNote {
  id: string;
  text: string;
  created_at: string;
  latest_at: string;
  merged: boolean;          // tidying made it out of several notes
  set_aside: boolean;       // flagged as out of date: kept, never recalled
}

export interface MemoryNotePage {
  notes: MemoryNote[];
  total: number;
}

export async function listMemoryNotes(search: string, offset: number): Promise<MemoryNotePage> {
  const authHeaders = await getAuthHeaders();
  const query = new URLSearchParams({ search, offset: String(offset) });
  const res = await fetch(`${BASE_URL}/api/memory/notes?${query}`, {
    headers: { ...authHeaders }
  });
  if (!res.ok) {
    throw new Error("Failed to load notes.");
  }
  return res.json();
}

export async function deleteMemoryNote(noteId: string): Promise<void> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/memory/notes/${encodeURIComponent(noteId)}`, {
    method: "DELETE",
    headers: { ...authHeaders }
  });
  if (!res.ok) {
    throw new Error("Failed to delete that note.");
  }
}

export interface MemoryStored {
  notes: number;
  archived: number;
  reminders?: number;
}

/** What Sonic is wondering about the person (backend/utils/wonder_list.py). `on` is false for a guest or where the feature is off; `asking` is false when their setting is on Less. */
export interface WonderList {
  on: boolean;
  asking: boolean;
  open: { id: string; text: string; added_at: string }[];
  done: { id: string; text: string; done_at: string }[];
}

export async function getWonderList(): Promise<WonderList> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/memory/wonders`, {
    headers: { ...authHeaders }
  });
  if (!res.ok) {
    throw new Error("Failed to load what Sonic is wondering about.");
  }
  return res.json();
}

export async function dropWonder(wonderId: string): Promise<void> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/memory/wonders/${encodeURIComponent(wonderId)}`, {
    method: "DELETE",
    headers: { ...authHeaders }
  });
  if (!res.ok) {
    throw new Error("Failed to remove that question.");
  }
}

export async function getMemoryStored(): Promise<MemoryStored> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/memory/stored`, {
    headers: { ...authHeaders }
  });
  if (!res.ok) {
    throw new Error("Failed to load what else Sonic keeps.");
  }
  return res.json();
}

/**
 * Clear everything Sonic remembers about the current user: facts, notes from past conversations, upcoming items and archived copies
 */
export async function clearMemoryFacts(): Promise<any> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/memory`, {
    method: "DELETE",
    headers: { ...authHeaders }
  });
  if (!res.ok) {
    throw new Error("Failed to clear memory.");
  }
  return res.json();
}

/** A file in Sonic's own folder (backend/utils/sonic_folder.py): a throwaway scratch file of one conversation, or a practice tab saved in `.sonic/tabs/` (kept until deleted). */
export interface SonicFolderItem {
  id: string;
  kind: 'scratch' | 'tab' | 'topic';
  title: string;
  text: string;
  rev: number;
  session_id: string;
  created_at: string;
  updated_at: string;
}

export interface SonicFolder {
  /** Their .sonic/memory.md, and the revision a save of it must name. */
  memory: { text: string; rev: number; updated_at: string };
  scratch: SonicFolderItem[];
  /** Practice tabs Sonic saved for them, newest first. */
  tabs: SonicFolderItem[];
  /** Their notes files (`.sonic/notes/`), A to Z: the detail memory.md points to. Editable like memory.md, each with its own revision. */
  notes: SonicFolderItem[];
  limits: { max_memory: number; top_chars: number; scratch_days: number; max_tabs: number; max_topics: number; max_topic_chars: number };
}

/** The server's own reason when it refused (a 400, or a 409 for a save that is out of date), else the plain line. */
async function sonicFolderError(res: Response, fallback: string): Promise<Error> {
  try {
    const body = await res.json();
    if ((res.status === 400 || res.status === 409) && typeof body?.detail === 'string') return new Error(body.detail);
  } catch { /* keep the plain line */ }
  return new Error(fallback);
}

export async function getSonicFolder(): Promise<SonicFolder> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/sonic-folder`, { headers: { ...authHeaders } });
  if (!res.ok) throw await sonicFolderError(res, 'Failed to open the .sonic folder.');
  return res.json();
}

/** Saves memory.md (or the notes file `file`) over the revision it was written from: `source` says whether it was a card of Sonic's, its Undo, or their own edit. Rejects with the server's reason when out of date. */
export async function saveSonicMemory(text: string, baseRev: number, source: 'card' | 'undo' | 'editor', file = ''): Promise<{ text: string; rev: number; updated_at: string }> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/sonic-folder/memory`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json', ...authHeaders },
    body: JSON.stringify({ text, base_rev: baseRev, source, file })
  });
  if (!res.ok) throw await sonicFolderError(res, file ? 'Failed to save that file.' : 'Failed to save memory.md.');
  return res.json();
}

export async function deleteSonicItem(id: string): Promise<void> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/sonic-folder/${encodeURIComponent(id)}`, { method: 'DELETE', headers: { ...authHeaders } });
  if (!res.ok) throw await sonicFolderError(res, 'Failed to delete that.');
}

/**
 * Connected local folder: a read-only server-side snapshot of the folder the user picked, which
 * Sonic reads instead of GitHub's copy (see localWorkspace.ts for the browser side).
 */
export interface LocalWorkspaceStatus {
  connected: boolean;
  name?: string;
  file_count?: number;
  total_bytes?: number;
  synced_at?: number;
  /** Who filled the server's copy: the browser's open folder, or the person's runner on their say-so. */
  source?: 'browser' | 'runner';
}

export interface LocalWorkspaceSyncResult {
  accepted: number;
  rejected: { path: string; reason: string }[];
  file_count: number;
  total_bytes: number;
}

/** The paths in a folder a runner sent, read back from the server's copy for the file pane (404 when the folder is not a runner's: a browser's folder is read from the person's own disk). */
export async function listRunnerFolderFiles(): Promise<string[]> {
  const res = await fetch(`${BASE_URL}/api/local-workspace/files`, { headers: { ...(await getAuthHeaders()) } });
  if (!res.ok) throw Object.assign(new Error('The folder could not be listed.'), { status: res.status });
  const body = await res.json();
  return Array.isArray(body?.files) ? body.files.filter((path: unknown): path is string => typeof path === 'string') : [];
}

/** One text file of that folder. An Error carrying `status` (404: the folder's own index does not hold it). */
export async function readRunnerFolderFile(path: string): Promise<{ text: string; size: number }> {
  const res = await fetch(`${BASE_URL}/api/local-workspace/file?path=${encodeURIComponent(path)}`, { headers: { ...(await getAuthHeaders()) } });
  if (!res.ok) throw Object.assign(new Error('That file could not be read.'), { status: res.status });
  const body = await res.json();
  return { text: String(body?.text ?? ''), size: Number(body?.size ?? 0) };
}

export async function getLocalWorkspaceStatus(): Promise<LocalWorkspaceStatus> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/local-workspace`, { headers: { ...authHeaders } });
  if (!res.ok) {
    throw new Error("Failed to check the connected folder.");
  }
  return res.json();
}

/** One batch of a folder upload. A FULL upload carries an `upload_id` (the server stages it and swaps it in on `commit`, so a failed upload never damages the working copy);
 *  a small delta of what changed has neither. A failed request throws a SyncRequestError carrying the HTTP status (none when the network dropped), which decides whether to retry. */
export async function syncLocalWorkspaceBatch(batch: {
  name: string;
  reset: boolean;
  files: { path: string; content?: string; text_b64?: string; content_base64?: string }[];
  deleted: string[];
  upload_id?: string;
  commit?: boolean;
}): Promise<LocalWorkspaceSyncResult> {
  const authHeaders = await getAuthHeaders();
  const step = batch.commit ? 'finishing' : `sending ${batch.files.length} file(s)`;
  let res: Response;
  try {
    res = await fetch(`${BASE_URL}/api/local-workspace/sync`, {
      method: "POST",
      headers: { ...authHeaders },
      body: JSON.stringify(batch)
    });
  } catch {
    // fetch rejects when the connection drops, the server is down or restarting, or the request is blocked: no answer at all, so no status.
    throw new SyncRequestError(`The browser got no usable answer while ${step} the folder upload (the network dropped, or something in front of the server refused it).`);
  }
  if (!res.ok) {
    const message = res.status === 403 ? "Sign in to connect a local folder."
      : res.status === 409 ? "The upload was replaced by a newer one."
      : res.status === 413 ? "The folder upload was too large for the server."
      : `The server refused the folder upload (HTTP ${res.status}) while ${step}.`;
    throw new SyncRequestError(message, res.status);
  }
  return res.json();
}

/**
 * The real .docx for a Word document Sonic proposed. Asked for only when the person presses Apply; the browser then writes the bytes into their folder.
 * Throws an Error with the server's plain reason when the description is not valid.
 */
export async function renderLocalDocx(document: { title: string; blocks: unknown[] }): Promise<ArrayBuffer> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/local-edits/render-docx`, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...authHeaders },
    body: JSON.stringify({ document })
  });
  if (!res.ok) {
    let reason = "The Word document could not be built.";
    try {
      const body = await res.json();
      if (typeof body?.detail === "string") reason = body.detail;
    } catch { /* keep the generic message */ }
    throw new Error(reason);
  }
  return res.arrayBuffer();
}

/**
 * An edited COPY of a Word document: the document's current bytes (base64) and the edits Sonic proposed go to the server, which edits, checks that nothing but the
 * named paragraphs changed, and returns the copy's bytes. Throws an Error with the server's plain reason when it can't.
 */
export async function editLocalDocx(docxBase64: string, wordEdits: unknown[]): Promise<ArrayBuffer> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/local-edits/edit-docx`, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...authHeaders },
    body: JSON.stringify({ docx_base64: docxBase64, word_edits: wordEdits })
  });
  if (!res.ok) {
    let reason = "The document could not be edited.";
    try {
      const body = await res.json();
      if (typeof body?.detail === "string") reason = body.detail;
    } catch { /* keep the generic message */ }
    throw new Error(reason);
  }
  return res.arrayBuffer();
}

export async function disconnectLocalWorkspace(): Promise<void> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/local-workspace`, {
    method: "DELETE",
    headers: { ...authHeaders }
  });
  if (!res.ok) {
    throw new Error("Failed to disconnect the folder.");
  }
}

/**
 * Dev utility login validator
 */
export async function verifyIdentity(username: string): Promise<boolean> {
  try {
    const authHeaders = await getAuthHeaders();
    const response = await fetch(`${BASE_URL}/api/login`, {
      method: "POST",
      headers: { 
        "Content-Type": "application/json",
        ...authHeaders 
      },
      body: JSON.stringify({ username }),
    });
    return response.ok;
  } catch (error) {
    console.error("Identity transmission subsystem error:", error);
    return false;
  }
}

/**
 * File attachment helper for live chats
 */
export async function uploadAttachment(username: string, sessionId: string, file: File): Promise<any> {
  const formData = new FormData();
  formData.append("username", username);
  formData.append("session_id", sessionId);
  formData.append("file", file);

  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/upload-attachment`, {
    method: "POST",
    headers: { ...authHeaders },
    body: formData,
  });

  if (!res.ok) {
    throw new Error("Attachment upload failed.");
  }

  return res.json();
}

/**
 * Send streaming chat events
 */
/**
 * Queues a message into the turn Sonic is currently working on, to be applied at its next step.
 * Anything other than "queued" means it could not be applied (no running turn, the work phase is
 * already over, or the queue is full); the caller then sends it as a normal follow-up instead.
 */
export async function steerChat(sessionId: string, message: string, attachments: { filename: string; content: string }[] = []): Promise<{ status: string }> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/chat/steer`, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...authHeaders },
    body: JSON.stringify({ session_id: sessionId, message, ...(attachments.length ? { attachments } : {}) }),
  });
  if (!res.ok) {
    throw new Error("Failed to send steering message.");
  }
  return res.json();
}

/** A moment from the person's history with Sonic that Sonic may bring up, once they approve it (backend/utils/shared_moments.py). */
export interface SharedMoment {
  id: string; text: string; when: string; cues: string[];
  status: 'proposed' | 'approved';
  source?: string; uses?: number; last_used_at?: string | null;
}

/** What is running on the person's computers because Sonic or they started it (backend/utils/runner_jobs.py background_tasks): preview servers, and checks or commands that are running. */
export interface BackgroundServer {
  runner_id: string; runner_name: string; project_id: string; project_name: string; name: string; port: number;
  /** Reachable from other computers on their network, not just theirs. */
  exposed: boolean;
  /** Whether the runner that started it is answering now (a server of a runner that went quiet may still be running). */
  connected: boolean;
}
export interface BackgroundCommand { job_id: string; kind: 'check' | 'command'; label: string; project_name: string; started_at: string; cancelling: boolean; }
/** A server start, check or command whose card is still waiting for the person's Run (cancelling it closes the card). */
export interface BackgroundWaiting { job_id: string; kind: 'check' | 'command' | 'serve'; label: string; project_name: string; }
export interface BackgroundTasks { servers: BackgroundServer[]; commands: BackgroundCommand[]; waiting?: BackgroundWaiting[]; }
export const getBackgroundTasks = (): Promise<BackgroundTasks> => taskRequest('/api/runner/background', {}, 'Failed to load the background tasks.');

/** The person's Browser pane (backend/services/browser_pane.py): a cloud browser they drive through its live view, which Sonic can read when they ask. */
export interface BrowserPaneState {
  available: boolean;
  open: boolean;
  /** Scheme, host and path of the page it shows (no query). */
  address?: string;
  /** Browserless's interactive live view, framed in the pane. */
  live_url?: string;
  /** Seconds until it closes on its own, if nothing is done in it. */
  seconds_left?: number;
  /** Which closes it first: 'idle' (nothing done) or 'time_limit' (the longest session the browser service allows). */
  ends_by?: string;
  /** Why their last pane closed on its own: idle, time_limit, ended or server_stopped. */
  closed_reason?: string;
}

async function paneCall(path: string, body?: unknown): Promise<BrowserPaneState> {
  const res = await fetch(`${BASE_URL}/api/browser-pane${path}`, body === undefined
    ? { headers: { ...(await getAuthHeaders()) } }
    : { method: "POST", headers: { "Content-Type": "application/json", ...(await getAuthHeaders()) }, body: JSON.stringify(body) });
  if (!res.ok) {
    let detail = "The browser pane could not be reached.";
    try { const data = await res.json(); if (typeof data?.detail === "string") detail = data.detail; } catch { /* keep the plain sentence */ }
    throw new Error(detail);
  }
  return (await res.json()) as BrowserPaneState;
}

export const getBrowserPane = () => paneCall("");
export const openBrowserPane = (url?: string) => paneCall("/open", { url: url || null });
export const goBrowserPane = (url: string) => paneCall("/go", { url });
export const pingBrowserPane = (active: boolean) => paneCall("/ping", { active });
export const closeBrowserPane = () => paneCall("/close", {});

/** A page shared from the person's own browser with the extension, as the chat is told about it: never its words. */
export interface SharedPage { id: string; url: string; title: string; question: string; chars: number; shared_at: string }
export interface ExtensionState { available: boolean; browsers: string[]; page: SharedPage | null }

async function extensionCall<T>(path: string, method = "GET"): Promise<T> {
  const res = await fetch(`${BASE_URL}/api/extension${path}`, { method, headers: { ...(await getAuthHeaders()) } });
  if (!res.ok) {
    let detail = "The browser extension could not be reached.";
    try { const data = await res.json(); if (typeof data?.detail === "string") detail = data.detail; } catch { /* keep the plain sentence */ }
    throw new Error(detail);
  }
  return (await res.json()) as T;
}

export const getExtension = () => extensionCall<ExtensionState>("");
export const createExtensionCode = () => extensionCall<{ code: string }>("/pairing", "POST");
export const dismissSharedPage = () => extensionCall<unknown>("/page", "DELETE");
export const disconnectExtension = () => extensionCall<unknown>("/disconnect", "POST");

/** Settings, "Connect your Muse" (backend/utils/muse_link.py). The key comes back once, when it is made, and is never asked for again. */
export interface MuseStatus {
  available: boolean;
  has_key?: boolean;
  connected?: boolean;
  last_seen?: string | null;
  /** The kind and how it went: never what was asked about, never the answer. */
  last_request?: { kind: string | null; status: string | null; at: string } | null;
}

async function museCall<T>(path: string, method = "GET"): Promise<T> {
  const res = await fetch(`${BASE_URL}/api/muse${path}`, { method, headers: { ...(await getAuthHeaders()) } });
  if (!res.ok) {
    let detail = "Muse could not be reached.";
    try { const data = await res.json(); if (typeof data?.detail === "string") detail = data.detail; } catch { /* keep the plain sentence */ }
    throw new Error(detail);
  }
  return (await res.json()) as T;
}

export const getMuse = () => museCall<MuseStatus>("");
export const createMuseKey = () => museCall<{ key: string; key_id: string }>("/key", "POST");
export const disconnectMuse = () => museCall<unknown>("/disconnect", "POST");
export const stopMuseLookup = () => museCall<{ stopped: number }>("/stop", "POST");

/** The home Sonnet inbox (backend/utils/sonnet_link.py): the threads waiting for the person's answer, the answer, and Stop. Admins only; the server checks. */
/** Settings, "Home Sonnet": the key the computer at home uses. It comes back once, when it is made. A thread's words are never in the status. */
export interface SonnetStatus {
  available: boolean;
  has_key?: boolean;
  connected?: boolean;
  last_seen?: string | null;
  open?: number;
  inbox?: number;
}
export const getSonnetLink = (): Promise<SonnetStatus> => taskRequest('/api/sonnet', {}, 'Could not load where home Sonnet stands.');
export const createSonnetKey = (): Promise<{ key: string; key_id: string }> => taskRequest('/api/sonnet/key', { method: 'POST' }, 'Could not make a key.');
export const disconnectSonnet = (): Promise<unknown> => taskRequest('/api/sonnet/disconnect', { method: 'POST' }, 'Could not disconnect.');
export const stopSonnetThreads = (): Promise<{ stopped: number }> => taskRequest('/api/sonnet/stop', { method: 'POST' }, 'Could not stop the threads.');
export const listSonnetInbox = (): Promise<{ threads: unknown[] }> => taskRequest('/api/sonnet/inbox', {}, 'Failed to load the home Sonnet inbox.');
export const sendSonnetNote = (id: string, text: string): Promise<unknown> => taskRequest(`/api/sonnet/threads/${encodeURIComponent(id)}/note`, { method: 'POST', body: JSON.stringify({ text }) }, 'Could not send that.');
/** One thread's messages, or null when the server says there is no such thread (any other failure throws). */
export const getSonnetThread = async (id: string): Promise<unknown> => {
  const res = await fetch(`${BASE_URL}/api/sonnet/threads/${encodeURIComponent(id)}`, { headers: await getAuthHeaders() });
  if (res.status === 404) return null;
  if (!res.ok) throw new Error(await readErrorDetail(res, 'Could not load what home Sonnet said.'));
  return res.json();
};
export const stopSonnetThread = (id: string): Promise<{ stopped: boolean }> => taskRequest(`/api/sonnet/threads/${encodeURIComponent(id)}/cancel`, { method: 'POST' }, 'Could not stop that thread.');

/** Sonic's check-ins with home Sonnet (backend/utils/checkins.py): the switch, the past ones, the study data and Delete. Admins only; the server checks. */
export const getCheckins = (): Promise<CheckinPage> => taskRequest('/api/checkins', {}, 'Could not load the check-ins.');
export const setCheckins = (on: boolean, tz: string): Promise<CheckinPage> => taskRequest('/api/checkins/settings', { method: 'POST', body: JSON.stringify({ on, tz }) }, 'Could not change that.');
export const runCheckin = (): Promise<CheckinPage> => taskRequest('/api/checkins/run', { method: 'POST' }, 'Could not start one.');
export const exportCheckins = (): Promise<{ records: unknown[] }> => taskRequest('/api/checkins/export', {}, 'Could not gather the study data.');
export const deleteCheckins = (day?: string): Promise<{ deleted: number }> =>
  taskRequest(deletePath(day), { method: 'DELETE' }, 'Could not delete that.');
/** The shared channel of Sonic, their Muse and home Sonnet (backend/utils/agent_channel.py). */
export const getChannel = (): Promise<CheckinPage> => taskRequest('/api/agent-channel', {}, 'Could not load the channel.');
export const setChannel = (on: boolean, tz: string): Promise<CheckinPage> => taskRequest('/api/agent-channel/settings', { method: 'POST', body: JSON.stringify({ on, tz }) }, 'Could not change that.');
export const runChannel = (): Promise<CheckinPage> => taskRequest('/api/agent-channel/run', { method: 'POST' }, 'Could not start one.');
export const exportChannel = (): Promise<{ records: unknown[] }> => taskRequest('/api/agent-channel/export', {}, 'Could not gather the records.');
export const deleteChannel = (day?: string): Promise<{ deleted: number }> =>
  taskRequest(deletePath(day, '/api/agent-channel'), { method: 'DELETE' }, 'Could not delete that.');

/** The ledger Sonic, their Muse and home Sonnet keep together (backend/utils/shared_ledger.py). */
// Sonic's curiosity.md (backend/utils/curiosity_file.py): the questions it noted, and what the person may do to them.
export const getCuriosity = (): Promise<CuriosityPage> => taskRequest('/api/curiosity', {}, 'Could not load curiosity.md.');
export const changeCuriosityLine = (number: number, change: { text: string } | { share: boolean }): Promise<CuriosityPage> =>
  taskRequest(`/api/curiosity/${number}`, { method: 'PATCH', body: JSON.stringify(change) }, 'Could not change that.');
export const deleteCuriosityLine = (number: number): Promise<CuriosityPage> => taskRequest(`/api/curiosity/${number}`, { method: 'DELETE' }, 'Could not delete that.');
export const shareCuriosityChats = (on: boolean): Promise<CuriosityPage> => taskRequest('/api/curiosity/share-chats', { method: 'POST', body: JSON.stringify({ on }) }, 'Could not change that.');

export const getLedger = (): Promise<LedgerPage> => taskRequest('/api/agent-ledger', {}, 'Could not load the ledger.');
export const hideLedgerEntry = (number: number, hidden: boolean): Promise<{ entries: LedgerEntry[] }> =>
  taskRequest(`/api/agent-ledger/${number}/hide`, { method: 'POST', body: JSON.stringify({ hidden }) }, 'Could not change that.');

/** The same with their Muse, a separate group (backend/utils/muse_checkins.py). */
export const getMuseCheckins = (): Promise<CheckinPage> => taskRequest('/api/muse-checkins', {}, 'Could not load the check-ins.');
export const setMuseCheckins = (on: boolean, tz: string): Promise<CheckinPage> => taskRequest('/api/muse-checkins/settings', { method: 'POST', body: JSON.stringify({ on, tz }) }, 'Could not change that.');
export const runMuseCheckin = (): Promise<CheckinPage> => taskRequest('/api/muse-checkins/run', { method: 'POST' }, 'Could not start one.');
export const exportMuseCheckins = (): Promise<{ records: unknown[] }> => taskRequest('/api/muse-checkins/export', {}, 'Could not gather the study data.');
export const deleteMuseCheckins = (day?: string): Promise<{ deleted: number }> =>
  taskRequest(deletePath(day, '/api/muse-checkins'), { method: 'DELETE' }, 'Could not delete that.');

/** What the chat page read from the tab Sonic asked to look at (backend/services/tab_look.py). */
export async function reportTabLook(lookId: string, reading: { url?: string; title?: string; text?: string; problem?: string }): Promise<void> {
  const res = await fetch(`${BASE_URL}/api/extension/look/${encodeURIComponent(lookId)}`, {
    method: "POST", headers: { "Content-Type": "application/json", ...(await getAuthHeaders()) }, body: JSON.stringify(reading),
  });
  if (!res.ok) throw new Error("The page could not be handed over.");
}

export async function listSharedMoments(): Promise<SharedMoment[]> {
  const res = await fetch(`${BASE_URL}/api/shared-moments`, { headers: { ...(await getAuthHeaders()) } });
  if (!res.ok) throw new Error("Failed to load shared moments.");
  return ((await res.json()).moments || []) as SharedMoment[];
}

export async function setSharedMomentStatus(id: string, status: 'approved' | 'dismissed'): Promise<void> {
  const res = await fetch(`${BASE_URL}/api/shared-moments/${encodeURIComponent(id)}/status`, {
    method: "POST", headers: { "Content-Type": "application/json", ...(await getAuthHeaders()) }, body: JSON.stringify({ status }),
  });
  if (!res.ok) throw new Error("Failed to update the moment.");
}

export async function deleteSharedMoment(id: string): Promise<void> {
  const res = await fetch(`${BASE_URL}/api/shared-moments/${encodeURIComponent(id)}`, { method: "DELETE", headers: { ...(await getAuthHeaders()) } });
  if (!res.ok) throw new Error("Failed to remove the moment.");
}

/** A letter to later (backend/utils/letters.py): a note Sonic writes for a day, shown on the Memory page, and the person's answer on an opened guess. */
export interface Letter {
  id: string; text: string; kind: 'prediction' | 'question'; status: 'proposed' | 'sealed' | 'delivered';
  anchor?: string; days?: number; written_at?: string; due?: string | null; delivered_at?: string | null; outcome?: 'held' | 'missed' | 'unsure' | null; source?: string;
}

export async function listLetters(): Promise<Letter[]> {
  const res = await fetch(`${BASE_URL}/api/letters`, { headers: { ...(await getAuthHeaders()) } });
  if (!res.ok) throw new Error("Failed to load letters.");
  return ((await res.json()).letters || []) as Letter[];
}

export async function getLetter(id: string): Promise<Letter> {
  const res = await fetch(`${BASE_URL}/api/letters/${encodeURIComponent(id)}`, { headers: { ...(await getAuthHeaders()) } });
  if (!res.ok) throw new Error("Failed to load the letter.");
  return (await res.json()).letter as Letter;
}

export async function setLetterStatus(id: string, status: 'approve' | 'decline'): Promise<void> {
  const res = await fetch(`${BASE_URL}/api/letters/${encodeURIComponent(id)}/status`, {
    method: "POST", headers: { "Content-Type": "application/json", ...(await getAuthHeaders()) }, body: JSON.stringify({ status }),
  });
  if (!res.ok) throw new Error("Failed to update the letter.");
}

export async function setLetterOutcome(id: string, outcome: 'held' | 'missed' | 'unsure'): Promise<void> {
  const res = await fetch(`${BASE_URL}/api/letters/${encodeURIComponent(id)}/outcome`, {
    method: "POST", headers: { "Content-Type": "application/json", ...(await getAuthHeaders()) }, body: JSON.stringify({ outcome }),
  });
  if (!res.ok) throw new Error("Failed to save the answer.");
}

export async function deleteLetter(id: string): Promise<void> {
  const res = await fetch(`${BASE_URL}/api/letters/${encodeURIComponent(id)}`, { method: "DELETE", headers: { ...(await getAuthHeaders()) } });
  if (!res.ok) throw new Error("Failed to remove the letter.");
}

/** Stop: the running turn of this conversation ends at its next check. A dropped connection no longer stops a turn on the server, so Stop has to say so itself. */
export async function stopChat(sessionId: string): Promise<{ status: string }> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/chat/stop`, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...authHeaders },
    body: JSON.stringify({ session_id: sessionId }),
  });
  if (!res.ok) throw new Error("Failed to stop the reply.");
  return res.json();
}

/** Whether a turn of this conversation is still running on the server (it carries on after the page loses its stream). */
export async function getTurnStatus(sessionId: string): Promise<{ running: boolean }> {
  const authHeaders = await getAuthHeaders();
  const res = await fetch(`${BASE_URL}/api/chat/turn-status?session_id=${encodeURIComponent(sessionId)}`, { headers: { ...authHeaders } });
  if (!res.ok) throw new Error("Failed to ask whether the reply is still being written.");
  return res.json();
}

/** What the server did with a report of the person's decision: 'recorded' (a turn was waiting and has it), 'no_waiter' (nobody is waiting any more: the turn ended, timed out or was lost when the server restarted), or 'error' (it could not be asked). */
export type EditDecisionResult = 'recorded' | 'no_waiter' | 'error';

/** Tells the waiting turn what the person decided on a proposed folder change. The folder change itself does not depend on this; the answer tells the page whether the turn it is waiting on is still there. */
export async function reportEditDecision(proposalId: string, outcome: 'applied' | 'declined' | 'undone', reason = '', repo = ''): Promise<EditDecisionResult> {
  return postDecision(`${BASE_URL}/api/local-edits/${encodeURIComponent(proposalId)}/decision`, outcome, reason, repo);
}

/** The same report for a change to memory.md (Sonic's own folder), which has its own address: a note is not counted as a change to a project. */
export async function reportMemoryDecision(proposalId: string, outcome: 'applied' | 'declined' | 'undone', reason = ''): Promise<EditDecisionResult> {
  return postDecision(`${BASE_URL}/api/sonic-folder/proposals/${encodeURIComponent(proposalId)}/decision`, outcome, reason);
}

async function postDecision(url: string, outcome: string, reason: string, repo = ''): Promise<EditDecisionResult> {
  try {
    const authHeaders = await getAuthHeaders();
    const res = await fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...authHeaders },
      // repo: the folder's GitHub origin, sent with an Apply so the edit can be judged later against the default branch (backend/utils/edit_landing.py)
      body: JSON.stringify(repo ? { outcome, reason, repo } : { outcome, reason }),
    });
    if (!res.ok) return 'error';
    const body = await res.json().catch(() => null);
    return body && body.status === 'no_waiter' ? 'no_waiter' : 'recorded';
  } catch {
    return 'error';
  }
}

export async function sendChatMessage(
  username: string,
  question: string,
  attachments: { filename: string; content: string }[],
  borderScope: string,
  session_id: string,
  onTokenReceived: (token: string) => void,
  onTraceReceived?: (payload: any) => void,
  signal?: AbortSignal,
  folderExpected = false,
  editDecisions = false,
  gitBranch: string | null = null,
  runnerCards = false,
  demoProject = false,
  guestReplyModel: ReplyModel | null = null,
  supportChoice: string | null = null,
  runnerId: string | null = null,
  research = false,
  sharedPage: string | null = null,
  openTab: string | null = null,
  filePane = false
): Promise<void> {
  const authHeaders = await getAuthHeaders();
  // A deliberate Stop surfaces as an AbortError and is the caller's to handle; every other failure is a ChatSendError that says what is
  // actually known (see chatErrors.ts), so the page never has to guess a cause.
  const isStop = (err: unknown) => err instanceof DOMException && err.name === 'AbortError';
  let response: Response;
  try {
    response = await fetch(`${BASE_URL}/api/chat`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...authHeaders
      },
      body: JSON.stringify({
        username,
        question,
        affiliate: borderScope,
        attachments,
        session_id,
        // The browser has a local folder connected: a code answer that finds none on the server says so, instead of quietly using GitHub.
        folder_expected: folderExpected,
        // This page reports Apply / Decline on a proposed folder change, so Sonic can wait for it and carry on in the same turn.
        edit_decisions: editDecisions,
        // The git branch the connected folder is on (read from .git/HEAD), so a commit goes where the person is working.
        git_branch: gitBranch,
        // This page can show a check card (Run / Cancel) for a local runner, so Sonic may ask to run one of the person's own checks.
        runner_cards: runnerCards,
        // This page can show a choice card (one question, a few options) and send the answer back, so Sonic may ask to be told which of a few things is meant (backend/services/choice_cards.py).
        choice_cards: true,
        // This page can show the A/B card (two replies side by side) and send the pick back, so a turn may wait on it (backend/utils/ab_picks.py). The server only ever uses it for the one account that collects training pairs.
        ab_picks: true,
        // This page can show a calendar-change card (Apply / Decline) and report the press, so Sonic may propose a change to the person's Google Calendar and wait for it (backend/services/change_cards.py).
        change_cards: true,
        // The shared guest chose a demo card: the folder tools work on the server's demo project (the server ignores this for anyone else).
        demo_project: demoProject,
        // The shared guest's base-model choice (the guests share one settings record, so it rides each message; the server honours only the cheaper ones). Null for everyone else: the server uses their saved setting.
        reply_model: guestReplyModel,
        // This message is a tap on the support card (just listen / advice / help fixing it): which option it was (backend/utils/support_choice.py). Null for an ordinary message.
        support_choice: supportChoice,
        // The computer picked for checks (components/runnerPick.ts): they go to it only. Null: the server picks.
        runner_id: runnerId,
        // This message is marked Research (the switch beside Send, for this one message): a longer budget, the research tools, and a table of what was confirmed (backend/utils/research.py).
        research,
        // The page shared from their own browser that they chose to use with this message (backend/utils/browser_extension.py). Null for an ordinary message.
        shared_page: sharedPage,
        // The address of the tab of their own browser they let Sonic look at, or null. Its text is fetched by this page only if the turn asks (tab_look).
        open_tab: openTab,
        // This page has the file pane (components/FileReader.tsx), so Sonic may open a file of the connected folder in it with show_file (backend/utils/file_view.py).
        file_pane: filePane,
      }),
      signal,
    });
  } catch (err) {
    throw isStop(err) ? err : toChatSendError(err);
  }

  if (!response.ok) {
    let body: unknown;
    try { body = await response.json(); } catch { /* not JSON (a proxy's error page, say) */ }
    // A guest out of free demo turns: the server says so in its own words (a 429 with code "guest_limit"), and the page offers an account instead of "try again".
    const guestLimit = response.status === 429 && typeof body === 'object' && body !== null && (body as { code?: unknown }).code === 'guest_limit';
    throw new ChatSendError(guestLimit ? 'guest_limit' : kindForStatus(response.status), { status: response.status, detail: safeDetail(response.status, body) });
  }

  const reader = response.body?.getReader();
  const decoder = new TextDecoder();

  if (!reader) {
    throw new ChatSendError('unknown', { detail: 'the browser cannot read a streamed response' });
  }

  let buffer = "";
  // The server says `: ready` when it keeps its promise to send `: keepalive` through any silence (backend/utils/stream_keepalive.py). Only then is a quiet stream treated as dead (streamWatchdog.ts).
  let keepalive = false;

  while (true) {
    let chunk: ReadableStreamReadResult<Uint8Array>;
    try {
      chunk = await readOrGiveUp(reader.read(), keepalive ? IDLE_LIMIT_MS : null, () => { void reader.cancel().catch(() => { /* already gone */ }); });
    } catch (err) {
      throw isStop(err) ? err : new ChatSendError('interrupted');
    }
    const { value, done } = chunk;
    if (done) break;

    buffer += decoder.decode(value, { stream: true });
    const lines = buffer.split("\n");
    buffer = lines.pop() || "";

    for (const line of lines) {
      const trimmed = line.trim();
      if (isKeepaliveLine(trimmed)) keepalive = true;
      if (trimmed.startsWith("data: ")) {
        try {
          const payload = JSON.parse(trimmed.substring(6));
          if (payload.event === "trace" && onTraceReceived) {
            onTraceReceived(payload);
          }
        } catch {
          // ignore non-JSON chunks
        }

        onTokenReceived(trimmed);
      }
    }
  }

  const trimmed = buffer.trim();
  if (trimmed.startsWith("data: ")) {
    try {
      const payload = JSON.parse(trimmed.substring(6));
      if (payload.event === "trace" && onTraceReceived) {
        onTraceReceived(payload);
      }
    } catch {
      // ignore non-JSON chunks
    }

    onTokenReceived(trimmed);
  }
}

/**
 * Static Task Board Object Endpoint Exporter
 */
export const api = {
  
  getMe: async (username: string) => {

    const authHeaders = await getAuthHeaders();
    const response = await fetch(`${BASE_URL}/api/me`, {
      method: "GET",
      headers: {
        "Content-Type": "application/json",
        ...authHeaders
      }
    });
    if (!response.ok) {
      throw new Error(`Failed to fetch /api/me Status: ${response.status}`);
    }
    return response.json();
  },
  logout: async () => {
  // 1. Clear guest token
  localStorage.removeItem('guest_token');

  // 2. Clear Clerk session
  const clerk = (window as any).Clerk;
  if (clerk) {
    // This signs the user out of Clerk and triggers a redirect to your login/home
    await clerk.signOut();
  }

  // Forget who this was, so a link into the app afterwards goes to the landing page (components/RequireEntry.tsx).
  localStorage.removeItem('principal');
  localStorage.removeItem('x-user-id');
  
  // Optional: Redirect the user to the landing page immediately
  window.location.href = "/";
},
  getAffiliates,
  getGitHubToken,
  updateGitHubToken,
  getUserGroups,
  getIngestedDocuments,
  uploadDocuments,
  deleteDocument,
  verifyIdentity,
  uploadAttachment,
  sendChatMessage,
  steerChat,
  stopChat,
  getBackgroundTasks,
  getBrowserPane,
  openBrowserPane,
  goBrowserPane,
  pingBrowserPane,
  closeBrowserPane,
  listSharedMoments,
  setSharedMomentStatus,
  deleteSharedMoment,
  listLetters,
  getLetter,
  setLetterStatus,
  setLetterOutcome,
  deleteLetter,
  getTurnStatus,
  listConversations,
  searchConversations,
  rewindConversation,
  branchConversation,
  getConversation,
  getPeerNotes,
  renameConversation,
  deleteConversation,
  listMemoryFacts,
  getCompactionMeter,
  deleteMemoryFact,
  editMemoryFact,
  setMemoryDomain,
  setNameAlias,
  deleteMemoryLink,
  clearMemoryFacts,
  getMemoryStored,
  getWonderList,
  dropWonder,
  listMemoryNotes,
  deleteMemoryNote,
  getSonicFolder,
  saveSonicMemory,
  deleteSonicItem,
  getCuriosity,
  listOpenLoops,
  deleteOpenLoop,
  updateOpenLoop,
  listGithubNotices,
  dismissGithubNotice,
  dismissPrReviewFinding,
  investigateGithubNotice,
  listGithubWatches,
  stopGithubWatch,
  listTasks,
  createTask,
  updateTask,
  deleteTask,
  listTaskRuns,
  markTaskSeen,
  runTaskNow,
  listWriteUps,
  markWriteUpOpened,
  deleteWriteUp,
  listMeetings,
  getMeetingsState,
  getWorkingNotes,
  getPlanMode,
  updatePlanMode,
  getCodePlan,
  actOnCodePlan,
  getLocalGitBundle,
  editWorkingNote,
  clearWorkingNotes,
  getConversationSummary,
  editConversationSummary,
  clearConversationSummary,
  compactConversationSummary,
  createMeeting,
  updateMeeting,
  deleteMeeting,
  listMeetingNotes,
  updateMeetingNote,
  deleteMeetingNote,
  startMeeting,
  endMeeting,
  listProgressNotes,
  addProgressNote,
  updateProgressNote,
  deleteProgressNote,
  getCalendarHeadsUps,
  putCalendarHeadsUps,
  previewCalendarHeadsUps,
  getRagMode,
  updateRagMode,
  getDeepThinking,
  updateDeepThinking,
  getToolModel,
  updateToolModel,
  getReplyModel,
  updateReplyModel,
  getExecuteModel,
  updateExecuteModel,
  getProactiveOpening,
  updateProactiveOpening,
  getOpsDigest,
  updateOpsDigest,
  getBudget,
  getGuestAllowance,
  guestSignUp,
  trackWelcomeCard,
  getBilling,
  getBillingQuote,
  startBillingCheckout,
  setBillingCeiling,
  extendBudget,
  requestBudgetIncrease,
  getBudgetRequests,
  decideBudgetRequest,
  verifySession,
  requestConversationOpening,
  getTargetRepo,
  updateTargetRepo,
  getTargetDoc,
  updateTargetDoc,
  getHasSeenHelp,
  updateHasSeenHelp,
  getProfile,
  updateProfile,
  getTimezone,
  updateTimezone,
  getCalendarStatus,
  startCalendarConnection,
  disconnectCalendar,
  getMicrosoftStatus,
  startMicrosoftConnection,
  disconnectMicrosoft,
  getSonicHealth,
  getServerMemory,
  getSelfModel,
  getHttpHosts,
  addHttpHost,
  removeHttpHost,
  getApiWorkbench,
  setApiVariable,
  removeApiVariable,
  removeApiSavedRequest,
  writeSelfModel,
  approveSelfModelStatement,
  listRunners,
  createRunnerPairing,
  updateRunnerSettings,
  addRunnerProject,
  shareRunnerFiles,
  removeRunnerProject,
  requestRunnerUpdate,
  removeRunner,
  getRunnerJob,
  answerChoice,
  decideChange,
  listCommandJobs,
  createRunnerCommand,
  readBranchChanges,
  approveRunnerJob,
  cancelRunnerJob,
  getLookPicture,
  stopRunnerServer,
  editSelfModelStatement,
  retireSelfModelStatement,
  getExperiences,
  getPatternTemplates,
  approvePatternTemplate,
  revokePatternTemplate,
  backfillPatternNotes,
  getVoiceReview,
  decideVoiceReview,
  writeExperienceReflections,
  decideExperienceReflection,
  approveExperience,
  editExperience,
  deleteExperience,
  setGoalApproval,
  approveObservation,
  retireObservation,
  runObservationReflection,
  getPublicReadingShelf,
  reportEditDecision,
  reportMemoryDecision,
  getReadingShelf,
  removeShelfItem,
  unblockShelfSource,
  refreshReadingShelf,
  getLearnedKnowledge,
  decideLearnedCard,
  decideCandidate,
  writeShelfReflections,
  decideShelfReflection,
  getOpsSuggestions,
  decideOpsSuggestion
};