import { useEffect, useState } from 'react'
import { Percent } from 'lucide-react'
import { api, backendDownMessage, ApiError } from '../api'
import type { Interest395Info, Interest395Result } from '../api'
import { plural, localIsoDate } from '../plural'
import { usePageReveal } from '../motion'

function fmtMoney(n: number): string {
  return `${new Intl.NumberFormat('ru-RU', { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(n)} ₽`
}

function fmtDate(iso: string): string {
  const [y, m, d] = iso.split('-')
  return `${d}.${m}.${y}`
}

function fmtRate(rate: number): string {
  return `${String(rate).replace('.', ',')}%`
}

function todayIso(): string {
  // Local wall-clock date, not toISOString() (UTC): near midnight MSK
  // the UTC date is a day early.
  return localIsoDate()
}

function daysAgoIso(days: number): string {
  const d = new Date()
  d.setDate(d.getDate() - days)
  return localIsoDate(d)
}

/** Parse a user-typed sum: spaces are thousand separators; a single
 *  comma is the decimal separator ("100 000,50"); several commas mean
 *  US-style thousand separators ("1,000,000") — the old code turned
 *  that into "1.000.000" → Number() → NaN. Rejects anything that is not
 *  a finite number, and sums above Number.MAX_SAFE_INTEGER, where
 *  Number() would silently lose kopecks before the backend Decimal
 *  ever sees them. */
function parseAmount(raw: string): number | null {
  const s = raw.replace(/[\s_]/g, '')
  if (!s) return null
  const commas = (s.match(/,/g) || []).length
  const dots = (s.match(/\./g) || []).length
  let norm: string
  if (commas > 1) norm = s.replace(/,/g, '')
  else if (commas === 1 && dots === 0) norm = s.replace(',', '.')
  else if (commas === 1 && dots >= 1) norm = s.replace(/,/g, '')
  else norm = s
  if (!/^\d+(\.\d+)?$/.test(norm)) return null
  const n = Number(norm)
  if (!Number.isFinite(n) || n <= 0 || n > Number.MAX_SAFE_INTEGER) return null
  return n
}

export default function Interest395() {
  const pageRef = usePageReveal<HTMLDivElement>()
  const [info, setInfo] = useState<Interest395Info | null>(null)
  const [amount, setAmount] = useState('')
  const [startDate, setStartDate] = useState(daysAgoIso(30))
  const [endDate, setEndDate] = useState(todayIso())
  const [result, setResult] = useState<Interest395Result | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    api.getInterest395Info()
      .then(setInfo)
      .catch(() => setError(backendDownMessage()))
      .finally(() => setLoading(false))
  }, [])

  const submit = async () => {
    const amountNum = parseAmount(amount)
    if (amountNum === null) {
      setError('Введите сумму долга — число рублей больше 0 (копейки через запятую, например 100 000,50). Суммы больше 9 007 199 254 740 991 ₽ калькулятор не принимает: теряется точность.')
      return
    }
    if (!startDate || !endDate) {
      setError('Укажите обе даты периода просрочки.')
      return
    }
    if (endDate < startDate) {
      setError('Дата окончания не может быть раньше даты начала.')
      return
    }
    if (startDate < '2016-08-01') {
      setError('Периоды до 01.08.2016 считаются не по ключевой ставке, а по средним ставкам Банка России по вкладам — калькулятор их не считает.')
      return
    }
    setBusy(true); setError(''); setResult(null)
    try {
      setResult(await api.calculateInterest395(amountNum, startDate, endDate))
    } catch (err) {
      setError(err instanceof ApiError ? err.message : backendDownMessage())
    } finally { setBusy(false) }
  }

  return (
    <div ref={pageRef}>
      <div className="page-head" data-reveal>
        <h1>Проценты по ст. 395 ГК РФ</h1>
        <p className="muted">Проценты за пользование чужими денежными средствами. Считаются по ключевой ставке Банка России, действовавшей в каждый период просрочки (ГК РФ, ст. 395). Период разбивается по датам изменения ставки и по границе года.</p>
      </div>
      {info && (
        <p className="muted">Текущая ключевая ставка — <strong>{fmtRate(info.current_rate)}</strong> годовых (с {fmtDate(info.current_rate_since)}). Таблица ставок сверена с Банком России {fmtDate(info.rates_verified)}.</p>
      )}
      {error && <div className="alert alert-error">{error}</div>}
      {loading ? (
        <div className="card"><p className="muted">Загрузка ставок…</p></div>
      ) : (
        <div className="card" data-reveal style={{ marginBottom: '1.5rem' }}>
          <div className="field">
            <label htmlFor="interest395-amount">Сумма долга, ₽</label>
            <input
              id="interest395-amount"
              type="text"
              inputMode="decimal"
              placeholder="Например, 250 000"
              value={amount}
              onChange={(e) => setAmount(e.target.value.replace(/[^0-9\s,.]/g, ''))}
            />
            <div className="hint">Копейки — через запятую: 100 000,50.</div>
          </div>
          <div className="field">
            <label htmlFor="interest395-start">Дата начала просрочки</label>
            <input
              id="interest395-start"
              type="date"
              min="2016-08-01"
              value={startDate}
              onChange={(e) => setStartDate(e.target.value)}
            />
            <div className="hint">Первый день просрочки — день, следующий за последним днём срока исполнения обязательства.</div>
          </div>
          <div className="field">
            <label htmlFor="interest395-end">Дата окончания (день оплаты)</label>
            <input
              id="interest395-end"
              type="date"
              min="2016-08-01"
              value={endDate}
              onChange={(e) => setEndDate(e.target.value)}
            />
            <div className="hint">День оплаты включается в расчёт (п. 48 Пленума ВС РФ № 7).</div>
          </div>
          <button className="btn" onClick={submit} disabled={busy}>
            {busy ? 'Считаем…' : 'Рассчитать проценты'}
          </button>
        </div>
      )}

      {result && (
        <div className="card result-card" data-reveal style={{ marginBottom: '1.5rem' }}>
          <div className="result-head">
            <Percent size={24} aria-hidden="true" />
            <div>
              <div className="result-figure">Проценты: {fmtMoney(result.total_interest)}</div>
              <p className="muted" style={{ marginBottom: 0 }}>Сумма долга: {fmtMoney(result.amount)} · Период: {fmtDate(result.start_date)} — {fmtDate(result.end_date)} ({result.days} {plural(result.days, ['день', 'дня', 'дней'])})</p>
            </div>
          </div>
          <p>Итого с долгом: <strong>{fmtMoney(result.total_due)}</strong></p>
          <table style={{ width: '100%', borderCollapse: 'collapse' }}>
            <thead>
              <tr>
                <th style={{ textAlign: 'left' }}>Период</th>
                <th style={{ textAlign: 'right' }}>Дней</th>
                <th style={{ textAlign: 'right' }}>Ставка</th>
                <th style={{ textAlign: 'right' }}>Дней в году</th>
                <th style={{ textAlign: 'right' }}>Проценты</th>
              </tr>
            </thead>
            <tbody>
              {result.segments.map((s, i) => (
                <tr key={i}>
                  <td>{fmtDate(s.from)} — {fmtDate(s.to)}</td>
                  <td style={{ textAlign: 'right' }}>{s.days}</td>
                  <td style={{ textAlign: 'right' }}>{fmtRate(s.rate)}</td>
                  <td style={{ textAlign: 'right' }}>{s.days_in_year}</td>
                  <td style={{ textAlign: 'right' }}><strong>{fmtMoney(s.interest)}</strong></td>
                </tr>
              ))}
            </tbody>
          </table>
          {result.note && <p className="small muted">{result.note}</p>}
          <p className="small muted">Расчёт носит информационный характер: перед подачей в суд сверьте ставку с сайтом Банка России и учтите частичные платежи и договорную неустойку — их калькулятор не считает.</p>
        </div>
      )}

      {info && (
        <details className="card">
          <summary style={{ cursor: 'pointer' }}>История ключевой ставки ЦБ РФ ({info.rates.length} изменений с 2016 года)</summary>
          <p className="small muted">{info.article}. {info.plenum}.</p>
          <ul>
            {info.rates.map((r) => (
              <li key={r.from}>с {fmtDate(r.from)} — {fmtRate(r.rate)}</li>
            ))}
          </ul>
        </details>
      )}
    </div>
  )
}
