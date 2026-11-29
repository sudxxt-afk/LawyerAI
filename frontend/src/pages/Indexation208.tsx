import { useEffect, useMemo, useState } from 'react'
import { TrendingUp } from 'lucide-react'
import { api, backendDownMessage, ApiError } from '../api'
import type { Indexation208Info, Indexation208Result } from '../api'
import { plural, localIsoDate } from '../plural'
import { usePageReveal } from '../motion'

function fmtMoney(n: number): string {
  return `${new Intl.NumberFormat('ru-RU', { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(n)} ₽`
}

function fmtDate(iso: string): string {
  const [y, m, d] = iso.split('-')
  return `${d}.${m}.${y}`
}

function fmtCpi(cpi: number): string {
  return `${String(cpi).replace('.', ',')}%`
}

function fmtMultiplier(m: number): string {
  return String(m).replace('.', ',')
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

function parseIsoDate(iso: string): Date {
  const [y, m, d] = iso.split('-').map(Number)
  return new Date(y, m - 1, d)
}

/** Календарные месяцы от месяца decision до месяца execution
 *  включительно, как "YYYY-MM". */
function monthsInPeriod(decisionIso: string, executionIso: string): string[] {
  if (!decisionIso || !executionIso || executionIso < decisionIso) return []
  const [dy, dm] = decisionIso.split('-').map(Number)
  const [ey, em] = executionIso.split('-').map(Number)
  const out: string[] = []
  let y = dy
  let m = dm
  while (y < ey || (y === ey && m <= em)) {
    out.push(`${y}-${String(m).padStart(2, '0')}`)
    m += 1
    if (m === 13) { y += 1; m = 1 }
  }
  return out
}

/** Дней периода в месяце: пересечение [decision, execution]
 *  с календарным месяцем, обе границы включительно. */
function daysInMonthInPeriod(month: string, decisionIso: string, executionIso: string): { days: number; daysInMonth: number } {
  const [y, m] = month.split('-').map(Number)
  const daysInMonth = new Date(y, m, 0).getDate()
  const first = new Date(y, m - 1, 1)
  const last = new Date(y, m - 1, daysInMonth)
  const start = parseIsoDate(decisionIso)
  const end = parseIsoDate(executionIso)
  const lo = start > first ? start : first
  const hi = end < last ? end : last
  const days = hi >= lo ? Math.round((hi.getTime() - lo.getTime()) / 86400000) + 1 : 0
  return { days, daysInMonth }
}

function monthLabel(month: string): string {
  const [y, m] = month.split('-').map(Number)
  return new Intl.DateTimeFormat('ru-RU', { month: 'long', year: 'numeric' }).format(new Date(y, m - 1, 1))
}

/** Parse a user-typed sum: spaces are thousand separators; a single
 *  comma is the decimal separator ("100 000,50"); several commas mean
 *  US-style thousand separators ("1,000,000"). Rejects anything that
 *  is not a finite number, and sums above Number.MAX_SAFE_INTEGER,
 *  where Number() would silently lose kopecks before the backend
 *  Decimal ever sees them. */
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

/** Parse a user-typed CPI: "101,23" or "101.23"; must be (0, 200]. */
function parseCpi(raw: string): number | null {
  const s = raw.replace(/[\s_]/g, '').replace(',', '.')
  if (!s || !/^\d+(\.\d+)?$/.test(s)) return null
  const n = Number(s)
  if (!Number.isFinite(n) || n <= 0 || n > 200) return null
  return n
}

export default function Indexation208() {
  const pageRef = usePageReveal<HTMLDivElement>()
  const [info, setInfo] = useState<Indexation208Info | null>(null)
  const [amount, setAmount] = useState('')
  const [decisionDate, setDecisionDate] = useState(daysAgoIso(180))
  const [executionDate, setExecutionDate] = useState(todayIso())
  // ИПЦ по месяцам: { "2025-01": "101,23", ... }
  const [cpis, setCpis] = useState<Record<string, string>>({})
  const [result, setResult] = useState<Indexation208Result | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    api.getIndexation208Info()
      .then(setInfo)
      .catch(() => setError(backendDownMessage()))
      .finally(() => setLoading(false))
  }, [])

  const monthList = useMemo(
    () => monthsInPeriod(decisionDate, executionDate),
    [decisionDate, executionDate],
  )

  const submit = async () => {
    const amountNum = parseAmount(amount)
    if (amountNum === null) {
      setError('Введите сумму по решению суда — число рублей больше 0 (копейки через запятую, например 100 000,50). Суммы больше 9 007 199 254 740 991 ₽ калькулятор не принимает: теряется точность.')
      return
    }
    if (!decisionDate || !executionDate) {
      setError('Укажите обе даты: дату вынесения решения и дату исполнения.')
      return
    }
    if (executionDate < decisionDate) {
      setError('Дата исполнения не может быть раньше даты вынесения решения.')
      return
    }
    const months: { month: string; cpi: number }[] = []
    for (const month of monthList) {
      const cpi = parseCpi(cpis[month] ?? '')
      if (cpi === null) {
        setError(`Укажите ИПЦ за ${monthLabel(month)} — число больше 0 и не больше 200 (в процентах к предыдущему месяцу, например 100,65). ИПЦ публикует Росстат на rosstat.gov.ru.`)
        return
      }
      months.push({ month, cpi })
    }
    setBusy(true); setError(''); setResult(null)
    try {
      setResult(await api.calculateIndexation208(amountNum, decisionDate, executionDate, months))
    } catch (err) {
      setError(err instanceof ApiError ? err.message : backendDownMessage())
    } finally { setBusy(false) }
  }

  return (
    <div ref={pageRef}>
      <div className="page-head" data-reveal>
        <h1>Индексация присуждённых сумм</h1>
        <p className="muted">Индексация присуждённой судом суммы по индексу потребительских цен Росстата (ст. 208 ГПК РФ): компенсация взыскателю за обесценение денег между вынесением решения и его исполнением. Это не штраф и не проценты — вина должника значения не имеет.</p>
      </div>
      {error && <div className="alert alert-error">{error}</div>}
      {loading ? (
        <div className="card"><p className="muted">Загрузка…</p></div>
      ) : (
        <div className="card" data-reveal style={{ marginBottom: '1.5rem' }}>
          <div className="field">
            <label htmlFor="idx-amount">Сумма по решению суда, ₽</label>
            <input
              id="idx-amount"
              type="text"
              inputMode="decimal"
              placeholder="Например, 250 000"
              value={amount}
              onChange={(e) => setAmount(e.target.value.replace(/[^0-9\s,.]/g, ''))}
            />
            <div className="hint">Копейки — через запятую: 100 000,50.</div>
          </div>
          <div className="field">
            <label htmlFor="idx-decision">Дата вынесения решения</label>
            <input
              id="idx-decision"
              type="date"
              value={decisionDate}
              onChange={(e) => { setDecisionDate(e.target.value); setResult(null) }}
            />
            <div className="hint">День объявления резолютивной части решения — с этого дня идёт индексация.</div>
          </div>
          <div className="field">
            <label htmlFor="idx-execution">Дата исполнения (день поступления денег)</label>
            <input
              id="idx-execution"
              type="date"
              value={executionDate}
              onChange={(e) => { setExecutionDate(e.target.value); setResult(null) }}
            />
            <div className="hint">День, когда деньги фактически поступили взыскателю, включается в расчёт.</div>
          </div>
          <div className="field">
            <label>ИПЦ Росстата по месяцам</label>
            <div className="hint" style={{ marginBottom: '0.5rem' }}>Индекс потребительских цен в процентах к предыдущему месяцу (например, 100,65 — рост цен на 0,65% за месяц). Месяцы с дефляцией (меньше 100) тоже введите — они уменьшают сумму. ИПЦ публикует Росстат на rosstat.gov.ru в середине следующего месяца.</div>
            {monthList.length === 0 ? (
              <p className="muted">Укажите даты, чтобы появился список месяцев.</p>
            ) : (
              <table className="table">
                <thead>
                  <tr><th>Месяц</th><th>Дней в периоде</th><th>ИПЦ, %</th></tr>
                </thead>
                <tbody>
                  {monthList.map((month) => {
                    const { days, daysInMonth } = daysInMonthInPeriod(month, decisionDate, executionDate)
                    return (
                      <tr key={month}>
                        <td style={{ textTransform: 'capitalize' }}>{monthLabel(month)}</td>
                        <td>{days} из {daysInMonth}</td>
                        <td>
                          <input
                            type="text"
                            inputMode="decimal"
                            aria-label={`ИПЦ за ${monthLabel(month)}`}
                            placeholder="100,00"
                            style={{ width: '7rem' }}
                            value={cpis[month] ?? ''}
                            onChange={(e) => setCpis({ ...cpis, [month]: e.target.value.replace(/[^0-9,.]/g, '') })}
                          />
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            )}
          </div>
          <button className="btn" onClick={submit} disabled={busy}>
            {busy ? 'Считаем…' : 'Рассчитать индексацию'}
          </button>
        </div>
      )}

      {result && (
        <div className="card result-card" data-reveal style={{ marginBottom: '1.5rem' }}>
          <div className="result-head">
            <TrendingUp size={24} aria-hidden="true" />
            <div>
              <div className="result-figure">Индексация: {fmtMoney(result.indexation)}</div>
              <p className="muted" style={{ marginBottom: 0 }}>Сумма по решению: {fmtMoney(result.amount)} · Период: {fmtDate(result.decision_date)} — {fmtDate(result.execution_date)} ({result.days} {plural(result.days, ['день', 'дня', 'дней'])}) · Коэффициент: {fmtMultiplier(result.coefficient)}</p>
            </div>
          </div>
          <p>Сумма с индексацией: <strong>{fmtMoney(result.indexed_amount)}</strong></p>
          <table className="table">
            <thead>
              <tr><th>Месяц</th><th>ИПЦ</th><th>Дней</th><th>Множитель</th><th>Сумма нарастающим итогом</th></tr>
            </thead>
            <tbody>
              {result.months.map((m) => (
                <tr key={m.month}>
                  <td style={{ textTransform: 'capitalize' }}>{monthLabel(m.month)}</td>
                  <td>{fmtCpi(m.cpi)}</td>
                  <td>{m.days} из {m.days_in_month}</td>
                  <td>{fmtMultiplier(m.multiplier)}</td>
                  <td>{fmtMoney(m.running_total)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {result.note && <p className="small muted">{result.note}</p>}
          <p className="small muted">Расчёт носит информационный характер: индексацию присуждает суд по заявлению взыскателя или должника — в течение года со дня исполнения решения. Калькулятор не считает индексацию по бюджетным решениям (ч. 4 ст. 208 ГПК РФ) и договорной размер индексации.</p>
        </div>
      )}

      {info && (
        <details className="card">
          <summary style={{ cursor: 'pointer' }}>Правовая база: ст. 208 ГПК РФ</summary>
          <p className="small muted">{info.article}, {info.editions}. {info.ks_decision}. {info.vs_review}. Текст закона сверен {fmtDate(info.verified)}.</p>
          <p className="small muted">{info.method}</p>
          <p className="small muted">{info.note}</p>
        </details>
      )}
    </div>
  )
}
