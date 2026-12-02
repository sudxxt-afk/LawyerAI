import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { Copy, Download, FolderOpen, Pencil, Plus, RotateCcw, Search, Star, Trash2, X } from 'lucide-react'
import { api, backendDownMessage, ApiError, type DocItem, type DocSearchMatch, type DocSearchResult } from '../api'
import { EmptyState, Modal, useToasts, ToastHost } from '../components/ui'
import { usePageReveal } from '../motion'

/** То же правило, что и tokenize_query на бэкенде (идея #31): токены —
 *  последовательности букв/цифр длиной от 2. Запрос без такого токена
 *  в сеть не уходит — бэкенд всё равно ответил бы 422. */
function searchableTokens(q: string): string[] {
  return q.split(/[^\p{L}\p{N}]+/u).filter((t) => t.length >= 2)
}

export default function Documents() {
  const pageRef = usePageReveal<HTMLDivElement>()
  const [docs, setDocs] = useState<DocItem[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [renameDoc, setRenameDoc] = useState<DocItem | null>(null)
  const [newName, setNewName] = useState('')
  const [deleteDoc, setDeleteDoc] = useState<DocItem | null>(null)
  const [favs, setFavs] = useState<string[]>(() => {
    try { return JSON.parse(localStorage.getItem('lawyerai_favs') || '[]') } catch { return [] }
  })
  const { toasts, push } = useToasts()
  // Поиск по содержимому документов (идея #37, API — идея #31).
  const [query, setQuery] = useState('')
  const [includeTrash, setIncludeTrash] = useState(false)
  const [results, setResults] = useState<DocSearchResult[] | null>(null)
  const [searching, setSearching] = useState(false)
  const [searchError, setSearchError] = useState('')
  const searchSeq = useRef(0)

  const toggleFav = (id: string) => {
    const next = favs.includes(id) ? favs.filter((f) => f !== id) : [...favs, id]
    setFavs(next)
    localStorage.setItem('lawyerai_favs', JSON.stringify(next))
  }

  const load = () => {
    api.listDocuments()
      .then((d) => { setDocs(d); setLoading(false) })
      .catch((err) => { setError(err instanceof ApiError && err.status === 0 ? backendDownMessage() : 'Не удалось загрузить документы.'); setLoading(false) })
  }
  useEffect(load, [])

  const doSearch = async (q: string, trash: boolean) => {
    const seq = ++searchSeq.current
    setSearching(true)
    setSearchError('')
    try {
      const active = await api.searchDocuments(q, 'active')
      let found = active.results
      if (trash) {
        const trashed = await api.searchDocuments(q, 'trash')
        found = [...found, ...trashed.results]
      }
      if (searchSeq.current !== seq) return
      setResults(found)
    } catch {
      if (searchSeq.current !== seq) return
      // Честный fallback: поиск не удался — показываем полный список,
      // а не пустой экран.
      setResults(null)
      setSearchError('Поиск не удался: сервер недоступен. Показан полный список документов.')
    } finally {
      if (searchSeq.current === seq) setSearching(false)
    }
  }

  useEffect(() => {
    if (searchableTokens(query).length === 0) {
      searchSeq.current++
      setResults(null)
      setSearching(false)
      setSearchError('')
      return
    }
    const t = setTimeout(() => { void doSearch(query, includeTrash) }, 300)
    return () => clearTimeout(t)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [query, includeTrash])

  const clearSearch = () => { setQuery(''); setIncludeTrash(false) }

  const download = async (d: DocItem, format: 'docx' | 'pdf') => {
    try {
      const a = document.createElement('a')
      a.href = await api.downloadUrl(d.id, format)
      a.download = `${d.name}.${format}`
      document.body.appendChild(a); a.click(); a.remove()
    } catch {
      push('Не удалось скачать документ: сервер недоступен.')
    }
  }
  const act = async (fn: () => Promise<unknown>, msg: string) => {
    try {
      await fn(); push(msg); load()
      if (searchableTokens(query).length > 0) void doSearch(query, includeTrash)
    } catch { push('Действие не выполнено: сервер недоступен.') }
  }
  const fmtDate = (s?: string) => (s ? new Date(s).toLocaleDateString('ru-RU') : '—')

  const searchingActive = results !== null
  const shownDocs: (DocItem & { matches?: DocSearchMatch[] })[] = searchingActive ? results : docs
  const queryTooShort = query.trim().length > 0 && searchableTokens(query).length === 0

  return (
    <div ref={pageRef}>
      <ToastHost toasts={toasts} />
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '0.5rem' }} data-reveal>
        <h1>Мои документы</h1>
        <Link className="btn btn-sm" to="/app/contracts"><Plus size={15} aria-hidden="true" /> Новый договор</Link>
      </div>
      <div className="card" style={{ marginTop: '0.75rem' }} data-reveal>
        <div style={{ display: 'flex', gap: '0.5rem', alignItems: 'center', flexWrap: 'wrap' }}>
          <div style={{ position: 'relative', flex: '1 1 16rem' }}>
            <Search size={15} aria-hidden="true" style={{ position: 'absolute', left: '0.6rem', top: '50%', transform: 'translateY(-50%)', color: 'var(--muted)' }} />
            <input
              className="input"
              style={{ paddingLeft: '2rem', paddingRight: query ? '2rem' : undefined, width: '100%' }}
              type="search"
              placeholder="Поиск по фамилии, сумме, адресу…"
              aria-label="Поиск по содержимому документов"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
            {query && (
              <button className="icon-btn" title="Очистить поиск" aria-label="Очистить поиск" onClick={clearSearch} style={{ position: 'absolute', right: '0.35rem', top: '50%', transform: 'translateY(-50%)' }}><X size={15} aria-hidden="true" /></button>
            )}
          </div>
          <label className="muted" style={{ display: 'flex', gap: '0.35rem', alignItems: 'center', cursor: 'pointer', whiteSpace: 'nowrap' }}>
            <input type="checkbox" checked={includeTrash} onChange={(e) => setIncludeTrash(e.target.checked)} /> Искать и в корзине
          </label>
        </div>
        {queryTooShort && <p className="muted" style={{ margin: '0.5rem 0 0' }}>Введите слово из двух и более букв — короткие запросы поиск не принимает.</p>}
        {searchingActive && (
          <p className="muted" style={{ margin: '0.5rem 0 0' }}>
            Найдено: {results.length} по запросу «{query.trim()}»
            {' '}<button className="btn btn-ghost btn-sm" onClick={clearSearch}>Показать все документы</button>
          </p>
        )}
      </div>
      {error && <div className="alert alert-warn">{error}</div>}
      {searchError && <div className="alert alert-warn">{searchError}</div>}
      {loading ? (
        <div className="card"><p className="muted">Загрузка документов…</p></div>
      ) : searching ? (
        <div className="card"><p className="muted">Поиск…</p></div>
      ) : searchingActive && results.length === 0 ? (
        <div className="card">
          <EmptyState icon={Search} title="Ничего не найдено">
            <p>По запросу «{query.trim()}» документов нет. Проверьте написание фамилии или суммы. Если документ был удалён, поставьте галочку «Искать и в корзине».</p>
            <button className="btn" onClick={clearSearch}>Показать все документы</button>
          </EmptyState>
        </div>
      ) : docs.length === 0 && !searchingActive ? (
        <div className="card">
          <EmptyState icon={FolderOpen} title="Документов пока нет">
            <p>Составьте первый договор в конструкторе. Он появится здесь с версиями и скачиванием в DOCX и PDF.</p>
            <Link className="btn" to="/app/contracts">Перейти к конструктору</Link>
          </EmptyState>
        </div>
      ) : (
        <div className="card" style={{ padding: 0, overflowX: 'auto' }}>
          <table className="table">
            <thead><tr><th>Название</th><th>Тип</th><th>Дата</th><th>Версия</th><th>Статус</th>{searchingActive && <th>Совпадения</th>}<th>Действия</th></tr></thead>
            <tbody>
              {shownDocs.map((d) => (
                <tr key={d.id}>
                  <td><strong>{d.name}</strong></td>
                  <td>{d.type}</td>
                  <td>{fmtDate(d.created_at)}</td>
                  <td>v{d.version}</td>
                  <td><span className={`badge ${d.status === 'deleted' ? 'badge-red' : d.status === 'draft' ? 'badge-grey' : 'badge-green'}`}>{d.status === 'deleted' ? 'В корзине' : d.status === 'draft' ? 'Черновик' : 'Готов'}</span></td>
                  {searchingActive && (
                    <td style={{ maxWidth: '22rem' }}>
                      {(d.matches ?? []).map((m) => (
                        <div key={m.field} className="muted" style={{ fontSize: '0.85rem', marginBottom: '0.25rem' }}>
                          <strong>{m.field}:</strong> {m.snippet}
                        </div>
                      ))}
                    </td>
                  )}
                  <td>
                    <div style={{ display: 'flex', gap: '0.35rem', flexWrap: 'wrap' }}>
                      <button className="icon-btn" title={favs.includes(d.id) ? 'Убрать из избранного' : 'В избранное'} aria-label={favs.includes(d.id) ? 'Убрать из избранного' : 'В избранное'} onClick={() => toggleFav(d.id)}><Star size={15} aria-hidden="true" fill={favs.includes(d.id) ? 'currentColor' : 'none'} /></button>
                      <button className="btn btn-ghost btn-sm" onClick={() => download(d, 'docx')}><Download size={13} aria-hidden="true" /> DOCX</button>
                      <button className="btn btn-ghost btn-sm" onClick={() => download(d, 'pdf')}><Download size={13} aria-hidden="true" /> PDF</button>
                      <button className="btn btn-ghost btn-sm" onClick={() => act(() => api.duplicateDocument(d.id), 'Копия документа создана.')}><Copy size={13} aria-hidden="true" /> Дублировать</button>
                      <button className="btn btn-ghost btn-sm" onClick={() => { setRenameDoc(d); setNewName(d.name) }}><Pencil size={13} aria-hidden="true" /> Переименовать</button>
                      {d.status === 'deleted' ? (
                        <button className="btn btn-ghost btn-sm" onClick={() => act(() => api.restoreDocument(d.id), 'Документ восстановлен.')}><RotateCcw size={13} aria-hidden="true" /> Восстановить</button>
                      ) : (
                        <button className="btn btn-danger btn-sm" onClick={() => setDeleteDoc(d)}><Trash2 size={13} aria-hidden="true" /> Удалить</button>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {renameDoc && (
        <Modal title="Переименовать документ" onClose={() => setRenameDoc(null)}>
          <div className="field"><label htmlFor="new-name">Новое название</label>
            <input id="new-name" className="input" value={newName} onChange={(e) => setNewName(e.target.value)} /></div>
          <div style={{ display: 'flex', gap: '0.5rem', justifyContent: 'flex-end' }}>
            <button className="btn btn-ghost" onClick={() => setRenameDoc(null)}>Отмена</button>
            <button className="btn" onClick={() => act(() => api.renameDocument(renameDoc.id, newName.trim()), 'Документ переименован.').then(() => setRenameDoc(null))} disabled={!newName.trim() || newName.trim() === renameDoc.name}>Сохранить</button>
          </div>
        </Modal>
      )}
      {deleteDoc && (
        <Modal title="Удалить документ?" onClose={() => setDeleteDoc(null)}>
          <p>Документ «{deleteDoc.name}» будет перемещён в корзину. Его можно восстановить.</p>
          <div style={{ display: 'flex', gap: '0.5rem', justifyContent: 'flex-end' }}>
            <button className="btn btn-ghost" onClick={() => setDeleteDoc(null)}>Отмена</button>
            <button className="btn btn-danger" onClick={() => act(() => api.deleteDocument(deleteDoc.id), 'Документ перемещён в корзину.').then(() => setDeleteDoc(null))}>Удалить</button>
          </div>
        </Modal>
      )}
    </div>
  )
}
