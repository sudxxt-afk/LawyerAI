import { useState } from 'react'
import { api, type ChatMessage as Msg, type Source } from '../api'

export function ChatMessageView({ msg, chatId, onRated }: { msg: Msg; chatId: string; onRated?: () => void }) {
  const [copied, setCopied] = useState(false)
  const [rating, setRating] = useState<number | null>(msg.rating ?? null)
  const copy = async () => {
    try { await navigator.clipboard.writeText(msg.content) } catch { /* clipboard недоступен */ }
    setCopied(true)
    setTimeout(() => setCopied(false), 2000)
  }
  const rate = async (v: number) => {
    setRating(v)
    try { await api.rateMessage(chatId, msg.id, v); onRated?.() } catch { /* рейтинг сохранится при следующем заходе */ }
  }
  return (
    <div className={`msg ${msg.role}`}>
      {msg.content}
      {msg.role === 'assistant' && (
        <div className="msg-meta">
          <button onClick={copy}>{copied ? 'Скопировано' : 'Копировать'}</button>
          <span>Оценка:</span>
          <button onClick={() => rate(1)} aria-label="Полезно" style={{ color: rating === 1 ? 'var(--accent)' : undefined }}>👍</button>
          <button onClick={() => rate(-1)} aria-label="Не полезно" style={{ color: rating === -1 ? 'var(--accent)' : undefined }}>👎</button>
          {msg.model && <span>Модель: {msg.model}</span>}
          {msg.tokens ? <span>{msg.tokens} токенов</span> : null}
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
            <div className="src-act">{s.act}</div>
            <div>Статья {s.article}{s.part ? `, часть ${s.part}` : ''}</div>
            {s.edition_date && <div className="muted small">Редакция: {s.edition_date}</div>}
            {s.title && <div className="small">{s.title}</div>}
            {s.url && <a href={s.url} target="_blank" rel="noreferrer">{s.url}</a>}
          </div>
        ))
      )}
      <h3 style={{ marginTop: '1.5rem' }}>Проверенные источники</h3>
      <p className="small muted">Ответы строятся только по официальным ресурсам: pravo.gov.ru, vsrf.ru, ksrf.ru, sudact.ru, kad.arbitr.ru.</p>
    </aside>
  )
}

export function ContractPreview({ title, fields, answers, clauses }: {
  title: string
  fields: { key: string; label: string }[]
  answers: Record<string, string>
  clauses: { id: string; title: string; text: string }[]
}) {
  const val = (key: string) => answers[key]?.trim() || '________________'
  const today = new Date().toLocaleDateString('ru-RU', { day: 'numeric', month: 'long', year: 'numeric' })
  return (
    <div className="a4">
      <h2>{title}</h2>
      <p>г. <span className="doc-field">{val('city')}</span>, <span className="doc-field">{answers.date || today}</span></p>
      <p><span className="doc-field">{val('party_a')}</span>, именуемое в дальнейшем «Сторона 1», с одной стороны, и <span className="doc-field">{val('party_b')}</span>, именуемое в дальнейшем «Сторона 2», с другой стороны, заключили настоящий договор о нижеследующем:</p>
      {clauses.map((c) => (
        <div key={c.id}>
          <h3>{c.title}</h3>
          <p>{c.text}</p>
        </div>
      ))}
      {answers.amount && <p>Сумма договора: <span className="doc-field">{answers.amount} ₽</span>.</p>}
      <h3>Реквизиты и подписи сторон</h3>
      <p>Сторона 1: <span className="doc-field">{val('party_a')}</span> &nbsp;&nbsp; _____________ / подпись /</p>
      <p>Сторона 2: <span className="doc-field">{val('party_b')}</span> &nbsp;&nbsp; _____________ / подпись /</p>
      <p className="small muted" style={{ marginTop: '2rem' }}>Поля, выделенные цветом, заполняются из анкеты слева. Документ формируется в DOCX и PDF.</p>
    </div>
  )
}
