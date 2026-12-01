import { useState, type ReactNode } from 'react'
import { Link, NavLink } from 'react-router-dom'
import {
  BadgePercent, Briefcase, CalendarClock, CreditCard, FileSearch, FileText, FolderOpen, Home, Hourglass, Library, LogOut,
  MessageSquare, Percent, Receipt, Scale, Settings, ShieldCheck, TrendingUp, Users, Wallet, X,
  type LucideIcon,
} from 'lucide-react'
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
  const item = (to: string, icon: LucideIcon, label: string, end = false) => (
    <NavLink to={to} end={end}>{(() => { const I = icon; return <I size={18} aria-hidden="true" /> })()}{label}</NavLink>
  )
  return (
    <aside className="sidebar">
      {item('/app', Home, 'Главная', true)}
      <div className="side-label">Чаты</div>
      {item('/app/lawyer', Scale, 'Юрист')}
      {item('/app/chat', MessageSquare, 'Обычный чат')}
      <div className="side-label">Документы</div>
      {item('/app/contracts', FileText, 'Конструктор договоров')}
      {item('/app/review', FileSearch, 'Проверка договора')}
      {item('/app/documents', FolderOpen, 'Мои документы')}
      {item('/app/cases', Briefcase, 'Дела')}
      {item('/app/library', Library, 'Библиотека')}
      <div className="side-label">Калькуляторы</div>
      {item('/app/deadlines', CalendarClock, 'Калькулятор сроков')}
      {item('/app/interest-395', Percent, 'Проценты по ст. 395')}
      {item('/app/salary-delay', Wallet, 'Задержка зарплаты')}
      {item('/app/gosposhlina', Receipt, 'Госпошлина')}
      {item('/app/zpp-penalty', BadgePercent, 'Неустойка по ЗоЗПП')}
      {item('/app/indexation-208', TrendingUp, 'Индексация сумм')}
      {item('/app/limitation-period', Hourglass, 'Срок давности')}
      {item('/app/alimony', Users, 'Алименты')}
      <div className="side-label">Аккаунт</div>
      {item('/app/billing', CreditCard, 'Тариф и оплата')}
      {item('/app/settings', Settings, 'Настройки')}
      {user?.is_admin && (
        <>
          <div className="side-label">Администрирование</div>
          {item('/admin', ShieldCheck, 'Панель администратора')}
        </>
      )}
      <div className="side-user">
        <p className="small" style={{ padding: '0 0.75rem', marginBottom: '0.5rem' }}>
          <strong>{user?.name || user?.email || 'Гость'}</strong><br />
          <span className="muted">{user?.tariff ? `Тариф: ${user.tariff}` : 'Бесплатный тариф'}</span>
        </p>
        <button className="btn btn-ghost btn-sm" style={{ marginLeft: '0.75rem' }} onClick={logout}><LogOut size={15} aria-hidden="true" /> Выйти</button>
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
          <button className="icon-btn" onClick={onClose} aria-label="Закрыть"><X size={18} aria-hidden="true" /></button>
        </div>
        {children}
      </div>
    </div>
  )
}

/** Empty state: one muted icon, one line, one action. The icon is the
 *  only illustration an empty state gets. */
export function EmptyState({ icon: Icon, title, children }: { icon: LucideIcon; title: string; children?: ReactNode }) {
  return (
    <div className="empty">
      <div className="empty-icon"><Icon size={32} aria-hidden="true" /></div>
      <p><strong>{title}</strong></p>
      {children}
    </div>
  )
}
