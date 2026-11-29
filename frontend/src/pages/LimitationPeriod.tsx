import { useEffect, useState } from 'react'
import { Hourglass } from 'lucide-react'
import { api, backendDownMessage, ApiError } from '../api'
import type { LimitationEvent, LimitationInfo, LimitationResult } from '../api'
import { plural, localIsoDate } from '../plural'
import { usePageReveal } from '../motion'

function fmtDate(iso: string): string {
  const [y, m, d] = iso.split('-')
  return `${d}.${m}.${y}`
}

function daysAgoIso(days: number): string {
  const d = new Date()
  d.setDate(d.getDate() - days)
  return localIsoDate(d)
}

function todayIso(): string {
  return localIsoDate()
}

type EventDraft = {
  key: number
  type: 'interruption' | 'suspension' | 'court'
  kind: string
  date: string
  start: string
  end: string
  description: string
}

let nextKey = 1

export default function LimitationPeriod() {
  const pageRef = usePageReveal<HTMLDivElement>()
  const [info, setInfo] = useState<LimitationInfo | null>(null)
  const [startDate, setStartDate] = useState(daysAgoIso(365))
  const [violationDate, setViolationDate] = useState('')
  const [events, setEvents] = useState<EventDraft[]>([])
  const [result, setResult] = useState<LimitationResult | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    api.getLimitationPeriodInfo()
      .then(setInfo)
      .catch(() => setError(backendDownMessage()))
      .finally(() => setLoading(false))
  }, [])

  const addEvent = (type: EventDraft['type']) => {
    setEvents((prev) => [...prev, {
      key: nextKey++, type, kind: 'mediation',
      date: todayIso(), start: todayIso(), end: todayIso(), description: '',
    }])
    setResult(null)
  }

  const patchEvent = (key: number, patch: Partial<EventDraft>) => {
    setEvents((prev) => prev.map((e) => (e.key === key ? { ...e, ...patch } : e)))
    setResult(null)
  }

  const removeEvent = (key: number) => {
    setEvents((prev) => prev.filter((e) => e.key !== key))
    setResult(null)
  }

  const submit = async () => {
    if (!startDate) {
      setError('Укажите дату, когда вы узнали о нарушении своего права.')
      return
    }
    if (violationDate && violationDate > startDate) {
      setError('Дата нарушения права не может быть позже даты, когда вы о нём узнали.')
      return
    }
    const apiEvents: LimitationEvent[] = []
    for (const e of events) {
      if (e.type === 'interruption') {
        if (!e.date) { setError('У перерыва укажите дату признания долга.'); return }
        apiEvents.push({ type: e.type, date: e.date, ...(e.description ? { description: e.description } : {}) })
      } else {
        if (!e.start || !e.end) { setError('У паузы и обращения в суд укажите начало и конец интервала.'); return }
        if (e.end < e.start) { setError('Конец интервала не может быть раньше его начала.'); return }
        apiEvents.push({
          type: e.type,
          ...(e.type === 'suspension' ? { kind: e.kind } : {}),
          start: e.start, end: e.end,
          ...(e.description ? { description: e.description } : {}),
        })
      }
    }
    setBusy(true); setError(''); setResult(null)
    try {
      setResult(await api.calculateLimitationPeriod(
        startDate, violationDate || undefined, apiEvents))
    } catch (err) {
      setError(err instanceof ApiError ? err.message : backendDownMessage())
    } finally { setBusy(false) }
  }

  const suspensionKinds = info?.event_types.find((t) => t.id === 'suspension')?.kinds ?? []

  return (
    <div ref={pageRef}>
      <div className="page-head" data-reveal>
        <h1>Срок исковой давности</h1>
        <p className="muted">Последний день для подачи иска по общему трёхлетнему сроку (ст. 196 ГК РФ): с учётом перерывов (ст. 203), приостановок (ст. 202), обращения в суд (ст. 204) и 10-летнего предела (ст. 196 п. 2). Если последний день выпадает на выходной — срок переносится на следующий рабочий день (ст. 193 ГК РФ).</p>
      </div>
      {error && <div className="alert alert-error">{error}</div>}
      {loading ? (
        <div className="card"><p className="muted">Загрузка…</p></div>
      ) : (
        <div className="card" data-reveal style={{ marginBottom: '1.5rem' }}>
          <div className="field">
            <label htmlFor="lim-start">День, когда узнали о нарушении права</label>
            <input
              id="lim-start"
              type="date"
              value={startDate}
              onChange={(e) => { setStartDate(e.target.value); setResult(null) }}
            />
            <div className="hint">День, когда вы узнали или должны были узнать о нарушении и о том, кто надлежащий ответчик (ст. 200 п. 1 ГК РФ). С этого дня течёт 3-летний срок.</div>
          </div>
          <div className="field">
            <label htmlFor="lim-violation">День нарушения права (для 10-летнего предела)</label>
            <input
              id="lim-violation"
              type="date"
              value={violationDate}
              onChange={(e) => { setViolationDate(e.target.value); setResult(null) }}
            />
            <div className="hint">Необязательно: если не указать, считается равным дате, когда узнали о нарушении. Срок не может превышать 10 лет со дня нарушения (ст. 196 п. 2).</div>
          </div>
          <div className="field">
            <label>События: перерывы, приостановки, обращение в суд</label>
            <div className="hint" style={{ marginBottom: '0.5rem' }}>Перерыв (признание долга) запускает 3-летний срок заново. Пауза (непреодолимая сила, мораторий, медиация) и обращение в суд останавливают течение срока на время интервала; остаток менее 6 месяцев удлиняется до 6 месяцев.</div>
            {events.map((e) => (
              <div key={e.key} className="card" style={{ marginBottom: '0.75rem', padding: '0.75rem 1rem' }}>
                <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap', alignItems: 'end' }}>
                  <div className="field" style={{ marginBottom: 0, minWidth: '11rem' }}>
                    <label>Тип события</label>
                    <select value={e.type} onChange={(ev) => patchEvent(e.key, { type: ev.target.value as EventDraft['type'] })}>
                      <option value="interruption">Перерыв — признание долга (ст. 203)</option>
                      <option value="suspension">Приостановка (ст. 202)</option>
                      <option value="court">Обращение в суд (ст. 204)</option>
                    </select>
                  </div>
                  {e.type === 'interruption' ? (
                    <div className="field" style={{ marginBottom: 0 }}>
                      <label>Дата признания долга</label>
                      <input type="date" value={e.date} onChange={(ev) => patchEvent(e.key, { date: ev.target.value })} />
                    </div>
                  ) : (
                    <>
                      {e.type === 'suspension' && (
                        <div className="field" style={{ marginBottom: 0, minWidth: '11rem' }}>
                          <label>Основание</label>
                          <select value={e.kind} onChange={(ev) => patchEvent(e.key, { kind: ev.target.value })}>
                            {suspensionKinds.map((k) => (
                              <option key={k.id} value={k.id}>{k.title}</option>
                            ))}
                          </select>
                        </div>
                      )}
                      <div className="field" style={{ marginBottom: 0 }}>
                        <label>Начало</label>
                        <input type="date" value={e.start} onChange={(ev) => patchEvent(e.key, { start: ev.target.value })} />
                      </div>
                      <div className="field" style={{ marginBottom: 0 }}>
                        <label>Конец</label>
                        <input type="date" value={e.end} onChange={(ev) => patchEvent(e.key, { end: ev.target.value })} />
                      </div>
                    </>
                  )}
                  <button className="btn btn-ghost btn-sm" onClick={() => removeEvent(e.key)}>Убрать</button>
                </div>
                <div className="field" style={{ marginBottom: 0, marginTop: '0.5rem' }}>
                  <input
                    type="text"
                    placeholder="Пояснение (необязательно, до 200 знаков)"
                    maxLength={200}
                    value={e.description}
                    onChange={(ev) => patchEvent(e.key, { description: ev.target.value })}
                  />
                </div>
              </div>
            ))}
            <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap' }}>
              <button className="btn btn-ghost btn-sm" onClick={() => addEvent('interruption')}>+ Перерыв</button>
              <button className="btn btn-ghost btn-sm" onClick={() => addEvent('suspension')}>+ Приостановка</button>
              <button className="btn btn-ghost btn-sm" onClick={() => addEvent('court')}>+ Обращение в суд</button>
            </div>
          </div>
          <button className="btn" onClick={submit} disabled={busy}>
            {busy ? 'Считаем…' : 'Рассчитать последний день'}
          </button>
        </div>
      )}

      {result && (
        <div className="card result-card" data-reveal style={{ marginBottom: '1.5rem' }}>
          <div className="result-head">
            <Hourglass size={24} aria-hidden="true" />
            <div>
              <div className="result-figure">Последний день: {fmtDate(result.deadline)}</div>
              <p className="muted" style={{ marginBottom: 0 }}>
                {result.expired
                  ? `Срок истёк ${Math.abs(result.days_left)} ${plural(Math.abs(result.days_left), ['день', 'дня', 'дней'])} назад (на ${fmtDate(result.as_of)}).`
                  : `Осталось ${result.days_left} ${plural(result.days_left, ['день', 'дня', 'дней'])} (на ${fmtDate(result.as_of)}).`}
                {' '}Базовый срок (без событий): {fmtDate(result.base_deadline)} · Предел 10 лет: {fmtDate(result.cap_date)}
                {result.cap_applied ? ' · применён' : ''}{result.cap_exempt ? ' · предел не применяется (п. 8 ПП № 43)' : ''}
              </p>
            </div>
          </div>
          <p>Начало течения: <strong>{fmtDate(result.start_date)}</strong>
            {result.effective_start !== result.start_date && <> · после перерыва срок течёт с <strong>{fmtDate(result.effective_start)}</strong></>}
            {result.shifted && <> · дата {fmtDate(result.raw_deadline)} выпала на нерабочий день и перенесена (ст. 193 ГК РФ)</>}
          </p>
          <table className="table">
            <thead><tr><th>Шаг расчёта</th></tr></thead>
            <tbody>
              {result.steps.map((s, i) => (
                <tr key={i}><td>{s}</td></tr>
              ))}
            </tbody>
          </table>
          {result.note && <p className="small muted">{result.note}</p>}
          <p className="small muted">Расчёт носит информационный характер: специальные сроки для отдельных требований отличаются от общего, а приостановку суд признаёт только если обстоятельство существовало в последние 6 месяцев срока (ст. 202 п. 2 ГК РФ).</p>
        </div>
      )}

      {info && (
        <details className="card">
          <summary style={{ cursor: 'pointer' }}>Правовая база: ГК РФ, гл. 12 (ст. 195–208)</summary>
          <p className="small muted">{info.article}. {info.plenum}. Текст закона сверен {fmtDate(info.verified)}.</p>
          <p className="small muted">Общий срок — 3 года (ст. 196 п. 1); предел — 10 лет со дня нарушения права (ст. 196 п. 2), кроме случаев по ФЗ № 35-ФЗ и ФЗ № 327-ФЗ. После паузы остаток срока менее 6 месяцев удлиняется до 6 месяцев (ст. 202 п. 4 / ст. 204 п. 3).</p>
          <p className="small muted">Исковая давность не распространяется на: {info.article_208_exceptions.join('; ')}.</p>
          <p className="small muted">{info.note}</p>
        </details>
      )}
    </div>
  )
}
