import { useEffect, useState } from 'react'
import { CalendarClock } from 'lucide-react'
import { api, backendDownMessage, ApiError } from '../api'
import type { DeadlineKind, DeadlineResult } from '../api'
import { plural, localIsoDate } from '../plural'
import { usePageReveal } from '../motion'

function fmtDate(iso: string): string {
  const d = new Date(`${iso}T00:00:00`)
  return d.toLocaleDateString('ru-RU', { day: 'numeric', month: 'long', year: 'numeric' })
}

function fmtWeekday(iso: string): string {
  const d = new Date(`${iso}T00:00:00`)
  return d.toLocaleDateString('ru-RU', { weekday: 'long' })
}

function unitLabel(kind: DeadlineKind): string {
  if (kind.unit === 'days') return `${kind.value} ${plural(kind.value, ['день', 'дня', 'дней'])}`
  if (kind.unit === 'months') return `${kind.value} ${plural(kind.value, ['месяц', 'месяца', 'месяцев'])}`
  return `${kind.value} ${plural(kind.value, ['год', 'года', 'лет'])}`
}

export default function Deadlines() {
  const pageRef = usePageReveal<HTMLDivElement>()
  const [kinds, setKinds] = useState<DeadlineKind[]>([])
  const [kindId, setKindId] = useState('')
  const [eventDate, setEventDate] = useState(() => localIsoDate())
  const [result, setResult] = useState<DeadlineResult | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  // Retryable list load: if listDeadlines() fails the kind select was
  // empty, the button disabled, and there was no way out but reload.
  const [loadFailed, setLoadFailed] = useState(false)

  const loadKinds = () => {
    setLoading(true); setLoadFailed(false); setError('')
    api.listDeadlines()
      .then((list) => { setKinds(list); if (list.length) setKindId(list[0].id) })
      .catch(() => { setLoadFailed(true); setError(backendDownMessage()) })
      .finally(() => setLoading(false))
  }

  useEffect(loadKinds, [])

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
    <div ref={pageRef}>
      <div className="page-head" data-reveal>
        <h1>Калькулятор процессуальных сроков</h1>
        <p className="muted">Введите дату события и вид срока. Сервис посчитает последний день для действия и укажет норму закона.</p>
      </div>
      {error && <div className="alert alert-error">{error}</div>}
      {loading ? (
        <div className="card"><p className="muted">Загрузка видов сроков…</p></div>
      ) : loadFailed ? (
        <div className="card empty">
          <p><strong>Не удалось загрузить виды сроков</strong></p>
          <p>Проверьте, что backend запущен, и попробуйте ещё раз.</p>
          <button className="btn btn-outline btn-sm" onClick={loadKinds}>Повторить загрузку</button>
        </div>
      ) : (
        <div className="card" data-reveal style={{ marginBottom: '1.5rem' }}>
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
        <div className="card result-card" data-reveal>
          <div className="result-head">
            <CalendarClock size={24} aria-hidden="true" />
            <div>
              <div className="result-figure">Последний день: {fmtDate(result.deadline)}</div>
              <p className="muted" style={{ marginBottom: 0 }}>{fmtWeekday(result.deadline)} · {result.title} · {result.article}</p>
            </div>
          </div>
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
