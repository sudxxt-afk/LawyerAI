import { useEffect, useState } from 'react'
import { NavLink, useParams } from 'react-router-dom'
import { api, backendDownMessage, ApiError } from '../api'
import { useToasts, ToastHost } from '../components/ui'

const TABS = [
  { id: 'stats', label: 'Статистика' },
  { id: 'users', label: 'Пользователи' },
  { id: 'quality', label: 'Очередь качества' },
  { id: 'prompts', label: 'Промпты' },
  { id: 'models', label: 'Модели' },
  { id: 'sources', label: 'Источники' },
  { id: 'templates', label: 'Шаблоны' },
  { id: 'tariffs', label: 'Тарифы' },
]

export default function Admin() {
  const { section = 'stats' } = useParams()
  const { toasts, push } = useToasts()
  const [stats, setStats] = useState<{ users: number; chats_today: number; documents: number; reviews: number } | null>(null)
  const [users, setUsers] = useState<{ email: string; name?: string; tariff?: string; is_admin?: boolean }[]>([])
  const [quality, setQuality] = useState<{ id: string; question: string; answer: string; rating: number | null; created_at: string }[]>([])
  const [prompts, setPrompts] = useState<{ id: string; name: string; version: number; text: string }[]>([])
  const [adminSettings, setAdminSettings] = useState<Record<string, unknown>>({})
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  const [promptName, setPromptName] = useState('')
  const [promptText, setPromptText] = useState('')

  useEffect(() => {
    setLoading(true)
    Promise.allSettled([api.adminStats(), api.adminUsers(), api.adminQuality(), api.getPrompts(), api.getAdminSettings()])
      .then(([s, u, q, p, a]) => {
        if (s.status === 'fulfilled') setStats(s.value)
        if (u.status === 'fulfilled') setUsers(u.value)
        if (q.status === 'fulfilled') setQuality(q.value)
        if (p.status === 'fulfilled') setPrompts(p.value)
        if (a.status === 'fulfilled') setAdminSettings(a.value)
        if (s.status === 'rejected') setError(backendDownMessage())
        setLoading(false)
      })
  }, [])

  const savePrompt = async () => {
    if (!promptName.trim() || !promptText.trim()) { push('Заполните название и текст промпта.'); return }
    try { await api.createPrompt({ name: promptName.trim(), text: promptText.trim() }); push('Промпт сохранён как новая версия.'); setPromptName(''); setPromptText('') }
    catch (err) { push(err instanceof ApiError ? err.message : backendDownMessage()) }
  }
  const saveAdminSettings = async () => {
    try { await api.putSettings(adminSettings); push('Настройки администратора сохранены.') }
    catch { push(backendDownMessage()) }
  }

  return (
    <div>
      <ToastHost toasts={toasts} />
      <h1>Панель администратора</h1>
      {error && <div className="alert alert-warn">{error} Раздел доступен только администраторам; данные требуют запущенного backend.</div>}
      <div className="tabs">
        {TABS.map((t) => (
          <NavLink key={t.id} to={`/admin/${t.id}`} className={({ isActive }) => (isActive || section === t.id ? 'active' : '')}>{t.label}</NavLink>
        ))}
      </div>
      {loading ? <p className="muted">Загрузка данных…</p> : (
        <>
          {section === 'stats' && (
            <div className="stat-grid">
              <div className="card"><div className="stat-num">{stats?.users ?? '—'}</div><p className="muted small">Пользователей</p></div>
              <div className="card"><div className="stat-num">{stats?.chats_today ?? '—'}</div><p className="muted small">Чатов сегодня</p></div>
              <div className="card"><div className="stat-num">{stats?.documents ?? '—'}</div><p className="muted small">Документов</p></div>
              <div className="card"><div className="stat-num">{stats?.reviews ?? '—'}</div><p className="muted small">Проверок договоров</p></div>
            </div>
          )}
          {section === 'users' && (
            <div className="card" style={{ padding: 0, overflowX: 'auto' }}>
              {users.length === 0 ? <div className="empty">Пользователей не найдено.</div> : (
                <table className="table"><thead><tr><th>Имя</th><th>Email</th><th>Тариф</th><th>Роль</th></tr></thead>
                <tbody>{users.map((u) => <tr key={u.email}><td>{u.name || '—'}</td><td>{u.email}</td><td>{u.tariff || 'free'}</td><td>{u.is_admin ? 'Администратор' : 'Пользователь'}</td></tr>)}</tbody></table>
              )}
            </div>
          )}
          {section === 'quality' && (
            quality.length === 0 ? <div className="card empty">Очередь качества пуста.</div> : quality.map((q) => (
              <div key={q.id} className="card" style={{ marginBottom: '1rem' }}>
                <p><strong>Вопрос:</strong> {q.question}</p>
                <p className="small muted">{q.answer}</p>
                <p className="small">Оценка: {q.rating === null ? 'нет' : q.rating} · {new Date(q.created_at).toLocaleString('ru-RU')}</p>
              </div>
            ))
          )}
          {section === 'prompts' && (
            <div>
              {prompts.length === 0 ? <div className="card empty">Промптов пока нет.</div> : prompts.map((p) => (
                <div key={p.id} className="card" style={{ marginBottom: '1rem' }}><strong>{p.name}</strong> <span className="badge">v{p.version}</span><p className="small muted" style={{ whiteSpace: 'pre-wrap' }}>{p.text}</p></div>
              ))}
              <div className="card">
                <h3>Новый промпт</h3>
                <div className="field"><label htmlFor="pr-name">Название</label><input id="pr-name" className="input" value={promptName} onChange={(e) => setPromptName(e.target.value)} /></div>
                <div className="field"><label htmlFor="pr-text">Текст</label><textarea id="pr-text" className="textarea" rows={5} value={promptText} onChange={(e) => setPromptText(e.target.value)} /></div>
                <button className="btn" onClick={savePrompt}>Сохранить промпт</button>
              </div>
            </div>
          )}
          {section === 'models' && (
            <div className="card" style={{ maxWidth: 640 }}>
              <h3>Модели</h3>
              <p className="muted small">Модель ответов задаётся в конфигурации backend (OPENROUTER_MODEL). Здесь — текущие значения из настроек администратора.</p>
              <pre className="small" style={{ whiteSpace: 'pre-wrap', background: 'var(--bg-soft)', padding: '1rem', borderRadius: 8 }}>{JSON.stringify(adminSettings.models || adminSettings, null, 2)}</pre>
              <button className="btn" onClick={saveAdminSettings}>Сохранить</button>
            </div>
          )}
          {section === 'sources' && (
            <div className="card" style={{ maxWidth: 640 }}>
              <h3>Белый список источников поиска</h3>
              <p className="small muted">pravo.gov.ru, publication.pravo.gov.ru, vsrf.ru, ksrf.ru, sudact.ru, kad.arbitr.ru, nalog.gov.ru, rostrud.gov.ru, rospotrebnadzor.ru, cbr.ru, mintrud.gov.ru, duma.gov.ru, government.ru. P3 (только открытые разделы, для сверки): consultant.ru, base.garant.ru</p>
              <p className="small">Форумы, блоги, пересказы новостей и агрегаторы в поиск не попадают.</p>
              <pre className="small" style={{ whiteSpace: 'pre-wrap', background: 'var(--bg-soft)', padding: '1rem', borderRadius: 8 }}>{JSON.stringify(adminSettings.whitelist || adminSettings, null, 2)}</pre>
            </div>
          )}
          {section === 'templates' && (
            <div className="card"><h3>Шаблоны договоров</h3><p className="muted">Шаблоны управляются в backend (каталог шаблонов). <a href="/app/contracts">Открыть каталог →</a></p></div>
          )}
          {section === 'tariffs' && (
            <div className="card"><h3>Тарифы</h3><p className="muted">Тарифы задаются в настройках администратора backend. <a href="/pricing">Открыть страницу тарифов →</a></p>
            <pre className="small" style={{ whiteSpace: 'pre-wrap', background: 'var(--bg-soft)', padding: '1rem', borderRadius: 8 }}>{JSON.stringify(adminSettings.tariffs || adminSettings, null, 2)}</pre></div>
          )}
        </>
      )}
    </div>
  )
}
