import { useEffect, useState } from 'react'
import { Wallet } from 'lucide-react'
import { api, backendDownMessage, ApiError } from '../api'
import type { SalaryDelayInfo, SalaryDelayResult } from '../api'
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

export default function SalaryDelay() {
  const pageRef = usePageReveal<HTMLDivElement>()
  const [info, setInfo] = useState<SalaryDelayInfo | null>(null)
  const [amount, setAmount] = useState('')
  const [dueDate, setDueDate] = useState(daysAgoIso(30))
  const [payDate, setPayDate] = useState(todayIso())
  const [result, setResult] = useState<SalaryDelayResult | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    api.getSalaryDelayInfo()
      .then(setInfo)
      .catch(() => setError(backendDownMessage()))
      .finally(() => setLoading(false))
  }, [])

  const submit = async () => {
    const amountNum = parseAmount(amount)
    if (amountNum === null) {
      setError('Введите невыплаченную сумму — число рублей больше 0 (копейки через запятую, например 100 000,50). Суммы больше 9 007 199 254 740 991 ₽ калькулятор не принимает: теряется точность.')
      return
    }
    if (!dueDate || !payDate) {
      setError('Укажите обе даты: установленный срок выплаты и день фактического расчёта.')
      return
    }
    if (dueDate < '2016-10-02') {
      setError('Сроки выплаты до 02.10.2016 считаются по ставке 1/300 (прежняя редакция ст. 236 ТК РФ) — калькулятор их не считает.')
      return
    }
    setBusy(true); setError(''); setResult(null)
    try {
      setResult(await api.calculateSalaryDelay(amountNum, dueDate, payDate))
    } catch (err) {
      setError(err instanceof ApiError ? err.message : backendDownMessage())
    } finally { setBusy(false) }
  }

  return (
    <div ref={pageRef}>
      <div className="page-head" data-reveal>
        <h1>Компенсация за задержку зарплаты</h1>
        <p className="muted">Денежная компенсация за задержку зарплаты, отпускных и выплат при увольнении — не ниже 1/150 ключевой ставки Банка России за каждый день задержки (ТК РФ, ст. 236). Первый день задержки — день после установленного срока выплаты, день фактического расчёта включается.</p>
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
            <label htmlFor="salary-delay-amount">Невыплаченная сумма, ₽</label>
            <input
              id="salary-delay-amount"
              type="text"
              inputMode="decimal"
              placeholder="Например, 85 000"
              value={amount}
              onChange={(e) => setAmount(e.target.value.replace(/[^0-9\s,.]/g, ''))}
            />
            <div className="hint">Копейки — через запятую: 100 000,50.</div>
          </div>
          <div className="field">
            <label htmlFor="salary-delay-due">Установленный срок выплаты</label>
            <input
              id="salary-delay-due"
              type="date"
              min="2016-10-02"
              value={dueDate}
              onChange={(e) => setDueDate(e.target.value)}
            />
            <div className="hint">День зарплаты по трудовому договору или правилам внутреннего распорядка. Первый день задержки — следующий день после этой даты.</div>
          </div>
          <div className="field">
            <label htmlFor="salary-delay-pay">День фактического расчёта</label>
            <input
              id="salary-delay-pay"
              type="date"
              min="2016-10-02"
              value={payDate}
              onChange={(e) => setPayDate(e.target.value)}
            />
            <div className="hint">День, когда деньги фактически выплатили, — он включается в расчёт. Если выплата ещё не произведена, укажите сегодняшний день: компенсация растёт каждый день.</div>
          </div>
          <button className="btn" onClick={submit} disabled={busy}>
            {busy ? 'Считаем…' : 'Рассчитать компенсацию'}
          </button>
        </div>
      )}

      {result && (
        <div className="card result-card" data-reveal style={{ marginBottom: '1.5rem' }}>
          <div className="result-head">
            <Wallet size={24} aria-hidden="true" />
            <div>
              <div className="result-figure">Компенсация: {fmtMoney(result.total_compensation)}</div>
              <p className="muted" style={{ marginBottom: 0 }}>Невыплаченная сумма: {fmtMoney(result.amount)} · Срок выплаты: {fmtDate(result.due_date)} · Расчёт: {fmtDate(result.pay_date)} ({result.days} {plural(result.days, ['день', 'дня', 'дней'])} задержки)</p>
            </div>
          </div>
          <p>Итого с суммой долга: <strong>{fmtMoney(result.total_due)}</strong></p>
          {result.segments.length > 0 && (
            <table style={{ width: '100%', borderCollapse: 'collapse' }}>
              <thead>
                <tr>
                  <th style={{ textAlign: 'left' }}>Период</th>
                  <th style={{ textAlign: 'right' }}>Дней</th>
                  <th style={{ textAlign: 'right' }}>Ставка</th>
                  <th style={{ textAlign: 'right' }}>Компенсация</th>
                </tr>
              </thead>
              <tbody>
                {result.segments.map((s, i) => (
                  <tr key={i}>
                    <td>{fmtDate(s.from)} — {fmtDate(s.to)}</td>
                    <td style={{ textAlign: 'right' }}>{s.days}</td>
                    <td style={{ textAlign: 'right' }}>{fmtRate(s.rate)}</td>
                    <td style={{ textAlign: 'right' }}><strong>{fmtMoney(s.compensation)}</strong></td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {result.note && <p className="small muted">{result.note}</p>}
          <p className="small muted">Расчёт носит информационный характер: это минимальная законная компенсация, коллективным или трудовым договором может быть установлен повышенный размер. Перед обращением к работодателю или в суд сверьте ставку с сайтом Банка России.</p>
        </div>
      )}

      {info && (
        <details className="card">
          <summary style={{ cursor: 'pointer' }}>История ключевой ставки ЦБ РФ ({info.rates.length} изменений с 2016 года)</summary>
          <p className="small muted">{info.article}. {info.amendment}.</p>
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
