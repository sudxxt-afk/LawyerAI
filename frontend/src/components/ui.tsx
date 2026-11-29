import { useState, type ReactNode } from 'react'
import { Link, NavLink } from 'react-router-dom'
import { useAuth } from '../auth'

export function Header() {
  const { user, logout } = useAuth()
  return (
    <header className="site-header">
      <div className="container site-header-inner">
        <Link to="/" className="brand"><img src="/logo.webp" alt="LawyerAI" /> LawyerAI</Link>
        <nav className="nav">
          <a href="/#modes">Режимы</a>
          <a href="/#sources">Источники</a>
          <a href="/#contracts">Договоры</a>
          <Link to="/pricing">Тарифы</Link>
          <a href="/#faq">Вопросы</a>
        </nav>
        <div style={{ marginLeft: 'auto', display: 'flex', gap: '0.6rem', alignItems: 'center' }}>
          {user ? (
            <>
              <Link className="btn btn-outline btn-sm" to="/app">Личный кабинет</Link>
              <button className="btn btn-ghost btn-sm" onClick={logout}>Выйти</button>
            </>
          ) : (
            <>
              <Link className="btn btn-ghost btn-sm" to="/login">Войти</Link>
              <Link className="btn btn-sm" to="/register">Регистрация</Link>
            </>
          )}
        </div>
      </div>
    </header>
  )
}

export function Footer() {
  return (
    <footer className="site-footer">
      <div className="container">
        <div className="grid grid-3">
          <div>
            <div className="brand" style={{ marginBottom: '0.5rem' }}><img src="/logo.webp" alt="LawyerAI" /> LawyerAI</div>
            <p className="small">Юридический помощник: ответы с ссылками на законы и судебную практику, конструктор договоров, проверка договоров.</p>
          </div>
          <div>
            <p><strong>Сервис</strong></p>
            <p className="small"><Link to="/pricing">Тарифы</Link><br /><Link to="/app/contracts">Конструктор договоров</Link><br /><Link to="/app/review">Проверка договора</Link><br /><Link to="/app/lawyer">Чат с юристом</Link></p>
          </div>
          <div>
            <p><strong>Документы</strong></p>
            <p className="small"><Link to="/privacy">Политика конфиденциальности</Link><br /><Link to="/terms">Условия использования</Link><br /><Link to="/offer">Публичная оферта</Link></p>
          </div>
        </div>
        <p className="small" style={{ marginTop: '1.5rem' }}>© 2026 LawyerAI. Все права защищены.</p>
      </div>
    </footer>
  )
}

export function Sidebar() {
  const { user, logout } = useAuth()
  return (
    <aside className="sidebar">
      <NavLink to="/app" end>Главная</NavLink>
      <div className="side-label">Чаты</div>
      <NavLink to="/app/lawyer">Юрист</NavLink>
      <NavLink to="/app/chat">Обычный чат</NavLink>
      <div className="side-label">Документы</div>
      <NavLink to="/app/contracts">Конструктор договоров</NavLink>
      <NavLink to="/app/review">Проверка договора</NavLink>
      <NavLink to="/app/documents">Мои документы</NavLink>
      <NavLink to="/app/library">Библиотека</NavLink>
      <div className="side-label">Калькуляторы</div>
      <NavLink to="/app/deadlines">Калькулятор сроков</NavLink>
      <NavLink to="/app/interest-395">Проценты по ст. 395</NavLink>
      <NavLink to="/app/gosposhlina">Госпошлина</NavLink>
      <div className="side-label">Аккаунт</div>
      <NavLink to="/app/billing">Тариф и оплата</NavLink>
      <NavLink to="/app/settings">Настройки</NavLink>
      {user?.is_admin && (
        <>
          <div className="side-label">Администрирование</div>
          <NavLink to="/admin">Панель администратора</NavLink>
        </>
      )}
      <div className="side-user">
        <p className="small" style={{ padding: '0 0.75rem', marginBottom: '0.5rem' }}>
          <strong>{user?.name || user?.email || 'Гость'}</strong><br />
          <span className="muted">{user?.tariff ? `Тариф: ${user.tariff}` : 'Бесплатный тариф'}</span>
        </p>
        <button className="btn btn-ghost btn-sm" style={{ marginLeft: '0.75rem' }} onClick={logout}>Выйти</button>
      </div>
    </aside>
  )
}

export function AppLayout({ children }: { children: ReactNode }) {
  return (
    <div className="app-shell">
      <Sidebar />
      <main className="app-main">{children}</main>
    </div>
  )
}

export function ToastHost({ toasts }: { toasts: string[] }) {
  return (
    <div className="toast-wrap" aria-live="polite">
      {toasts.map((t, i) => <div key={i} className="toast">{t}</div>)}
    </div>
  )
}

export function useToasts() {
  const [toasts, setToasts] = useState<string[]>([])
  const push = (msg: string) => {
    setToasts((prev) => [...prev, msg])
    setTimeout(() => setToasts((prev) => prev.slice(1)), 4000)
  }
  return { toasts, push }
}

export function Modal({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal" role="dialog" aria-modal="true" onClick={(e) => e.stopPropagation()}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '1rem' }}>
          <h3 style={{ margin: 0 }}>{title}</h3>
          <button className="btn btn-ghost btn-sm" onClick={onClose} aria-label="Закрыть">✕</button>
        </div>
        {children}
      </div>
    </div>
  )
}
