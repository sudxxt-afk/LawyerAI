import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { Copy, Download, FolderOpen, Pencil, Plus, RotateCcw, Star, Trash2 } from 'lucide-react'
import { api, backendDownMessage, ApiError, type DocItem } from '../api'
import { EmptyState, Modal, useToasts, ToastHost } from '../components/ui'
import { usePageReveal } from '../motion'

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
    try { await fn(); push(msg); load() } catch { push('Действие не выполнено: сервер недоступен.') }
  }
  const fmtDate = (s?: string) => (s ? new Date(s).toLocaleDateString('ru-RU') : '—')

  return (
    <div ref={pageRef}>
      <ToastHost toasts={toasts} />
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '0.5rem' }} data-reveal>
        <h1>Мои документы</h1>
        <Link className="btn btn-sm" to="/app/contracts"><Plus size={15} aria-hidden="true" /> Новый договор</Link>
      </div>
      {error && <div className="alert alert-warn">{error}</div>}
      {loading ? (
        <div className="card"><p className="muted">Загрузка документов…</p></div>
      ) : docs.length === 0 ? (
        <div className="card">
          <EmptyState icon={FolderOpen} title="Документов пока нет">
            <p>Составьте первый договор в конструкторе. Он появится здесь с версиями и скачиванием в DOCX и PDF.</p>
            <Link className="btn" to="/app/contracts">Перейти к конструктору</Link>
          </EmptyState>
        </div>
      ) : (
        <div className="card" style={{ padding: 0, overflowX: 'auto' }}>
          <table className="table">
            <thead><tr><th>Название</th><th>Тип</th><th>Дата</th><th>Версия</th><th>Статус</th><th>Действия</th></tr></thead>
            <tbody>
              {docs.map((d) => (
                <tr key={d.id}>
                  <td><strong>{d.name}</strong></td>
                  <td>{d.type}</td>
                  <td>{fmtDate(d.created_at)}</td>
                  <td>v{d.version}</td>
                  <td><span className={`badge ${d.status === 'deleted' ? 'badge-red' : d.status === 'draft' ? 'badge-grey' : 'badge-green'}`}>{d.status === 'deleted' ? 'В корзине' : d.status === 'draft' ? 'Черновик' : 'Готов'}</span></td>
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
