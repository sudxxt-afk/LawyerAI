import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api, streamChatMessage, backendDownMessage, ApiError, type Chat, type ChatMessage, type Source } from '../api'
import { ChatMessageView, SourcesPanel } from '../components/chat'
import { Modal } from '../components/ui'

type Props = { mode: 'lawyer' | 'general' }

export default function ChatPage({ mode }: Props) {
  const nav = useNavigate()
  const [chats, setChats] = useState<Chat[]>([])
  const [chatId, setChatId] = useState<string | null>(null)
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
  const [confirmDelete, setConfirmDelete] = useState<Chat | null>(null)
  const abortRef = useRef<AbortController | null>(null)
  const bottomRef = useRef<HTMLDivElement | null>(null)
  const isLawyer = mode === 'lawyer'

  const loadChats = async () => {
    try {
      const list = await api.listChats(mode)
      setChats(list)
      if (list.length > 0 && !chatId) { setChatId(list[0].id) }
    } catch (err) {
      setError(err instanceof ApiError && err.status === 0 ? backendDownMessage() : 'Не удалось загрузить список чатов.')
    } finally { setLoading(false) }
  }
  useEffect(() => { loadChats() }, [mode])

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

  useEffect(() => {
    if (!chatId) { setMessages([]); setSources([]); setHasMore(false); setNextBeforeId(null); return }
    api.listMessages(chatId)
      .then((page) => { setMessages(page.messages); setSources(page.messages.flatMap((x) => x.sources || [])); setHasMore(page.has_more); setNextBeforeId(page.next_before_id) })
      .catch(() => setMessages([]))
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
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages])

  const newChat = async () => {
    try {
      const c = await api.createChat(mode)
      setChats((prev) => [c, ...prev]); setChatId(c.id); setMessages([]); setSources([]); setHasMore(false); setNextBeforeId(null)
    } catch {
      // Backend недоступен — локальный черновик чата
      const id = `local-${Date.now()}`
      setChats((prev) => [{ id, title: 'Новый чат', mode }, ...prev])
      setChatId(id); setMessages([]); setSources([]); setHasMore(false); setNextBeforeId(null)
      setError(backendDownMessage())
    }
  }

  const send = async () => {
    const text = input.trim()
    if (!text || streaming) return
    setError('')
    let id = chatId
    if (!id) {
      try { const c = await api.createChat(mode, text.slice(0, 60)); id = c.id; setChats((p) => [c, ...p]); setChatId(id) }
      catch { setError(backendDownMessage()); return }
    }
    const userMsg: ChatMessage = { id: `u-${Date.now()}`, role: 'user', content: text }
    setMessages((prev) => [...prev, userMsg])
    setInput(''); setStreaming(true)
    const assistantId = `a-${Date.now()}`
    setMessages((prev) => [...prev, { id: assistantId, role: 'assistant', content: '' }])
    const ctrl = new AbortController()
    abortRef.current = ctrl
    try {
      const final = await streamChatMessage(id, text, { depth, region }, (delta) => {
        setMessages((prev) => prev.map((m) => (m.id === assistantId ? { ...m, content: m.content + delta } : m)))
      }, (s) => setSources(s), ctrl.signal)
      setMessages((prev) => prev.map((m) => (m.id === assistantId ? { ...m, ...final, id: assistantId } : m)))
      if (final.sources) setSources(final.sources)
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : 'Ответ не получен. Попробуйте ещё раз.'
      setMessages((prev) => prev.map((m) => (m.id === assistantId ? { ...m, content: m.content || msg } : m)))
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
    if (chatId === c.id) { setChatId(null); setMessages([]) }
    setConfirmDelete(null)
  }

  const togglePin = async (c: Chat) => {
    try {
      const updated = await api.pinChat(c.id)
      setChats((prev) => prev.map((x) => (x.id === c.id ? { ...x, pinned: (updated as Chat).pinned } : x)))
    } catch { setError('Не удалось закрепить чат. Попробуйте ещё раз.') }
  }

  const lastAssistant = [...messages].reverse().find((m) => m.role === 'assistant')

  return (
    <div>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '1rem', flexWrap: 'wrap', gap: '0.5rem' }}>
        <h1 style={{ margin: 0 }}>{isLawyer ? 'Чат с юристом' : 'Обычный чат'}</h1>
        <button className="btn btn-sm" onClick={newChat}>+ Новый чат</button>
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
            ) : chats.length === 0 ? (
              <div className="empty">Чатов пока нет.<br />Нажмите «Новый чат».</div>
            ) : chats.filter((c) => !chatQuery || (c.title || '').toLowerCase().includes(chatQuery.toLowerCase())).length === 0 ? (
              <div className="empty">По запросу «{chatQuery}» ничего не найдено.</div>
            ) : chats.filter((c) => !chatQuery || (c.title || '').toLowerCase().includes(chatQuery.toLowerCase())).map((c) => (
              <div key={c.id} style={{ display: 'flex', alignItems: 'center' }}>
                <button className={`chat-list-item${c.id === chatId ? ' active' : ''}`} onClick={() => setChatId(c.id)}>
                  {c.pinned ? '📌 ' : ''}{c.title || 'Чат без названия'}
                </button>
                <button className="btn btn-ghost btn-sm" title={c.pinned ? 'Открепить чат' : 'Закрепить чат'} onClick={() => togglePin(c)}>{c.pinned ? '📌' : '📍'}</button>
                <button className="btn btn-ghost btn-sm" title="Удалить чат" onClick={() => setConfirmDelete(c)}>✕</button>
              </div>
            ))}
          </div>
        </div>

        <div className="chat-main">
          <div className="chat-messages">
            {hasMore && (
              <div style={{ textAlign: 'center', marginBottom: '0.5rem' }}>
                <button className="btn btn-ghost btn-sm" onClick={loadOlder} disabled={loadingOlder}>
                  {loadingOlder ? 'Загрузка…' : '↑ Показать более ранние сообщения'}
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
                <ChatMessageView msg={m} chatId={chatId || ''} />
                {m.role === 'assistant' && m.content && (
                  <button className="btn btn-ghost btn-sm" style={{ marginTop: '0.25rem' }} onClick={() => retry(m.id)} disabled={streaming}>↻ Повторить ответ</button>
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
            <div className="chat-input-row">
              <button className="btn btn-ghost btn-sm" title="Прикрепление файлов скоро появится" disabled aria-disabled="true">📎</button>
              <textarea
                className="textarea" rows={2} placeholder="Напишите вопрос… (Enter — отправить, Shift+Enter — новая строка)"
                value={input}
                onChange={(e) => setInput(e.target.value)}
                onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send() } }}
              />
              {streaming ? (
                <button className="btn btn-danger" onClick={() => abortRef.current?.abort()}>Стоп</button>
              ) : (
                <button className="btn" onClick={send} disabled={!input.trim()}>Отправить</button>
              )}
            </div>
            <p className="small muted" style={{ margin: '0.5rem 0 0' }}>
              {isLawyer ? 'Ответ формируется по базе норм и судебной практики с указанием источников.' : 'Короткий ответ на общий юридический вопрос.'}
              {' '}<button className="btn btn-ghost btn-sm" onClick={() => nav('/app/contracts')}>Составить документ →</button>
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
