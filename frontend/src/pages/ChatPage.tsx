import { useEffect, useRef, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { ChevronUp, Download, MessageSquare, Paperclip, Pin, Plus, RotateCcw, Send, Square, X } from 'lucide-react'
import { api, streamChatMessage, backendDownMessage, ApiError, type Chat, type ChatAttachment, type ChatMessage, type ChatSearchResult, type Source } from '../api'
import { ChatMessageView, SourcesPanel } from '../components/chat'
import { EmptyState, Modal } from '../components/ui'

type Props = { mode: 'lawyer' | 'general' }

export default function ChatPage({ mode }: Props) {
  const nav = useNavigate()
  const [searchParams, setSearchParams] = useSearchParams()
  const [chats, setChats] = useState<Chat[]>([])
  const [chatId, setChatId] = useState<string | null>(null)
  const chatIdRef = useRef<string | null>(null)
  const selectChat = (id: string | null) => { chatIdRef.current = id; setChatId(id) }
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [hasMore, setHasMore] = useState(false)
  const [nextBeforeId, setNextBeforeId] = useState<number | null>(null)
  const [loadingOlder, setLoadingOlder] = useState(false)
  const loadingOlderRef = useRef(false)
  const [sources, setSources] = useState<Source[]>([])
  const [input, setInput] = useState('')
  const [streaming, setStreaming] = useState(false)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  const [depth, setDepth] = useState('deep')
  const [region, setRegion] = useState('')
  const [chatQuery, setChatQuery] = useState('')
  // Idea #22: серверный поиск по истории — по названиям и по тексту
  // сообщений. null = поиск не активен, показывается обычный список.
  const [searchResults, setSearchResults] = useState<ChatSearchResult[] | null>(null)
  const [searching, setSearching] = useState(false)
  const searchSeqRef = useRef(0)
  const [confirmDelete, setConfirmDelete] = useState<Chat | null>(null)
  const [pending, setPending] = useState<ChatAttachment[]>([])
  const [uploading, setUploading] = useState(false)
  const [exportingPdf, setExportingPdf] = useState(false)
  const fileInputRef = useRef<HTMLInputElement | null>(null)
  const abortRef = useRef<AbortController | null>(null)
  const bottomRef = useRef<HTMLDivElement | null>(null)
  const isLawyer = mode === 'lawyer'

  const loadChats = async (reset = false) => {
    try {
      const list = await api.listChats(mode)
      setChats(list)
      // Deep link from the Dashboard (?chat=<id>): open that exact chat
      // when it belongs to this mode; fall back to the first chat.
      const wanted = searchParams.get('chat')
      if (wanted && list.some((c) => c.id === wanted)) {
        selectChat(wanted)
      } else if (list.length > 0 && (reset || !chatIdRef.current)) {
        selectChat(list[0].id)
      }
      if (wanted) setSearchParams({}, { replace: true })
    } catch (err) {
      setError(err instanceof ApiError && err.status === 0 ? backendDownMessage() : 'Не удалось загрузить список чатов.')
    } finally { setLoading(false) }
  }
  // H9: /app/lawyer and /app/chat render the same component type, so
  // React preserves state across the route change. Without a reset the
  // previous mode's chatId survived and its messages stayed on screen
  // under the other mode's heading — a question could be sent into the
  // wrong chat. Reset the selection on every mode switch, then load
  // that mode's own chats.
  useEffect(() => {
    selectChat(null)
    setMessages([]); setSources([]); setHasMore(false); setNextBeforeId(null)
    setLoading(true)
    loadChats(true)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [mode])

  // Default answer depth comes from the server settings, not a hardcoded value.
  useEffect(() => {
    api.getSettings()
      .then((s) => {
        const chats = s.chats as Record<string, unknown> | undefined
        const d = chats?.search_depth
        if (d === 'fast' || d === 'deep') setDepth(d)
      })
      .catch(() => { /* keep the default */ })
  }, [])

  // Idea #22: серверный поиск по истории диалогов (названия + текст
  // сообщений). От 2 символов, с дебаунсом; короткие запросы ищут
  // только по названиям локально, как раньше.
  useEffect(() => {
    const q = chatQuery.trim()
    if (q.length < 2) { setSearchResults(null); setSearching(false); return }
    setSearching(true)
    const seq = ++searchSeqRef.current
    const t = setTimeout(() => {
      api.searchChats(q, mode)
        .then((rows) => { if (seq === searchSeqRef.current) setSearchResults(rows) })
        .catch(() => { if (seq === searchSeqRef.current) setSearchResults([]) })
        .finally(() => { if (seq === searchSeqRef.current) setSearching(false) })
    }, 300)
    return () => clearTimeout(t)
  }, [chatQuery, mode])

  useEffect(() => {
    if (!chatId) { setMessages([]); setSources([]); setHasMore(false); setNextBeforeId(null); setPending([]); return }
    api.listMessages(chatId)
      .then((page) => { setMessages(page.messages); setSources(page.messages.flatMap((x) => x.sources || [])); setHasMore(page.has_more); setNextBeforeId(page.next_before_id) })
      .catch((err) => {
        // Was silent (.catch(() => setMessages([]))): an empty pane
        // looked like an empty chat. Show the failure instead.
        setMessages([])
        setError(err instanceof ApiError ? err.message : 'Не удалось загрузить историю чата.')
      })
    // Pending files survive a reload: they belong to this chat until sent.
    api.listAttachments(chatId).then(setPending).catch(() => setPending([]))
  }, [chatId])

  const loadOlder = async () => {
    if (!chatId || !nextBeforeId || loadingOlder) return
    setLoadingOlder(true)
    loadingOlderRef.current = true
    try {
      const page = await api.listMessages(chatId, { before_id: nextBeforeId })
      setMessages((prev) => [...page.messages, ...prev])
      setHasMore(page.has_more)
      setNextBeforeId(page.next_before_id)
    } catch {
      setError('Не удалось загрузить более ранние сообщения.')
    } finally {
      setLoadingOlder(false)
    }
  }

  useEffect(() => {
    // Prepending older messages must not yank the view to the bottom.
    if (loadingOlderRef.current) { loadingOlderRef.current = false; return }
    // Scroll only the thread pane: scrollIntoView() would also scroll
    // every scrollable ancestor, including the .chat-layout grid itself,
    // dragging the chat list and sources panels out of view on long
    // threads (the grid row is sized by the thread content).
    const thread = bottomRef.current?.parentElement
    thread?.scrollTo({ top: thread.scrollHeight, behavior: 'smooth' })
  }, [messages])

  const newChat = async () => {
    try {
      const c = await api.createChat(mode)
      setChats((prev) => [c, ...prev]); selectChat(c.id); setMessages([]); setSources([]); setHasMore(false); setNextBeforeId(null)
    } catch (err) {
      // M-F5: no invented `local-<ts>` chat. A fake chat can never be
      // created server-side, so every later send to
      // POST /chats/local-…/messages would fail and the dead chat would
      // stay in the list. Show the error and stay where we are.
      setError(err instanceof ApiError ? err.message : backendDownMessage())
    }
  }

  const ensureChat = async (): Promise<string | null> => {
    if (chatIdRef.current) return chatIdRef.current
    try {
      const c = await api.createChat(mode, input.trim().slice(0, 60) || undefined)
      setChats((p) => [c, ...p]); selectChat(c.id)
      return c.id
    } catch { setError(backendDownMessage()); return null }
  }

  // Attachments: PDF/DOCX/TXT, at most 5 pending files per message.
  // Upload is per-file and immediate; a failed file shows the server's
  // error (wrong type, over the tariff size cap) and the rest still go.
  const onPickFiles = async () => {
    const id = await ensureChat()
    if (id) fileInputRef.current?.click()
  }
  const onFiles = async (files: FileList | null) => {
    const id = chatIdRef.current
    if (!files || !id) return
    setUploading(true)
    for (const file of Array.from(files)) {
      if (pending.length >= 5) { setError('Не больше 5 файлов в одном сообщении.'); break }
      try {
        const att = await api.uploadAttachment(id, file)
        setPending((prev) => [...prev, att])
      } catch (err) {
        setError(err instanceof ApiError ? err.message : 'Не удалось загрузить файл.')
      }
    }
    setUploading(false)
    if (fileInputRef.current) fileInputRef.current.value = ''
  }
  const removePending = async (att: ChatAttachment) => {
    try { await api.deleteAttachment(chatIdRef.current || '', att.id) } catch { /* файл уже ушёл или удалён */ }
    setPending((prev) => prev.filter((a) => a.id !== att.id))
  }

  const send = async (textOverride?: string) => {
    const text = (textOverride ?? input).trim()
    if (!text || streaming) return
    setError('')
    let id = chatId
    if (!id) {
      try { const c = await api.createChat(mode, text.slice(0, 60)); id = c.id; setChats((p) => [c, ...p]); selectChat(id) }
      catch { setError(backendDownMessage()); return }
    }
    const sentAttachments = pending
    const userMsg: ChatMessage = { id: `u-${Date.now()}`, role: 'user', content: text, attachments: sentAttachments.length ? sentAttachments : undefined }
    setMessages((prev) => [...prev, userMsg])
    setInput(''); setStreaming(true)
    const assistantId = `a-${Date.now()}`
    setMessages((prev) => [...prev, { id: assistantId, role: 'assistant', content: '' }])
    const ctrl = new AbortController()
    abortRef.current = ctrl
    try {
      const final = await streamChatMessage(id, text, { depth, region, attachmentIds: sentAttachments.map((a) => a.id) }, (delta) => {
        setMessages((prev) => prev.map((m) => (m.id === assistantId ? { ...m, content: m.content + delta } : m)))
      }, (s) => setSources(s), ctrl.signal)
      // H8: `final` now carries the real server id from the SSE `done`
      // event (numeric, stringified at the api boundary) plus model and
      // token meta — rating/retry use this id, and the meta renders in
      // the message footer. Before, the placeholder id was kept and
      // rating/retry 422'd on `msg-<ts>`.
      setMessages((prev) => prev.map((m) => (m.id === assistantId ? { ...final } : m)))
      if (final.sources) setSources(final.sources)
      // Sent: the files are now linked to the user message, no longer pending.
      setPending([])
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : 'Ответ не получен. Попробуйте ещё раз.'
      // The error is NOT pasted into the assistant bubble as if the
      // lawyer had answered it (old code did exactly that with raw
      // backend details like "Недействительный токен"). Partial streamed
      // text stays; an empty placeholder is removed; the error goes to
      // the banner above the chat. Pending files stay pending — the
      // message was never sent, so the user can retry with them.
      setMessages((prev) => prev.filter((m) => !(m.id === assistantId && !m.content)))
      setError(msg)
    } finally { setStreaming(false); abortRef.current = null }
  }

  const retry = async (mid: string) => {
    if (!chatId || streaming) return
    try {
      const m = await api.retryMessage(chatId, mid)
      setMessages((prev) => prev.map((x) => (x.id === mid ? m : x)))
    } catch { setError('Не удалось повторить ответ. Попробуйте отправить вопрос ещё раз.') }
  }

  const deleteChat = async (c: Chat) => {
    try { await api.deleteChat(c.id) } catch { /* локально удаляем в любом случае */ }
    setChats((prev) => prev.filter((x) => x.id !== c.id))
    if (chatId === c.id) { selectChat(null); setMessages([]) }
    setConfirmDelete(null)
  }

  const togglePin = async (c: Chat) => {
    try {
      const updated = await api.pinChat(c.id)
      setChats((prev) => prev.map((x) => (x.id === c.id ? { ...x, pinned: (updated as Chat).pinned } : x)))
    } catch { setError('Не удалось закрепить чат. Попробуйте ещё раз.') }
  }

  // Chat export to PDF (IDEAS.md #18): the whole consultation as one
  // file. Disabled while there is no open chat; a failure shows in
  // the banner instead of a fake download.
  const exportPdf = async () => {
    if (!chatId || exportingPdf) return
    setExportingPdf(true)
    try { await api.exportChatPdf(chatId) }
    catch (err) { setError(err instanceof ApiError ? err.message : 'Не удалось экспортировать чат в PDF.') }
    finally { setExportingPdf(false) }
  }

  const lastAssistant = [...messages].reverse().find((m) => m.role === 'assistant')

  return (
    <div>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '1rem', flexWrap: 'wrap', gap: '0.5rem' }}>
        <h1 style={{ margin: 0 }}>{isLawyer ? 'Чат с юристом' : 'Обычный чат'}</h1>
        <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap' }}>
          <button className="btn btn-sm" onClick={exportPdf} disabled={!chatId || exportingPdf}><Download size={15} aria-hidden="true" /> {exportingPdf ? 'Экспорт…' : 'Экспорт в PDF'}</button>
          <button className="btn btn-sm" onClick={newChat}><Plus size={15} aria-hidden="true" /> Новый чат</button>
        </div>
      </div>
      {error && <div className="alert alert-warn">{error}</div>}
      <div className={`chat-layout${isLawyer ? '' : ' no-sources'}`}>
        <div className="chat-list">
          <div style={{ padding: '0.75rem 0.75rem 0.25rem' }}>
            <input className="input" placeholder="Поиск по чатам" value={chatQuery} onChange={(e) => setChatQuery(e.target.value)} aria-label="Поиск по чатам" />
          </div>
          <div className="chat-list-items">
            {loading ? (
              <p className="muted small" style={{ padding: '0.5rem' }}>Загрузка чатов…</p>
            ) : searchResults !== null ? (
              searching ? (
                <p className="muted small" style={{ padding: '0.5rem' }}>Идёт поиск…</p>
              ) : searchResults.length === 0 ? (
                <EmptyState icon={MessageSquare} title="Ничего не найдено">
                  <p>По запросу «{chatQuery.trim()}» нет совпадений ни в названиях, ни в тексте диалогов.</p>
                </EmptyState>
              ) : searchResults.map((c) => (
                <div key={c.id} style={{ display: 'flex', alignItems: 'center' }}>
                  <button className={`chat-list-item${c.id === chatId ? ' active' : ''}`} onClick={() => { selectChat(c.id); setChatQuery('') }} style={{ textAlign: 'left' }}>
                    <span style={{ display: 'block' }}>{c.title || 'Чат без названия'}</span>
                    {c.matches[0] && (
                      <span className="muted small" style={{ display: 'block', whiteSpace: 'normal' }}>{c.matches[0].snippet}</span>
                    )}
                    <span className="muted small">Совпадений: {c.match_count}</span>
                  </button>
                  <button className={`icon-btn${c.pinned ? ' active' : ''}`} title={c.pinned ? 'Открепить чат' : 'Закрепить чат'} aria-label={c.pinned ? 'Открепить чат' : 'Закрепить чат'} onClick={() => togglePin(c)}><Pin size={15} aria-hidden="true" /></button>
                  <button className="icon-btn" title="Удалить чат" aria-label="Удалить чат" onClick={() => setConfirmDelete(c)}><X size={15} aria-hidden="true" /></button>
                </div>
              ))
            ) : chats.length === 0 ? (
              <EmptyState icon={MessageSquare} title="Чатов пока нет">
                <p>Нажмите «Новый чат».</p>
              </EmptyState>
            ) : chats.filter((c) => !chatQuery || (c.title || '').toLowerCase().includes(chatQuery.toLowerCase())).length === 0 ? (
              <EmptyState icon={MessageSquare} title="Ничего не найдено">
                <p>По запросу «{chatQuery}» ничего нет.</p>
              </EmptyState>
            ) : chats.filter((c) => !chatQuery || (c.title || '').toLowerCase().includes(chatQuery.toLowerCase())).map((c) => (
              <div key={c.id} style={{ display: 'flex', alignItems: 'center' }}>
                <button className={`chat-list-item${c.id === chatId ? ' active' : ''}`} onClick={() => selectChat(c.id)}>
                  {c.title || 'Чат без названия'}
                </button>
                <button className={`icon-btn${c.pinned ? ' active' : ''}`} title={c.pinned ? 'Открепить чат' : 'Закрепить чат'} aria-label={c.pinned ? 'Открепить чат' : 'Закрепить чат'} onClick={() => togglePin(c)}><Pin size={15} aria-hidden="true" /></button>
                <button className="icon-btn" title="Удалить чат" aria-label="Удалить чат" onClick={() => setConfirmDelete(c)}><X size={15} aria-hidden="true" /></button>
              </div>
            ))}
          </div>
        </div>

        <div className="chat-main">
          <div className="chat-messages">
            {hasMore && (
              <div style={{ textAlign: 'center', marginBottom: '0.5rem' }}>
                <button className="btn btn-ghost btn-sm" onClick={loadOlder} disabled={loadingOlder}>
                  <ChevronUp size={15} aria-hidden="true" /> {loadingOlder ? 'Загрузка…' : 'Показать более ранние сообщения'}
                </button>
              </div>
            )}
            {messages.length === 0 && (
              <div className="empty">
                <p><strong>{isLawyer ? 'Задайте вопрос юристу' : 'Задайте вопрос'}</strong></p>
                <p>Например: «Могут ли меня уволить во время отпуска?» или «Как вернуть деньги за некачественный товар?»</p>
                <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap', justifyContent: 'center' }}>
                  <button className="chip" onClick={() => setInput('Могут ли меня уволить во время отпуска?')}>Увольнение в отпуске</button>
                  <button className="chip" onClick={() => setInput('Как вернуть товар, если он не подошёл по размеру?')}>Возврат товара</button>
                  <button className="chip" onClick={() => setInput('Работодатель задерживает зарплату. Что делать?')}>Задержка зарплаты</button>
                </div>
              </div>
            )}
            {messages.map((m) => (
              <div key={m.id}>
                <ChatMessageView msg={m} chatId={chatId || ''} onAsk={(t) => send(t)} />
                {m.role === 'assistant' && m.content && (
                  <button className="btn btn-ghost btn-sm" style={{ marginTop: '0.25rem' }} onClick={() => retry(m.id)} disabled={streaming}><RotateCcw size={14} aria-hidden="true" /> Повторить ответ</button>
                )}
              </div>
            ))}
            {streaming && <p className="typing">Печатает…</p>}
            <div ref={bottomRef} />
          </div>
          <div className="chat-input-bar">
            {isLawyer && (
              <div className="chat-toolbar">
                <span><label>Глубина: </label>
                  <span className="toggle-group">
                    <button className={depth === 'fast' ? 'active' : ''} onClick={() => setDepth('fast')}>Быстрый</button>
                    <button className={depth === 'deep' ? 'active' : ''} onClick={() => setDepth('deep')}>Глубокий</button>
                  </span></span>
                <span><label>Регион: </label>
                  <input className="input" style={{ width: '160px', padding: '0.4rem 0.6rem' }} placeholder="Например, Москва" value={region} onChange={(e) => setRegion(e.target.value)} /></span>
              </div>
            )}
            {pending.length > 0 && (
              <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap', marginBottom: '0.5rem' }} aria-label="Прикреплённые файлы">
                {pending.map((a) => (
                  <span key={a.id} className="chip" style={{ display: 'inline-flex', alignItems: 'center', gap: '0.25rem' }}>
                    <Paperclip size={13} aria-hidden="true" /> {a.filename}
                    <button className="icon-btn" style={{ padding: 0, minWidth: 'auto' }} title="Убрать файл" aria-label={`Убрать файл ${a.filename}`} onClick={() => removePending(a)}><X size={13} aria-hidden="true" /></button>
                  </span>
                ))}
              </div>
            )}
            <div className="chat-input-row">
              <input
                ref={fileInputRef}
                type="file"
                multiple
                accept=".pdf,.docx,.txt"
                style={{ display: 'none' }}
                aria-hidden="true"
                tabIndex={-1}
                onChange={(e) => onFiles(e.target.files)}
              />
              <button className="icon-btn" title={pending.length >= 5 ? 'Не больше 5 файлов в одном сообщении' : 'Прикрепить файл (PDF, DOCX, TXT)'} aria-label="Прикрепить файл" onClick={onPickFiles} disabled={uploading || pending.length >= 5} aria-disabled={uploading || pending.length >= 5}><Paperclip size={17} aria-hidden="true" /></button>
              <textarea
                className="textarea" rows={2} placeholder="Напишите вопрос… (Enter — отправить, Shift+Enter — новая строка)"
                value={input}
                onChange={(e) => setInput(e.target.value)}
                onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send() } }}
              />
              {streaming ? (
                <button className="btn btn-danger" onClick={() => abortRef.current?.abort()}><Square size={14} aria-hidden="true" /> Стоп</button>
              ) : (
                <button className="btn" onClick={() => send()} disabled={!input.trim()}><Send size={15} aria-hidden="true" /> Отправить</button>
              )}
            </div>
            <p className="small muted" style={{ margin: '0.5rem 0 0' }}>
              {isLawyer ? 'Ответ формируется по базе норм и судебной практики с указанием источников.' : 'Короткий ответ на общий юридический вопрос.'}
              {' '}<button className="btn btn-ghost btn-sm" onClick={() => nav('/app/contracts')}>Составить документ</button>
            </p>
          </div>
        </div>

        {isLawyer && <SourcesPanel sources={sources.length ? sources : (lastAssistant?.sources || [])} />}
      </div>

      {confirmDelete && (
        <Modal title="Удалить чат?" onClose={() => setConfirmDelete(null)}>
          <p>Чат «{confirmDelete.title || 'без названия'}» будет удалён без возможности восстановления.</p>
          <div style={{ display: 'flex', gap: '0.5rem', justifyContent: 'flex-end' }}>
            <button className="btn btn-ghost" onClick={() => setConfirmDelete(null)}>Отмена</button>
            <button className="btn btn-danger" onClick={() => deleteChat(confirmDelete)}>Удалить</button>
          </div>
        </Modal>
      )}
    </div>
  )
}
