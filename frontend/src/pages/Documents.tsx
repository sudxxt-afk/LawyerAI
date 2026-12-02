import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { Copy, Download, FolderOpen, History, Pencil, Plus, RotateCcw, Star, Trash2 } from 'lucide-react'
import { api, backendDownMessage, ApiError, type DocItem, type DocVersion, type VersionDiff } from '../api'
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
  // Идея #38: история версий и сравнение (фронтенд для API #35).
  const [versionsDoc, setVersionsDoc] = useState<DocItem | null>(null)
  const [versions, setVersions] = useState<DocVersion[] | null>(null)
  const [versionsError, setVersionsError] = useState('')
  const [fromV, setFromV] = useState(0)
  const [toV, setToV] = useState(0)
  const [diff, setDiff] = useState<VersionDiff | null>(null)
  const [diffLoading, setDiffLoading] = useState(false)
  const [diffError, setDiffError] = useState('')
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

  /** Значение ответа для показа в diff: длинные обрезаются. */
  const fmtVal = (v: unknown) => {
    if (v === null || v === undefined || v === '') return '—'
    const s = typeof v === 'string' ? v : JSON.stringify(v)
    return s.length > 140 ? s.slice(0, 140) + '…' : s
  }

  const openVersions = async (d: DocItem) => {
    setVersionsDoc(d); setVersions(null); setDiff(null); setDiffError(''); setVersionsError('')
    try {
      const detail = await api.getDocument(d.id)
      const vs = detail.versions || []
      setVersions(vs)
      if (vs.length >= 2) { setFromV(vs[vs.length - 2].version); setToV(vs[vs.length - 1].version) }
      else if (vs.length === 1) { setFromV(vs[0].version); setToV(vs[0].version) }
    } catch {
      setVersionsError('Не удалось загрузить версии документа.')
    }
  }

  const compareVersions = async () => {
    if (!versionsDoc || fromV === toV) return
    setDiffLoading(true); setDiffError(''); setDiff(null)
    try { setDiff(await api.diffDocumentVersions(versionsDoc.id, fromV, toV)) }
    catch { setDiffError('Не удалось сравнить версии.') }
    finally { setDiffLoading(false) }
  }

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
                      <button className="btn btn-ghost btn-sm" onClick={() => openVersions(d)}><History size={13} aria-hidden="true" /> Версии</button>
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
      {versionsDoc && (
        <Modal title={`Версии — ${versionsDoc.name}`} onClose={() => setVersionsDoc(null)}>
          {versionsError && <div className="alert alert-warn">{versionsError}</div>}
          {!versions && !versionsError && <p className="muted">Загрузка версий…</p>}
          {versions && versions.length === 0 && <p>У документа пока нет версий.</p>}
          {versions && versions.length === 1 && (
            <p className="muted">У документа пока одна версия (v{versions[0].version}, {fmtDate(versions[0].created_at ?? undefined)}). Новая версия появляется при каждом изменении ответов договора.</p>
          )}
          {versions && versions.length >= 2 && (
            <>
              <p className="muted">Версий: {versions.length}. Последняя — v{versions[versions.length - 1].version} от {fmtDate(versions[versions.length - 1].created_at ?? undefined)}.</p>
              <div style={{ display: 'flex', gap: '0.5rem', alignItems: 'flex-end', flexWrap: 'wrap' }}>
                <div className="field"><label htmlFor="from-v">Сравнить с</label>
                  <select id="from-v" className="input" value={fromV} onChange={(e) => setFromV(Number(e.target.value))}>
                    {versions.map((v) => <option key={v.version} value={v.version}>v{v.version} — {fmtDate(v.created_at ?? undefined)}</option>)}
                  </select></div>
                <div className="field"><label htmlFor="to-v">и версию</label>
                  <select id="to-v" className="input" value={toV} onChange={(e) => setToV(Number(e.target.value))}>
                    {versions.map((v) => <option key={v.version} value={v.version}>v{v.version} — {fmtDate(v.created_at ?? undefined)}</option>)}
                  </select></div>
                <button className="btn" onClick={compareVersions} disabled={diffLoading || fromV === toV}>{diffLoading ? 'Сравнение…' : 'Сравнить'}</button>
              </div>
              {fromV === toV && <p className="muted">Выберите две разные версии.</p>}
              {diffError && <div className="alert alert-warn">{diffError}</div>}
              {diff && (
                <div style={{ marginTop: '1rem' }}>
                  <h3 style={{ marginTop: 0 }}>Что изменилось: v{diff.from_version} → v{diff.to_version}</h3>
                  {diff.answers.length === 0 && (!diff.clauses || (diff.clauses.added.length === 0 && diff.clauses.removed.length === 0 && diff.clauses.changed.length === 0)) && (
                    <p>Версии идентичны — различий нет.</p>
                  )}
                  {diff.answers.length > 0 && (
                    <>
                      <h4>Поля договора</h4>
                      <div style={{ overflowX: 'auto' }}>
                        <table className="table">
                          <thead><tr><th>Поле</th><th>Изменение</th><th>Было</th><th>Стало</th></tr></thead>
                          <tbody>
                            {diff.answers.map((a) => (
                              <tr key={a.field}>
                                <td><strong>{a.field}</strong></td>
                                <td><span className={`badge ${a.change === 'changed' ? 'badge-grey' : a.change === 'added' ? 'badge-green' : 'badge-red'}`}>{a.change === 'changed' ? 'Изменено' : a.change === 'added' ? 'Добавлено' : 'Удалено'}</span></td>
                                <td>{fmtVal(a.old)}</td>
                                <td>{fmtVal(a.new)}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </>
                  )}
                  {!diff.text_diff_available && (
                    <div className="alert alert-warn">Текст договора для одной из версий недоступен (файлы удалены) — показано только сравнение полей.</div>
                  )}
                  {diff.clauses && (
                    <>
                      <h4>Пункты договора</h4>
                      <p className="muted">Без изменений: {diff.clauses.unchanged} п.</p>
                      {diff.clauses.changed.map((c, i) => (
                        <div key={`ch-${i}`} className="card" style={{ marginBottom: '0.5rem' }}>
                          <span className="badge badge-grey">Переписан</span>
                          <p style={{ margin: '0.5rem 0 0.25rem' }}><strong>Было:</strong></p>
                          <div style={{ maxHeight: '140px', overflow: 'auto', whiteSpace: 'pre-wrap' }}>{c.old}</div>
                          <p style={{ margin: '0.5rem 0 0.25rem' }}><strong>Стало:</strong></p>
                          <div style={{ maxHeight: '140px', overflow: 'auto', whiteSpace: 'pre-wrap' }}>{c.new}</div>
                        </div>
                      ))}
                      {diff.clauses.added.map((c, i) => (
                        <div key={`add-${i}`} className="card" style={{ marginBottom: '0.5rem' }}>
                          <span className="badge badge-green">Добавлен</span>
                          <div style={{ marginTop: '0.5rem', maxHeight: '140px', overflow: 'auto', whiteSpace: 'pre-wrap' }}>{c}</div>
                        </div>
                      ))}
                      {diff.clauses.removed.map((c, i) => (
                        <div key={`rem-${i}`} className="card" style={{ marginBottom: '0.5rem' }}>
                          <span className="badge badge-red">Удалён</span>
                          <div style={{ marginTop: '0.5rem', maxHeight: '140px', overflow: 'auto', whiteSpace: 'pre-wrap' }}>{c}</div>
                        </div>
                      ))}
                    </>
                  )}
                </div>
              )}
            </>
          )}
        </Modal>
      )}
    </div>
  )
}
