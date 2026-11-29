import { useEffect, useMemo, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { api, backendDownMessage, ApiError, shortTemplateDescription, type Template, type TemplateCategory } from '../api'
import { TEMPLATE_CATEGORIES } from '../data'

type Sort = 'popular' | 'new' | 'name'

function TemplateCard({ t }: { t: Template }) {
  const desc = shortTemplateDescription(t.description)
  return (
    <Link to={`/app/contracts/${t.slug}`} className="card mode-card" style={{ color: 'var(--text)' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', gap: '0.5rem' }}>
        <span className="badge">{t.category_name || t.category}</span>
        {t.popular && <span className="badge badge-amber">Популярный</span>}
      </div>
      <h3 style={{ marginTop: '0.6rem' }}>{t.title}</h3>
      {desc && desc !== t.title && (
        <p className="small muted" style={{ display: '-webkit-box', WebkitLineClamp: 2, WebkitBoxOrient: 'vertical', overflow: 'hidden' }}>{desc}</p>
      )}
      <p className="small muted">Версия {t.version}{t.updated_at ? ` · обновлён ${new Date(t.updated_at).toLocaleDateString('ru-RU')}` : ''}</p>
    </Link>
  )
}

function SkeletonCard() {
  return <div className="card" aria-hidden="true"><div style={{ height: 20, width: '40%', background: 'var(--bg-soft)', borderRadius: 6, marginBottom: 12 }} /><div style={{ height: 22, background: 'var(--bg-soft)', borderRadius: 6, marginBottom: 8 }} /><div style={{ height: 14, background: 'var(--bg-soft)', borderRadius: 6, width: '80%' }} /></div>
}

export function Contracts() {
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
    <div>
      <h1>Конструктор договоров</h1>
      <p className="muted">Выберите шаблон, ответьте на вопросы анкеты — и скачайте готовый договор в DOCX и PDF.</p>
      {!backendOk && error && <div className="alert alert-warn">{error}</div>}

      <div style={{ display: 'flex', gap: '0.75rem', flexWrap: 'wrap', marginBottom: '1rem' }}>
        <input className="input" style={{ flex: '1 1 280px' }} placeholder="Поиск по названию шаблона…" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Поиск по названию" />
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
        <div className="card empty">
          <p><strong>Ничего не найдено</strong></p>
          <p>Попробуйте изменить запрос или выбрать другую категорию.</p>
          <button className="btn btn-outline btn-sm" onClick={() => { setQ(''); setCategory('Все') }}>Сбросить фильтры</button>
        </div>
      ) : (
        <>
          <p className="small muted">Найдено шаблонов: {shown.length}</p>
          <div className="grid grid-3">{shown.map((t) => <TemplateCard key={t.slug} t={t} />)}</div>
        </>
      )}
    </div>
  )
}

export function CategoryPage() {
  const { category = '' } = useParams()
  const decoded = decodeURIComponent(category)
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
    <div>
      <p className="small"><Link to="/app/contracts">← Все шаблоны</Link></p>
      <h1>Категория: {decoded}</h1>
      {error && <div className="alert alert-warn">{error}</div>}
      <div style={{ display: 'flex', gap: '0.75rem', flexWrap: 'wrap', marginBottom: '1.5rem' }}>
        <input className="input" style={{ flex: '1 1 280px' }} placeholder="Поиск по названию шаблона…" value={q} onChange={(e) => setQ(e.target.value)} />
        <select className="select" style={{ width: 'auto' }} value={sort} onChange={(e) => setSort(e.target.value as Sort)}>
          <option value="popular">Сначала популярные</option>
          <option value="new">Сначала новые</option>
          <option value="name">По названию</option>
        </select>
      </div>
      {loading ? (
        <div className="grid grid-3">{[0, 1, 2].map((i) => <SkeletonCard key={i} />)}</div>
      ) : templates.length === 0 ? (
        <div className="card empty"><p><strong>В этой категории пока нет шаблонов</strong></p><p><Link to="/app/contracts">Посмотреть все шаблоны</Link></p></div>
      ) : (
        <div className="grid grid-3">{templates.map((t) => <TemplateCard key={t.slug} t={t} />)}</div>
      )}
    </div>
  )
}
