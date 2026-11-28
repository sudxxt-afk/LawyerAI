import { useEffect, useState } from 'react'
import { NavLink, useParams } from 'react-router-dom'
import { api, backendDownMessage, ApiError } from '../api'
import { useAuth } from '../auth'
import { useToasts, ToastHost } from '../components/ui'

const USER_TYPE_LABELS: Record<string, string> = {
  individual: 'Частное лицо',
  ip: 'ИП',
  company: 'Компания',
  lawyer: 'Юрист',
}

const TABS = [
  { id: 'profile', label: 'Профиль' },
  { id: 'chats', label: 'Чаты' },
  { id: 'documents', label: 'Документы' },
  { id: 'notifications', label: 'Уведомления' },
  { id: 'security', label: 'Безопасность' },
  { id: 'data', label: 'Данные' },
  { id: 'appearance', label: 'Внешний вид' },
]

export default function Settings() {
  const { tab = 'profile' } = useParams()
  const { user, refreshUser, logout } = useAuth()
  const { toasts, push } = useToasts()
  const [name, setName] = useState(user?.name || '')
  const [email, setEmail] = useState(user?.email || '')
  const [fontSize, setFontSize] = useState(() => localStorage.getItem('lawyerai_fontsize') || '16')
  const [notifyEmail, setNotifyEmail] = useState(true)
  const [notifyLimits, setNotifyLimits] = useState(true)
  const [sessions, setSessions] = useState<{ id: string; device: string; created_at: string }[]>([])
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => { setName(user?.name || ''); setEmail(user?.email || '') }, [user])
  useEffect(() => {
    if (tab === 'security') api.sessions().then(setSessions).catch(() => {})
  }, [tab])

  const save = async () => {
    setBusy(true); setError('')
    try {
      await api.putSettings({ name, email, notifications: { email: notifyEmail, limits: notifyLimits } })
      await refreshUser()
      push('Настройки сохранены.')
    } catch (err) { setError(err instanceof ApiError ? err.message : backendDownMessage()) }
    finally { setBusy(false) }
  }
  const applyFont = (v: string) => {
    setFontSize(v)
    localStorage.setItem('lawyerai_fontsize', v)
    document.documentElement.style.setProperty('--font-size', `${v}px`)
  }
  const exportData = async () => {
    try { await api.exportData(); push('Архив данных запрошен. Ссылка придёт на почту.') }
    catch { push('Выгрузка недоступна: сервер не запущен.') }
  }
  const deleteAccount = async () => {
    if (!window.confirm('Удалить аккаунт и все данные без возможности восстановления?')) return
    try { await api.deleteAccount(); logout(); window.location.href = '/' }
    catch { setError(backendDownMessage()) }
  }

  return (
    <div>
      <ToastHost toasts={toasts} />
      <h1>Настройки</h1>
      {error && <div className="alert alert-error">{error}</div>}
      <div className="tabs">
        {TABS.map((t) => (
          <NavLink key={t.id} to={`/app/settings/${t.id}`} className={({ isActive }) => (isActive || (tab === t.id) ? 'active' : '')}>{t.label}</NavLink>
        ))}
      </div>

      {tab === 'profile' && (
        <div className="card" style={{ maxWidth: 560 }}>
          <div className="field"><label htmlFor="s-name">Имя</label>
            <input id="s-name" className="input" value={name} onChange={(e) => setName(e.target.value)} /></div>
          <div className="field"><label htmlFor="s-email">Электронная почта</label>
            <input id="s-email" className="input" type="email" value={email} onChange={(e) => setEmail(e.target.value)} /></div>
          <div className="field"><label htmlFor="s-type">Тип пользователя</label>
            <input id="s-type" className="input" value={user?.user_type ? (USER_TYPE_LABELS[user.user_type] || user.user_type) : '—'} disabled /></div>
          <button className="btn" onClick={save} disabled={busy}>{busy ? 'Сохранение…' : 'Сохранить'}</button>
        </div>
      )}
      {tab === 'chats' && (
        <div className="card" style={{ maxWidth: 560 }}>
          <p className="muted">Настройки чатов применяются к новым диалогам.</p>
          <div className="field"><label htmlFor="s-depth">Глубина ответа юриста по умолчанию</label>
            <select id="s-depth" className="select" defaultValue="deep"><option value="fast">Быстрый</option><option value="deep">Глубокий</option></select></div>
          <div className="field"><label htmlFor="s-area">Область по умолчанию</label>
            <select id="s-area" className="select" defaultValue="all"><option value="all">Все</option><option value="norms">Нормы</option><option value="practice">Практика</option></select></div>
          <button className="btn" onClick={save}>Сохранить</button>
        </div>
      )}
      {tab === 'documents' && (
        <div className="card" style={{ maxWidth: 560 }}>
          <p className="muted">Форматы скачивания и хранение версий документов.</p>
          <div className="field"><label htmlFor="s-fmt">Формат скачивания по умолчанию</label>
            <select id="s-fmt" className="select" defaultValue="docx"><option value="docx">DOCX</option><option value="pdf">PDF</option></select></div>
          <button className="btn" onClick={save}>Сохранить</button>
        </div>
      )}
      {tab === 'notifications' && (
        <div className="card" style={{ maxWidth: 560 }}>
          <label style={{ display: 'block', marginBottom: '0.75rem' }}><input type="checkbox" checked={notifyEmail} onChange={(e) => setNotifyEmail(e.target.checked)} /> Письма на почту</label>
          <label style={{ display: 'block', marginBottom: '1rem' }}><input type="checkbox" checked={notifyLimits} onChange={(e) => setNotifyLimits(e.target.checked)} /> Уведомления о приближении к лимиту тарифа</label>
          <button className="btn" onClick={save}>Сохранить</button>
        </div>
      )}
      {tab === 'security' && (
        <div className="card" style={{ maxWidth: 640 }}>
          <h3>Активные сессии</h3>
          {sessions.length === 0 ? <p className="muted">Активные сессии недоступны или не загружены.</p> : sessions.map((s) => (
            <p key={s.id}>{s.device} · {new Date(s.created_at).toLocaleString('ru-RU')}{' '}
              <button className="btn btn-ghost btn-sm" onClick={async () => { try { await api.deleteSession(s.id); setSessions((p) => p.filter((x) => x.id !== s.id)) } catch { push('Не удалось завершить сессию.') } }}>Завершить</button></p>
          ))}
          <h3 style={{ marginTop: '1.5rem' }}>Смена пароля</h3>
          <p className="small muted">Ссылка для сброса пароля отправляется на почту. <a href="/forgot">Запросить сброс пароля</a></p>
        </div>
      )}
      {tab === 'data' && (
        <div className="card" style={{ maxWidth: 560 }}>
          <h3>Мои данные</h3>
          <p className="muted">Выгрузите все чаты, документы и настройки в архив или удалите аккаунт вместе со всеми данными.</p>
          <button className="btn btn-outline" onClick={exportData}>Выгрузить мои данные</button>{' '}
          <button className="btn btn-danger" onClick={deleteAccount}>Удалить аккаунт</button>
        </div>
      )}
      {tab === 'appearance' && (
        <div className="card" style={{ maxWidth: 560 }}>
          <div className="field"><label htmlFor="s-theme">Тема оформления</label>
            <select id="s-theme" className="select" defaultValue="light"><option value="light">Светлая</option></select>
            <div className="hint">Доступна только светлая тема.</div></div>
          <div className="field"><label htmlFor="s-font">Размер шрифта</label>
            <select id="s-font" className="select" value={fontSize} onChange={(e) => applyFont(e.target.value)}>
              <option value="14">Маленький (14)</option>
              <option value="16">Обычный (16)</option>
              <option value="18">Крупный (18)</option>
              <option value="20">Очень крупный (20)</option>
            </select></div>
          <button className="btn" onClick={() => push('Настройки внешнего вида сохранены.')}>Сохранить</button>
        </div>
      )}
    </div>
  )
}
