import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, backendDownMessage, type Chat, type DocItem, type Tariff } from '../api'
import { useAuth } from '../auth'

export default function Dashboard() {
  const { user } = useAuth()
  const [chats, setChats] = useState<Chat[]>([])
  const [docs, setDocs] = useState<DocItem[]>([])
  const [tariffs, setTariffs] = useState<Tariff[]>([])
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    Promise.allSettled([api.listChats(), api.listDocuments(), api.tariffs()]).then(([c, d, t]) => {
      if (c.status === 'fulfilled') setChats(c.value)
      if (d.status === 'fulfilled') setDocs(d.value)
      if (t.status === 'fulfilled') setTariffs(t.value)
      if (c.status === 'rejected' && d.status === 'rejected') setError(backendDownMessage())
      setLoading(false)
    })
  }, [])

  const tariff = tariffs.find((t) => t.id === (user?.tariff || 'free')) || null
  const fmtDate = (s?: string) => (s ? new Date(s).toLocaleDateString('ru-RU') : '—')

  return (
    <div>
      <h1>Здравствуйте{user?.name ? `, ${user.name}` : ''}</h1>
      <p className="muted">Что нужно сделать сегодня?</p>
      {error && <div className="alert alert-warn">{error} Данные ниже могут быть недоступны, пока backend не запущен.</div>}

      <div className="grid grid-3" style={{ marginBottom: '1.5rem' }}>
        <Link className="card mode-card" to="/app/lawyer" style={{ color: 'var(--text)' }}>
          <div className="mode-icon">§</div><h3>Спросить юриста</h3>
          <p className="small muted">Ответ с нормами закона и судебной практикой</p>
        </Link>
        <Link className="card mode-card" to="/app/contracts" style={{ color: 'var(--text)' }}>
          <div className="mode-icon">▤</div><h3>Составить договор</h3>
          <p className="small muted">Анкета за 10 минут, DOCX и PDF</p>
        </Link>
        <Link className="card mode-card" to="/app/review" style={{ color: 'var(--text)' }}>
          <div className="mode-icon">✓</div><h3>Проверить договор</h3>
          <p className="small muted">Риски, нормы закона, отчёт в PDF</p>
        </Link>
      </div>

      <div className="grid grid-2">
        <div className="card">
          <h3>Недавние чаты</h3>
          {loading ? <p className="muted">Загрузка…</p> : chats.length === 0 ? (
            <div className="empty">Чатов пока нет. <br /><Link to="/app/lawyer">Начните первый чат с юристом</Link></div>
          ) : chats.slice(0, 5).map((c) => (
            <p key={c.id}><Link to={c.mode === 'lawyer' ? '/app/lawyer' : '/app/chat'}>{c.title || 'Чат без названия'}</Link><br /><span className="small muted">{c.mode === 'lawyer' ? 'Юрист' : 'Обычный чат'} · {fmtDate(c.updated_at || c.created_at)}</span></p>
          ))}
        </div>
        <div className="card">
          <h3>Недавние документы</h3>
          {loading ? <p className="muted">Загрузка…</p> : docs.length === 0 ? (
            <div className="empty">Документов пока нет. <br /><Link to="/app/contracts">Составить первый договор</Link></div>
          ) : docs.slice(0, 5).map((d) => (
            <p key={d.id}><Link to="/app/documents">{d.name}</Link><br /><span className="small muted">{d.type} · v{d.version} · {fmtDate(d.created_at)}</span></p>
          ))}
        </div>
      </div>

      <div className="card" style={{ marginTop: '1.5rem' }}>
        {tariff ? (
          <>
            <h3>Тариф: {tariff.name}</h3>
            <p className="muted small">Лимиты на сегодня: {tariff.lawyer_per_day} запросов юристу · {tariff.general_per_day} общих запросов · {tariff.docs_per_month >= 1000000 ? 'документы без ограничений' : `${tariff.docs_per_month} документов в месяц`}. Точный остаток запросов появится, когда backend запущен.</p>
          </>
        ) : (
          <p className="muted">Тарифы недоступны — backend не запущен. Цены и лимиты берутся только с сервера.</p>
        )}
        <Link className="btn btn-outline btn-sm" to="/pricing">Сменить тариф</Link>{' '}
        <Link className="btn btn-ghost btn-sm" to="/app/billing">Тариф и оплата</Link>
      </div>
    </div>
  )
}
