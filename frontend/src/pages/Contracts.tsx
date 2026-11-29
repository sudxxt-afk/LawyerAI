import { useEffect, useMemo, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { FileText, Search, SearchX } from 'lucide-react'
import { api, backendDownMessage, ApiError, shortTemplateDescription, type Template, type TemplateCategory } from '../api'
import { TEMPLATE_CATEGORIES } from '../data'
import { EmptyState } from '../components/ui'
import { usePageReveal } from '../motion'

type Sort = 'popular' | 'new' | 'name'

function TemplateCard({ t }: { t: Template }) {
  const desc = shortTemplateDescription(t.description)
  return (
    <Link to={`/app/contracts/${t.slug}`} className="card mode-card" style={{ color: 'var(--text)' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', gap: '0.5rem' }}>
        <span className="badge">{t.category_name || t.category}</span>
        {t.popular && <span className="badge badge-amber">Популярный</span>}
      </div>
      <div className="card-head" style={{ marginTop: '0.6rem' }}>
        <FileText size={19} aria-hidden="true" />
        <div className="card-head-text">
          <h3>{t.title}</h3>
        </div>
      </div>
      {desc && desc !== t.title && (
        <p className="small muted" style={{ display: '-webkit-box', WebkitLineClamp: 2, WebkitBoxOrient: 'vertical', overflow: 'hidden' }}>{desc}</p>
      )}
      <p className="small muted">Версия {t.version}{t.updated_at ? ` · обновлён ${new Date(t.updated_at).toLocaleDateString('ru-RU')}` : ''}</p>
    </Link>
  )
}

function SkeletonCard() {
  return <div className="card skeleton" aria-hidden="true"><div style={{ height: 20, width: '40%', background: 'var(--bg-soft)', borderRadius: 6, marginBottom: 12 }} /><div style={{ height: 22, background: 'var(--bg-soft)', borderRadius: 6, marginBottom: 8 }} /><div style={{ height: 14, background: 'var(--bg-soft)', borderRadius: 6, width: '80%' }} /></div>
}

function SearchInput({ value, onChange, label }: { value: string; onChange: (v: string) => void; label: string }) {
  return (
    <div style={{ position: 'relative', flex: '1 1 280px' }}>
      <Search size={17} aria-hidden="true" style={{ position: 'absolute', left: '0.8rem', top: '50%', transform: 'translateY(-50%)', color: 'var(--text-3)', pointerEvents: 'none' }} />
      <input className="input" style={{ paddingLeft: '2.4rem' }} placeholder="Поиск по названию шаблона…" value={value} onChange={(e) => onChange(e.target.value)} aria-label={label} />
    </div>
  )
}

export function Contracts() {
  const pageRef = usePageReveal<HTMLDivElement>()
  const [q, setQ] = useState('')
  const [category, setCategory] = useState('Все')
  const [sort, setSort] = useState<Sort>('popular')
  const [categories, setCategories] = useState<TemplateCategory[]>(
    TEMPLATE_CATEGORIES.map((c) => ({ id: c, name: c })),
  )
  const [templates, setTemplates] = useState<Template[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [backendOk, setBackendOk] = useState(true)

  useEffect(() => {
    api.getTemplateCategories()
      .then((cats) => {
        if (cats.length) {
          const norm: TemplateCategory[] = cats.map((c: TemplateCategory | string) =>
            typeof c === 'string' ? { id: c, name: c } : { id: c.id, name: c.name || c.id, count: c.count },
          )
          setCategories([{ id: 'Все', name: 'Все' }, ...norm])
        }
      })
      .catch(() => { /* остаёмся на локальном списке категорий */ })
  }, [])

  const [debouncedQ, setDebouncedQ] = useState('')
  useEffect(() => {
    const t = setTimeout(() => setDebouncedQ(q), 350)
    return () => clearTimeout(t)
  }, [q])

  useEffect(() => {
    const ctrl = new AbortController()
    setLoading(true)
    api.listTemplates({ q: debouncedQ || undefined, category: category === 'Все' ? undefined : category, sort, signal: ctrl.signal })
      .then((list) => { setTemplates(list); setBackendOk(true); setLoading(false) })
      .catch((err) => {
        if (err instanceof DOMException && err.name === 'AbortError') return
        setBackendOk(false)
        // No fallback to the built-in stale catalogue (54 templates):
        // filling a questionnaire for an outdated template would fail
        // at document creation. Show the honest error instead.
        setTemplates([])
        setError(err instanceof ApiError && err.status === 0 ? backendDownMessage() : 'Каталог шаблонов недоступен на сервере.')
        setLoading(false)
      })
    return () => ctrl.abort()
  }, [debouncedQ, category, sort])

  const shown = useMemo(() => templates, [templates])

  return (
    <div ref={pageRef}>
      <div className="page-head" data-reveal>
        <h1>Конструктор договоров</h1>
        <p className="muted">Выберите шаблон, ответьте на вопросы анкеты, и скачайте готовый договор в DOCX и PDF.</p>
      </div>
      {!backendOk && error && <div className="alert alert-warn">{error}</div>}

      <div style={{ display: 'flex', gap: '0.75rem', flexWrap: 'wrap', marginBottom: '1rem' }}>
        <SearchInput value={q} onChange={setQ} label="Поиск по названию" />
        <select className="select" style={{ width: 'auto' }} value={sort} onChange={(e) => setSort(e.target.value as Sort)} aria-label="Сортировка">
          <option value="popular">Сначала популярные</option>
          <option value="new">Сначала новые</option>
          <option value="name">По названию</option>
        </select>
      </div>

      <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap', marginBottom: '1.5rem' }}>
        {categories.map((c) => (
          <button key={c.id} className={`chip${category === c.id ? ' active' : ''}`} onClick={() => setCategory(c.id)}>
            {c.name}{typeof c.count === 'number' ? ` (${c.count})` : ''}
          </button>
        ))}
      </div>

      {loading ? (
        <div className="grid grid-3">{[0, 1, 2, 3, 4, 5].map((i) => <SkeletonCard key={i} />)}</div>
      ) : shown.length === 0 ? (
        <div className="card">
          <EmptyState icon={SearchX} title="Ничего не найдено">
            <p>Попробуйте изменить запрос или выбрать другую категорию.</p>
            <button className="btn btn-outline btn-sm" onClick={() => { setQ(''); setCategory('Все') }}>Сбросить фильтры</button>
          </EmptyState>
        </div>
      ) : (
        <>
          <p className="small muted">Найдено шаблонов: {shown.length}</p>
          <div className="grid grid-3">{shown.map((t) => <div key={t.slug} data-reveal><TemplateCard t={t} /></div>)}</div>
        </>
      )}
    </div>
  )
}

export function CategoryPage() {
  const { category = '' } = useParams()
  const decoded = decodeURIComponent(category)
  const pageRef = usePageReveal<HTMLDivElement>()
  const [q, setQ] = useState('')
  const [sort, setSort] = useState<Sort>('popular')
  const [templates, setTemplates] = useState<Template[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  // Same 350 ms debounce as the main catalogue, plus AbortController:
  // without them every keystroke fired a request and a slower earlier
  // response could overwrite the results of a later query.
  const [debouncedQ, setDebouncedQ] = useState('')
  useEffect(() => {
    const t = setTimeout(() => setDebouncedQ(q), 350)
    return () => clearTimeout(t)
  }, [q])

  useEffect(() => {
    const ctrl = new AbortController()
    setLoading(true)
    api.listTemplates({ q: debouncedQ || undefined, category: decoded, sort, signal: ctrl.signal })
      .then((list) => { setTemplates(list); setLoading(false) })
      .catch((err) => {
        if (err instanceof DOMException && err.name === 'AbortError') return
        setTemplates([])
        setError(backendDownMessage())
        setLoading(false)
      })
    return () => ctrl.abort()
  }, [decoded, debouncedQ, sort])

  return (
    <div ref={pageRef}>
      <p className="small"><Link to="/app/contracts">← Все шаблоны</Link></p>
      <h1>Категория: {decoded}</h1>
      {error && <div className="alert alert-warn">{error}</div>}
      <div style={{ display: 'flex', gap: '0.75rem', flexWrap: 'wrap', marginBottom: '1.5rem' }}>
        <SearchInput value={q} onChange={setQ} label="Поиск по названию" />
        <select className="select" style={{ width: 'auto' }} value={sort} onChange={(e) => setSort(e.target.value as Sort)} aria-label="Сортировка">
          <option value="popular">Сначала популярные</option>
          <option value="new">Сначала новые</option>
          <option value="name">По названию</option>
        </select>
      </div>
      {loading ? (
        <div className="grid grid-3">{[0, 1, 2].map((i) => <SkeletonCard key={i} />)}</div>
      ) : templates.length === 0 ? (
        <div className="card">
          <EmptyState icon={SearchX} title="В этой категории пока нет шаблонов">
            <p><Link to="/app/contracts">Посмотреть все шаблоны</Link></p>
          </EmptyState>
        </div>
      ) : (
        <div className="grid grid-3">{templates.map((t) => <div key={t.slug} data-reveal><TemplateCard t={t} /></div>)}</div>
      )}
    </div>
  )
}
