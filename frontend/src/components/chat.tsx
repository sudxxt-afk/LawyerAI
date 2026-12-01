import { useState } from 'react'
import { Check, Copy, Paperclip, ThumbsDown, ThumbsUp } from 'lucide-react'
import { api, type ChatMessage as Msg, type Source } from '../api'
import { formatRuDate, sumToWords } from '../num2words'

export function ChatMessageView({ msg, chatId, onRated, onAsk }: { msg: Msg; chatId: string; onRated?: () => void; onAsk?: (text: string) => void }) {
  const [copied, setCopied] = useState(false)
  const [rating, setRating] = useState<number | null>(msg.rating ?? null)
  const [dlError, setDlError] = useState('')
  const download = async (att: { id: number; filename: string; size_bytes: number }) => {
    setDlError('')
    try { await api.downloadAttachment(chatId, att) }
    catch { setDlError('Не удалось скачать файл.') }
  }
  const copy = async () => {
    try { await navigator.clipboard.writeText(msg.content) } catch { /* clipboard недоступен */ }
    setCopied(true)
    setTimeout(() => setCopied(false), 2000)
  }
  const rate = async (v: number) => {
    const prev = rating
    setRating(v)
    try { await api.rateMessage(chatId, msg.id, v); onRated?.() }
    catch {
      // Optimistic rating reverts on failure: before, the thumbs stayed
      // lit and the comment claimed the rating "will be saved next
      // visit" — false, a failed rate call is never retried.
      setRating(prev)
    }
  }
  return (
    <div className={`msg ${msg.role}`}>
      {msg.attachments && msg.attachments.length > 0 && (
        <div style={{ display: 'flex', gap: '0.4rem', flexWrap: 'wrap', marginBottom: '0.4rem' }}>
          {msg.attachments.map((a) => (
            <button key={a.id} className="chip" title="Скачать файл" onClick={() => download(a)}>
              <Paperclip size={13} aria-hidden="true" /> {a.filename}
            </button>
          ))}
        </div>
      )}
      {dlError && <p className="small" style={{ color: 'var(--danger, #b91c1c)' }}>{dlError}</p>}
      {msg.content}
      {msg.role === 'assistant' && (
        <div className="msg-meta">
          <button onClick={copy}>{copied ? <><Check size={13} aria-hidden="true" /> Скопировано</> : <><Copy size={13} aria-hidden="true" /> Копировать</>}</button>
          <span>Оценка:</span>
          <button onClick={() => rate(1)} aria-label="Полезно" style={{ color: rating === 1 ? 'var(--accent)' : undefined }}><ThumbsUp size={14} aria-hidden="true" /></button>
          <button onClick={() => rate(-1)} aria-label="Не полезно" style={{ color: rating === -1 ? 'var(--accent)' : undefined }}><ThumbsDown size={14} aria-hidden="true" /></button>
          {msg.model && <span>Модель: {msg.model === 'demo' ? 'Демо-режим' : msg.model}</span>}
          {msg.model !== 'demo' && msg.tokens ? <span>{msg.tokens} токенов</span> : null}
          {msg.web_search && (
            <span>
              Поиск в интернете: {msg.web_search.used
                ? `использован (${msg.web_search.provider}, источников: ${msg.web_search.results_count}${msg.web_search.cached ? ', из кэша' : ''})`
                : `недоступен${msg.web_search.reason ? ` — ${msg.web_search.reason}` : ''}`}
            </span>
          )}
        </div>
      )}
      {msg.role === 'assistant' && msg.suggestions && msg.suggestions.length > 0 && onAsk && (
        <div style={{ display: 'flex', gap: '0.4rem', flexWrap: 'wrap', marginTop: '0.5rem' }}>
          {msg.suggestions.map((s) => (
            <button key={s} className="chip" title="Задать этот вопрос" onClick={() => onAsk(s)}>{s}</button>
          ))}
        </div>
      )}
    </div>
  )
}

export function SourcesPanel({ sources }: { sources: Source[] }) {
  return (
    <aside className="sources-panel">
      <h3>Источники</h3>
      {sources.length === 0 ? (
        <p className="small muted">Источники появятся здесь после ответа юриста: акт, статья, дата редакции и ссылка на официальный ресурс.</p>
      ) : (
        sources.map((s, i) => (
          <div key={i} className="source-card">
            {s.act ? (
              <>
                <div className="src-act">{s.act}</div>
                <div>Статья {s.article}{s.part ? `, часть ${s.part}` : ''}</div>
              </>
            ) : (
              <div className="src-act">{s.title || s.source || s.url}</div>
            )}
            {s.edition_date && <div className="muted small">Редакция: {s.edition_date}</div>}
            {s.snippet && <div className="small">{s.snippet.slice(0, 300)}</div>}
            {s.aggregator && <div className="small muted">Агрегатор — сверьте норму с официальным источником.</div>}
            {s.title && s.act && <div className="small">{s.title}</div>}
            {s.url && (/^https?:\/\//i.test(s.url) ? (
              <a href={s.url} target="_blank" rel="noreferrer">{s.url}</a>
            ) : (
              // Server/search-provided URL, not http(s): never render it
              // as a clickable href (javascript:/data: would execute).
              <span className="small muted">{s.url}</span>
            ))}
          </div>
        ))
      )}
      <h3 style={{ marginTop: '1.5rem' }}>Проверенные источники</h3>
      <p className="small muted">Ответы строятся только по официальным ресурсам: pravo.gov.ru, vsrf.ru, ksrf.ru, sudact.ru, kad.arbitr.ru.</p>
    </aside>
  )
}

export function ContractPreview({ title, fields, answers, clauses, kind, slug }: {
  title: string
  fields: { key: string; label: string }[]
  answers: Record<string, string>
  clauses: { id: string; title: string; text: string }[]
  kind?: string
  slug?: string
}) {
  const BLANK = '________________'
  // Document kind from slug/title/category: the preamble of a contract
  // ("заключили настоящий договор") is wrong for statements, claims,
  // lawsuits, powers of attorney and receipts.
  const hay = `${slug || ''} ${title} ${kind || ''}`.toLowerCase()
  const docKind = /zayavlenie|заявлен/.test(hay) ? 'statement'
    : /pretenziya|претенз/.test(hay) ? 'claim'
    : /lawsuit|isk|\bиск/.test(hay) ? 'lawsuit'
    : /doverennost|доверенн/.test(hay) ? 'power'
    : /raspiska|расписк/.test(hay) ? 'receipt'
    : /zhaloba|жалоб/.test(hay) ? 'complaint'
    : 'contract'
  const isContract = docKind === 'contract'
  const hasAmount = fields.some((f) => f.key === 'amount')
  const detailsFields = fields.filter((f) => f.key.endsWith('_details'))
  // Поле может называться по-разному в разных версиях шаблонов
  // (city/doc_city, party_a/principal_name и т.д.) — берём первое заполненное.
  const fieldVal = (...keys: string[]) => {
    for (const k of keys) {
      const v = answers[k]?.trim()
      if (v) return v
    }
    return BLANK
  }
  // Значение плейсхолдера {key}: заполненное значение; для производных
  // {amount_words} — сумма прописью (как backend sum_to_words), иначе null.
  const resolvePlaceholder = (key: string): string | null => {
    const v = answers[key]?.trim()
    if (v) return v
    if (key.endsWith('_words')) {
      const base = answers[key.slice(0, -'_words'.length)]?.trim()
      if (base) return sumToWords(base) ?? base
    }
    return null
  }
  // Подстановка {var} в тексте: заполненные — значением, пустые — подчёркнутым полем.
  // Сырые плейсхолдеры вида {name} пользователю не показываются никогда.
  const renderText = (text: string) => {
    const parts = text.split(/\{([a-zA-Z0-9_]+)\}/g)
    return parts.map((part, i) => {
      if (i % 2 === 1) {
        const v = resolvePlaceholder(part)
        return <span key={i} className="doc-field">{v ?? BLANK}</span>
      }
      return <span key={i}>{part}</span>
    })
  }
  const today = new Date().toLocaleDateString('ru-RU', { day: 'numeric', month: 'long', year: 'numeric' })
  const docDateRaw = (answers.date || answers.doc_date || '').trim()
  const docDate = docDateRaw ? formatRuDate(docDateRaw) : today
  return (
    <div className="a4">
      <h2>{renderText(title)}</h2>
      <p>г. <span className="doc-field">{fieldVal('city', 'doc_city')}</span>, <span className="doc-field">{docDate}</span></p>
      {isContract ? (
        <p><span className="doc-field">{fieldVal('party_a', 'principal_name')}</span>, именуемое в дальнейшем «Сторона 1», с одной стороны, и <span className="doc-field">{fieldVal('party_b', 'agent_name')}</span>, именуемое в дальнейшем «Сторона 2», с другой стороны, заключили настоящий договор о нижеследующем:</p>
      ) : (
        <p>Заявитель: <span className="doc-field">{fieldVal('party_a', 'principal_name', 'applicant_name', 'seller_name', 'buyer_name')}</span></p>
      )}
      {clauses.map((c) => (
        <div key={c.id}>
          <h3>{c.title}</h3>
          <p>{renderText(c.text)}</p>
        </div>
      ))}
      {hasAmount && answers.amount && <p>Сумма договора: <span className="doc-field">{answers.amount} ₽</span>.</p>}
      <h3>Реквизиты и подписи сторон</h3>
      {isContract ? (
        <>
          <p>Сторона 1: <span className="doc-field">{fieldVal('party_a', 'principal_name')}</span> &nbsp;&nbsp; _____________ / подпись /</p>
          <p>Сторона 2: <span className="doc-field">{fieldVal('party_b', 'agent_name')}</span> &nbsp;&nbsp; _____________ / подпись /</p>
        </>
      ) : (
        <p>Подпись: &nbsp;&nbsp; _____________ / подпись /</p>
      )}
      {detailsFields.map((f) => {
        const v = answers[f.key]?.trim()
        if (!v) return null
        return <p key={f.key}>{f.label}: <span className="doc-field">{v}</span></p>
      })}
      <p className="small muted" style={{ marginTop: '2rem' }}>Поля, выделенные цветом, заполняются из анкеты слева. Документ формируется в DOCX и PDF.</p>
    </div>
  )
}
