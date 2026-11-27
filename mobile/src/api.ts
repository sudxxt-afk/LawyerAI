// LawyerAI — API-клиент. Зеркало веб-клиента, те же эндпоинты из API.md.
// Базовый URL: EXPO_PUBLIC_API_URL, по умолчанию http://localhost:8000.
// На физическом телефоне localhost не работает — укажите LAN-адрес компьютера,
// например EXPO_PUBLIC_API_URL=http://192.168.1.10:8000 (см. README.md).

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
export function setAuthToken(token: string | null) {
  authToken = token;
}
export function getAuthToken() {
  return authToken;
}

// ---------- Типы ----------

export type ChatMode = 'general' | 'lawyer';
export type UserType = 'individual' | 'company' | 'lawyer';

export interface User {
  id: string;
  email: string;
  name?: string;
  user_type?: UserType;
  tariff?: string;
  created_at?: string;
}

export interface Source {
  act: string;
  article: string;
  part?: string;
  edition_date?: string;
  url?: string;
  title?: string;
}

export interface ChatMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  sources?: Source[];
  model?: string;
  tokens?: number;
  rating?: number | null;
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

export type TemplateSort = 'popular' | 'new' | 'name';

export interface TemplateField {
  key: string;
  label: string;
  type: 'text' | 'textarea' | 'number' | 'date' | 'select' | 'boolean';
  required?: boolean;
  placeholder?: string;
  hint?: string;
  options?: { value: string; label: string }[] | string[];
  validation?: Record<string, unknown>;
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
  description?: string;
  version?: string;
  popularity?: number;
  is_new?: boolean;
  created_at?: string;
  fields: TemplateField[];
  clauses?: TemplateClause[];
  variables?: string[];
}

export interface TemplateCategory {
  slug: string;
  title: string;
  count?: number;
}

export interface DocumentItem {
  id: string;
  title: string;
  template_slug?: string;
  template_title?: string;
  version?: number;
  status?: string;
  created_at?: string;
  updated_at?: string;
  trashed?: boolean;
}

export interface Tariff {
  slug: string;
  title: string;
  price?: number;
  period?: string;
  lawyer_per_day?: number;
  general_per_day?: number;
  docs_per_month?: number;
  max_file_mb?: number;
  review?: boolean;
  features?: string[];
  current?: boolean;
}

export interface Settings {
  profile?: { name?: string; email?: string; user_type?: UserType };
  chats?: { default_mode?: ChatMode; save_history?: boolean };
  documents?: { default_format?: 'docx' | 'pdf' };
  notifications?: { email?: boolean; limits?: boolean };
  security?: { two_factor?: boolean };
  data?: Record<string, unknown>;
  appearance?: { theme?: string; font_size?: string };
  [key: string]: unknown;
}

export interface Invoice {
  id: string;
  date?: string;
  amount?: number;
  tariff?: string;
  status?: string;
}

export interface SearchResult {
  title: string;
  act?: string;
  article?: string;
  snippet?: string;
  url?: string;
  source?: string;
  date?: string;
}

export interface ReviewRisk {
  clause: string;
  risk: string;
  level: 'low' | 'medium' | 'high';
  norm?: { act: string; article: string };
  suggestion?: string;
}

export interface ReviewResult {
  id?: string;
  score?: number;
  risks: ReviewRisk[];
}

export interface AuthSession {
  id: string;
  device?: string;
  ip?: string;
  created_at?: string;
  current?: boolean;
}

export interface Usage {
  tariff?: string;
  lawyer_used?: number;
  lawyer_limit?: number;
  general_used?: number;
  general_limit?: number;
  docs_used?: number;
  docs_limit?: number;
}

// ---------- Низкоуровневый запрос ----------

function friendlyMessage(status: number, body: unknown): string {
  if (status === 402) return 'Лимит тарифа исчерпан. Перейдите на другой тариф, чтобы продолжить.';
  if (status === 401) return 'Сессия истекла. Войдите снова.';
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

async function request<T>(
  path: string,
  options: RequestInit = {},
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
  const text = await res.text();
  let body: unknown = null;
  try {
    body = text ? JSON.parse(text) : null;
  } catch {
    body = text;
  }
  if (!res.ok) {
    throw new ApiError(res.status, friendlyMessage(res.status, body));
  }
  return body as T;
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
    for (const key of ['items', 'templates', 'results', 'chats', 'documents', 'invoices', 'categories']) {
      if (Array.isArray(o[key])) return o[key] as T[];
    }
  }
  return [];
}

// ---------- Проверка связи ----------

export async function health(): Promise<boolean> {
  try {
    await get<{ status?: string }>('/health');
    return true;
  } catch {
    return false;
  }
}

// ---------- Auth ----------

export async function register(data: {
  email: string;
  password: string;
  name?: string;
  user_type?: UserType;
}): Promise<{ access_token: string; user?: User }> {
  return post('/api/auth/register', data);
}

export async function login(data: {
  email: string;
  password: string;
}): Promise<{ access_token: string; user?: User }> {
  return post('/api/auth/login', data);
}

export async function refreshToken(): Promise<{ access_token: string }> {
  return post('/api/auth/refresh');
}

export async function getMe(): Promise<User> {
  return get('/api/auth/me');
}

export async function forgotPassword(email: string): Promise<void> {
  await post('/api/auth/forgot', { email });
}

export async function resetPassword(token: string, password: string): Promise<void> {
  await post('/api/auth/reset', { token, password });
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

export async function listMessages(chatId: string): Promise<ChatMessage[]> {
  return asArray<ChatMessage>(await get(`/api/chats/${chatId}/messages`));
}

export async function rateMessage(
  chatId: string,
  messageId: string,
  rating: 1 | -1 | 0,
): Promise<void> {
  await post(`/api/chats/${chatId}/messages/${messageId}/rate`, { rating });
}

export async function retryMessage(chatId: string, messageId: string): Promise<ChatMessage> {
  return post(`/api/chats/${chatId}/messages/${messageId}/retry`);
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
    onToken: (fullText: string, sources: Source[]) => void;
    onDone: (message: ChatMessage) => void;
    onError: (error: Error) => void;
  },
): { stop: () => void } {
  const xhr = new XMLHttpRequest();
  let fullText = '';
  let sources: Source[] = [];
  let finished = false;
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
      }
      callbacks.onToken(fullText, sources);
    } catch {
      // Строка — не JSON, считаем её сырым текстом.
      fullText += payload;
      callbacks.onToken(fullText, sources);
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
    finished = true;
    if (xhr.status >= 200 && xhr.status < 300) {
      // Сервер мог вернуть обычный JSON вместо SSE.
      if (!fullText) {
        try {
          const json = JSON.parse(xhr.responseText);
          fullText = json.content || json.text || '';
          sources = json.sources || [];
        } catch {
          fullText = xhr.responseText;
        }
      }
      callbacks.onDone({
        id: `msg-${Date.now()}`,
        role: 'assistant',
        content: fullText,
        sources,
      });
    } else {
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
    if (finished) return;
    finished = true;
    callbacks.onError(new ApiError(0, 'Нет связи с сервером. Проверьте интернет и попробуйте снова.'));
  };

  xhr.ontimeout = () => {
    if (finished) return;
    finished = true;
    callbacks.onError(new ApiError(0, 'Сервер долго не отвечает. Попробуйте снова.'));
  };

  xhr.timeout = 120000;
  xhr.send(JSON.stringify({ content }));
  return { stop: () => { finished = true; xhr.abort(); } };
}

/** Непотоковая отправка (запасной вариант, если SSE недоступен). */
export async function sendMessage(chatId: string, content: string): Promise<ChatMessage> {
  return post(`/api/chats/${chatId}/messages`, { content });
}

// ---------- Поиск по нормам (юрист) ----------

export async function lawyerSearch(data: {
  query: string;
  region?: string;
  depth?: number;
}): Promise<SearchResult[]> {
  const body = await post<{ results?: SearchResult[] } | SearchResult[]>('/api/lawyer/search', data);
  return asArray<SearchResult>(body);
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

export async function listDocuments(params: { trashed?: boolean } = {}): Promise<DocumentItem[]> {
  const qs = params.trashed ? '?trashed=true' : '';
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

export function documentDownloadUrl(id: string, format: 'docx' | 'pdf'): string {
  return `${API_URL}/api/documents/${id}/download?format=${format}`;
}

// ---------- Проверка договора ----------

export async function uploadReview(file: {
  uri: string;
  name: string;
  type: string;
}): Promise<ReviewResult> {
  const form = new FormData();
  // React Native FormData: объект с uri/name/type.
  form.append('file', file as unknown as Blob);
  const res = await fetch(`${API_URL}/api/review/upload`, {
    method: 'POST',
    headers: authToken ? { Authorization: `Bearer ${authToken}` } : {},
    body: form,
  });
  if (!res.ok) {
    const text = await res.text();
    let body: unknown = null;
    try { body = JSON.parse(text); } catch { /* ignore */ }
    throw new ApiError(res.status, friendlyMessage(res.status, body));
  }
  return (await res.json()) as ReviewResult;
}

export async function getReview(id: string): Promise<ReviewResult> {
  return get(`/api/review/${id}`);
}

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

export async function exportData(): Promise<{ url?: string }> {
  return post('/api/export');
}

export async function deleteAccount(): Promise<void> {
  await del('/api/account');
}

// ---------- Админка ----------

export async function getAdminStats(): Promise<Record<string, unknown>> {
  return get('/api/admin/stats');
}

export async function getAdminUsers(): Promise<unknown[]> {
  return asArray(await get('/api/admin/users'));
}

export async function getAdminQuality(): Promise<unknown> {
  return get('/api/admin/quality');
}

export async function getAdminAudit(): Promise<unknown[]> {
  return asArray(await get('/api/admin/audit'));
}
