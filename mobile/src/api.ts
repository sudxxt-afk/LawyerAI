// LawyerAI — API-клиент. Зеркало веб-клиента, те же эндпоинты из API.md.
// Базовый URL: EXPO_PUBLIC_API_URL, по умолчанию http://localhost:8000.
// На физическом телефоне localhost не работает — укажите LAN-адрес компьютера,
// например EXPO_PUBLIC_API_URL=http://192.168.1.10:8000 (см. README.md).

import { loadRefreshToken, loadToken, saveRefreshToken, saveToken } from './storage';

export const API_URL =
  process.env.EXPO_PUBLIC_API_URL?.replace(/\/$/, '') || 'http://localhost:8000';

export class ApiError extends Error {
  status: number;
  code?: string;
  constructor(status: number, message: string, code?: string) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

let authToken: string | null = null;
let refreshTokenValue: string | null = null;
export function setAuthToken(token: string | null) {
  authToken = token;
}
export function getAuthToken() {
  return authToken;
}
/** Refresh-токен живёт только в памяти api-клиента и в SecureStore
 * (см. storage.ts) — никогда в AsyncStorage. */
export function setRefreshToken(token: string | null) {
  refreshTokenValue = token;
}

// ---------- Типы ----------

export type ChatMode = 'general' | 'lawyer';
export type UserType = 'individual' | 'ip' | 'company' | 'lawyer';

export interface User {
  id: string;
  email: string;
  name?: string;
  user_type?: UserType;
  tariff?: string;
  role?: string;
  is_admin?: boolean;
  totp_enabled?: boolean;
  created_at?: string;
}

export interface Source {
  act: string;
  article: string;
  part?: string;
  edition_date?: string;
  url?: string;
  title?: string;
  // Web-search link results (no act/article): real URL + snippet.
  snippet?: string;
  source?: string;
  priority?: number;
  aggregator?: boolean;
  needs_primary_verification?: boolean;
}

export interface WebSearchMeta {
  enabled: boolean;
  used: boolean;
  provider: string;
  results_count: number;
  reason?: string;
  cached?: boolean;
  engines?: Record<string, { status: string; results: number }>;
}

export interface ChatAttachment {
  id: number;
  filename: string;
  size_bytes: number;
  created_at?: string;
}

export interface ChatMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  sources?: Source[];
  web_search?: WebSearchMeta;
  model?: string;
  tokens?: number;
  rating?: number | null;
  attachments?: ChatAttachment[];
  created_at?: string;
}

export interface Chat {
  id: string;
  title: string;
  mode: ChatMode;
  pinned?: boolean;
  created_at?: string;
  updated_at?: string;
  last_message?: string;
}

export type TemplateSort = 'popular' | 'newest' | 'name';

export interface TemplateField {
  key: string;
  label: string;
  type: 'text' | 'textarea' | 'number' | 'date' | 'select' | 'boolean'
    | 'checkbox' | 'phone' | 'passport' | 'email' | 'inn' | 'sum';
  required?: boolean;
  placeholder?: string;
  hint?: string;
  options?: { value: string; label: string }[] | string[];
  // Бэкенд шлёт validation строкой ('passport' / 'phone' / 'inn' / ...),
  // а не объектом — см. _validate_answers в routers/documents.py.
  validation?: string;
}

export interface TemplateClause {
  id: string;
  title: string;
  text: string;
  condition?: { field: string; equals?: string | boolean };
}

export interface ContractTemplate {
  slug: string;
  title: string;
  category: string;
  category_name?: string;
  description?: string;
  version?: string;
  // Бэкенд отдаёт числовой popularity (0..N), а не boolean popular.
  popularity?: number;
  created_at?: string;
  fields: TemplateField[];
  clauses?: TemplateClause[];
  variables?: string[];
}

export interface TemplateCategory {
  // Бэкенд GET /templates/categories отдаёт {id, name, count}.
  id: string;
  name: string;
  count?: number;
}

export interface DocumentItem {
  id: string;
  title: string;
  name?: string;
  // Бэкенд отдаёт заголовок шаблона как `type` (см. _doc_out в
  // routers/documents.py); поля template_title в ответе нет.
  type?: string;
  template_slug?: string;
  version?: number;
  current_version?: number;
  // Бэкенд: status 'active' | 'trash'. Поля trashed нет — не использовать.
  status?: string;
  created_at?: string;
  updated_at?: string;
}

export interface Tariff {
  // Бэкенд GET /tariffs отдаёт {id, name, price, ...}; поля current нет —
  // текущий тариф вычисляется на клиенте из user.tariff.
  id: string;
  name: string;
  price?: number;
  price_kopecks?: number;
  description?: string;
  lawyer_per_day?: number;
  general_per_day?: number;
  docs_per_month?: number;
  max_file_mb?: number;
  review?: boolean;
  deep_search?: boolean;
  features?: string[];
  current?: boolean;
}

export interface Settings {
  profile?: { name?: string; email?: string; user_type?: UserType };
  // Только ключи из бэкенд-DEFAULT_USER_SETTINGS (routers/settings.py):
  // chats.default_mode, notifications.email/limits и appearance.font_size
  // в бэкенде не существуют — их тумблеры удалены из SettingsScreen.
  chats?: { lawyer_style?: string; search_depth?: string; show_sources?: boolean; auto_title?: boolean; save_history?: boolean };
  documents?: { default_format?: 'docx' | 'pdf' };
  notifications?: { email_receipts?: boolean; email_tariff_end?: boolean; email_news?: boolean; push_all?: boolean };
  security?: { two_factor?: boolean };
  data?: Record<string, unknown>;
  appearance?: { theme?: string; chat_font_size?: string };
  [key: string]: unknown;
}

export interface Invoice {
  id: string;
  // Бэкенд отдаёт created_at, поля date нет (routers/billing.py).
  created_at?: string;
  amount?: number;
  tariff?: string;
  status?: string;
}

export interface AuthSession {
  id: string;
  device?: string;
  ip?: string;
  created_at?: string;
  // Бэкенд поле current НЕ отдаёт (GET /auth/sessions) — не полагаться на него.
  current?: boolean;
}

export interface Usage {
  // Форма ответа GET /billing/usage (routers/billing.py): вложенная,
  // а не плоская. tariff — объект, used/remaining — счётчики.
  tariff?: {
    id?: string;
    name?: string;
    lawyer_per_day?: number;
    general_per_day?: number;
    docs_per_month?: number;
    deep_search?: boolean;
    review?: boolean;
    max_file_mb?: number;
  };
  used?: {
    lawyer_today?: number;
    general_today?: number;
    docs_this_month?: number;
    tokens_today?: number;
    cost_usd_today?: number;
  };
  // remaining.docs === null означает «без лимита» (docs_per_month == -1).
  remaining?: {
    lawyer?: number | null;
    general?: number | null;
    docs?: number | null;
  };
}

// ---------- Глобальная реакция на смерть сессии (M-M2) ----------
// Когда refresh-токен мёртв, каждый экран показывал бы вечный ErrorView
// с кнопкой «Попробовать снова», которая никогда не сработает. Вместо
// этого api-клиент уведомляет AuthProvider, и тот разлогинивает
// пользователя (экраны уходят на вход). Регистрируется в auth.tsx;
// вызовы к /api/auth/login|register|forgot|reset сюда не попадают,
// потому что там токена ещё нет (см. guard в request()).
let onSessionExpired: (() => void) | null = null;
export function setOnSessionExpired(cb: (() => void) | null) {
  onSessionExpired = cb;
}
function notifySessionExpired() {
  onSessionExpired?.();
}

// ---------- Низкоуровневый запрос ----------

function friendlyMessage(status: number, body: unknown): string {
  if (status === 402) return 'Лимит тарифа исчерпан. Перейдите на другой тариф, чтобы продолжить.';
  if (status === 401) {
    // Вход с включённой 2FA без кода: бэкенд отдаёт detail={detail:
    // "totp_required", message: ...} — это не протухшая сессия.
    const nested = (body as { detail?: unknown } | null)?.detail;
    if (nested && typeof nested === 'object' && (nested as { detail?: unknown }).detail === 'totp_required') {
      const m = (nested as { message?: unknown }).message;
      return typeof m === 'string' ? m : 'Введите код из приложения-аутентификатора';
    }
    return 'Сессия истекла. Войдите снова.';
  }
  if (status === 403) return 'Нет доступа к этому действию.';
  if (status === 404) return 'Не найдено. Возможно, объект был удалён.';
  if (status === 429) return 'Слишком много запросов. Подождите немного и попробуйте снова.';
  if (status >= 500) return 'Сервер временно недоступен. Попробуйте позже.';
  if (body && typeof body === 'object' && 'detail' in body) {
    const d = (body as { detail: unknown }).detail;
    if (typeof d === 'string') return d;
  }
  if (body && typeof body === 'object' && 'message' in body) {
    const m = (body as { message: unknown }).message;
    if (typeof m === 'string') return m;
  }
  return `Ошибка ${status}. Попробуйте снова.`;
}

/** Машинный код ошибки из тела ответа (например, totp_required при входе с 2FA). */
function errorCode(body: unknown): string | undefined {
  const d = (body as { detail?: unknown } | null)?.detail;
  if (typeof d === 'string' && d === 'totp_required') return 'totp_required';
  if (d && typeof d === 'object' && (d as { detail?: unknown }).detail === 'totp_required') {
    return 'totp_required';
  }
  return undefined;
}

async function request<T>(
  path: string,
  options: RequestInit = {},
  _isRetry = false,
): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API_URL}${path}`, {
      ...options,
      headers: {
        'Content-Type': 'application/json',
        ...(authToken ? { Authorization: `Bearer ${authToken}` } : {}),
        ...(options.headers || {}),
      },
    });
  } catch {
    throw new ApiError(0, 'Нет связи с сервером. Проверьте интернет и адрес сервера в настройках.');
  }
  // Access-токен живёт 15 минут: при 401 один раз обновляем пару
  // через refresh-токен и повторяем запрос. Без refresh-токена —
  // честная ошибка «сессия истекла», пользователя ведёт на экран входа.
  if (res.status === 401 && !_isRetry && path !== '/api/auth/refresh') {
    const refreshed = await tryRefreshSession();
    if (refreshed) {
      return request<T>(path, options, true);
    }
  }
  const text = await res.text();
  let body: unknown = null;
  try {
    body = text ? JSON.parse(text) : null;
  } catch {
    body = text;
  }
  if (!res.ok) {
    // Сессия мертва (refresh не сработал или токен отклонён и после
    // обновления): уведомляем AuthProvider — он разлогинит пользователя,
    // а не оставит его на вечных ErrorView. Только если мы считали себя
    // залогиненными: у запросов входа/регистрации токена нет.
    if (res.status === 401 && (authToken || refreshTokenValue)) {
      notifySessionExpired();
    }
    throw new ApiError(res.status, friendlyMessage(res.status, body), errorCode(body));
  }
  return body as T;
}

// Один refresh на всех параллельных запросов: повторные вызовы ждут
// тот же промис, чтобы не плодить ротацию токенов.
let refreshPromise: Promise<boolean> | null = null;

export async function tryRefreshSession(): Promise<boolean> {
  if (refreshPromise) return refreshPromise;
  refreshPromise = (async () => {
    try {
      const stored = refreshTokenValue ?? (await loadRefreshToken());
      if (!stored) return false;
      const res = await fetch(`${API_URL}/api/auth/refresh`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ refresh_token: stored }),
      });
      if (!res.ok) return false;
      const data = (await res.json()) as { access_token?: string; refresh_token?: string };
      if (!data.access_token || !data.refresh_token) return false;
      authToken = data.access_token;
      refreshTokenValue = data.refresh_token;
      // Сохраняем оба токена в SecureStore, иначе после перезапуска
      // приложение стартует с протухшим access-токеном.
      await saveToken(data.access_token);
      await saveRefreshToken(data.refresh_token);
      return true;
    } catch {
      return false;
    } finally {
      refreshPromise = null;
    }
  })();
  return refreshPromise;
}

function get<T>(path: string) {
  return request<T>(path, { method: 'GET' });
}
function post<T>(path: string, data?: unknown) {
  return request<T>(path, { method: 'POST', body: data !== undefined ? JSON.stringify(data) : undefined });
}
function patch<T>(path: string, data?: unknown) {
  return request<T>(path, { method: 'PATCH', body: data !== undefined ? JSON.stringify(data) : undefined });
}
function put<T>(path: string, data?: unknown) {
  return request<T>(path, { method: 'PUT', body: data !== undefined ? JSON.stringify(data) : undefined });
}
function del<T>(path: string) {
  return request<T>(path, { method: 'DELETE' });
}

/** Достаёт массив из ответа вида [...] | {items:[...]} | {templates:[...]} | {results:[...]} */
function asArray<T>(body: unknown): T[] {
  if (Array.isArray(body)) return body as T[];
  if (body && typeof body === 'object') {
    const o = body as Record<string, unknown>;
    for (const key of ['items', 'templates', 'results', 'chats', 'documents', 'invoices', 'categories', 'messages']) {
      if (Array.isArray(o[key])) return o[key] as T[];
    }
  }
  return [];
}

// ---------- Auth ----------

export async function register(data: {
  email: string;
  password: string;
  name?: string;
  user_type?: UserType;
  consent?: boolean;
}): Promise<{ access_token: string; refresh_token?: string; user?: User }> {
  return post('/api/auth/register', data);
}

export async function login(data: {
  email: string;
  password: string;
  /** Код из приложения-аутентификатора или резервный код, если включена 2FA. */
  totp_code?: string;
}): Promise<{ access_token: string; refresh_token?: string; user?: User }> {
  return post('/api/auth/login', data);
}

/** Выход: отзывает текущую сессию на сервере (иначе refresh-токен
 * живёт 7 дней после «выхода»).
 * Нюанс бэкенда: POST /auth/logout отзывает сессию ТОЛЬКО по cookie
 * lawyerai_token, а мобилка ходит с Bearer и cookie не хранит.
 * Поэтому шлём access-токен и как Cookie-заголовок — иначе выход
 * ничего не отзывает. Протухший токен сначала обновляем и повторяем. */
export async function logout(): Promise<void> {
  try {
    const token = authToken ?? (await loadToken());
    const headersFor = (t: string | null): Record<string, string> => ({
      'Content-Type': 'application/json',
      ...(t ? { Authorization: `Bearer ${t}`, Cookie: `lawyerai_token=${t}` } : {}),
    });
    const res = await fetch(`${API_URL}/api/auth/logout`, {
      method: 'POST',
      headers: headersFor(token),
    });
    if (res.status === 401 && token) {
      if (await tryRefreshSession()) {
        await fetch(`${API_URL}/api/auth/logout`, {
          method: 'POST',
          headers: headersFor(authToken),
        });
      }
    }
  } catch {
    // Сервер недоступен или сессия уже мертва — локальный выход всё равно делаем.
  }
}

export async function getMe(): Promise<User> {
  return get('/api/auth/me');
}

/** 2FA (TOTP): setup возвращает secret + otpauth_url, enable — backup-коды.
 * Внимание: enable/disable на бэкенде отзывают ВСЕ сессии — после успеха
 * нужно перелогиниться. Setup требует текущий пароль (M-S3 step-up:
 * ответ содержит TOTP-секрет, украденная сессия одна его получить
 * не должна). */
export async function setup2fa(password: string): Promise<{ secret: string; otpauth_url: string }> {
  return post('/api/auth/2fa/setup', { password });
}

export async function enable2fa(code: string): Promise<{ ok: boolean; backup_codes?: string[] }> {
  return post('/api/auth/2fa/enable', { code });
}

export async function disable2fa(code: string): Promise<{ ok: boolean }> {
  return post('/api/auth/2fa/disable', { code });
}

export async function getSessions(): Promise<AuthSession[]> {
  return asArray<AuthSession>(await get('/api/auth/sessions'));
}

export async function deleteSession(id: string): Promise<void> {
  await del(`/api/auth/sessions/${id}`);
}

// ---------- Чаты ----------

export async function listChats(mode?: ChatMode): Promise<Chat[]> {
  const q = mode ? `?mode=${mode}` : '';
  return asArray<Chat>(await get(`/api/chats${q}`));
}

export async function createChat(mode: ChatMode, title?: string): Promise<Chat> {
  return post('/api/chats', { mode, title });
}

export async function updateChat(id: string, data: { title?: string }): Promise<Chat> {
  return patch(`/api/chats/${id}`, data);
}

export async function deleteChat(id: string): Promise<void> {
  await del(`/api/chats/${id}`);
}

export async function pinChat(id: string, pinned: boolean): Promise<void> {
  await post(`/api/chats/${id}/pin`, { pinned });
}

export interface MessagesPage {
  messages: ChatMessage[];
  has_more: boolean;
  next_before_id: string | null;
}

/** Одна страница истории: первая — последние `limit` сообщений.
 * Для более ранних — передать next_before_id предыдущей страницы
 * как before_id (бэкенд: GET /chats/{id}/messages, has_more /
 * next_before_id). Без этого старше 100 сообщений было не достать. */
export async function listMessagesPage(chatId: string, beforeId?: string | null): Promise<MessagesPage> {
  const qs = beforeId
    ? `?limit=100&before_id=${encodeURIComponent(beforeId)}`
    : '?limit=100';
  const body = await get<Record<string, unknown>>(`/api/chats/${chatId}/messages${qs}`);
  const next = body?.next_before_id;
  return {
    messages: asArray<ChatMessage>(body),
    has_more: body?.has_more === true,
    next_before_id: next === null || next === undefined ? null : String(next),
  };
}

export async function listMessages(chatId: string): Promise<ChatMessage[]> {
  return (await listMessagesPage(chatId)).messages;
}

export async function rateMessage(
  chatId: string,
  messageId: string,
  // Снятие оценки — null: бэкенд принимает только 1 / -1 / null,
  // 0 даёт 400.
  rating: 1 | -1 | null,
): Promise<void> {
  await post(`/api/chats/${chatId}/messages/${messageId}/rate`, { rating });
}

export async function retryMessage(chatId: string, messageId: string): Promise<ChatMessage> {
  return post(`/api/chats/${chatId}/messages/${messageId}/retry`);
}

// ---------- Вложения в чат (stub-sweep) ----------

/** Загрузить файл в чат (PDF/DOCX/TXT, проверка — magic bytes и лимит
 * тарифа — на сервере). Возвращает pending-вложение: его id уходит
 * в sendMessageStream вместе со следующим сообщением. */
export async function uploadAttachment(
  chatId: string,
  file: { uri: string; name: string; mimeType: string },
): Promise<ChatAttachment> {
  const form = new FormData();
  // RN FormData: файл — объект {uri, name, type}; Content-Type с
  // boundary выставляет сам fetch, поэтому request() (который всегда
  // ставит application/json) здесь не подходит — прямой fetch.
  form.append('file', {
    uri: file.uri,
    name: file.name,
    type: file.mimeType,
  } as unknown as Blob);
  const doFetch = () =>
    fetch(`${API_URL}/api/chats/${chatId}/attachments`, {
      method: 'POST',
      headers: authToken ? { Authorization: `Bearer ${authToken}` } : {},
      body: form,
    });
  let res: Response;
  try {
    res = await doFetch();
  } catch {
    throw new ApiError(0, 'Нет связи с сервером. Проверьте интернет и попробуйте снова.');
  }
  if (res.status === 401) {
    const ok = await tryRefreshSession();
    if (ok) res = await doFetch();
  }
  let body: unknown = null;
  try {
    body = await res.json();
  } catch {
    body = null;
  }
  if (!res.ok) {
    if (res.status === 401 && (authToken || refreshTokenValue)) notifySessionExpired();
    throw new ApiError(res.status, friendlyMessage(res.status, body), errorCode(body));
  }
  return body as ChatAttachment;
}

export async function listAttachments(chatId: string): Promise<ChatAttachment[]> {
  return get<ChatAttachment[]>(`/api/chats/${chatId}/attachments`);
}

export async function deleteAttachment(chatId: string, attId: number): Promise<void> {
  await del(`/api/chats/${chatId}/attachments/${attId}`);
}

/**
 * Отправка сообщения с потоковой SSE-ответкой.
 * React Native fetch не даёт потокового чтения тела, поэтому используется
 * XMLHttpRequest: по мере прихода данных парсим SSE-события `data:` и
 * отдаём накопленный текст через onToken. Возвращает объект с методом stop().
 */
export function sendMessageStream(
  chatId: string,
  content: string,
  callbacks: {
    onToken: (fullText: string, sources: Source[], webSearch?: WebSearchMeta) => void;
    onDone: (message: ChatMessage) => void;
    onError: (error: Error) => void;
  },
  attachmentIds?: number[],
): { stop: () => void } {
  let finished = false;
  let retried401 = false;
  let currentXhr: XMLHttpRequest | null = null;
  let fullText = '';
  let sources: Source[] = [];
  let webSearch: WebSearchMeta | undefined;
  // Сообщение из done-события: бэкенд присылает сохранённый ответ
  // (_msg_out: числовой id, model, tokens, created_at). Раньше id
  // выбрасывался и ставился синтетический `msg-${Date.now()}` — оценка
  // и повтор такого сообщения всегда давали 422 (mid: int на бэкенде).
  let doneMessage: ChatMessage | null = null;

  const captureDoneMessage = (m: unknown) => {
    if (!m || typeof m !== 'object') return;
    const msg = m as Record<string, unknown>;
    if (msg.id === undefined || msg.id === null) return;
    doneMessage = {
      id: String(msg.id),
      role: 'assistant',
      content: typeof msg.content === 'string' ? msg.content : fullText,
      sources: Array.isArray(msg.sources) ? (msg.sources as Source[]) : sources,
      web_search: (msg.web_search as WebSearchMeta | undefined) ?? webSearch,
      model: typeof msg.model === 'string' ? msg.model : undefined,
      tokens: typeof msg.tokens === 'number' ? msg.tokens : undefined,
      rating: typeof msg.rating === 'number' ? (msg.rating as number) : null,
      created_at: typeof msg.created_at === 'string' ? msg.created_at : undefined,
    };
  };

  const fail = (err: Error) => {
    if (finished) return;
    finished = true;
    callbacks.onError(err);
  };

  const startStream = () => {
    const xhr = new XMLHttpRequest();
    currentXhr = xhr;
    let seenLength = 0;

    const handleDataLine = (line: string) => {
      const payload = line.replace(/^data:\s*/, '').trim();
      if (!payload || payload === '[DONE]') return;
      try {
        const json = JSON.parse(payload);
        if (typeof json.content === 'string') fullText += json.content;
        else if (typeof json.text === 'string') fullText += json.text;
        else if (typeof json.delta === 'string') fullText += json.delta;
        else if (typeof json.token === 'string') fullText += json.token;
        if (Array.isArray(json.sources)) sources = json.sources;
        if (typeof json.message === 'object' && json.message) {
          if (typeof json.message.content === 'string') fullText = json.message.content;
          if (Array.isArray(json.message.sources)) sources = json.message.sources;
          // done-событие несёт web_search meta — раньше оно игнорировалось.
          if (json.message.web_search) webSearch = json.message.web_search as WebSearchMeta;
          // done-событие несёт и сам сохранённый ответ: его id/model/
          // tokens забираем в onDone вместо синтетического id.
          if (json.done) captureDoneMessage(json.message);
        }
        if (json.done && json.message?.web_search) {
          webSearch = json.message.web_search as WebSearchMeta;
        }
        callbacks.onToken(fullText, sources, webSearch);
      } catch {
        // Строка — не JSON, считаем её сырым текстом.
        fullText += payload;
        callbacks.onToken(fullText, sources, webSearch);
      }
    };

    xhr.open('POST', `${API_URL}/api/chats/${chatId}/messages`);
    xhr.setRequestHeader('Content-Type', 'application/json');
    if (authToken) xhr.setRequestHeader('Authorization', `Bearer ${authToken}`);

    xhr.onprogress = () => {
      const chunk = xhr.responseText.slice(seenLength);
      seenLength = xhr.responseText.length;
      for (const line of chunk.split('\n')) {
        if (line.startsWith('data:')) handleDataLine(line);
      }
    };

    xhr.onload = () => {
      if (finished) return;
      // Протухший access-токен посреди стрима: обновляем пару и
      // повторяем запрос один раз, не роняя диалог.
      if (xhr.status === 401 && !retried401) {
        retried401 = true;
        void tryRefreshSession().then((ok) => {
          if (ok && !finished) startStream();
          else {
            // Refresh мёртв — сессия кончилась посреди стрима: уводим
            // пользователя на вход, а не оставляем вечный ErrorView.
            notifySessionExpired();
            fail(new ApiError(401, 'Сессия истекла. Войдите снова.'));
          }
        });
        return;
      }
      finished = true;
      if (xhr.status >= 200 && xhr.status < 300) {
        // Сервер мог вернуть обычный JSON вместо SSE.
        if (!fullText) {
          try {
            const json = JSON.parse(xhr.responseText);
            fullText = json.content || json.text || '';
            sources = json.sources || [];
            if (json.web_search) webSearch = json.web_search as WebSearchMeta;
            captureDoneMessage(json);
          } catch {
            fullText = xhr.responseText;
          }
        }
        callbacks.onDone(
          doneMessage ?? {
            id: `msg-${Date.now()}`,
            role: 'assistant',
            content: fullText,
            sources,
            web_search: webSearch,
          },
        );
      } else {
        // Второй 401 подряд (обновили токен, а стрим всё равно отклонён —
        // например, пользователя удалили): сессия мертва, уходим на вход.
        if (xhr.status === 401) notifySessionExpired();
        let msg = `Ошибка ${xhr.status}`;
        try {
          const json = JSON.parse(xhr.responseText);
          msg = friendlyMessage(xhr.status, json);
        } catch {
          msg = friendlyMessage(xhr.status, null);
        }
        callbacks.onError(new ApiError(xhr.status, msg));
      }
    };

    xhr.onerror = () => {
      fail(new ApiError(0, 'Нет связи с сервером. Проверьте интернет и попробуйте снова.'));
    };

    xhr.ontimeout = () => {
      fail(new ApiError(0, 'Сервер долго не отвечает. Попробуйте снова.'));
    };

    xhr.timeout = 120000;
    xhr.send(JSON.stringify({ content, attachment_ids: attachmentIds ?? [] }));
  };

  startStream();
  return {
    stop: () => {
      finished = true;
      currentXhr?.abort();
    },
  };
}

// ---------- Шаблоны договоров ----------

export interface TemplatesQuery {
  q?: string;
  category?: string;
  sort?: TemplateSort;
}

export async function listTemplates(query: TemplatesQuery = {}): Promise<ContractTemplate[]> {
  const params = new URLSearchParams();
  if (query.q) params.set('q', query.q);
  if (query.category) params.set('category', query.category);
  if (query.sort) params.set('sort', query.sort);
  const qs = params.toString();
  return asArray<ContractTemplate>(await get(`/api/templates${qs ? `?${qs}` : ''}`));
}

export async function listTemplateCategories(): Promise<TemplateCategory[]> {
  return asArray<TemplateCategory>(await get('/api/templates/categories'));
}

export async function getTemplate(slug: string): Promise<ContractTemplate> {
  return get(`/api/templates/${slug}`);
}

// ---------- Документы ----------

export async function createDocument(data: {
  template_slug: string;
  answers: Record<string, unknown>;
  title?: string;
}): Promise<DocumentItem> {
  return post('/api/documents', data);
}

export async function listDocuments(params: { status?: 'active' | 'trash' } = {}): Promise<DocumentItem[]> {
  // Бэкенд принимает ?status=active|trash; ?trashed=true игнорируется
  // и возвращает активные документы.
  const qs = params.status === 'trash' ? '?status=trash' : '';
  return asArray<DocumentItem>(await get(`/api/documents${qs}`));
}

export async function getDocument(id: string): Promise<DocumentItem & { text?: string; content?: string }> {
  return get(`/api/documents/${id}`);
}

export async function updateDocument(
  id: string,
  data: { title?: string; answers?: Record<string, unknown> },
): Promise<DocumentItem> {
  return patch(`/api/documents/${id}`, data);
}

export async function deleteDocument(id: string): Promise<void> {
  await del(`/api/documents/${id}`);
}

export async function restoreDocument(id: string): Promise<void> {
  await post(`/api/documents/${id}/restore`);
}

export async function duplicateDocument(id: string): Promise<DocumentItem> {
  return post(`/api/documents/${id}/duplicate`);
}

/** Подписанная ссылка на скачивание (C-07): бэкенд требует подпись,
 * прямой /download без неё всегда даёт 403.
 * Бэкенд отдаёт ОТНОСИТЕЛЬНЫЙ url (/api/documents/...?sig=...) — в вебе
 * браузер резолвит его против origin, а FileSystem.downloadAsync нужен
 * абсолютный, поэтому префиксим API_URL. */
export async function getDownloadUrl(id: string, format: 'docx' | 'pdf'): Promise<string> {
  const data = await post<{ url: string }>(`/api/documents/${id}/download-link?format=${format}`);
  const url = data.url;
  return url.startsWith('/') ? `${API_URL}${url}` : url;
}

// ---------- Проверка договора ----------

// NOTE: экрана проверки договора в мобилке нет, поэтому uploadReview /
// getReview здесь не определены — мёртвый код удалён (см. stub-hunt).

// ---------- Настройки, тарифы, оплата ----------

export async function getSettings(): Promise<Settings> {
  return get('/api/settings');
}

export async function updateSettings(data: Partial<Settings>): Promise<Settings> {
  return put('/api/settings', data);
}

export async function getTariffs(): Promise<Tariff[]> {
  return asArray<Tariff>(await get('/api/tariffs'));
}

export async function subscribe(tariffSlug: string): Promise<{ url?: string; status?: string }> {
  return post('/api/billing/subscribe', { tariff: tariffSlug });
}

export async function listInvoices(): Promise<Invoice[]> {
  return asArray<Invoice>(await get('/api/billing/invoices'));
}

export async function cancelAutorenew(): Promise<void> {
  await post('/api/billing/cancel-autorenew');
}

export async function getUsage(): Promise<Usage> {
  try {
    return await get('/api/billing/usage');
  } catch {
    return {};
  }
}

export async function deleteAccount(): Promise<void> {
  await del('/api/account');
}
