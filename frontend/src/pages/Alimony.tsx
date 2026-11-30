import { useEffect, useState } from 'react'
import { Users } from 'lucide-react'
import { api, backendDownMessage, ApiError } from '../api'
import type { AlimonyInfo, AlimonyResult, AlimonyArrearsInput } from '../api'
import { plural, localIsoDate } from '../plural'
import { usePageReveal } from '../motion'

function fmtMoney(n: number): string {
  return `${new Intl.NumberFormat('ru-RU', { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(n)} ₽`
}

function fmtDate(iso: string): string {
  const [y, m, d] = iso.split('-')
  return `${d}.${m}.${y}`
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

interface ArrearsRow {
  key: number
  amount: string
  start: string
  end: string
}

let nextKey = 1

export default function Alimony() {
  const pageRef = usePageReveal<HTMLDivElement>()
  const [info, setInfo] = useState<AlimonyInfo | null>(null)
  const [income, setIncome] = useState('')
  const [childrenCount, setChildrenCount] = useState(1)
  const [arrears, setArrears] = useState<ArrearsRow[]>([])
  const [result, setResult] = useState<AlimonyResult | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    api.getAlimonyInfo()
      .then(setInfo)
      .catch(() => setError(backendDownMessage()))
      .finally(() => setLoading(false))
  }, [])

  const addArrears = () => {
    setArrears((rows) => [...rows, { key: nextKey++, amount: '', start: daysAgoIso(30), end: todayIso() }])
  }

  const updateArrears = (key: number, patch: Partial<ArrearsRow>) => {
    setArrears((rows) => rows.map((r) => (r.key === key ? { ...r, ...patch } : r)))
  }

  const removeArrears = (key: number) => {
    setArrears((rows) => rows.filter((r) => r.key !== key))
  }

  const submit = async () => {
    const incomeNum = parseAmount(income)
    if (incomeNum === null) {
      setError('Введите ежемесячный доход после НДФЛ — число рублей больше 0 (копейки через запятую, например 69 600,50). Суммы больше 9 007 199 254 740 991 ₽ калькулятор не принимает: теряется точность.')
      return
    }
    const arrearsInput: AlimonyArrearsInput[] = []
    for (const row of arrears) {
      const amountNum = parseAmount(row.amount)
      if (amountNum === null) {
        setError('Введите сумму каждого просроченного платежа — число рублей больше 0 (копейки через запятую).')
        return
      }
      if (!row.start || !row.end) {
        setError('Укажите обе даты каждого просроченного платежа: первый день просрочки и день расчёта.')
        return
      }
      if (row.start < '2018-08-10') {
        setError('Просрочка до 10.08.2018 считается по ставке 0,5% в день (прежняя редакция ст. 115 СК РФ) — калькулятор её не считает.')
        return
      }
      arrearsInput.push({ amount: amountNum, start_date: row.start, end_date: row.end })
    }
    setBusy(true); setError(''); setResult(null)
    try {
      setResult(await api.calculateAlimony(incomeNum, childrenCount, arrearsInput))
    } catch (err) {
      setError(err instanceof ApiError ? err.message : backendDownMessage())
    } finally { setBusy(false) }
  }

  const shareLabel = childrenCount === 1 ? 'одна четверть (1/4)' : childrenCount === 2 ? 'одна треть (1/3)' : 'половина (1/2)'

  return (
    <div ref={pageRef}>
      <div className="page-head" data-reveal>
        <h1>Алименты и неустойка за просрочку</h1>
        <p className="muted">Размер алиментов на несовершеннолетних детей — в долях от дохода после НДФЛ (СК РФ, ст. 81): на одного ребёнка — 1/4, на двух — 1/3, на трёх и более — 1/2. По каждому просроченному платежу — неустойка 0,1% в день (ст. 115 СК РФ).</p>
      </div>
      {error && <div className="alert alert-error">{error}</div>}
      {loading ? (
        <div className="card"><p className="muted">Загрузка справочника…</p></div>
      ) : (
        <div className="card" data-reveal style={{ marginBottom: '1.5rem' }}>
          <div className="field">
            <label htmlFor="alimony-income">Ежемесячный доход после НДФЛ, ₽</label>
            <input
              id="alimony-income"
              type="text"
              inputMode="decimal"
              placeholder="Например, 69 600"
              value={income}
              onChange={(e) => setIncome(e.target.value.replace(/[^0-9\s,.]/g, ''))}
            />
            <div className="hint">Алименты считаются от заработка после удержания налога. Если знаете зарплату до налога, вычтите НДФЛ сами: например, с 80 000 ₽ после налога 13% остаётся 69 600 ₽.</div>
          </div>
          <div className="field">
            <label htmlFor="alimony-children">Число несовершеннолетних детей</label>
            <select
              id="alimony-children"
              value={childrenCount}
              onChange={(e) => setChildrenCount(Number(e.target.value))}
            >
              {[1, 2, 3, 4, 5, 6, 7, 8, 9, 10].map((n) => (
                <option key={n} value={n}>{n} {plural(n, ['ребёнок', 'ребёнка', 'детей'])}</option>
              ))}
            </select>
            <div className="hint">Доля дохода: {shareLabel}. Суд может уменьшить или увеличить долю с учётом положения сторон.</div>
          </div>
          <div className="field">
            <label>Просроченные платежи (необязательно)</label>
            <div className="hint" style={{ marginBottom: '0.5rem' }}>Если алименты уже назначены судом и платежи задерживаются, добавьте каждый просроченный платёж: неустойка считается отдельно по каждому (Пленум ВС РФ № 56, п. 64).</div>
            {arrears.map((row) => (
              <div key={row.key} className="card" style={{ padding: '0.75rem', marginBottom: '0.75rem' }}>
                <div className="field">
                  <label>Сумма платежа, ₽</label>
                  <input
                    type="text"
                    inputMode="decimal"
                    placeholder="Например, 15 000"
                    value={row.amount}
                    onChange={(e) => updateArrears(row.key, { amount: e.target.value.replace(/[^0-9\s,.]/g, '') })}
                  />
                </div>
                <div className="field">
                  <label>Первый день просрочки</label>
                  <input
                    type="date"
                    min="2018-08-10"
                    value={row.start}
                    onChange={(e) => updateArrears(row.key, { start: e.target.value })}
                  />
                  <div className="hint">День после даты, когда платёж должен был поступить.</div>
                </div>
                <div className="field">
                  <label>День расчёта</label>
                  <input
                    type="date"
                    min="2018-08-10"
                    value={row.end}
                    onChange={(e) => updateArrears(row.key, { end: e.target.value })}
                  />
                  <div className="hint">День расчёта включается. Если долг ещё не погашен, укажите сегодняшний день: неустойка растёт каждый день.</div>
                </div>
                <button className="btn btn-ghost btn-sm" onClick={() => removeArrears(row.key)}>Убрать платёж</button>
              </div>
            ))}
            <button className="btn btn-outline btn-sm" onClick={addArrears}>+ Добавить просроченный платёж</button>
          </div>
          <button className="btn" onClick={submit} disabled={busy}>
            {busy ? 'Считаем…' : 'Рассчитать алименты'}
          </button>
        </div>
      )}

      {result && (
        <div className="card result-card" data-reveal style={{ marginBottom: '1.5rem' }}>
          <div className="result-head">
            <Users size={24} aria-hidden="true" />
            <div>
              <div className="result-figure">Алименты: {fmtMoney(result.monthly_amount)} в месяц</div>
              <p className="muted" style={{ marginBottom: 0 }}>Доход после НДФЛ: {fmtMoney(result.income)} · {result.children_count} {plural(result.children_count, ['ребёнок', 'ребёнка', 'детей'])} · доля {result.share} · на одного ребёнка: {fmtMoney(result.per_child)}</p>
            </div>
          </div>
          {result.arrears.length > 0 && (
            <>
              <p>Задолженность: <strong>{fmtMoney(result.total_debt)}</strong> · Неустойка: <strong>{fmtMoney(result.total_penalty)}</strong></p>
              <p>Итого к взысканию с учётом неустойки: <strong>{fmtMoney(result.total_due)}</strong></p>
              <table style={{ width: '100%', borderCollapse: 'collapse' }}>
                <thead>
                  <tr>
                    <th style={{ textAlign: 'left' }}>Платёж</th>
                    <th style={{ textAlign: 'left' }}>Просрочка</th>
                    <th style={{ textAlign: 'right' }}>Дней</th>
                    <th style={{ textAlign: 'right' }}>Неустойка</th>
                  </tr>
                </thead>
                <tbody>
                  {result.arrears.map((a, i) => (
                    <tr key={i}>
                      <td>{fmtMoney(a.amount)}</td>
                      <td>{fmtDate(a.start_date)} — {fmtDate(a.end_date)}</td>
                      <td style={{ textAlign: 'right' }}>{a.days}</td>
                      <td style={{ textAlign: 'right' }}><strong>{fmtMoney(a.penalty)}</strong></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </>
          )}
          {result.note && <p className="small muted">{result.note}</p>}
          <p className="small muted">Расчёт носит информационный характер: суд может изменить долю, взыскать алименты в твёрдой сумме (ст. 83 СК РФ) или уменьшить неустойку, если она явно несоразмерна. Перед обращением в суд сверьте действующую редакцию Семейного кодекса.</p>
        </div>
      )}

      {info && (
        <details className="card">
          <summary style={{ cursor: 'pointer' }}>Правовая база: ст. 81 и ст. 115 СК РФ</summary>
          <p className="small muted">{info.article}. {info.plenum}. {info.amendment}.</p>
          <ul>
            {info.shares.map((s) => (
              <li key={s.children_count}>{s.children_count} {plural(s.children_count, ['ребёнок', 'ребёнка', 'детей'])} — {s.share} дохода ({s.percent}%)</li>
            ))}
            <li>Неустойка — 0,1% от суммы просроченного платежа за каждый день просрочки (с 10.08.2018; до этой даты — 0,5%).</li>
            <li>Из заработка по алиментам может удерживаться до 70% (ФЗ № 229-ФЗ, ст. 99).</li>
          </ul>
          <p className="small muted">{info.note}</p>
        </details>
      )}
    </div>
  )
}
