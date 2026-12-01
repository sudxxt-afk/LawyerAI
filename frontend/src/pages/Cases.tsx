import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { Briefcase, Download, FolderOpen, Link2, Pencil, Plus, Trash2, Unlink } from 'lucide-react'
import { api, backendDownMessage, ApiError, type CaseItem, type Chat, type DocItem } from '../api'
import { EmptyState, Modal, useToasts, ToastHost } from '../components/ui'
import { usePageReveal } from '../motion'

// Idea #36: экран папок-дел в вебе. До этого дела (#30) и экспорт дела
// в PDF (#34) существовали только как API — пользоваться ими из
// интерфейса было нельзя. Страница: список дел, создание с цветом,
// переименование, привязка/отвязка диалогов и документов, экспорт
// всего дела одним PDF. Удаление дела только отвязывает содержимое —
// диалоги и документы остаются (это гарантирует backend).

const CASE_COLORS = ['', '#c41e2a', '#2563eb', '#16a34a', '#d97706', '#7c3aed', '#0e7490', '#6b7280']

export default function Cases() {
  const pageRef = usePageReveal<HTMLDivElement>()
  const [cases, setCases] = useState<CaseItem[]>([])
  const [chats, setChats] = useState<Chat[]>([])
  const [docs, setDocs] = useState<DocItem[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [newTitle, setNewTitle] = useState('')
  const [newColor, setNewColor] = useState('#c41e2a')
  const [editTitle, setEditTitle] = useState('')
  const [editColor, setEditColor] = useState('')
  const [chatToBind, setChatToBind] = useState('')
  const [docToBind, setDocToBind] = useState('')
  const [deleteCase, setDeleteCase] = useState<CaseItem | null>(null)
  const { toasts, push } = useToasts()

  const load = () => {
    Promise.all([api.listCases(), api.listChats(), api.listDocuments()])
      .then(([c, ch, d]) => { setCases(c); setChats(ch); setDocs(d); setLoading(false) })
      .catch((err) => { setError(err instanceof ApiError && err.status === 0 ? backendDownMessage() : 'Не удалось загрузить дела.'); setLoading(false) })
  }
  useEffect(load, [])

  const selected = cases.find((c) => c.id === selectedId) ?? null
  const caseChats = selected ? chats.filter((c) => c.case_id != null && String(c.case_id) === selected.id) : []
  const caseDocs = selected ? docs.filter((d) => d.case_id != null && String(d.case_id) === selected.id) : []
  const unboundChats = chats.filter((c) => c.case_id == null)
  const unboundDocs = docs.filter((d) => d.case_id == null)

  const openCase = (c: CaseItem) => {
    setSelectedId(c.id)
    setEditTitle(c.title)
    setEditColor(c.color || '')
    setChatToBind('')
    setDocToBind('')
  }

  const act = async (fn: () => Promise<unknown>, msg: string) => {
    try { await fn(); push(msg); load() } catch { push('Действие не выполнено: сервер недоступен.') }
  }

  const createCase = async () => {
    const title = newTitle.trim()
    if (!title) return
    try {
      const created = await api.createCase(title, newColor)
      push('Дело создано.')
      setNewTitle('')
      load()
      openCase(created)
    } catch { push('Не удалось создать дело: сервер недоступен.') }
  }

  const saveCase = async () => {
    if (!selected) return
    const title = editTitle.trim()
    if (!title) return
    await act(() => api.updateCase(selected.id, { title, color: editColor }), 'Дело сохранено.')
  }

  const exportPdf = async (c: CaseItem) => {
    try { await api.exportCasePdf(c.id); push('PDF дела скачивается.') }
    catch { push('Не удалось экспортировать дело: сервер недоступен.') }
  }

  const fmtDate = (s?: string) => (s ? new Date(s).toLocaleDateString('ru-RU') : '—')
  const colorDot = (color: string) => (
    <span aria-hidden="true" style={{ display: 'inline-block', width: 12, height: 12, borderRadius: '50%', background: color || '#6b7280', flexShrink: 0 }} />
  )

  return (
    <div ref={pageRef}>
      <ToastHost toasts={toasts} />
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '0.5rem' }} data-reveal>
        <h1>Дела</h1>
      </div>
      <p className="muted" data-reveal>Папка-дело собирает диалоги и документы по одному вопросу — «Спор с УК», «Развод», «Наследство». Удаление дела не удаляет содержимое: диалоги и документы просто возвращаются в общий список.</p>
      {error && <div className="alert alert-warn">{error}</div>}

      <div className="card" data-reveal>
        <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap', alignItems: 'center' }}>
          <input
            className="input"
            style={{ flex: '1 1 220px' }}
            placeholder="Название нового дела, например «Спор с УК»"
            value={newTitle}
            onChange={(e) => setNewTitle(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter') void createCase() }}
          />
          <span style={{ display: 'inline-flex', gap: '0.35rem', alignItems: 'center' }} role="group" aria-label="Цвет дела">
            {CASE_COLORS.map((col) => (
              <button
                key={col || 'none'}
                type="button"
                title={col ? `Цвет ${col}` : 'Без цвета'}
                aria-label={col ? `Цвет ${col}` : 'Без цвета'}
                aria-pressed={newColor === col}
                onClick={() => setNewColor(col)}
                style={{
                  width: 22, height: 22, borderRadius: '50%', cursor: 'pointer',
                  background: col || 'transparent',
                  border: newColor === col ? '2px solid currentColor' : '1px solid var(--hatch-widget-border, #ccc)',
                }}
              />
            ))}
            <input type="color" value={newColor || '#c41e2a'} onChange={(e) => setNewColor(e.target.value)} title="Свой цвет" aria-label="Свой цвет" style={{ width: 32, height: 26, padding: 0, border: 'none', background: 'none', cursor: 'pointer' }} />
          </span>
          <button className="btn btn-sm" onClick={() => void createCase()} disabled={!newTitle.trim()}><Plus size={15} aria-hidden="true" /> Создать дело</button>
        </div>
      </div>

      {loading ? (
        <div className="card"><p className="muted">Загрузка дел…</p></div>
      ) : cases.length === 0 ? (
        <div className="card">
          <EmptyState icon={Briefcase} title="Дел пока нет">
            <p>Создайте первое дело — и привяжите к нему диалоги и документы по одному вопросу, чтобы ничего не терялось в общем списке.</p>
          </EmptyState>
        </div>
      ) : (
        <div style={{ display: 'grid', gridTemplateColumns: 'minmax(220px, 320px) 1fr', gap: '1rem', alignItems: 'start' }} data-reveal>
          <div className="card" style={{ padding: 0, overflow: 'hidden' }}>
            {cases.map((c) => (
              <button
                key={c.id}
                type="button"
                onClick={() => openCase(c)}
                style={{
                  display: 'flex', width: '100%', gap: '0.6rem', alignItems: 'center', textAlign: 'left',
                  padding: '0.7rem 0.9rem', background: selectedId === c.id ? 'var(--hatch-widget-surface-muted, #f3f4f6)' : 'transparent',
                  border: 'none', borderBottom: '1px solid var(--hatch-widget-border, #e5e7eb)', cursor: 'pointer', color: 'inherit', font: 'inherit',
                }}
              >
                {colorDot(c.color)}
                <span style={{ flex: 1, minWidth: 0 }}>
                  <strong style={{ display: 'block', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{c.title}</strong>
                  <span className="small muted">{c.chats_count} {c.chats_count === 1 ? 'диалог' : 'диалогов'} · {c.documents_count} {c.documents_count === 1 ? 'документ' : 'документов'}</span>
                </span>
              </button>
            ))}
          </div>

          {selected ? (
            <div className="card">
              <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap', alignItems: 'center', marginBottom: '0.75rem' }}>
                {colorDot(selected.color)}
                <input className="input" style={{ flex: '1 1 200px' }} value={editTitle} onChange={(e) => setEditTitle(e.target.value)} aria-label="Название дела" />
                <input type="color" value={editColor || '#c41e2a'} onChange={(e) => setEditColor(e.target.value)} title="Цвет дела" aria-label="Цвет дела" style={{ width: 32, height: 26, padding: 0, border: 'none', background: 'none', cursor: 'pointer' }} />
                <button className="btn btn-sm" onClick={() => void saveCase()} disabled={!editTitle.trim() || (editTitle.trim() === selected.title && editColor === (selected.color || ''))}><Pencil size={13} aria-hidden="true" /> Сохранить</button>
                <button className="btn btn-ghost btn-sm" onClick={() => void exportPdf(selected)}><Download size={13} aria-hidden="true" /> Экспорт в PDF</button>
                <button className="btn btn-danger btn-sm" onClick={() => setDeleteCase(selected)}><Trash2 size={13} aria-hidden="true" /> Удалить дело</button>
              </div>
              <p className="small muted">Создано {fmtDate(selected.created_at)} · В деле: {caseChats.length} диалогов, {caseDocs.length} документов.</p>

              <h2 style={{ marginTop: '1rem' }}>Консультации</h2>
              {caseChats.length === 0 ? (
                <p className="muted">В деле пока нет диалогов.</p>
              ) : (
                <div style={{ display: 'grid', gap: '0.5rem' }}>
                  {caseChats.map((ch) => (
                    <div key={ch.id} style={{ display: 'flex', gap: '0.5rem', alignItems: 'center', flexWrap: 'wrap' }}>
                      <Link to={ch.mode === 'lawyer' ? `/app/lawyer?chat=${ch.id}` : `/app/chat?chat=${ch.id}`}><strong>{ch.title || 'Новый диалог'}</strong></Link>
                      <span className="badge badge-grey">{ch.mode === 'lawyer' ? 'Юрист' : 'Обычный чат'}</span>
                      <span className="small muted">{fmtDate(ch.updated_at)}</span>
                      <button className="btn btn-ghost btn-sm" onClick={() => void act(() => api.unbindChatFromCase(selected.id, ch.id), 'Диалог отвязан от дела.')}><Unlink size={13} aria-hidden="true" /> Отвязать</button>
                    </div>
                  ))}
                </div>
              )}
              {unboundChats.length > 0 && (
                <div style={{ display: 'flex', gap: '0.5rem', marginTop: '0.5rem', flexWrap: 'wrap', alignItems: 'center' }}>
                  <select className="input" style={{ flex: '1 1 220px' }} value={chatToBind} onChange={(e) => setChatToBind(e.target.value)} aria-label="Диалог без дела">
                    <option value="">Диалог без дела…</option>
                    {unboundChats.map((ch) => (
                      <option key={ch.id} value={ch.id}>{ch.title || 'Новый диалог'} ({ch.mode === 'lawyer' ? 'юрист' : 'обычный чат'})</option>
                    ))}
                  </select>
                  <button className="btn btn-ghost btn-sm" disabled={!chatToBind} onClick={() => { const id = chatToBind; setChatToBind(''); void act(() => api.bindChatToCase(selected.id, id), 'Диалог привязан к делу.') }}><Link2 size={13} aria-hidden="true" /> Привязать диалог</button>
                </div>
              )}

              <h2 style={{ marginTop: '1.25rem' }}>Документы</h2>
              {caseDocs.length === 0 ? (
                <p className="muted">В деле пока нет документов.</p>
              ) : (
                <div style={{ display: 'grid', gap: '0.5rem' }}>
                  {caseDocs.map((d) => (
                    <div key={d.id} style={{ display: 'flex', gap: '0.5rem', alignItems: 'center', flexWrap: 'wrap' }}>
                      <strong>{d.name}</strong>
                      <span className="small muted">{d.type} · v{d.version} · {fmtDate(d.created_at)}</span>
                      <button className="btn btn-ghost btn-sm" onClick={() => void act(() => api.unbindDocumentFromCase(selected.id, d.id), 'Документ отвязан от дела.')}><Unlink size={13} aria-hidden="true" /> Отвязать</button>
                    </div>
                  ))}
                </div>
              )}
              {unboundDocs.length > 0 && (
                <div style={{ display: 'flex', gap: '0.5rem', marginTop: '0.5rem', flexWrap: 'wrap', alignItems: 'center' }}>
                  <select className="input" style={{ flex: '1 1 220px' }} value={docToBind} onChange={(e) => setDocToBind(e.target.value)} aria-label="Документ без дела">
                    <option value="">Документ без дела…</option>
                    {unboundDocs.map((d) => (
                      <option key={d.id} value={d.id}>{d.name} ({d.type})</option>
                    ))}
                  </select>
                  <button className="btn btn-ghost btn-sm" disabled={!docToBind} onClick={() => { const id = docToBind; setDocToBind(''); void act(() => api.bindDocumentToCase(selected.id, id), 'Документ привязан к делу.') }}><Link2 size={13} aria-hidden="true" /> Привязать документ</button>
                </div>
              )}
              <p style={{ marginTop: '1rem' }}><Link to="/app/documents">Перейти к списку документов →</Link></p>
            </div>
          ) : (
            <div className="card">
              <EmptyState icon={FolderOpen} title="Выберите дело">
                <p>Нажмите на дело в списке слева — здесь появятся его консультации и документы.</p>
              </EmptyState>
            </div>
          )}
        </div>
      )}

      {deleteCase && (
        <Modal title="Удалить дело?" onClose={() => setDeleteCase(null)}>
          <p>Дело «{deleteCase.title}» будет удалено. Диалоги и документы останутся в общем списке — снимется только их привязка к делу.</p>
          <div style={{ display: 'flex', gap: '0.5rem', justifyContent: 'flex-end' }}>
            <button className="btn btn-ghost" onClick={() => setDeleteCase(null)}>Отмена</button>
            <button
              className="btn btn-danger"
              onClick={() => {
                const c = deleteCase
                setDeleteCase(null)
                setSelectedId(null)
                void act(() => api.deleteCase(c.id), 'Дело удалено. Диалоги и документы остались в общем списке.')
              }}
            >
              Удалить дело
            </button>
          </div>
        </Modal>
      )}
    </div>
  )
}
