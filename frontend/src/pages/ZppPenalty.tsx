import { useEffect, useState } from 'react'
import { BadgePercent } from 'lucide-react'
import { api, backendDownMessage, ApiError } from '../api'
import type { ZppPenaltyInfo, ZppPenaltyResult } from '../api'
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

type Mode = 'article23' | 'article23-1'

export default function ZppPenalty() {
  const pageRef = usePageReveal<HTMLDivElement>()
  const [info, setInfo] = useState<ZppPenaltyInfo | null>(null)
  const [mode, setMode] = useState<Mode>('article23')
  const [amount, setAmount] = useState('')
  const [paid, setPaid] = useState('')
  const [startDate, setStartDate] = useState(daysAgoIso(30))
  const [endDate, setEndDate] = useState(todayIso())
  const [result, setResult] = useState<ZppPenaltyResult | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    api.getZppPenaltyInfo()
      .then(setInfo)
      .catch(() => setError(backendDownMessage()))
      .finally(() => setLoading(false))
  }, [])

  const submit = async () => {
    const amountNum = parseAmount(amount)
    if (amountNum === null) {
      setError('Введите сумму — число рублей больше 0 (копейки через запятую, например 100 000,50). Суммы больше 9 007 199 254 740 991 ₽ калькулятор не принимает: теряется точность.')
      return
    }
    let paidNum: number | undefined
    if (mode === 'article23' && paid.trim() !== '') {
      paidNum = parseAmount(paid) ?? undefined
      if (paidNum === undefined) {
        setError('Уплаченная сумма — число рублей больше 0, либо оставьте поле пустым: тогда она считается равной цене товара.')
        return
      }
    }
    if (!startDate || !endDate) {
      setError('Укажите обе даты периода просрочки.')
      return
    }
    if (endDate < startDate) {
      setError('Дата окончания не может быть раньше даты начала.')
      return
    }
    setBusy(true); setError(''); setResult(null)
    try {
      setResult(await api.calculateZppPenalty(mode, amountNum, startDate, endDate, paidNum))
    } catch (err) {
      setError(err instanceof ApiError ? err.message : backendDownMessage())
    } finally { setBusy(false) }
  }

  const is23 = mode === 'article23'

  return (
    <div ref={pageRef}>
      <div className="page-head" data-reveal>
        <h1>Неустойка по ЗоЗПП</h1>
        <p className="muted">Неустойка за нарушение сроков удовлетворения требований потребителя: 1% цены товара за каждый день просрочки (ст. 23) или 0,5% предоплаты за каждый день просрочки передачи предварительно оплаченного товара (ст. 23.1). С 1 февраля 2026 года сумма неустойки по ст. 23 не может превышать сумму, уплаченную потребителем по договору.</p>
      </div>
      {error && <div className="alert alert-error">{error}</div>}
      {loading ? (
        <div className="card"><p className="muted">Загрузка…</p></div>
      ) : (
        <div className="card" data-reveal style={{ marginBottom: '1.5rem' }}>
          <div className="field">
            <label>Что считаем</label>
            <label style={{ display: 'block', fontWeight: 400 }}>
              <input type="radio" name="zpp-mode" checked={is23} onChange={() => { setMode('article23'); setResult(null) }} /> Неустойка 1% цены товара — нарушение сроков по ст. 20, 21, 22 (ст. 23)
            </label>
            <label style={{ display: 'block', fontWeight: 400 }}>
              <input type="radio" name="zpp-mode" checked={!is23} onChange={() => { setMode('article23-1'); setResult(null) }} /> Неустойка 0,5% предоплаты — просрочка передачи предварительно оплаченного товара (ст. 23.1)
            </label>
          </div>
          <div className="field">
            <label htmlFor="zpp-amount">{is23 ? 'Цена товара, ₽' : 'Сумма предоплаты, ₽'}</label>
            <input
              id="zpp-amount"
              type="text"
              inputMode="decimal"
              placeholder="Например, 250 000"
              value={amount}
              onChange={(e) => setAmount(e.target.value.replace(/[^0-9\s,.]/g, ''))}
            />
            <div className="hint">Копейки — через запятую: 100 000,50. {is23 ? 'Цена товара — на день добровольного удовлетворения требования или на день решения суда (ст. 23).' : ''}</div>
          </div>
          {is23 && (
            <div className="field">
              <label htmlFor="zpp-paid">Уплачено по договору, ₽ (необязательно)</label>
              <input
                id="zpp-paid"
                type="text"
                inputMode="decimal"
                placeholder="Равно цене товара"
                value={paid}
                onChange={(e) => setPaid(e.target.value.replace(/[^0-9\s,.]/g, ''))}
              />
              <div className="hint">Потолок неустойки с 01.02.2026 — уплаченная сумма. Если поле пустое, считается равной цене товара.</div>
            </div>
          )}
          <div className="field">
            <label htmlFor="zpp-start">{is23 ? 'Дата начала просрочки' : 'День, когда товар должны были передать'}</label>
            <input
              id="zpp-start"
              type="date"
              value={startDate}
              onChange={(e) => setStartDate(e.target.value)}
            />
            <div className="hint">{is23 ? 'Первый день просрочки — день, следующий за последним днём срока по ст. 20/21/22: возврат денег — 10 дней, замена — 7 дней (20 при проверке качества), ремонт — до 45 дней.' : 'Неустойка идёт именно с этого дня (п. 3 ст. 23.1) — это день, когда передача должна была быть осуществлена по договору.'}</div>
          </div>
          <div className="field">
            <label htmlFor="zpp-end">Дата окончания (день исполнения)</label>
            <input
              id="zpp-end"
              type="date"
              value={endDate}
              onChange={(e) => setEndDate(e.target.value)}
            />
            <div className="hint">{is23 ? 'День добровольного удовлетворения требования включается в расчёт.' : 'День передачи товара или день удовлетворения требования о возврате предоплаты включается в расчёт.'}</div>
          </div>
          <button className="btn" onClick={submit} disabled={busy}>
            {busy ? 'Считаем…' : 'Рассчитать неустойку'}
          </button>
        </div>
      )}

      {result && (
        <div className="card result-card" data-reveal style={{ marginBottom: '1.5rem' }}>
          <div className="result-head">
            <BadgePercent size={24} aria-hidden="true" />
            <div>
              <div className="result-figure">Неустойка: {fmtMoney(result.total_penalty)}</div>
              <p className="muted" style={{ marginBottom: 0 }}>{is23 ? 'Цена товара' : 'Предоплата'}: {fmtMoney(result.amount)} · Период: {fmtDate(result.start_date)} — {fmtDate(result.end_date)} ({result.days} {plural(result.days, ['день', 'дня', 'дней'])}) · {fmtRate(result.rate)} в день</p>
            </div>
          </div>
          {result.cap_applied && (
            <p>Без ограничения было бы: <strong>{fmtMoney(result.raw_penalty)}</strong> — сумма уменьшена до потолка {fmtMoney(result.cap ?? 0)}.</p>
          )}
          <p>Вместе с возвратом уплаченного: <strong>{fmtMoney(result.total_with_refund)}</strong></p>
          {result.note && <p className="small muted">{result.note}</p>}
          <p className="small muted">Расчёт носит информационный характер: суд вправе уменьшить неустойку при явной несоразмерности, а калькулятор не считает моральный вред и штраф 50% за отказ удовлетворить требование добровольно — их считают отдельно.</p>
        </div>
      )}

      {info && (
        <details className="card">
          <summary style={{ cursor: 'pointer' }}>Правовая база: ст. 23 и 23.1 ЗоЗПП</summary>
          <p className="small muted">{info.article}. {info.amendment}. {info.plenum}. Текст закона сверен {fmtDate(info.verified)}.</p>
          <ul>
            {info.modes.map((m) => (
              <li key={m.id}><strong>{m.title}</strong> — {m.formula}. {m.cap_rule}.</li>
            ))}
          </ul>
          <p className="small muted">{info.note}</p>
        </details>
      )}
    </div>
  )
}
