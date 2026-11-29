import { useEffect, useState } from 'react'
import { NavLink, useParams } from 'react-router-dom'
import { Bell, Database, Download, FileText, MessageSquare, Palette, ShieldCheck, Trash2, User, type LucideIcon } from 'lucide-react'
import { api, backendDownMessage, ApiError } from '../api'
import { useAuth } from '../auth'
import { useToasts, ToastHost } from '../components/ui'
import { usePageReveal } from '../motion'

const USER_TYPE_LABELS: Record<string, string> = {
  individual: 'Частное лицо',
  ip: 'ИП',
  company: 'Компания',
  lawyer: 'Юрист',
}

const TABS: { id: string; label: string; icon: LucideIcon }[] = [
  { id: 'profile', label: 'Профиль', icon: User },
  { id: 'chats', label: 'Чаты', icon: MessageSquare },
  { id: 'documents', label: 'Документы', icon: FileText },
  { id: 'notifications', label: 'Уведомления', icon: Bell },
  { id: 'security', label: 'Безопасность', icon: ShieldCheck },
  { id: 'data', label: 'Данные', icon: Database },
  { id: 'appearance', label: 'Внешний вид', icon: Palette },
]

// Server stores chat_font_size as small/normal/large/xlarge; the UI shows px.
const FONT_PX_TO_NAME: Record<string, string> = { '14': 'small', '16': 'normal', '18': 'large', '20': 'xlarge' }
const FONT_NAME_TO_PX: Record<string, string> = { small: '14', normal: '16', large: '18', xlarge: '20' }

function asRecord(v: unknown): Record<string, unknown> {
  return v && typeof v === 'object' ? (v as Record<string, unknown>) : {}
}

export default function Settings() {
  const { tab = 'profile' } = useParams()
  const pageRef = usePageReveal<HTMLDivElement>()
  const { user, refreshUser, logout } = useAuth()
  const { toasts, push } = useToasts()
  const [name, setName] = useState(user?.name || '')
  const [email, setEmail] = useState(user?.email || '')
  const [fontSize, setFontSize] = useState(() => localStorage.getItem('lawyerai_fontsize') || '16')
  const [depth, setDepth] = useState('deep')
  const [format, setFormat] = useState('docx')
  const [notifyEmail, setNotifyEmail] = useState(true)
  const [notifyLimits, setNotifyLimits] = useState(true)
  const [settingsLoaded, setSettingsLoaded] = useState(false)
  const [sessions, setSessions] = useState<{ id: string; device: string; created_at: string }[]>([])
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  // 2FA
  const [totpSecret, setTotpSecret] = useState('')
  const [totpUrl, setTotpUrl] = useState('')
  const [totpCode, setTotpCode] = useState('')
  const [totpPassword, setTotpPassword] = useState('')
  const [backupCodes, setBackupCodes] = useState<string[]>([])
  const [totpBusy, setTotpBusy] = useState(false)
  // Смена пароля (M-F2): POST /auth/change-password. Backend при успехе
  // отзывает все сессии, включая текущую, — после успеха выходим и
  // отправляем пользователя на страницу входа.
  const [oldPassword, setOldPassword] = useState('')
  const [newPassword, setNewPassword] = useState('')
  const [newPassword2, setNewPassword2] = useState('')
  const [pwBusy, setPwBusy] = useState(false)
  const changePassword = async () => {
    if (!oldPassword || !newPassword) { setError('Введите текущий и новый пароль.'); return }
    if (newPassword.length < 8) { setError('Новый пароль должен быть не короче 8 символов.'); return }
    if (newPassword !== newPassword2) { setError('Новые пароли не совпадают.'); return }
    setPwBusy(true); setError('')
    try {
      await api.changePassword(oldPassword, newPassword)
      push('Пароль изменён. Все сессии завершены — войдите снова.')
      setOldPassword(''); setNewPassword(''); setNewPassword2('')
      logout()
      window.location.href = '/login'
    } catch (err) { setError(err instanceof ApiError ? err.message : backendDownMessage()) }
    finally { setPwBusy(false) }
  }

  useEffect(() => { setName(user?.name || ''); setEmail(user?.email || '') }, [user])
  useEffect(() => {
    if (tab === 'security') api.sessions().then(setSessions).catch(() => {})
  }, [tab])

  // Settings are loaded from the server once; toggles/selects start from
  // real values instead of hardcoded defaults (WEB-08).
  useEffect(() => {
    api.getSettings()
      .then((s) => {
        const notifications = asRecord(s.notifications)
        const chats = asRecord(s.chats)
        const documents = asRecord(s.documents)
        const appearance = asRecord(s.appearance)
        if (typeof notifications.email_receipts === 'boolean') setNotifyEmail(notifications.email_receipts)
        if (typeof notifications.email_tariff_end === 'boolean') setNotifyLimits(notifications.email_tariff_end)
        if (chats.search_depth === 'fast' || chats.search_depth === 'deep') setDepth(chats.search_depth)
        if (documents.default_format === 'docx' || documents.default_format === 'pdf') setFormat(documents.default_format)
        if (typeof appearance.chat_font_size === 'string' && FONT_NAME_TO_PX[appearance.chat_font_size]) {
          const px = FONT_NAME_TO_PX[appearance.chat_font_size]
          setFontSize(px)
          localStorage.setItem('lawyerai_fontsize', px)
          document.documentElement.style.setProperty('--font-size', `${px}px`)
        }
        setSettingsLoaded(true)
      })
      .catch(() => { /* keep local defaults; save still works */ })
  }, [])

  const save = async () => {
    setBusy(true); setError('')
    try {
      // M-F1: email is NOT sent — the backend ignores profile.email
      // (PUT /settings applies only name/company/inn/phone/region), so
      // sending it and toasting "saved" lied about the login email
      // changing. The field below is disabled with an honest note.
      await api.putSettings({
        profile: { name },
        notifications: { email_receipts: notifyEmail, email_tariff_end: notifyLimits },
        chats: { search_depth: depth },
        documents: { default_format: format },
        appearance: { theme: 'light', chat_font_size: FONT_PX_TO_NAME[fontSize] || 'normal' },
      })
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
    try {
      await api.exportData()
      push('Архив данных скачивается.')
    } catch (err) { push(err instanceof ApiError ? err.message : 'Выгрузка недоступна: сервер не запущен.') }
  }
  const deleteAccount = async () => {
    if (!window.confirm('Удалить аккаунт и все данные без возможности восстановления?')) return
    try { await api.deleteAccount(); logout(); window.location.href = '/' }
    catch { setError(backendDownMessage()) }
  }

  const startTotpSetup = async () => {
    // M-S3 (step-up): the backend requires the current password to
    // start 2FA setup — the setup response contains the TOTP secret.
    if (!totpPassword) { setError('Введите текущий пароль, чтобы начать настройку 2FA.'); return }
    setTotpBusy(true); setError('')
    try {
      const res = await api.setup2fa(totpPassword)
      setTotpSecret(res.secret)
      setTotpUrl(res.otpauth_url)
      setTotpPassword('')
    } catch (err) { setError(err instanceof ApiError ? err.message : backendDownMessage()) }
    finally { setTotpBusy(false) }
  }
  const confirmTotp = async () => {
    if (!totpCode.trim()) { setError('Введите код из приложения-аутентификатора.'); return }
    setTotpBusy(true); setError('')
    try {
      const res = await api.enable2fa(totpCode.trim())
      setBackupCodes(res.backup_codes || [])
      setTotpSecret(''); setTotpUrl(''); setTotpCode('')
      await refreshUser()
      push('Двухфакторная защита включена.')
    } catch (err) { setError(err instanceof ApiError ? err.message : backendDownMessage()) }
    finally { setTotpBusy(false) }
  }
  const disableTotp = async () => {
    if (!totpCode.trim()) { setError('Введите код из приложения-аутентификатора, чтобы отключить 2FA.'); return }
    setTotpBusy(true); setError('')
    try {
      await api.disable2fa(totpCode.trim())
      setBackupCodes([]); setTotpCode('')
      await refreshUser()
      push('Двухфакторная защита отключена.')
    } catch (err) { setError(err instanceof ApiError ? err.message : backendDownMessage()) }
    finally { setTotpBusy(false) }
  }

  return (
    <div ref={pageRef}>
      <ToastHost toasts={toasts} />
      <div className="page-head" data-reveal>
        <h1>Настройки</h1>
      </div>
      {error && <div className="alert alert-error">{error}</div>}
      <div className="tabs">
        {TABS.map((t) => {
          const TabIcon = t.icon
          return (
            <NavLink key={t.id} to={`/app/settings/${t.id}`} className={({ isActive }) => (isActive || (tab === t.id) ? 'active' : '')}><TabIcon size={15} aria-hidden="true" /> {t.label}</NavLink>
          )
        })}
      </div>

      {tab === 'profile' && (
        <div className="card" style={{ maxWidth: 560 }}>
          <div className="field"><label htmlFor="s-name">Имя</label>
            <input id="s-name" className="input" value={name} onChange={(e) => setName(e.target.value)} /></div>
          <div className="field"><label htmlFor="s-email">Электронная почта</label>
            <input id="s-email" className="input" type="email" value={email} disabled title="Смена адреса электронной почты пока недоступна" />
            <div className="hint">Смена адреса электронной почты пока недоступна: сервер не меняет email через настройки. Чтобы сменить почту, напишите администратору сервиса.</div></div>
          <div className="field"><label htmlFor="s-type">Тип пользователя</label>
            <input id="s-type" className="input" value={user?.user_type ? (USER_TYPE_LABELS[user.user_type] || user.user_type) : '—'} disabled /></div>
          <button className="btn" onClick={save} disabled={busy}>{busy ? 'Сохранение…' : 'Сохранить'}</button>
        </div>
      )}
      {tab === 'chats' && (
        <div className="card" style={{ maxWidth: 560 }}>
          <p className="muted">Настройки чатов применяются к новым диалогам.</p>
          <div className="field"><label htmlFor="s-depth">Глубина ответа юриста по умолчанию</label>
            <select id="s-depth" className="select" value={depth} onChange={(e) => setDepth(e.target.value)} disabled={!settingsLoaded}>
              <option value="fast">Быстрый</option><option value="deep">Глубокий</option>
            </select></div>
          <button className="btn" onClick={save} disabled={busy}>{busy ? 'Сохранение…' : 'Сохранить'}</button>
        </div>
      )}
      {tab === 'documents' && (
        <div className="card" style={{ maxWidth: 560 }}>
          <p className="muted">Форматы скачивания и хранение версий документов.</p>
          <div className="field"><label htmlFor="s-fmt">Формат скачивания по умолчанию</label>
            <select id="s-fmt" className="select" value={format} onChange={(e) => setFormat(e.target.value)} disabled={!settingsLoaded}>
              <option value="docx">DOCX</option><option value="pdf">PDF</option>
            </select></div>
          <button className="btn" onClick={save} disabled={busy}>{busy ? 'Сохранение…' : 'Сохранить'}</button>
        </div>
      )}
      {tab === 'notifications' && (
        <div className="card" style={{ maxWidth: 560 }}>
          <label style={{ display: 'block', marginBottom: '0.75rem' }}><input type="checkbox" checked={notifyEmail} onChange={(e) => setNotifyEmail(e.target.checked)} /> Письма на почту</label>
          <label style={{ display: 'block', marginBottom: '1rem' }}><input type="checkbox" checked={notifyLimits} onChange={(e) => setNotifyLimits(e.target.checked)} /> Уведомления о приближении к лимиту тарифа</label>
          <button className="btn" onClick={save} disabled={busy}>{busy ? 'Сохранение…' : 'Сохранить'}</button>
        </div>
      )}
      {tab === 'security' && (
        <div className="card" data-reveal style={{ maxWidth: 640 }}>
          <div className="card-head">
            <ShieldCheck size={20} aria-hidden="true" />
            <div className="card-head-text">
              <h3>Двухфакторная защита</h3>
            </div>
          </div>
          {user?.totp_enabled ? (
            <>
              <p className="muted">2FA включена: при входе требуется код из приложения-аутентификатора.</p>
              <div className="field"><label htmlFor="s-totp-off">Код из приложения, чтобы отключить 2FA</label>
                <input id="s-totp-off" className="input" inputMode="numeric" value={totpCode} onChange={(e) => setTotpCode(e.target.value.replace(/\D/g, '').slice(0, 8))} placeholder="6 цифр" /></div>
              <button className="btn btn-danger" onClick={disableTotp} disabled={totpBusy}>{totpBusy ? 'Отключение…' : 'Отключить 2FA'}</button>
            </>
          ) : (
            <>
              <p className="muted">2FA выключена. Включение: отсканируйте QR-код или введите секрет в приложении-аутентификаторе (Google Authenticator, Яндекс Ключ), затем подтвердите кодом.</p>
              {!totpSecret ? (
                <>
                  <div className="field"><label htmlFor="s-totp-pw">Текущий пароль — подтверждение для настройки 2FA</label>
                    <input id="s-totp-pw" className="input" type="password" value={totpPassword} onChange={(e) => setTotpPassword(e.target.value)} placeholder="Текущий пароль" autoComplete="current-password" /></div>
                  <button className="btn" onClick={startTotpSetup} disabled={totpBusy}>{totpBusy ? 'Подготовка…' : 'Включить 2FA'}</button>
                </>
              ) : (
                <>
                  <div className="field"><label>Секрет</label>
                    <p><code>{totpSecret}</code></p>
                    <p className="small muted">Ссылка для приложения: <a href={totpUrl}>{totpUrl}</a></p></div>
                  <div className="field"><label htmlFor="s-totp-on">Код из приложения</label>
                    <input id="s-totp-on" className="input" inputMode="numeric" value={totpCode} onChange={(e) => setTotpCode(e.target.value.replace(/\D/g, '').slice(0, 8))} placeholder="6 цифр" /></div>
                  <button className="btn" onClick={confirmTotp} disabled={totpBusy}>{totpBusy ? 'Включение…' : 'Подтвердить и включить'}</button>
                </>
              )}
            </>
          )}
          {backupCodes.length > 0 && (
            <div className="alert alert-warn" style={{ marginTop: '1rem' }}>
              <strong>Резервные коды — сохраните их, каждый работает один раз:</strong>
              <ul>{backupCodes.map((c) => <li key={c}><code>{c}</code></li>)}</ul>
            </div>
          )}
          <h3 style={{ marginTop: '1.5rem' }}>Активные сессии</h3>
          {sessions.length === 0 ? <p className="muted">Активные сессии недоступны или не загружены.</p> : sessions.map((s) => (
            <p key={s.id}>{s.device} · {new Date(s.created_at).toLocaleString('ru-RU')}{' '}
              <button className="btn btn-ghost btn-sm" onClick={async () => { try { await api.deleteSession(s.id); setSessions((p) => p.filter((x) => x.id !== s.id)) } catch { push('Не удалось завершить сессию.') } }}>Завершить</button></p>
          ))}
          <h3 style={{ marginTop: '1.5rem' }}>Смена пароля</h3>
          <div className="field"><label htmlFor="s-old-pw">Текущий пароль</label>
            <input id="s-old-pw" className="input" type="password" autoComplete="current-password" value={oldPassword} onChange={(e) => setOldPassword(e.target.value)} /></div>
          <div className="field"><label htmlFor="s-new-pw">Новый пароль</label>
            <input id="s-new-pw" className="input" type="password" autoComplete="new-password" value={newPassword} onChange={(e) => setNewPassword(e.target.value)} />
            <div className="hint">Минимум 8 символов. После смены пароля все сессии, включая текущую, будут завершены — нужно будет войти снова.</div></div>
          <div className="field"><label htmlFor="s-new-pw2">Новый пароль ещё раз</label>
            <input id="s-new-pw2" className="input" type="password" autoComplete="new-password" value={newPassword2} onChange={(e) => setNewPassword2(e.target.value)} /></div>
          <button className="btn" onClick={changePassword} disabled={pwBusy}>{pwBusy ? 'Смена пароля…' : 'Сменить пароль'}</button>
          <p className="small muted" style={{ marginTop: '0.75rem' }}>Забыли текущий пароль? <a href="/forgot">Восстановление по почте</a> — письмо придёт, когда отправка писем будет подключена; сейчас сервер честно вернёт ошибку.</p>
        </div>
      )}
      {tab === 'data' && (
        <div className="card" data-reveal style={{ maxWidth: 560 }}>
          <h3>Мои данные</h3>
          <p className="muted">Выгрузите все чаты, документы и настройки в архив или удалите аккаунт вместе со всеми данными.</p>
          <button className="btn btn-outline" onClick={exportData}><Download size={15} aria-hidden="true" /> Выгрузить мои данные</button>{' '}
          <button className="btn btn-danger" onClick={deleteAccount}><Trash2 size={15} aria-hidden="true" /> Удалить аккаунт</button>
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
          <button className="btn" onClick={save} disabled={busy}>{busy ? 'Сохранение…' : 'Сохранить'}</button>
        </div>
      )}
    </div>
  )
}
