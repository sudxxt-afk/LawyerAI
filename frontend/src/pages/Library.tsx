import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, type DocItem, type Chat } from '../api'

interface Fav { id: string; title: string; kind: string; to: string }

interface Norm { act: string; article: string; note: string }

const DEFAULT_NORMS: Norm[] = [
  { act: 'Гражданский кодекс РФ', article: 'ст. 309', note: 'Обязательства должны исполняться надлежащим образом.' },
  { act: 'Гражданский кодекс РФ', article: 'ст. 421', note: 'Свобода договора.' },
  { act: 'Трудовой кодекс РФ', article: 'ст. 81', note: 'Расторжение трудового договора по инициативе работодателя.' },
  { act: 'Закон о защите прав потребителей', article: 'ст. 25', note: 'Право покупателя на обмен товара надлежащего качества.' },
  { act: 'Гражданский кодекс РФ', article: 'ст. 782', note: 'Односторонний отказ от исполнения договора возмездного оказания услуг.' },
]

function loadNorms(): Norm[] {
  try {
    const raw = localStorage.getItem('lawyerai_norms')
    if (raw) return JSON.parse(raw) as Norm[]
  } catch { /* fall through to defaults */ }
  return DEFAULT_NORMS
}

export default function Library() {
  const [tab, setTab] = useState<'fav' | 'norms' | 'folders'>('fav')
  const [docs, setDocs] = useState<DocItem[]>([])
  const [chats, setChats] = useState<Chat[]>([])
  const [folders, setFolders] = useState<string[]>(() => {
    try { return JSON.parse(localStorage.getItem('lawyerai_folders') || '[]') } catch { return [] }
  })
  const [newFolder, setNewFolder] = useState('')
  const [error, setError] = useState('')
  const [savedNorms, setSavedNorms] = useState<Norm[]>(loadNorms)
  const [normAct, setNormAct] = useState('')
  const [normArticle, setNormArticle] = useState('')
  const [normNote, setNormNote] = useState('')

  const persistNorms = (next: Norm[]) => {
    setSavedNorms(next)
    localStorage.setItem('lawyerai_norms', JSON.stringify(next))
  }
  const addNorm = () => {
    const act = normAct.trim(); const article = normArticle.trim()
    if (!act || !article) return
    persistNorms([...savedNorms, { act, article, note: normNote.trim() }])
    setNormAct(''); setNormArticle(''); setNormNote('')
  }
  const removeNorm = (i: number) => persistNorms(savedNorms.filter((_, j) => j !== i))

  useEffect(() => {
    api.listDocuments().then(setDocs).catch(() => setError('Документы недоступны: backend не запущен на порту 8000.'))
    api.listChats().then(setChats).catch(() => {})
  }, [])

  const favIds: string[] = (() => {
    try { return JSON.parse(localStorage.getItem('lawyerai_favs') || '[]') } catch { return [] }
  })()
  const favs: Fav[] = [
    ...docs.filter((d) => favIds.includes(d.id)).map((d) => ({ id: d.id, title: d.name, kind: 'Документ', to: '/app/documents' })),
    ...chats.filter((c) => favIds.includes(c.id)).map((c) => ({ id: c.id, title: c.title || 'Чат без названия', kind: c.mode === 'lawyer' ? 'Чат с юристом' : 'Обычный чат', to: c.mode === 'lawyer' ? `/app/lawyer?chat=${c.id}` : `/app/chat?chat=${c.id}` })),
  ]
  const addFolder = () => {
    const name = newFolder.trim()
    if (!name) return
    // No duplicates (case-insensitive): before, the same name could be
    // added twice, and removeFolder then deleted every same-named folder.
    if (folders.some((f) => f.toLowerCase() === name.toLowerCase())) { setNewFolder(''); return }
    const next = [...folders, name]
    setFolders(next)
    localStorage.setItem('lawyerai_folders', JSON.stringify(next))
    setNewFolder('')
  }
  // Remove by index, not by name: two folders with the same name (e.g.
  // created before dedupe) must not both disappear on one click.
  const removeFolder = (index: number) => {
    const next = folders.filter((_, i) => i !== index)
    setFolders(next)
    localStorage.setItem('lawyerai_folders', JSON.stringify(next))
  }

  return (
    <div>
      <h1>Библиотека</h1>
      <p className="muted">Избранное, сохранённые нормы и папки.</p>
      {error && <div className="alert alert-warn">{error}</div>}
      <div className="tabs">
        <button className={tab === 'fav' ? 'active' : ''} onClick={() => setTab('fav')}>Избранное</button>
        <button className={tab === 'norms' ? 'active' : ''} onClick={() => setTab('norms')}>Сохранённые нормы</button>
        <button className={tab === 'folders' ? 'active' : ''} onClick={() => setTab('folders')}>Папки</button>
      </div>
      {tab === 'fav' && (
        favs.length === 0 ? <div className="card empty"><p><strong>В избранном пока пусто</strong></p><p>Отметьте документ звёздочкой ☆ в разделе «Мои документы» — он появится здесь.</p><p><Link to="/app/documents">Перейти к документам →</Link></p></div>
        : <div className="grid grid-2">{favs.map((f) => (
          <Link key={f.id} to={f.to} className="card mode-card" style={{ color: 'var(--text)' }}><span className="badge">{f.kind}</span><h3 style={{ marginTop: '0.5rem' }}>{f.title}</h3><span className="small muted">Открыть →</span></Link>
        ))}</div>
      )}
      {tab === 'norms' && (
        <>
          <div className="card" style={{ marginBottom: '1rem' }}>
            <h3>Сохранить норму</h3>
            <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap' }}>
              <input className="input" style={{ flex: '2 1 200px' }} placeholder="Акт, например: Гражданский кодекс РФ" value={normAct} onChange={(e) => setNormAct(e.target.value)} />
              <input className="input" style={{ flex: '1 1 120px' }} placeholder="Статья, например: ст. 309" value={normArticle} onChange={(e) => setNormArticle(e.target.value)} />
              <input className="input" style={{ flex: '2 1 200px' }} placeholder="Заметка (необязательно)" value={normNote} onChange={(e) => setNormNote(e.target.value)} />
              <button className="btn" onClick={addNorm} disabled={!normAct.trim() || !normArticle.trim()}>Сохранить</button>
            </div>
            <p className="small muted">Нормы хранятся в вашем браузере.</p>
          </div>
          {savedNorms.length === 0 ? (
            <div className="card empty"><p><strong>Сохранённых норм пока нет</strong></p><p>Добавьте первую через форму выше.</p></div>
          ) : (
            <div className="grid grid-2">{savedNorms.map((n, i) => (
              <div key={i} className="card"><strong>{n.act}</strong><p style={{ marginTop: '0.5rem' }}>{n.article}</p><p className="small muted">{n.note}</p>
                <button className="btn btn-ghost btn-sm" onClick={() => removeNorm(i)}>Удалить</button></div>
            ))}</div>
          )}
        </>
      )}
      {tab === 'folders' && (
        <div className="card">
          <div style={{ display: 'flex', gap: '0.5rem', marginBottom: '1rem' }}>
            <input className="input" placeholder="Название новой папки" value={newFolder} onChange={(e) => setNewFolder(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter') addFolder() }} />
            <button className="btn" onClick={addFolder}>Создать</button>
          </div>
          {folders.length === 0 ? <p className="muted">Папок пока нет. Создайте первую — например, «Работа» или «Недвижимость».</p>
          : folders.map((f, i) => (
            <p key={`${f}-${i}`}>📁 {f} <button className="btn btn-ghost btn-sm" onClick={() => removeFolder(i)}>Удалить</button></p>
          ))}
          <p className="small muted"><Link to="/app/documents">Перейти к документам →</Link></p>
        </div>
      )}
    </div>
  )
}
