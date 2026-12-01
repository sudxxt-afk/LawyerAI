// API client — endpoints per ~/workspace/lawyerai/API.md
// Auth (C-03): HttpOnly Secure SameSite=Lax cookie set by the backend.
// All requests use credentials:'include'. The token is NEVER stored in
// browser storage. In dev only, if the backend still returns access_token in
// the login body, it is kept in module memory as a transitional fallback
// until cookie auth lands server-side.
// The refresh token has NO cookie (POST /auth/refresh takes it in the
// body), so it is kept in module memory too — in production as well,
// or refresh could never run. A page reload drops it: after a reload
// with an expired access cookie the user signs in again (same as before).
// Chat messages stream via fetch + ReadableStream reader (SSE-style).

export const API_BASE = '/api'

export interface Source {
  act: string
  article: string
  part?: string
  edition_date?: string
  url?: string
  title?: string
  // Web-search link results (no act/article): real URL + snippet.
  snippet?: string
  source?: string
  priority?: number
  aggregator?: boolean
  needs_primary_verification?: boolean
}

export interface WebSearchMeta {
  enabled: boolean
  used: boolean
  provider: string
  results_count: number
  reason?: string
  cached?: boolean
  engines?: Record<string, { status: string; results: number }>
}

export interface ChatAttachment {
  id: number
  filename: string
  size_bytes: number
  created_at?: string
}

export interface ChatMessage {
  id: string
  role: 'user' | 'assistant'
  content: string
  sources?: Source[]
  web_search?: WebSearchMeta
  model?: string
  tokens?: number
  rating?: number | null
  suggestions?: string[]
  attachments?: ChatAttachment[]
  created_at?: string
}

export interface MessagePage {
  messages: ChatMessage[]
  has_more: boolean
  next_before_id: number | null
}

export interface Chat {
  id: string
  title: string
  mode: 'general' | 'lawyer'
  pinned?: boolean
  // Idea #36: папка-дело, к которому привязан диалог (null — без дела).
  case_id?: number | null
  created_at?: string
  updated_at?: string
}

export interface ChatSearchMatch {
  message_id: number | null
  role: 'user' | 'assistant' | 'title'
  snippet: string
}

export interface ChatSearchResult extends Chat {
  match_count: number
  matches: ChatSearchMatch[]
}

export interface TemplateFieldOption {
  value: string
  label: string
}

export interface TemplateField {
  key: string
  label: string
  type: 'text' | 'date' | 'number' | 'textarea' | 'select' | 'checkbox' | 'phone' | 'passport' | 'email' | 'inn' | 'sum'
  required?: boolean
  placeholder?: string
  hint?: string
  validation?: string
  options?: (TemplateFieldOption | string)[]
}

export interface Template {
  slug: string
  title: string
  category: string
  category_name?: string
  version: string
  updated_at?: string
  popular?: boolean
  description?: string
  fields: TemplateField[]
  clauses: { id: string; title: string; text: string; condition?: string }[]
}

/**
 * Короткое описание шаблона для карточек каталога и лендинга.
 * Описание в данных часто содержит стену «Правовое основание: ГК ст. …»
 * — она отрезается, остаётся только смысл (первое предложение или
 * до 160 символов с «…»). Полное описание с правовым основанием
 * показывается на странице конструктора шаблона.
 */
export function shortTemplateDescription(description?: string, maxLen = 160): string {
  if (!description) return ''
  let text = description.trim()
  const basisIdx = text.search(/правовое основание:/i)
  if (basisIdx > 0) text = text.slice(0, basisIdx).trim()
  text = text.replace(/[.;:,\s]+$/, '')
  if (!text) return ''
  if (text.length <= maxLen) return text
  const firstSentence = text.match(/^[^.!?]+[.!?]/)
  if (firstSentence && firstSentence[0].length >= 20 && firstSentence[0].length <= maxLen) {
    return firstSentence[0]
  }
  const cut = text.slice(0, maxLen)
  const lastSpace = cut.lastIndexOf(' ')
  return (lastSpace > 40 ? cut.slice(0, lastSpace) : cut).trimEnd() + '…'
}

export interface DocItem {
  id: string
  name: string
  type: string
  template_slug?: string
  created_at?: string
  updated_at?: string
  version: number
  status: string
  // Idea #36: папка-дело, к которому привязан документ (null — без дела).
  case_id?: number | null
}

/** Папка-дело (IDEAS.md #30): группа диалогов и документов по одному
 *  вопросу. Счётчики — из ответа backend (GET /cases). */
export interface CaseItem {
  id: string
  title: string
  color: string
  chats_count: number
  documents_count: number
  created_at?: string
  updated_at?: string
}

export interface Tariff {
  id: string
  name: string
  price: number
  lawyer_per_day: number
  general_per_day: number
  docs_per_month: number
  features?: string[]
}

export interface TemplateCategory {
  id: string
  name: string
  count?: number
}

export interface DeadlineKind {
  id: string
  title: string
  article: string
  unit: 'days' | 'months' | 'years'
  value: number
  description: string
  note?: string
}

export interface GosposhlinaKind {
  id: string
  title: string
  article: string
  needs_amount: boolean
  payers: ('individual' | 'legal')[] | null
  description: string
  note?: string
}

export interface DeadlineResult {
  kind: string
  title: string
  article: string
  event_date: string
  raw_deadline: string
  deadline: string
  shifted: boolean
  shift_reason: string | null
  note: string
}

export interface Interest395Rate {
  from: string
  rate: number
}

export interface Interest395Info {
  article: string
  plenum: string
  formula: string
  min_start_date: string
  current_rate: number
  current_rate_since: string
  rates_verified: string
  rates: Interest395Rate[]
  note: string
}

export interface Interest395Segment {
  from: string
  to: string
  days: number
  rate: number
  days_in_year: number
  interest: number
}

export interface Interest395Result {
  amount: number
  start_date: string
  end_date: string
  days: number
  segments: Interest395Segment[]
  total_interest: number
  total_due: number
  note: string
}

export interface SalaryDelayInfo {
  article: string
  amendment: string
  formula: string
  first_delay_day: string
  min_due_date: string
  current_rate: number
  current_rate_since: string
  rates_verified: string
  rates: Interest395Rate[]
  note: string
}

export interface SalaryDelaySegment {
  from: string
  to: string
  days: number
  rate: number
  compensation: number
}

export interface SalaryDelayResult {
  amount: number
  due_date: string
  pay_date: string
  days: number
  segments: SalaryDelaySegment[]
  total_compensation: number
  total_due: number
  note: string
}

export interface ZppPenaltyModeInfo {
  id: string
  title: string
  rate: number
  base_label: string
  formula: string
  cap_rule: string
}

export interface ZppPenaltyInfo {
  article: string
  amendment: string
  plenum: string
  verified: string
  cap_effective_from: string
  modes: ZppPenaltyModeInfo[]
  note: string
}

export interface ZppPenaltyResult {
  mode: string
  amount: number
  paid: number | null
  start_date: string
  end_date: string
  days: number
  rate: number
  raw_penalty: number
  cap: number | null
  cap_applied: boolean
  total_penalty: number
  total_with_refund: number
  note: string
}

export interface Indexation208Month {
  month: string
  cpi: number
  days: number
  days_in_month: number
  multiplier: number
  running_total: number
}

export interface Indexation208Info {
  article: string
  editions: string
  ks_decision: string
  vs_review: string
  verified: string
  method: string
  note: string
}

export interface Indexation208Result {
  amount: number
  decision_date: string
  execution_date: string
  days: number
  months: Indexation208Month[]
  coefficient: number
  indexed_amount: number
  indexation: number
  note: string
}

export interface LimitationEventType {
  id: string
  title: string
  description: string
  fields: string[]
  kinds?: { id: string; title: string }[]
}

export interface LimitationInfo {
  article: string
  plenum: string
  verified: string
  general_years: number
  cap_years: number
  extension_months: number
  event_types: LimitationEventType[]
  article_208_exceptions: string[]
  note: string
}

export interface LimitationEvent {
  type: string
  date?: string
  kind?: string
  start?: string
  end?: string
  description?: string
}

export interface LimitationResult {
  start_date: string
  effective_start: string
  violation_date: string
  base_deadline: string
  raw_deadline: string
  deadline: string
  shifted: boolean
  shift_reason: string | null
  cap_date: string
  cap_applied: boolean
  cap_exempt: boolean
  days_left: number
  expired: boolean
  as_of: string
  steps: string[]
  note: string
}

export interface AlimonyShare {
  children_count: number
  share: string
  percent: number
}

export interface AlimonyInfo {
  article: string
  plenum: string
  amendment: string
  formula: string
  shares: AlimonyShare[]
  penalty_rate: number
  min_penalty_date: string
  first_delay_day: string
  note: string
}

export interface AlimonyArrearsItem {
  amount: number
  start_date: string
  end_date: string
  days: number
  penalty_rate: number
  penalty: number
}

export interface AlimonyArrearsInput {
  amount: number
  start_date: string
  end_date: string
}

export interface AlimonyResult {
  income: number
  children_count: number
  share: string
  share_percent: number
  monthly_amount: number
  per_child: number
  arrears: AlimonyArrearsItem[]
  total_debt: number
  total_penalty: number
  total_due: number
  note: string
}

export interface GosposhlinaResult {
  kind: string
  title: string
  article: string
  amount: number | null
  fee: number
  breakdown: { label: string; value: number }[]
  max_fee?: number
  note: string
}

export interface User {
  id?: string
  email: string
  name?: string
  user_type?: string
  role?: string
  is_admin?: boolean
  totp_enabled?: boolean
  tariff?: string
}

/** Clause-diff section of a review report (idea 11). */
export interface ClauseDiff {
  template: { slug: string; title: string; url: string } | null
  matched_by: 'explicit' | 'auto' | null
  confidence: number
  explicit_slug_unknown?: boolean
  requested_slug?: string
  no_template_found: boolean
  message?: string
  clauses_checked: number
  clauses_present: number
  missing: { clause_id: string; title: string; template_slug: string; template_url: string }[]
}

/** Encrypted DB backup metadata (IDEAS.md #27). The passphrase is never
 *  returned: without it the downloaded file cannot be decrypted. */
export interface BackupMeta {
  id: number
  filename: string
  db_kind: string
  size_bytes: number
  sha256: string
  created_at: string
}

export class ApiError extends Error {
  status: number
  /** Machine-readable error code from the backend, e.g. "totp_required". */
  code?: string
  constructor(status: number, message: string, code?: string) {
    super(message)
    this.status = status
    this.code = code
  }
}

// Transitional dev-only in-memory token (never localStorage, never persisted).
let devToken: string | null = null
export function getToken(): string | null {
  return import.meta.env.DEV ? devToken : null
}
export function setToken(t: string | null) {
  if (import.meta.env.DEV) devToken = t
}

// Refresh token (POST /auth/refresh body, 7 days, rotated on use):
// module memory only, never browser storage — same rule as the access
// token, but NOT dev-gated: there is no refresh cookie, so in production
// this is the only place it can live.
let refreshToken: string | null = null
export function getRefreshToken(): string | null {
  return refreshToken
}
export function setRefreshToken(t: string | null) {
  refreshToken = t
}
/** Drop both tokens (logout, dead session). */
export function clearTokens() {
  setToken(null)
  setRefreshToken(null)
}

/** Fired when the session is dead and refresh failed (or no refresh token
 *  exists to try): AuthProvider listens and signs the user out, and
 *  RequireAuth then redirects to /login. */
export const SESSION_EXPIRED_EVENT = 'lawyerai:session-expired'
function notifySessionExpired() {
  window.dispatchEvent(new Event(SESSION_EXPIRED_EVENT))
}

/** Extract a human-readable message from an error body.

 *  API errors come in several shapes and must never surface as
 *  "[object Object]":
 *  - detail: "plain string" (most HTTPExceptions)
 *  - detail: {detail: "limit_exceeded", message: "..."} (402 limits)
 *  - detail: {errors: {field: "msg"}} (422 answer validation)
 *  - detail: [{loc: [...], msg: "..."}] (FastAPI request validation)
 */
function errorMessage(data: unknown, fallback: string): string {
  if (!data || typeof data !== 'object') return fallback
  const body = data as Record<string, unknown>
  const detail = body.detail ?? body.message
  if (typeof detail === 'string' && detail) return detail
  if (Array.isArray(detail) && detail.length > 0) {
    const first = detail[0] as Record<string, unknown>
    if (typeof first?.msg === 'string') return first.msg
    if (typeof first?.message === 'string') return first.message
  }
  if (detail && typeof detail === 'object') {
    const d = detail as Record<string, unknown>
    if (typeof d.message === 'string' && d.message) return d.message
    if (typeof d.detail === 'string' && d.detail) return d.detail
    if (d.errors && typeof d.errors === 'object') {
      const parts = Object.entries(d.errors as Record<string, unknown>).map(
        ([field, msg]) => `${field}: ${msg}`,
      )
      if (parts.length) return parts.join('; ')
    }
  }
  if (typeof body.message === 'string' && body.message) return body.message
  return fallback
}

/** Machine-readable error code from an error body, e.g. "totp_required".
 *  Only the nested shape carries a code — {"detail": {"detail": "…", …}}
 *  (TOTP challenge, 402 limits). A flat {"detail": "<string>"} is a human
 *  message, never a code. */
function extractErrorCode(data: unknown): string | undefined {
  if (!data || typeof data !== 'object') return undefined
  const detail = (data as Record<string, unknown>).detail
  if (detail && typeof detail === 'object' && typeof (detail as Record<string, unknown>).detail === 'string') {
    return (detail as Record<string, unknown>).detail as string
  }
  return undefined
}

/** Credential-flow paths: a 401 here means the credentials were wrong,
 *  not that the session expired — never attempt a refresh, never fire the
 *  session-expired event. */
function isAuthFlowPath(path: string): boolean {
  return ['/auth/login', '/auth/register', '/auth/forgot', '/auth/reset', '/auth/refresh', '/auth/logout']
    .some((p) => path === p || path.startsWith(p + '?'))
}

/** Exchange the stored refresh token for a fresh pair (rotation: the old
 *  refresh token is revoked server-side). Raw fetch, NOT req(): going
 *  through req() would recurse into this same refresh logic. Concurrent
 *  401s share one in-flight refresh instead of each burning the token
 *  (the second refresh with a rotated-out token would fail).
 *  Returns the fresh pair, or null when refresh is impossible/failed. */
let refreshPromise: Promise<{ access_token: string; refresh_token: string } | null> | null = null
async function tryRefresh(): Promise<{ access_token: string; refresh_token: string } | null> {
  if (refreshPromise) return refreshPromise
  refreshPromise = (async () => {
    const rt = getRefreshToken()
    if (!rt) return null
    try {
      const res = await fetch(`${API_BASE}/auth/refresh`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-Requested-With': 'XMLHttpRequest' },
        body: JSON.stringify({ refresh_token: rt }),
        credentials: 'include',
      })
      if (!res.ok) return null
      const data = await res.json() as Record<string, unknown>
      if (typeof data.access_token !== 'string' || typeof data.refresh_token !== 'string') return null
      // The backend also sets a fresh access cookie on this response.
      setToken(data.access_token)
      setRefreshToken(data.refresh_token)
      return { access_token: data.access_token, refresh_token: data.refresh_token }
    } catch {
      return null
    } finally {
      refreshPromise = null
    }
  })()
  return refreshPromise
}

async function req<T>(path: string, init: RequestInit = {}, _retried = false): Promise<T> {
  const headers: Record<string, string> = { 'Content-Type': 'application/json', 'X-Requested-With': 'XMLHttpRequest' }
  const token = getToken()
  if (token) headers['Authorization'] = `Bearer ${token}`
  let res: Response
  try {
    res = await fetch(`${API_BASE}${path}`, { ...init, credentials: 'include', headers: { ...headers, ...(init.headers as Record<string, string> | undefined) } })
  } catch (err) {
    // An aborted request (debounced search, unmounted page) is not a
    // dead backend: let the caller ignore it instead of showing
    // "Сервер недоступен".
    if (err instanceof DOMException && err.name === 'AbortError') throw err
    throw new ApiError(0, 'Сервер недоступен. Проверьте, что backend запущен на порту 8000.')
  }
  if (res.status === 401) {
    // Parse the body FIRST: the backend signals TOTP via 401 with a
    // nested {"detail": {"detail": "totp_required", ...}} body, and a
    // wrong password via a flat {"detail": "Неверный email или пароль"}.
    // The old code threw "Сессия истекла" for every 401 before looking
    // at the body, which made 2FA login impossible (Auth.tsx only shows
    // the TOTP field when err.code === 'totp_required').
    let msg = 'Сессия истекла. Войдите снова.'
    let code: string | undefined
    try {
      const data = await res.json()
      code = extractErrorCode(data)
      const bodyMsg = errorMessage(data, '')
      if (bodyMsg) msg = bodyMsg
    } catch { /* keep defaults */ }
    // TOTP challenge: not a session problem — hand the code to Auth.tsx.
    if (code === 'totp_required') {
      throw new ApiError(401, msg, code)
    }
    if (isAuthFlowPath(path)) {
      throw new ApiError(401, msg, code)
    }
    // Session 401 (expired/invalid access token): try the refresh token
    // once, then retry the original request once.
    if (!_retried && getRefreshToken()) {
      if (await tryRefresh()) {
        return req<T>(path, init, true)
      }
    }
    // Refresh failed (revoked/expired refresh token) or no refresh token
    // stored (e.g. page reloaded after the access cookie expired): the
    // session is dead. Clear everything, let AuthProvider sign out.
    clearTokens()
    notifySessionExpired()
    throw new ApiError(401, 'Сессия истекла. Войдите снова.', 'session_expired')
  }
  if (!res.ok) {
    let msg = `Ошибка ${res.status}`
    let code: string | undefined
    try {
      const data = await res.json()
      msg = errorMessage(data, msg)
      code = extractErrorCode(data)
    } catch { /* keep default */ }
    throw new ApiError(res.status, msg, code)
  }
  if (res.status === 204) return undefined as T
  return res.json() as Promise<T>
}

/** Raw-fetch callers (uploadReview, streamChatMessage, exportData) bypass
 *  req(), so they need the same 401 contract by hand: on 401 try the
 *  refresh token once and retry the request once; if refresh fails (or
 *  there is no refresh token) the session is dead — clear tokens, fire
 *  the session-expired event so AuthProvider signs the user out, and
 *  throw a session-expired ApiError instead of a misleading raw detail.
 *  `doFetch` receives fresh auth headers so the retry is built the same
 *  way as the first attempt. */
async function fetchWithAuth(
  doFetch: (headers: Record<string, string>) => Promise<Response>,
  _retried = false,
): Promise<Response> {
  const headers: Record<string, string> = { 'X-Requested-With': 'XMLHttpRequest' }
  const token = getToken()
  if (token) headers['Authorization'] = `Bearer ${token}`
  let res: Response
  try {
    res = await doFetch(headers)
  } catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError') throw err
    throw new ApiError(0, 'Сервер недоступен. Проверьте, что backend запущен на порту 8000.')
  }
  if (res.status === 401 && !_retried && getRefreshToken()) {
    if (await tryRefresh()) return fetchWithAuth(doFetch, true)
  }
  if (res.status === 401) {
    clearTokens()
    notifySessionExpired()
    throw new ApiError(401, 'Сессия истекла. Войдите снова.', 'session_expired')
  }
  return res
}

/** Error message from a non-OK raw-fetch response, parsed like req(). */
async function rawError(res: Response): Promise<ApiError> {
  let msg = `Ошибка ${res.status}`
  try { msg = errorMessage(await res.json(), msg) } catch { /* keep default */ }
  return new ApiError(res.status, msg)
}

/** Id type drift: the backend returns numeric ids for chats, messages
 *  and documents, while the frontend types them as string. Coerce once,
 *  at the API boundary, so a numeric id never leaks into a comparison,
 *  a localStorage key or a URL — and so a synthetic string id can never
 *  again pass type-checking into a route that declares `mid: int`. */
function withStringId<T extends { id: unknown }>(row: T): T & { id: string } {
  return { ...row, id: String(row.id) }
}
function withStringIds<T extends { id: unknown }>(rows: T[]): (T & { id: string })[] {
  return rows.map(withStringId)
}

export const api = {
  tariffs: () => req<Tariff[]>('/tariffs'),
  register: (body: { email: string; password: string; name: string; user_type: string; consent?: boolean }) =>
    req<{ access_token: string; refresh_token: string; user: User }>('/auth/register', { method: 'POST', body: JSON.stringify(body) }),
  login: (email: string, password: string, totp_code?: string) =>
    req<{ access_token: string; refresh_token: string; user: User }>('/auth/login', { method: 'POST', body: JSON.stringify({ email, password, totp_code: totp_code || '' }) }),
  /** Refresh the session with the stored refresh token (rotates it).
   *  The deleted dead-code version sent no body and expected only an
   *  access token back; POST /auth/refresh requires {refresh_token} in
   *  the body and returns a fresh {access_token, refresh_token} pair. */
  refresh: async () => {
    const pair = await tryRefresh()
    if (!pair) throw new ApiError(401, 'Сессия истекла. Войдите снова.', 'session_expired')
    return pair
  },
  me: () => req<User>('/auth/me'),
  forgot: (email: string) => req<{ ok: boolean }>('/auth/forgot', { method: 'POST', body: JSON.stringify({ email }) }),
  /** Смена пароля из настроек: требует текущий пароль. Backend при
   *  успехе отзывает ВСЕ сессии, включая текущую, — вызывающий код
   *  должен после успеха разлогинить пользователя и отправить на /login. */
  changePassword: (old_password: string, new_password: string) =>
    req<{ ok: boolean; message?: string }>('/auth/change-password', { method: 'POST', body: JSON.stringify({ old_password, new_password }) }),
  /** Сброс пароля по коду из письма (POST /auth/reset). Пока SMTP не
   *  настроен, forgot вернёт 503 — форма честно покажет эту ошибку. */
  resetPassword: (email: string, code: string, new_password: string) =>
    req<{ ok: boolean }>('/auth/reset', { method: 'POST', body: JSON.stringify({ email, code, new_password }) }),
  sessions: () => req<{ id: string; device: string; created_at: string }[]>('/auth/sessions'),
  deleteSession: (id: string) => req(`/auth/sessions/${id}`, { method: 'DELETE' }),
  logout: () => req('/auth/logout', { method: 'POST' }).catch(() => undefined),

  listChats: (mode?: string, caseId?: number) => {
    const qs = new URLSearchParams()
    if (mode) qs.set('mode', mode)
    if (caseId !== undefined) qs.set('case_id', String(caseId))
    const s = qs.toString()
    return req<Chat[]>(`/chats${s ? `?${s}` : ''}`).then(withStringIds)
  },
  // Idea #22: поиск по истории диалогов — по названиям и по тексту
  // сообщений. GET /chats?q= ищет только по названиям.
  searchChats: (q: string, mode?: string, limit = 20) => {
    const qs = new URLSearchParams({ q, limit: String(limit) })
    if (mode) qs.set('mode', mode)
    return req<ChatSearchResult[]>(`/chats/search?${qs.toString()}`).then(withStringIds)
  },
  createChat: (mode: 'general' | 'lawyer', title?: string) =>
    req<Chat>('/chats', { method: 'POST', body: JSON.stringify({ mode, title }) }).then(withStringId),
  deleteChat: (id: string) => req(`/chats/${id}`, { method: 'DELETE' }),
  pinChat: (id: string) => req(`/chats/${id}/pin`, { method: 'POST' }),
  // Paginated history: first page = latest `limit` messages; pass
  // `before_id` = previous page's next_before_id for older pages.
  listMessages: (id: string, params?: { limit?: number; before_id?: number }) => {
    const qs = new URLSearchParams()
    if (params?.limit !== undefined) qs.set('limit', String(params.limit))
    if (params?.before_id !== undefined) qs.set('before_id', String(params.before_id))
    const s = qs.toString()
    return req<MessagePage>(`/chats/${id}/messages${s ? `?${s}` : ''}`).then((page) => ({
      ...page,
      messages: withStringIds(page.messages),
    }))
  },
  rateMessage: (chatId: string, mid: string | number, rating: number) =>
    req(`/chats/${chatId}/messages/${mid}/rate`, { method: 'POST', body: JSON.stringify({ rating }) }),
  retryMessage: (chatId: string, mid: string | number) => req<ChatMessage>(`/chats/${chatId}/messages/${mid}/retry`, { method: 'POST' }).then((m) => withStringId(m)),
  // Chat attachments (stub-sweep): PDF/DOCX/TXT, validated server-side
  // (magic bytes, tariff size cap). Upload returns the pending file;
  // pass its id in streamChatMessage's attachmentIds to send it with
  // a message — the server reads the file and cites it in the answer.
  uploadAttachment: async (chatId: string, file: File): Promise<ChatAttachment> => {
    const form = new FormData()
    form.append('file', file)
    const res = await fetchWithAuth((headers) =>
      fetch(`${API_BASE}/chats/${chatId}/attachments`, {
        method: 'POST', headers, body: form, credentials: 'include',
      }))
    if (!res.ok) throw await rawError(res)
    return res.json() as Promise<ChatAttachment>
  },
  listAttachments: (chatId: string) =>
    req<ChatAttachment[]>(`/chats/${chatId}/attachments`),
  deleteAttachment: (chatId: string, attId: number) =>
    req(`/chats/${chatId}/attachments/${attId}`, { method: 'DELETE' }),
  // Download needs the Bearer token, so a plain <a href> will not do:
  // fetch the blob with auth and trigger a browser download.
  downloadAttachment: async (chatId: string, att: ChatAttachment) => {
    const res = await fetchWithAuth((headers) =>
      fetch(`${API_BASE}/chats/${chatId}/attachments/${att.id}/download`, {
        headers, credentials: 'include',
      }))
    if (!res.ok) throw await rawError(res)
    const blob = await res.blob()
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = att.filename
    a.click()
    URL.revokeObjectURL(url)
  },

  // Cases (IDEAS.md #30 — API, #34 — экспорт дела в PDF, #36 — экран
  // папок-дел в вебе): группировка диалогов и документов по вопросу.
  // Удаление дела только отвязывает содержимое — диалоги и документы
  // не удаляются; это гарантирует backend, страница лишь показывает
  // подтверждение с этим текстом.
  listCases: () => req<CaseItem[]>('/cases').then(withStringIds),
  getCase: (id: string) => req<CaseItem>(`/cases/${id}`).then(withStringId),
  createCase: (title: string, color?: string) =>
    req<CaseItem>('/cases', { method: 'POST', body: JSON.stringify({ title, color: color ?? '' }) }).then(withStringId),
  updateCase: (id: string, body: { title?: string; color?: string }) =>
    req<CaseItem>(`/cases/${id}`, { method: 'PATCH', body: JSON.stringify(body) }).then(withStringId),
  deleteCase: (id: string) => req(`/cases/${id}`, { method: 'DELETE' }),
  bindChatToCase: (caseId: string, chatId: string) =>
    req(`/cases/${caseId}/chats/${chatId}`, { method: 'POST' }),
  unbindChatFromCase: (caseId: string, chatId: string) =>
    req(`/cases/${caseId}/chats/${chatId}`, { method: 'DELETE' }),
  bindDocumentToCase: (caseId: string, docId: string) =>
    req(`/cases/${caseId}/documents/${docId}`, { method: 'POST' }),
  unbindDocumentFromCase: (caseId: string, docId: string) =>
    req(`/cases/${caseId}/documents/${docId}`, { method: 'DELETE' }),
  // Case export to PDF (IDEAS.md #34): всё дело — консультации с
  // источниками и список документов — одним PDF. Тот же blob-download
  // паттерн, что у exportChatPdf.
  exportCasePdf: async (id: string) => {
    const res = await fetchWithAuth((headers) =>
      fetch(`${API_BASE}/cases/${id}/export-pdf`, { method: 'GET', headers, credentials: 'include' }))
    if (!res.ok) throw await rawError(res)
    const blob = await res.blob()
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `case_${id}_${new Date().toISOString().slice(0, 10).replace(/-/g, '')}.pdf`
    document.body.appendChild(a); a.click(); a.remove()
    setTimeout(() => URL.revokeObjectURL(url), 60_000)
  },

  listTemplates: (params?: { q?: string; category?: string; sort?: 'popular' | 'new' | 'name'; signal?: AbortSignal }) => {
    const qs = new URLSearchParams()
    if (params?.q) qs.set('q', params.q)
    if (params?.category) qs.set('category', params.category)
    if (params?.sort) qs.set('sort', params.sort)
    const s = qs.toString()
    return req<Template[]>(`/templates${s ? `?${s}` : ''}`, params?.signal ? { signal: params.signal } : {})
  },
  getTemplateCategories: () => req<TemplateCategory[]>('/templates/categories'),
  // Public catalogue for guests: no auth, light payload (slug/title/description).
  listPublicTemplates: (params?: { q?: string; category?: string; sort?: 'popular' | 'new' | 'name' }) => {
    const qs = new URLSearchParams()
    if (params?.q) qs.set('q', params.q)
    if (params?.category) qs.set('category', params.category)
    if (params?.sort) qs.set('sort', params.sort)
    const s = qs.toString()
    return req<Template[]>(`/templates/public${s ? `?${s}` : ''}`)
  },
  getTemplate: (slug: string) => req<Template>(`/templates/${slug}`),
  // Калькулятор процессуальных сроков (идея #13): публичные эндпоинты.
  listDeadlines: () => req<DeadlineKind[]>('/deadlines'),
  calculateDeadline: (kind: string, event_date: string) =>
    req<DeadlineResult>('/deadlines/calculate', { method: 'POST', body: JSON.stringify({ kind, event_date }) }),
  createDocument: (template_slug: string, answers: Record<string, string>) =>
    req<DocItem>('/documents', { method: 'POST', body: JSON.stringify({ template_slug, answers }) }).then(withStringId),
  listDocuments: (caseId?: number) =>
    req<DocItem[]>(caseId !== undefined ? `/documents?case_id=${caseId}` : '/documents').then(withStringIds),
  patchDocument: (id: string, body: Record<string, unknown>) =>
    req<DocItem>(`/documents/${id}`, { method: 'PATCH', body: JSON.stringify(body) }).then(withStringId),
  /** Переименование документа (H4): контракт с backend — PATCH
   *  /documents/{id} только с {"title": "..."}; файлы не
   *  перегенерируются, новая версия не создаётся. НЕ отправлять {name}:
   *  такого поля у DocumentPatch нет, Pydantic его отбрасывает, а
   *  answers={} по умолчанию даёт 422 на любом шаблоне с обязательными
   *  полями. */
  renameDocument: (id: string, title: string) =>
    api.patchDocument(id, { title }),
  deleteDocument: (id: string) => req(`/documents/${id}`, { method: 'DELETE' }),
  restoreDocument: (id: string) => req<DocItem>(`/documents/${id}/restore`, { method: 'POST' }).then((d) => withStringId(d)),
  duplicateDocument: (id: string) => req<DocItem>(`/documents/${id}/duplicate`, { method: 'POST' }).then(withStringId),
  // Signed download (C-07): the backend requires a signed URL, so the
  // link is fetched first from POST /documents/{id}/download-link.
  // The old direct /download URL returned 403 in the UI.
  downloadUrl: async (id: string, format: 'docx' | 'pdf') => {
    const data = await req<{ url: string }>(`/documents/${id}/download-link?format=${format}`, { method: 'POST' })
    return data.url
  },

  uploadReview: async (file: File, templateSlug?: string) => {
    const fd = new FormData()
    fd.append('file', file)
    // Optional reference template for clause-diff (idea 11): when
    // omitted, the backend auto-detects the best-matching template.
    if (templateSlug) fd.append('template_slug', templateSlug)
    // Same 401 contract as req(): refresh once and retry; a dead session
    // surfaces as "Сессия истекла", not a generic upload error.
    const res = await fetchWithAuth((headers) =>
      fetch(`${API_BASE}/review/upload`, { method: 'POST', headers, body: fd, credentials: 'include' }))
    if (!res.ok) throw await rawError(res)
    return res.json() as Promise<{ id: string; clause_diff?: ClauseDiff }>
  },
  getReview: (id: string) =>
    req<{ id: string; score: number; risks: { clause: string; risk: string; level: 'high' | 'medium' | 'low'; norm: { act: string; article: string }; suggestion: string }[]; clause_diff?: ClauseDiff }>(`/review/${id}`),
  /** Скачивание PDF-отчёта проверки: через fetch (а не window.open),
   *  чтобы истёкшая сессия не открывала новую вкладку с голым 401 JSON
   *  от backend, а честно показывала "Сессия истекла" или обновляла
   *  токен и скачивала файл. */
  downloadReviewPdf: async (id: string) => {
    const res = await fetchWithAuth((headers) =>
      fetch(`${API_BASE}/review/${id}/report`, { method: 'GET', headers, credentials: 'include' }))
    if (!res.ok) throw await rawError(res)
    const blob = await res.blob()
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `review-${id}.pdf`
    document.body.appendChild(a); a.click(); a.remove()
    setTimeout(() => URL.revokeObjectURL(url), 60_000)
  },

  getSettings: () => req<Record<string, unknown>>('/settings'),
  putSettings: (body: Record<string, unknown>) => req('/settings', { method: 'PUT', body: JSON.stringify(body) }),
  getAdminSettings: () => req<Record<string, unknown>>('/settings/admin'),
  putAdminSettings: (body: Record<string, unknown>) => req('/settings/admin', { method: 'PUT', body: JSON.stringify(body) }),
  getPrompts: () => req<{ id: string; name: string; version: number; text: string }[]>('/prompts'),
  createPrompt: (body: { name: string; text: string }) => req('/prompts', { method: 'POST', body: JSON.stringify(body) }),
  getInvoices: () => req<{ id: string; date: string; amount: number; tariff: string; status: string; auto_renew?: boolean }[]>('/billing/invoices'),
  subscribe: (tariff_id: string) => req<{ ok: boolean }>('/billing/subscribe', { method: 'POST', body: JSON.stringify({ tariff: tariff_id }) }),
  cancelAutorenew: () => req<{ ok: boolean }>('/billing/cancel-autorenew', { method: 'POST' }),
  // Usage endpoint may not exist yet on the backend: a 404 is not an
  // error here, the caller shows limits without the remaining balance.
  getUsage: async (): Promise<Record<string, unknown> | null> => {
    try { return await req<Record<string, unknown>>('/billing/usage') }
    catch (err) { if (err instanceof ApiError && err.status === 404) return null; throw err }
  },
  setup2fa: (password: string) =>
    // M-S3 (step-up): setup returns the TOTP secret, so the backend
    // requires the current password — a stolen session alone must not
    // let an attacker plant their own authenticator.
    req<{ secret: string; otpauth_url: string }>('/auth/2fa/setup', { method: 'POST', body: JSON.stringify({ password }) }),
  enable2fa: (code: string) => req<{ ok: boolean; backup_codes?: string[] }>('/auth/2fa/enable', { method: 'POST', body: JSON.stringify({ code }) }),
  disable2fa: (code: string) => req<{ ok: boolean }>('/auth/2fa/disable', { method: 'POST', body: JSON.stringify({ code }) }),
  adminStats: () => req<{ users: number; chats_today: number; documents: number; reviews: number }>('/admin/stats'),
  adminUsers: () => req<User[]>('/admin/users'),
  adminQuality: () => req<{ id: number; chat_id: number; question?: string | null; content?: string | null; rating?: number | null; model?: string; reason?: string | null; created_at: string }[]>('/admin/quality'),
  // Quality moderation (stub-sweep): mark a downvoted answer reviewed
  // or dismissed — it leaves the queue, the action is audit-logged.
  adminQualityAction: (id: number, action: 'reviewed' | 'dismissed', note?: string) =>
    req<{ ok: boolean; quality_status: string }>(`/admin/quality/${id}/action`, { method: 'POST', body: JSON.stringify({ action, note: note ?? '' }) }),
  // Source health (IDEAS.md #25): availability of the whitelisted
  // legal sources; GET serves the ~15 min cache, POST forces a recheck.
  adminSourceHealth: () => req<{
    checked_at: string; cached: boolean
    sources: { domain: string; url: string; status: string; http_status: number | null; latency_ms: number | null; tier: string; checked_at: string; note: string | null }[]
    failed: string[]
    summary: { total: number; ok: number; fail: number; scheduled: number; p0_failed: string[] }
  }>('/admin/source-health'),
  refreshSourceHealth: () => req<{
    checked_at: string; cached: boolean
    sources: { domain: string; url: string; status: string; http_status: number | null; latency_ms: number | null; tier: string; checked_at: string; note: string | null }[]
    failed: string[]
    summary: { total: number; ok: number; fail: number; scheduled: number; p0_failed: string[] }
  }>('/admin/source-health/refresh', { method: 'POST' }),
  // Encrypted DB backups (IDEAS.md #27): admin only. The passphrase is
  // typed on every create/restore and is never stored server-side.
  listBackups: () => req<BackupMeta[]>('/admin/backups'),
  createBackup: (passphrase: string) =>
    req<BackupMeta>('/admin/backups', { method: 'POST', body: JSON.stringify({ passphrase }) }),
  downloadBackup: async (b: BackupMeta) => {
    const res = await fetchWithAuth((headers) =>
      fetch(`${API_BASE}/admin/backups/${b.id}/download`, {
        headers, credentials: 'include',
      }))
    if (!res.ok) throw await rawError(res)
    const blob = await res.blob()
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = b.filename
    document.body.appendChild(a); a.click(); a.remove()
    setTimeout(() => URL.revokeObjectURL(url), 60_000)
  },
  restoreBackup: (id: number, passphrase: string) =>
    req<{ restored: boolean; backup_id: number; db_kind: string; note: string }>(`/admin/backups/${id}/restore`, { method: 'POST', body: JSON.stringify({ passphrase }) }),
  deleteBackup: (id: number) =>
    req<{ deleted: boolean }>(`/admin/backups/${id}`, { method: 'DELETE' }),
  // POST /export returns a ZIP archive (application/zip), not JSON and
  // not an email link: the file is downloaded immediately. Same 401
  // contract as req(): refresh once and retry; a dead session throws
  // "Сессия истекла" instead of a bare "Ошибка 401".
  exportData: async () => {
    const res = await fetchWithAuth((headers) =>
      fetch(`${API_BASE}/export`, { method: 'POST', headers, credentials: 'include' }))
    if (!res.ok) throw await rawError(res)
    const blob = await res.blob()
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = 'lawyerai-export.zip'
    document.body.appendChild(a); a.click(); a.remove()
    setTimeout(() => URL.revokeObjectURL(url), 60_000)
  },
  // Chat export to PDF (IDEAS.md #18): the whole consultation —
  // questions, answers, sources — as one PDF file. Same blob-download
  // pattern as exportData; the filename carries the chat id and date.
  exportChatPdf: async (id: string) => {
    const res = await fetchWithAuth((headers) =>
      fetch(`${API_BASE}/chats/${id}/export-pdf`, { method: 'GET', headers, credentials: 'include' }))
    if (!res.ok) throw await rawError(res)
    const blob = await res.blob()
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `chat_${id}_${new Date().toISOString().slice(0, 10).replace(/-/g, '')}.pdf`
    document.body.appendChild(a); a.click(); a.remove()
    setTimeout(() => URL.revokeObjectURL(url), 60_000)
  },
  deleteAccount: () => req('/account', { method: 'DELETE' }),
  getInterest395Info: () => req<Interest395Info>('/interest-395'),
  calculateInterest395: (amount: number, start_date: string, end_date: string) =>
    req<Interest395Result>('/interest-395/calculate', { method: 'POST', body: JSON.stringify({ amount, start_date, end_date }) }),
  getSalaryDelayInfo: () => req<SalaryDelayInfo>('/salary-delay'),
  calculateSalaryDelay: (amount: number, due_date: string, pay_date: string) =>
    req<SalaryDelayResult>('/salary-delay/calculate', { method: 'POST', body: JSON.stringify({ amount, due_date, pay_date }) }),
  getZppPenaltyInfo: () => req<ZppPenaltyInfo>('/zpp-penalty'),
  calculateZppPenalty: (mode: string, amount: number, start_date: string, end_date: string, paid?: number) =>
    req<ZppPenaltyResult>('/zpp-penalty/calculate', { method: 'POST', body: JSON.stringify({ mode, amount, start_date, end_date, ...(paid !== undefined ? { paid } : {}) }) }),
  getIndexation208Info: () => req<Indexation208Info>('/indexation-208'),
  calculateIndexation208: (amount: number, decision_date: string, execution_date: string, months: { month: string; cpi: number }[]) =>
    req<Indexation208Result>('/indexation-208/calculate', { method: 'POST', body: JSON.stringify({ amount, decision_date, execution_date, months }) }),
  getLimitationPeriodInfo: () => req<LimitationInfo>('/limitation-period'),
  calculateLimitationPeriod: (start_date: string, violation_date: string | undefined, events: LimitationEvent[]) =>
    req<LimitationResult>('/limitation-period/calculate', { method: 'POST', body: JSON.stringify({ start_date, ...(violation_date ? { violation_date } : {}), events }) }),
  getAlimonyInfo: () => req<AlimonyInfo>('/alimony'),
  calculateAlimony: (income: number, children_count: number, arrears: AlimonyArrearsInput[]) =>
    req<AlimonyResult>('/alimony/calculate', { method: 'POST', body: JSON.stringify({ income, children_count, arrears }) }),
  listGosposhlina: () => req<GosposhlinaKind[]>('/gosposhlina'),
  calculateGosposhlina: (kind: string, amount?: number, payer?: 'individual' | 'legal') =>
    req<GosposhlinaResult>('/gosposhlina/calculate', { method: 'POST', body: JSON.stringify({ kind, amount, payer }) }),
}

/** Stream a chat message. Calls onDelta with each text chunk, onSources with
 *  the sources array when the server sends it, returns the final message.
 *  H8: the SSE `done` event carries the real saved message (`done_msg`
 *  with numeric `id`, `model`, `tokens`) — that id is returned, so
 *  rating/retry hit `.../messages/<int>/rate|retry` instead of 422ing on
 *  a synthetic `msg-<Date.now()>`. If the stream ends without a `done`
 *  event the answer was never saved server-side, so there is no real id
 *  to return: throw instead of inventing one — the partial text already
 *  streamed stays in the bubble, and the caller shows the error. */
export async function streamChatMessage(
  chatId: string,
  content: string,
  opts: { depth?: string; region?: string; attachmentIds?: number[] },
  onDelta: (text: string) => void,
  onSources: (s: Source[]) => void,
  signal: AbortSignal,
): Promise<ChatMessage> {
  // Same 401 contract as req(): refresh once and retry; a dead session
  // throws "Сессия истекла" instead of the backend's raw detail pasted
  // into the assistant bubble as if the lawyer had answered it.
  const res = await fetchWithAuth((headers) =>
    fetch(`${API_BASE}/chats/${chatId}/messages`, {
      method: 'POST',
      headers: { ...headers, 'Content-Type': 'application/json' },
      body: JSON.stringify({ content, depth: opts.depth, region: opts.region, attachment_ids: opts.attachmentIds ?? [] }),
      signal,
      credentials: 'include',
    }))
  if (!res.ok) throw await rawError(res)
  const reader = res.body?.getReader()
  if (!reader) throw new ApiError(0, 'Поток ответа недоступен')
  const decoder = new TextDecoder()
  let full = ''
  let sources: Source[] = []
  let webSearch: WebSearchMeta | undefined
  // Real saved message from the `done` event (backend _msg_out):
  // {id: <int>, role, content, sources, model, tokens, rating, created_at}
  // plus optional web_search attached to the done message.
  let doneMsg: Record<string, unknown> | null = null
  let buffer = ''
  for (;;) {
    const { done, value } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    const parts = buffer.split('\n\n')
    buffer = parts.pop() || ''
    for (const part of parts) {
      // One SSE event may span several lines (id: + data:); only data:
      // lines carry a payload, id: lines are the event number.
      for (const rawLine of part.split('\n')) {
        const line = rawLine.trim()
        if (!line.startsWith('data:')) continue
        const payload = line.slice(5).trim()
        if (payload === '[DONE]') continue
        try {
          const obj = JSON.parse(payload)
          if (typeof obj === 'string') { full += obj; onDelta(obj) }
          else if (obj.delta) { full += obj.delta; onDelta(obj.delta) }
          else if (obj.content) { full += obj.content; onDelta(obj.content) }
          else if (obj.sources) { sources = obj.sources; onSources(sources) }
          else if (obj.done && obj.message) {
            // Final message from the backend: real id + model/token meta.
            doneMsg = obj.message as Record<string, unknown>
            if (Array.isArray(doneMsg.sources)) { sources = doneMsg.sources as Source[]; onSources(sources) }
            if (doneMsg.web_search) webSearch = doneMsg.web_search as WebSearchMeta
          }
          else if (obj.choices?.[0]?.delta?.content) {
            const t = obj.choices[0].delta.content
            full += t; onDelta(t)
          }
        } catch {
          full += payload; onDelta(payload)
        }
      }
    }
  }
  if (!doneMsg || typeof doneMsg.id !== 'number') {
    throw new ApiError(0, 'Ответ не был сохранён на сервере: поток оборвался до подтверждения. Попробуйте отправить вопрос ещё раз.')
  }
  return {
    id: String(doneMsg.id),
    role: 'assistant',
    // The saved content is authoritative; fall back to the streamed
    // text only if the done message somehow carries no content.
    content: typeof doneMsg.content === 'string' && doneMsg.content ? doneMsg.content : full,
    sources,
    web_search: webSearch,
    model: typeof doneMsg.model === 'string' ? doneMsg.model : undefined,
    tokens: typeof doneMsg.tokens === 'number' ? doneMsg.tokens : undefined,
    rating: typeof doneMsg.rating === 'number' ? doneMsg.rating : null,
    created_at: typeof doneMsg.created_at === 'string' ? doneMsg.created_at : undefined,
  }
}

export function backendDownMessage(): string {
  return 'Backend не запущен на порту 8000. Запустите backend (uvicorn app.main:app --port 8000), затем обновите страницу.'
}
