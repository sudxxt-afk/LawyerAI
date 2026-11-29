import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { Check } from 'lucide-react'
import { api, backendDownMessage, ApiError, type Tariff } from '../api'
import { useAuth } from '../auth'
import { usePageReveal } from '../motion'

export function Pricing() {
  const { user, refreshUser } = useAuth()
  const pageRef = usePageReveal<HTMLDivElement>()
  const [tariffs, setTariffs] = useState<Tariff[]>([])
  const [loading, setLoading] = useState(true)
  const [msg, setMsg] = useState('')
  const [error, setError] = useState('')

  useEffect(() => {
    api.tariffs().then((t) => { if (t.length) setTariffs(t); setLoading(false) }).catch(() => setLoading(false))
  }, [])

  const choose = async (id: string) => {
    if (!user) { window.location.href = '/register'; return }
    try { await api.subscribe(id); await refreshUser(); setMsg('Тариф оформлен. Детали — в разделе «Тариф и оплата».') }
    catch (err) { setError(err instanceof ApiError ? err.message : backendDownMessage()) }
  }

  return (
    <div className="container page" ref={pageRef}>
      <div className="page-head" data-reveal>
        <h1>Тарифы LawyerAI</h1>
        <p className="muted">Выберите тариф под свои задачи. Лимиты обновляются ежедневно, документы — ежемесячно.</p>
      </div>
      {msg && <div className="alert alert-info">{msg}</div>}
      {error && <div className="alert alert-error">{error}</div>}
      {loading ? <p className="muted">Загрузка тарифов…</p> : tariffs.length === 0 ? (
        <p className="muted">Тарифы недоступны, backend не запущен. Цены и лимиты берутся только с сервера.</p>
      ) : (
        <div className="grid grid-4">
          {tariffs.map((t) => (
            <div key={t.id} className="card" data-reveal>
              <h3>{t.name}</h3>
              <p style={{ fontSize: '1.6rem', fontWeight: 800 }}>{t.price === 0 ? '0 ₽' : `${t.price.toLocaleString('ru-RU')} ₽/мес`}</p>
              <ul className="small" style={{ paddingLeft: 0, listStyle: 'none', display: 'grid', gap: '0.35rem' }}>
                <li style={{ display: 'flex', gap: '0.45rem', alignItems: 'flex-start' }}><Check size={15} aria-hidden="true" style={{ flex: 'none', marginTop: '0.2rem', color: 'var(--accent)' }} />{t.lawyer_per_day} запросов юристу в день</li>
                <li style={{ display: 'flex', gap: '0.45rem', alignItems: 'flex-start' }}><Check size={15} aria-hidden="true" style={{ flex: 'none', marginTop: '0.2rem', color: 'var(--accent)' }} />{t.general_per_day} общих запросов в день</li>
                <li style={{ display: 'flex', gap: '0.45rem', alignItems: 'flex-start' }}><Check size={15} aria-hidden="true" style={{ flex: 'none', marginTop: '0.2rem', color: 'var(--accent)' }} />{t.docs_per_month < 0 || t.docs_per_month >= 1000000 ? 'Документы без ограничений' : `${t.docs_per_month} документов в месяц`}</li>
                {(t.features ?? []).map((f) => <li key={f} style={{ display: 'flex', gap: '0.45rem', alignItems: 'flex-start' }}><Check size={15} aria-hidden="true" style={{ flex: 'none', marginTop: '0.2rem', color: 'var(--accent)' }} />{f}</li>)}
              </ul>
              <button className="btn btn-block" style={{ marginTop: '0.75rem' }} onClick={() => choose(t.id)} disabled={user?.tariff === t.id}>
                {user?.tariff === t.id ? <><Check size={15} aria-hidden="true" /> Текущий тариф</> : t.price === 0 ? 'Начать бесплатно' : 'Выбрать тариф'}
              </button>
            </div>
          ))}
        </div>
      )}
      <p className="small muted" style={{ marginTop: '1.5rem' }}>Оплата — картой онлайн. Автопродление можно отключить в любой момент в разделе «Тариф и оплата». <Link to="/offer">Публичная оферта</Link></p>
    </div>
  )
}

export function Billing() {
  const { user } = useAuth()
  const [tariffs, setTariffs] = useState<Tariff[]>([])
  const [invoices, setInvoices] = useState<{ id: string; date: string; amount: number; tariff: string; status: string; auto_renew?: boolean }[]>([])
  const [autorenew, setAutorenew] = useState<boolean | null>(null)
  const [error, setError] = useState('')
  const [msg, setMsg] = useState('')

  useEffect(() => {
    api.tariffs().then((t) => { if (t.length) setTariffs(t) }).catch(() => {})
    api.getInvoices().then((inv) => {
      setInvoices(inv)
      // Auto-renew state comes from the latest payment, not a hardcoded default.
      if (inv.length) setAutorenew(typeof inv[0].auto_renew === 'boolean' ? inv[0].auto_renew : true)
    }).catch((err) => setError(err instanceof ApiError && err.status === 0 ? backendDownMessage() : 'История платежей недоступна.'))
  }, [])

  const tariff = tariffs.find((t) => t.id === (user?.tariff || 'free')) || null
  const cancel = async () => {
    try { await api.cancelAutorenew(); setAutorenew(false); setMsg('Автопродление отключено. Тариф действует до конца оплаченного периода.') }
    catch { setError(backendDownMessage()) }
  }

  return (
    <div>
      <h1>Тариф и оплата</h1>
      {error && <div className="alert alert-warn">{error}</div>}
      {msg && <div className="alert alert-info">{msg}</div>}
      <div className="card" style={{ marginBottom: '1.5rem' }}>
        {tariff ? (
          <>
            <h3>Текущий тариф: {tariff.name}</h3>
            <p className="muted">{tariff.price === 0 ? 'Бесплатно' : `${tariff.price.toLocaleString('ru-RU')} ₽ в месяц`}</p>
            <p className="small">Лимиты: {tariff.lawyer_per_day} запросов юристу в день · {tariff.general_per_day} общих запросов в день · {tariff.docs_per_month < 0 || tariff.docs_per_month >= 1000000 ? 'документы без ограничений' : `${tariff.docs_per_month} документов в месяц`}</p>
          </>
        ) : (
          <p className="muted">Тарифы недоступны — backend не запущен. Цены и лимиты берутся только с сервера.</p>
        )}
        <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap', alignItems: 'center' }}>
          <Link className="btn" to="/pricing">Сменить тариф</Link>
          {tariff && tariff.price > 0 && autorenew === true && (
            <label style={{ display: 'flex', gap: '0.5rem', alignItems: 'center' }}>
              <input type="checkbox" checked={autorenew} onChange={() => cancel()} /> Автопродление
            </label>
          )}
          {tariff && tariff.price > 0 && autorenew === false && (
            <span className="small muted">Автопродление отключено. Включить его снова пока нельзя: подключение платёжного провайдера ещё не завершено.</span>
          )}
        </div>
      </div>
      <div className="card">
        <h3>История платежей</h3>
        {invoices.length === 0 ? (
          <div className="empty">Платежей пока нет.</div>
        ) : (
          <table className="table">
            <thead><tr><th>Дата</th><th>Тариф</th><th>Сумма</th><th>Статус</th></tr></thead>
            <tbody>{invoices.map((inv) => (
              <tr key={inv.id}><td>{new Date(inv.date).toLocaleDateString('ru-RU')}</td><td>{inv.tariff}</td><td>{inv.amount.toLocaleString('ru-RU')} ₽</td><td>{inv.status}</td></tr>
            ))}</tbody>
          </table>
        )}
      </div>
    </div>
  )
}
