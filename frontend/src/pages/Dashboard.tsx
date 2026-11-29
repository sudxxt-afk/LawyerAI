import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { FileSearch, FileText, MessageSquare, Scale } from 'lucide-react'
import { api, backendDownMessage, type Chat, type DocItem, type Tariff } from '../api'
import { useAuth } from '../auth'
import { EmptyState } from '../components/ui'
import { usePageReveal } from '../motion'

export default function Dashboard() {
  const { user } = useAuth()
  const pageRef = usePageReveal<HTMLDivElement>()
  const [chats, setChats] = useState<Chat[]>([])
  const [docs, setDocs] = useState<DocItem[]>([])
  const [tariffs, setTariffs] = useState<Tariff[]>([])
  const [usage, setUsage] = useState<Record<string, unknown> | null | undefined>(undefined)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    Promise.allSettled([api.listChats(), api.listDocuments(), api.tariffs(), api.getUsage()]).then(([c, d, t, u]) => {
      if (c.status === 'fulfilled') setChats(c.value)
      if (d.status === 'fulfilled') setDocs(d.value)
      if (t.status === 'fulfilled') setTariffs(t.value)
      if (u.status === 'fulfilled') setUsage(u.value)
      if (c.status === 'rejected' && d.status === 'rejected') setError(backendDownMessage())
      setLoading(false)
    })
  }, [])

  const tariff = tariffs.find((t) => t.id === (user?.tariff || 'free')) || null
  const fmtDate = (s?: string) => (s ? new Date(s).toLocaleDateString('ru-RU') : '—')
  // Remaining balance, when the backend reports it; keys are read
  // defensively because the usage endpoint is new.
  const num = (v: unknown) => (typeof v === 'number' ? v : null)
  const rem = (used: unknown, limit: unknown) => {
    const u = num(used); const l = num(limit)
    if (u === null || l === null) return null
    return l < 0 ? 'без ограничений' : String(Math.max(0, l - u))
  }
  const usageRows: { label: string; value: string | null }[] = usage ? [
    { label: 'Запросов юристу осталось', value: rem(usage.lawyer_used, usage.lawyer_limit) },
    { label: 'Общих запросов осталось', value: rem(usage.general_used, usage.general_limit) },
    { label: 'Документов осталось', value: rem(usage.docs_used, usage.docs_limit) },
  ] : []

  return (
    <div ref={pageRef}>
      <div className="page-head" data-reveal>
        <h1>Здравствуйте{user?.name ? `, ${user.name}` : ''}</h1>
      </div>
      {error && <div className="alert alert-warn">{error} Данные ниже могут быть недоступны, пока backend не запущен.</div>}

      <div className="grid grid-3" style={{ marginBottom: '1.5rem' }}>
        <Link className="card mode-card" data-reveal to="/app/lawyer" style={{ color: 'var(--text)' }}>
          <div className="card-head">
            <Scale size={20} aria-hidden="true" />
            <div className="card-head-text">
              <h3>Спросить юриста</h3>
              <p className="small muted">Ответ с нормами закона и судебной практикой</p>
            </div>
          </div>
        </Link>
        <Link className="card mode-card" data-reveal to="/app/contracts" style={{ color: 'var(--text)' }}>
          <div className="card-head">
            <FileText size={20} aria-hidden="true" />
            <div className="card-head-text">
              <h3>Составить договор</h3>
              <p className="small muted">Анкета за 10 минут, DOCX и PDF</p>
            </div>
          </div>
        </Link>
        <Link className="card mode-card" data-reveal to="/app/review" style={{ color: 'var(--text)' }}>
          <div className="card-head">
            <FileSearch size={20} aria-hidden="true" />
            <div className="card-head-text">
              <h3>Проверить договор</h3>
              <p className="small muted">Риски, нормы закона, отчёт в PDF</p>
            </div>
          </div>
        </Link>
      </div>

      <div className="grid grid-2">
        <div className="card" data-reveal>
          <h3>Недавние чаты</h3>
          {loading ? <p className="muted">Загрузка…</p> : chats.length === 0 ? (
            <EmptyState icon={MessageSquare} title="Чатов пока нет">
              <p><Link to="/app/lawyer">Начните первый чат с юристом</Link></p>
            </EmptyState>
          ) : chats.slice(0, 5).map((c) => (
            <p key={c.id}><Link to={c.mode === 'lawyer' ? `/app/lawyer?chat=${c.id}` : `/app/chat?chat=${c.id}`}>{c.title || 'Чат без названия'}</Link><br /><span className="small muted">{c.mode === 'lawyer' ? 'Юрист' : 'Обычный чат'} · {fmtDate(c.updated_at || c.created_at)}</span></p>
          ))}
        </div>
        <div className="card" data-reveal>
          <h3>Недавние документы</h3>
          {loading ? <p className="muted">Загрузка…</p> : docs.length === 0 ? (
            <EmptyState icon={FileText} title="Документов пока нет">
              <p><Link to="/app/contracts">Составить первый договор</Link></p>
            </EmptyState>
          ) : docs.slice(0, 5).map((d) => (
            <p key={d.id}><Link to="/app/documents">{d.name}</Link><br /><span className="small muted">{d.type} · v{d.version} · {fmtDate(d.created_at)}</span></p>
          ))}
        </div>
      </div>

      <div className="card" data-reveal style={{ marginTop: '1.5rem' }}>
        {tariff ? (
          <>
            <h3>Тариф: {tariff.name}</h3>
            <p className="muted small">Лимиты на сегодня: {tariff.lawyer_per_day} запросов юристу · {tariff.general_per_day} общих запросов · {tariff.docs_per_month < 0 || tariff.docs_per_month >= 1000000 ? 'документы без ограничений' : `${tariff.docs_per_month} документов в месяц`}.</p>
            {usageRows.length > 0 ? (
              <div className="stat-list">
                {usageRows.map((r) => (
                  <div key={r.label}><span className="stat-label">{r.label}</span><span className="stat-value">{r.value ?? '—'}</span></div>
                ))}
              </div>
            ) : (
              <p className="muted small">Точный остаток пока недоступен. Учёт использования ещё не подключён на сервере.</p>
            )}
          </>
        ) : (
          <p className="muted">Тарифы недоступны, backend не запущен. Цены и лимиты берутся только с сервера.</p>
        )}
        <div style={{ marginTop: '1rem' }}>
          <Link className="btn btn-outline btn-sm" to="/pricing">Сменить тариф</Link>{' '}
          <Link className="btn btn-ghost btn-sm" to="/app/billing">Тариф и оплата</Link>
        </div>
      </div>
    </div>
  )
}
