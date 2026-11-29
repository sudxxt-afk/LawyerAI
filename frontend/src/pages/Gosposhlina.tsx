import { useEffect, useState } from 'react'
import { Receipt } from 'lucide-react'
import { api, backendDownMessage, ApiError } from '../api'
import type { GosposhlinaKind, GosposhlinaResult } from '../api'
import { usePageReveal } from '../motion'

function fmtMoney(n: number): string {
  return `${new Intl.NumberFormat('ru-RU').format(n)} ₽`
}

function payerLabel(p: 'individual' | 'legal'): string {
  return p === 'legal' ? 'Юридическое лицо' : 'Физическое лицо'
}

export default function Gosposhlina() {
  const pageRef = usePageReveal<HTMLDivElement>()
  const [kinds, setKinds] = useState<GosposhlinaKind[]>([])
  const [kindId, setKindId] = useState('')
  const [payer, setPayer] = useState<'individual' | 'legal'>('individual')
  const [amount, setAmount] = useState('')
  const [result, setResult] = useState<GosposhlinaResult | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  // Retryable list load: if listGosposhlina() fails the kind select was
  // empty, the button disabled, and there was no way out but reload.
  const [loadFailed, setLoadFailed] = useState(false)

  const loadKinds = () => {
    setLoading(true); setLoadFailed(false); setError('')
    api.listGosposhlina()
      .then((list) => { setKinds(list); if (list.length) setKindId(list[0].id) })
      .catch(() => { setLoadFailed(true); setError(backendDownMessage()) })
      .finally(() => setLoading(false))
  }

  useEffect(loadKinds, [])

  const selected = kinds.find((k) => k.id === kindId)

  const submit = async () => {
    if (!kindId) { setError('Выберите вид обращения.'); return }
    const amountNum = selected?.needs_amount ? Number(amount.replace(/\s/g, '')) : undefined
    if (selected?.needs_amount && (!Number.isInteger(amountNum) || (amountNum as number) <= 0)) {
      setError('Введите цену иска — целое число рублей больше 0.')
      return
    }
    setBusy(true); setError(''); setResult(null)
    try {
      setResult(await api.calculateGosposhlina(
        kindId,
        amountNum,
        selected?.payers ? payer : undefined,
      ))
    } catch (err) {
      setError(err instanceof ApiError ? err.message : backendDownMessage())
    } finally { setBusy(false) }
  }

  return (
    <div ref={pageRef}>
      <div className="page-head" data-reveal>
        <h1>Калькулятор госпошлины</h1>
        <p className="muted">Выберите вид обращения в суд. Сервис посчитает госпошлину по НК РФ (ст. 333.19 и 333.21 в редакции закона № 259-ФЗ, действуют с 09.09.2024) и покажет пошаговый расчёт. Неверная сумма пошлины — иск оставят без движения.</p>
      </div>
      {error && <div className="alert alert-error">{error}</div>}
      {loading ? (
        <div className="card"><p className="muted">Загрузка видов расчёта…</p></div>
      ) : loadFailed ? (
        <div className="card empty">
          <p><strong>Не удалось загрузить виды расчёта</strong></p>
          <p>Проверьте, что backend запущен, и попробуйте ещё раз.</p>
          <button className="btn btn-outline btn-sm" onClick={loadKinds}>Повторить загрузку</button>
        </div>
      ) : (
        <div className="card" data-reveal style={{ marginBottom: '1.5rem' }}>
          <div className="field">
            <label htmlFor="gosposhlina-kind">Вид обращения</label>
            <select id="gosposhlina-kind" value={kindId} onChange={(e) => setKindId(e.target.value)}>
              {kinds.map((k) => (
                <option key={k.id} value={k.id}>{k.title} ({k.article})</option>
              ))}
            </select>
            {selected && <div className="hint">{selected.description}</div>}
          </div>
          {selected?.payers && (
            <div className="field">
              <label htmlFor="gosposhlina-payer">Кто подаёт</label>
              <select id="gosposhlina-payer" value={payer} onChange={(e) => setPayer(e.target.value as 'individual' | 'legal')}>
                {selected.payers.map((p) => (
                  <option key={p} value={p}>{payerLabel(p)}</option>
                ))}
              </select>
            </div>
          )}
          {selected?.needs_amount && (
            <div className="field">
              <label htmlFor="gosposhlina-amount">Цена иска, ₽</label>
              <input
                id="gosposhlina-amount"
                type="text"
                inputMode="numeric"
                placeholder="Например, 250 000"
                value={amount}
                onChange={(e) => setAmount(e.target.value.replace(/[^0-9\s]/g, ''))}
              />
              <div className="hint">Только имущественные иски: пошлина считается от цены иска.</div>
            </div>
          )}
          <button className="btn" onClick={submit} disabled={busy || !kindId}>
            {busy ? 'Считаем…' : 'Рассчитать пошлину'}
          </button>
        </div>
      )}

      {result && (
        <div className="card result-card" data-reveal>
          <div className="result-head">
            <Receipt size={24} aria-hidden="true" />
            <div>
              <div className="result-figure">Госпошлина: {fmtMoney(result.fee)}</div>
              <p className="muted" style={{ marginBottom: 0 }}>{result.title} · {result.article}</p>
            </div>
          </div>
          {result.amount !== null && <p>Цена иска: {fmtMoney(result.amount)}</p>}
          {result.max_fee !== undefined && (
            <p className="muted">Максимальный размер пошлины — {fmtMoney(result.max_fee)}.</p>
          )}
          <ul>
            {result.breakdown.map((b, i) => (
              <li key={i}>
                {b.value < 0 ? (
                  <>Снижено до максимума на <strong>{fmtMoney(-b.value)}</strong></>
                ) : (
                  <>{b.label} — <strong>{fmtMoney(b.value)}</strong></>
                )}
              </li>
            ))}
          </ul>
          {result.note && <p className="small muted">{result.note}</p>}
          <p className="small muted">Расчёт носит информационный характер: ставки сверены с НК РФ в редакции закона № 259-ФЗ. Перед оплатой проверьте актуальную редакцию статьи и реквизиты суда; льготы (ст. 333.36 НК РФ) калькулятор не учитывает.</p>
        </div>
      )}
    </div>
  )
}
