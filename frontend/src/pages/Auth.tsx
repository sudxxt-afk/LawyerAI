import { useState, type FormEvent } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useAuth } from '../auth'
import { ApiError, api } from '../api'
import { usePageReveal } from '../motion'

export function AuthShell({ title, subtitle, children }: { title: string; subtitle?: string; children: React.ReactNode }) {
  const shellRef = usePageReveal<HTMLDivElement>()
  return (
    <div className="container" ref={shellRef}>
      <div className="auth-wrap" data-reveal>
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
  const [totp, setTotp] = useState('')
  const [needTotp, setNeedTotp] = useState(false)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const submit = async (e: FormEvent) => {
    e.preventDefault()
    setError(''); setBusy(true)
    try { await login(email.trim(), password, needTotp ? totp.trim() : undefined); nav('/app') }
    catch (err) {
      if (err instanceof ApiError && err.code === 'totp_required') {
        setNeedTotp(true)
        setError('Включена двухфакторная защита. Введите код из приложения-аутентификатора.')
      } else {
        setError(err instanceof ApiError ? err.message : 'Не удалось войти. Проверьте данные и попробуйте снова.')
      }
    }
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
        {needTotp && (
          <div className="field"><label htmlFor="totp">Код двухфакторной защиты</label>
            <input id="totp" className="input" inputMode="numeric" autoComplete="one-time-code" required value={totp} onChange={(e) => setTotp(e.target.value.replace(/\D/g, '').slice(0, 8))} placeholder="6 цифр из приложения" />
            <div className="hint">Подойдёт и одноразовый резервный код.</div></div>
        )}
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

export function Reset() {
  const nav = useNavigate()
  const [email, setEmail] = useState('')
  const [code, setCode] = useState('')
  const [password, setPassword] = useState('')
  const [password2, setPassword2] = useState('')
  const [done, setDone] = useState(false)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const submit = async (e: FormEvent) => {
    e.preventDefault()
    if (password.length < 8) { setError('Новый пароль должен быть не короче 8 символов.'); return }
    if (password !== password2) { setError('Новые пароли не совпадают.'); return }
    setError(''); setBusy(true)
    try {
      // Пока SMTP не настроен, код не приходит и сервер вернёт 400/503 —
      // форма честно покажет эту ошибку, а не "пароль сброшен".
      await api.resetPassword(email.trim(), code.trim(), password)
      setDone(true)
      setTimeout(() => nav('/login'), 1500)
    } catch (err) { setError(err instanceof ApiError ? err.message : 'Не удалось сбросить пароль. Попробуйте снова.') }
    finally { setBusy(false) }
  }
  return (
    <AuthShell title="Сброс пароля" subtitle="Введите почту, код из письма и новый пароль.">
      {done ? (
        <div className="alert alert-info">Пароль сброшен. Сейчас перейдём на страницу входа…</div>
      ) : (
        <form onSubmit={submit}>
          {error && <div className="alert alert-error">{error}</div>}
          <div className="field"><label htmlFor="email">Электронная почта</label>
            <input id="email" className="input" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} placeholder="you@example.ru" /></div>
          <div className="field"><label htmlFor="code">Код из письма</label>
            <input id="code" className="input" inputMode="numeric" required value={code} onChange={(e) => setCode(e.target.value.replace(/\D/g, '').slice(0, 6))} placeholder="6 цифр" autoComplete="one-time-code" />
            <div className="hint">Код действует 10 минут, не больше 5 попыток.</div></div>
          <div className="field"><label htmlFor="password">Новый пароль</label>
            <input id="password" className="input" type="password" required minLength={8} value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="new-password" />
            <div className="hint">Минимум 8 символов.</div></div>
          <div className="field"><label htmlFor="password2">Новый пароль ещё раз</label>
            <input id="password2" className="input" type="password" required minLength={8} value={password2} onChange={(e) => setPassword2(e.target.value)} autoComplete="new-password" /></div>
          <button className="btn btn-block" disabled={busy}>{busy ? 'Сброс…' : 'Сбросить пароль'}</button>
        </form>
      )}
      <p className="small" style={{ marginTop: '1rem', textAlign: 'center' }}><Link to="/login">Вернуться ко входу</Link> · <Link to="/forgot">Запросить код ещё раз</Link></p>
    </AuthShell>
  )
}
export function Register() {
  const { register } = useAuth()
  const nav = useNavigate()
  const [name, setName] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [userType, setUserType] = useState('individual')
  const [consent, setConsent] = useState(false)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const submit = async (e: FormEvent) => {
    e.preventDefault()
    if (password.length < 8) { setError('Пароль должен быть не короче 8 символов.'); return }
    if (!consent) { setError('Для регистрации нужно согласие на обработку персональных данных.'); return }
    setError(''); setBusy(true)
    try { await register({ email: email.trim(), password, name: name.trim(), user_type: userType, consent: true }); nav('/app') }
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
        <div className="field">
          <label style={{ display: 'flex', gap: '0.5rem', alignItems: 'flex-start' }}>
            <input type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)} />
            <span className="small">Соглашаюсь на обработку персональных данных в соответствии с <Link to="/privacy" target="_blank" rel="noreferrer">Политикой конфиденциальности</Link> (152-ФЗ).</span>
          </label>
        </div>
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
    } catch (err) { setError(err instanceof ApiError ? err.message : 'Не удалось отправить запрос. Попробуйте снова.') }
    finally { setBusy(false) }
  }
  return (
    <AuthShell title="Восстановление пароля">
      <div className="alert alert-warn" style={{ marginBottom: '1rem' }}>
        Восстановление пароля по почте временно недоступно: отправка писем ещё не подключена.
        Если вы не можете войти в аккаунт, попробуйте позже — письмо придёт, когда отправка заработает.
      </div>
      {sent ? (
        <div className="alert alert-info">Заявка принята. Обратите внимание: письмо со ссылкой пока не отправляется, так как отправка писем ещё не подключена. Когда код придёт на почту, введите его на <Link to="/reset">странице сброса пароля</Link>.</div>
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
