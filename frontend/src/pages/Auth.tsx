import { useState, type FormEvent } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useAuth } from '../auth'
import { ApiError, api } from '../api'

export function AuthShell({ title, subtitle, children }: { title: string; subtitle?: string; children: React.ReactNode }) {
  return (
    <div className="container">
      <div className="auth-wrap">
        <div className="logo-big"><img src="/logo.webp" alt="LawyerAI" /></div>
        <h1 style={{ textAlign: 'center' }}>{title}</h1>
        {subtitle && <p className="muted" style={{ textAlign: 'center' }}>{subtitle}</p>}
        <div className="card">{children}</div>
      </div>
    </div>
  )
}

export function Login() {
  const { login } = useAuth()
  const nav = useNavigate()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const submit = async (e: FormEvent) => {
    e.preventDefault()
    setError(''); setBusy(true)
    try { await login(email.trim(), password); nav('/app') }
    catch (err) { setError(err instanceof ApiError ? err.message : 'Не удалось войти. Проверьте данные и попробуйте снова.') }
    finally { setBusy(false) }
  }
  return (
    <AuthShell title="Вход в LawyerAI">
      <form onSubmit={submit}>
        {error && <div className="alert alert-error">{error}</div>}
        <div className="field"><label htmlFor="email">Электронная почта</label>
          <input id="email" className="input" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} placeholder="you@example.ru" autoComplete="email" /></div>
        <div className="field"><label htmlFor="password">Пароль</label>
          <input id="password" className="input" type="password" required value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" /></div>
        <button className="btn btn-block" disabled={busy}>{busy ? 'Вход…' : 'Войти'}</button>
      </form>
      <p className="small" style={{ marginTop: '1rem', textAlign: 'center' }}>
        <Link to="/forgot">Забыли пароль?</Link> · Нет аккаунта? <Link to="/register">Зарегистрироваться</Link>
      </p>
    </AuthShell>
  )
}

const USER_TYPES = [
  { value: 'individual', label: 'Частное лицо' },
  { value: 'ip', label: 'ИП' },
  { value: 'company', label: 'Компания' },
  { value: 'lawyer', label: 'Юрист' },
]

export function Register() {
  const { register } = useAuth()
  const nav = useNavigate()
  const [name, setName] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [userType, setUserType] = useState('individual')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const submit = async (e: FormEvent) => {
    e.preventDefault()
    if (password.length < 8) { setError('Пароль должен быть не короче 8 символов.'); return }
    setError(''); setBusy(true)
    try { await register({ email: email.trim(), password, name: name.trim(), user_type: userType }); nav('/app') }
    catch (err) { setError(err instanceof ApiError ? err.message : 'Не удалось зарегистрироваться. Попробуйте снова.') }
    finally { setBusy(false) }
  }
  return (
    <AuthShell title="Регистрация" subtitle="Бесплатный тариф: 10 запросов юристу в день и 1 документ в месяц.">
      <form onSubmit={submit}>
        {error && <div className="alert alert-error">{error}</div>}
        <div className="field"><label htmlFor="name">Имя</label>
          <input id="name" className="input" required value={name} onChange={(e) => setName(e.target.value)} placeholder="Как к вам обращаться" autoComplete="name" /></div>
        <div className="field"><label htmlFor="email">Электронная почта</label>
          <input id="email" className="input" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} placeholder="you@example.ru" autoComplete="email" /></div>
        <div className="field"><label htmlFor="password">Пароль</label>
          <input id="password" className="input" type="password" required minLength={8} value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="new-password" />
          <div className="hint">Минимум 8 символов.</div></div>
        <div className="field"><label htmlFor="utype">Кто вы</label>
          <select id="utype" className="select" value={userType} onChange={(e) => setUserType(e.target.value)}>
            {USER_TYPES.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
          </select></div>
        <button className="btn btn-block" disabled={busy}>{busy ? 'Регистрация…' : 'Создать аккаунт'}</button>
      </form>
      <p className="small" style={{ marginTop: '1rem', textAlign: 'center' }}>
        Уже есть аккаунт? <Link to="/login">Войти</Link>
      </p>
    </AuthShell>
  )
}

export function Forgot() {
  const [email, setEmail] = useState('')
  const [sent, setSent] = useState(false)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const submit = async (e: FormEvent) => {
    e.preventDefault()
    setError(''); setBusy(true)
    try {
      await api.forgot(email.trim())
      setSent(true)
    } catch (err) { setError(err instanceof ApiError ? err.message : 'Не удалось отправить письмо. Попробуйте снова.') }
    finally { setBusy(false) }
  }
  return (
    <AuthShell title="Восстановление пароля">
      {sent ? (
        <div className="alert alert-info">Если такой адрес зарегистрирован, мы отправили на него письмо со ссылкой для сброса пароля. Проверьте почту.</div>
      ) : (
        <form onSubmit={submit}>
          {error && <div className="alert alert-error">{error}</div>}
          <div className="field"><label htmlFor="email">Электронная почта</label>
            <input id="email" className="input" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} placeholder="you@example.ru" /></div>
          <button className="btn btn-block" disabled={busy}>{busy ? 'Отправка…' : 'Отправить ссылку'}</button>
        </form>
      )}
      <p className="small" style={{ marginTop: '1rem', textAlign: 'center' }}><Link to="/login">Вернуться ко входу</Link></p>
    </AuthShell>
  )
}
