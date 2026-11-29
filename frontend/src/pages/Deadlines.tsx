import { useEffect, useState } from 'react'
import { api, backendDownMessage, ApiError } from '../api'
import type { DeadlineKind, DeadlineResult } from '../api'

function fmtDate(iso: string): string {
  const d = new Date(`${iso}T00:00:00`)
  return d.toLocaleDateString('ru-RU', { day: 'numeric', month: 'long', year: 'numeric' })
}

function fmtWeekday(iso: string): string {
  const d = new Date(`${iso}T00:00:00`)
  return d.toLocaleDateString('ru-RU', { weekday: 'long' })
}

function unitLabel(kind: DeadlineKind): string {
  if (kind.unit === 'days') return `${kind.value} ${kind.value === 1 ? 'день' : kind.value < 5 ? 'дня' : 'дней'}`
  if (kind.unit === 'months') return `${kind.value} ${kind.value === 1 ? 'месяц' : kind.value < 5 ? 'месяца' : 'месяцев'}`
  return `${kind.value} ${kind.value === 1 ? 'год' : kind.value < 5 ? 'года' : 'лет'}`
}

export default function Deadlines() {
  const [kinds, setKinds] = useState<DeadlineKind[]>([])
  const [kindId, setKindId] = useState('')
  const [eventDate, setEventDate] = useState(() => new Date().toISOString().slice(0, 10))
  const [result, setResult] = useState<DeadlineResult | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    api.listDeadlines()
      .then((list) => { setKinds(list); if (list.length) setKindId(list[0].id) })
      .catch(() => setError(backendDownMessage()))
      .finally(() => setLoading(false))
  }, [])

  const selected = kinds.find((k) => k.id === kindId)

  const submit = async () => {
    if (!kindId || !eventDate) { setError('Выберите вид срока и дату события.'); return }
    setBusy(true); setError(''); setResult(null)
    try {
      setResult(await api.calculateDeadline(kindId, eventDate))
    } catch (err) {
      setError(err instanceof ApiError ? err.message : backendDownMessage())
    } finally { setBusy(false) }
  }

  return (
    <div>
      <h1>Калькулятор процессуальных сроков</h1>
      <p className="muted">Введите дату события и вид срока — сервис посчитает точный последний день для действия и укажет норму закона. Пропущенный срок — самая частая фатальная ошибка в суде.</p>
      {error && <div className="alert alert-error">{error}</div>}
      {loading ? (
        <div className="card"><p className="muted">Загрузка видов сроков…</p></div>
      ) : (
        <div className="card" style={{ marginBottom: '1.5rem' }}>
          <div className="field">
            <label htmlFor="deadline-kind">Вид срока</label>
            <select id="deadline-kind" value={kindId} onChange={(e) => setKindId(e.target.value)}>
              {kinds.map((k) => (
                <option key={k.id} value={k.id}>{k.title} — {unitLabel(k)} ({k.article})</option>
              ))}
            </select>
            {selected && <div className="hint">{selected.description}</div>}
          </div>
          <div className="field">
            <label htmlFor="deadline-date">Дата события</label>
            <input id="deadline-date" type="date" value={eventDate} onChange={(e) => setEventDate(e.target.value)} />
            {selected && <div className="hint">{selected.note}</div>}
          </div>
          <button className="btn" onClick={submit} disabled={busy || !kindId || !eventDate}>
            {busy ? 'Считаем…' : 'Рассчитать срок'}
          </button>
        </div>
      )}

      {result && (
        <div className="card">
          <h2 style={{ marginTop: 0 }}>Последний день: {fmtDate(result.deadline)}</h2>
          <p className="muted">{fmtWeekday(result.deadline)} · {result.title} · {result.article}</p>
          <p>Дата события: {fmtDate(result.event_date)}</p>
          {result.shifted ? (
            <div className="alert" role="status">
              <strong>Срок перенесён.</strong> По расчёту последний день выпадал на {fmtDate(result.raw_deadline)}, но {result.shift_reason}
            </div>
          ) : (
            <p className="muted">Переноса нет: {fmtDate(result.raw_deadline)} — рабочий день.</p>
          )}
          {result.note && <p className="small muted">{result.note}</p>}
          <p className="small muted">Расчёт носит информационный характер: сверяйте срок с текстом закона и материалами дела. Официальные нерабочие праздничные дни учтены по производственному календарю на 2026–2027 годы.</p>
        </div>
      )}
    </div>
  )
}
