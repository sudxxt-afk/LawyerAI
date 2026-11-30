import { useEffect, useState } from 'react'
import { NavLink, useParams } from 'react-router-dom'
import { api, backendDownMessage, ApiError, type BackupMeta } from '../api'
import { useToasts, ToastHost } from '../components/ui'

const TABS = [
  { id: 'stats', label: 'Статистика' },
  { id: 'users', label: 'Пользователи' },
  { id: 'quality', label: 'Очередь качества' },
  { id: 'prompts', label: 'Промпты' },
  { id: 'models', label: 'Модели' },
  { id: 'sources', label: 'Источники' },
  { id: 'templates', label: 'Шаблоны' },
  { id: 'tariffs', label: 'Тарифы' },
  { id: 'backups', label: 'Бэкапы' },
]

// Whitelist as it is in the backend code (search.py): 24 domains.
// Used as a fallback when the admin settings do not carry the list.
const WHITELIST_FALLBACK: Record<string, string[]> = {
  'P0 — официальные тексты актов': ['pravo.gov.ru', 'publication.pravo.gov.ru', 'minjust.gov.ru', 'rg.ru', 'kremlin.ru', 'government.ru', 'duma.gov.ru', 'council.gov.ru'],
  'P1 — высшие суды': ['vsrf.ru', 'ksrf.ru'],
  'P2 — судебная практика и ведомства': ['sudact.ru', 'sudrf.ru', 'kad.arbitr.ru', 'ras.arbitr.ru', 'nalog.gov.ru', 'rostrud.gov.ru', 'cbr.ru', 'rospotrebnadzor.ru', 'fssp.gov.ru', 'mintrud.gov.ru', 'minfin.gov.ru'],
  'P3 — справочные системы (только открытые разделы)': ['consultant.ru', 'base.garant.ru', 'garant.ru'],
}
const WHITELIST_PRIORITY: Record<string, string> = {
  'pravo.gov.ru': 'P0 — официальные тексты актов', 'publication.pravo.gov.ru': 'P0 — официальные тексты актов',
  'minjust.gov.ru': 'P0 — официальные тексты актов', 'rg.ru': 'P0 — официальные тексты актов',
  'kremlin.ru': 'P0 — официальные тексты актов', 'government.ru': 'P0 — официальные тексты актов',
  'duma.gov.ru': 'P0 — официальные тексты актов', 'council.gov.ru': 'P0 — официальные тексты актов',
  'vsrf.ru': 'P1 — высшие суды', 'ksrf.ru': 'P1 — высшие суды',
  'sudact.ru': 'P2 — судебная практика и ведомства', 'sudrf.ru': 'P2 — судебная практика и ведомства',
  'kad.arbitr.ru': 'P2 — судебная практика и ведомства', 'ras.arbitr.ru': 'P2 — судебная практика и ведомства',
  'nalog.gov.ru': 'P2 — судебная практика и ведомства', 'rostrud.gov.ru': 'P2 — судебная практика и ведомства',
  'cbr.ru': 'P2 — судебная практика и ведомства', 'rospotrebnadzor.ru': 'P2 — судебная практика и ведомства',
  'fssp.gov.ru': 'P2 — судебная практика и ведомства', 'mintrud.gov.ru': 'P2 — судебная практика и ведомства',
  'minfin.gov.ru': 'P2 — судебная практика и ведомства',
  'consultant.ru': 'P3 — справочные системы (только открытые разделы)', 'base.garant.ru': 'P3 — справочные системы (только открытые разделы)',
  'garant.ru': 'P3 — справочные системы (только открытые разделы)',
}

type SourceHealthItem = { domain: string; url: string; status: string; http_status: number | null; latency_ms: number | null; tier: string; checked_at: string; note: string | null }
type SourceHealth = { checked_at: string; cached: boolean; sources: SourceHealthItem[]; failed: string[]; summary: { total: number; ok: number; fail: number; scheduled: number; p0_failed: string[] } }

export default function Admin() {
  const { section = 'stats' } = useParams()
  const { toasts, push } = useToasts()
  const [stats, setStats] = useState<{ users: number; chats_today: number; documents: number; reviews: number } | null>(null)
  const [users, setUsers] = useState<{ email: string; name?: string; tariff?: string; role?: string }[]>([])
  const [quality, setQuality] = useState<{ id: number; chat_id: number; question?: string | null; content?: string | null; rating?: number | null; model?: string; reason?: string | null; created_at: string }[]>([])
  const [sourceHealth, setSourceHealth] = useState<SourceHealth | null>(null)
  const [healthLoading, setHealthLoading] = useState(false)
  const [healthRefreshing, setHealthRefreshing] = useState(false)
  const [prompts, setPrompts] = useState<{ id: string; name: string; version: number; text: string }[]>([])
  const [adminSettings, setAdminSettings] = useState<Record<string, unknown>>({})
  const [models, setModels] = useState({ lawyer_model: '', cheap_model: '', lawyer_temperature: 0.25, general_temperature: 0.7 })
  const [tariffsEdit, setTariffsEdit] = useState<Record<string, { price: number; lawyer_per_day: number; docs_per_month: number }>>({})
  const [templateCount, setTemplateCount] = useState<number | null>(null)
  const [backups, setBackups] = useState<BackupMeta[]>([])
  const [backupsLoaded, setBackupsLoaded] = useState(false)
  const [backupPass, setBackupPass] = useState('')
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  const [promptName, setPromptName] = useState('')
  const [promptText, setPromptText] = useState('')

  useEffect(() => {
    setLoading(true)
    Promise.allSettled([api.adminStats(), api.adminUsers(), api.adminQuality(), api.getPrompts(), api.getAdminSettings(), api.listTemplates()])
      .then(([s, u, q, p, a, t]) => {
        if (s.status === 'fulfilled') setStats(s.value)
        if (u.status === 'fulfilled') setUsers(u.value)
        if (q.status === 'fulfilled') setQuality(q.value)
        if (p.status === 'fulfilled') setPrompts(p.value)
        if (a.status === 'fulfilled') {
          setAdminSettings(a.value)
          const m = (a.value.models || {}) as Record<string, unknown>
          setModels({
            lawyer_model: typeof m.lawyer_model === 'string' ? m.lawyer_model : '',
            cheap_model: typeof m.cheap_model === 'string' ? m.cheap_model : '',
            lawyer_temperature: typeof m.lawyer_temperature === 'number' ? m.lawyer_temperature : 0.25,
            general_temperature: typeof m.general_temperature === 'number' ? m.general_temperature : 0.7,
          })
          const tr = (a.value.tariffs || {}) as Record<string, Record<string, number>>
          const next: Record<string, { price: number; lawyer_per_day: number; docs_per_month: number }> = {}
          for (const [k, v] of Object.entries(tr)) {
            next[k] = { price: v.price ?? 0, lawyer_per_day: v.lawyer_per_day ?? 0, docs_per_month: v.docs_per_month ?? 0 }
          }
          setTariffsEdit(next)
        }
        if (t.status === 'fulfilled') setTemplateCount(t.value.length)
        if (s.status === 'rejected') setError(backendDownMessage())
        setLoading(false)
      })
  }, [])

  // Source health (IDEAS.md #25): loaded lazily when the tab opens —
  // the first call may run a live probe, later ones serve the cache.
  useEffect(() => {
    if (section !== 'sources' || sourceHealth) return
    setHealthLoading(true)
    api.adminSourceHealth()
      .then(setSourceHealth)
      .catch((err) => push(err instanceof ApiError ? err.message : backendDownMessage()))
      .finally(() => setHealthLoading(false))
  }, [section]) // eslint-disable-line react-hooks/exhaustive-deps

  const refreshHealth = async () => {
    setHealthRefreshing(true)
    try {
      const data = await api.refreshSourceHealth()
      setSourceHealth(data)
      push(data.summary.fail === 0
        ? 'Источники перепроверены: все доступны.'
        : `Источники перепроверены: недоступно ${data.summary.fail} из ${data.summary.total}.`)
    }
    catch (err) { push(err instanceof ApiError ? err.message : backendDownMessage()) }
    finally { setHealthRefreshing(false) }
  }

  // Encrypted DB backups (IDEAS.md #27): loaded lazily when the tab
  // opens. The passphrase is typed here for every create/restore and
  // is never stored — lose it and the backup cannot be decrypted.
  useEffect(() => {
    if (section !== 'backups' || backupsLoaded) return
    api.listBackups()
      .then((list) => { setBackups(list); setBackupsLoaded(true) })
      .catch((err) => push(err instanceof ApiError ? err.message : backendDownMessage()))
  }, [section]) // eslint-disable-line react-hooks/exhaustive-deps

  const createBackup = async () => {
    if (backupPass.length < 12) { push('Парольная фраза — минимум 12 символов.'); return }
    try {
      const created = await api.createBackup(backupPass)
      setBackups((prev) => [created, ...prev])
      push('Бэкап создан и зашифрован. Сохраните парольную фразу — без неё файл не восстановить.')
    }
    catch (err) { push(err instanceof ApiError ? err.message : backendDownMessage()) }
  }
  const downloadBackup = async (b: BackupMeta) => {
    try { await api.downloadBackup(b); push('Зашифрованный файл бэкапа скачан.') }
    catch (err) { push(err instanceof ApiError ? err.message : backendDownMessage()) }
  }
  const restoreBackup = async (b: BackupMeta) => {
    if (backupPass.length < 12) { push('Введите парольную фразу этого бэкапа (минимум 12 символов).'); return }
    if (!window.confirm(`Восстановить базу из бэкапа ${b.filename}? Текущие данные заменятся снимком на момент бэкапа.`)) return
    try {
      const res = await api.restoreBackup(b.id, backupPass)
      push(`База восстановлена из бэкапа. ${res.note}`)
      const list = await api.listBackups()
      setBackups(list)
    }
    catch (err) { push(err instanceof ApiError ? err.message : backendDownMessage()) }
  }
  const deleteBackup = async (b: BackupMeta) => {
    if (!window.confirm(`Удалить бэкап ${b.filename}? Файл и запись удалятся безвозвратно.`)) return
    try {
      await api.deleteBackup(b.id)
      setBackups((prev) => prev.filter((x) => x.id !== b.id))
      push('Бэкап удалён.')
    }
    catch (err) { push(err instanceof ApiError ? err.message : backendDownMessage()) }
  }

  const savePrompt = async () => {
    if (!promptName.trim() || !promptText.trim()) { push('Заполните название и текст промпта.'); return }
    try { await api.createPrompt({ name: promptName.trim(), text: promptText.trim() }); push('Промпт сохранён как новая версия.'); setPromptName(''); setPromptText('') }
    catch (err) { push(err instanceof ApiError ? err.message : backendDownMessage()) }
  }
  const saveModels = async () => {
    try {
      await api.putAdminSettings({ models })
      // Models ARE applied now (stub-sweep): llm.resolve_models reads
      // these admin settings for every new answer. In demo mode (no
      // OpenRouter key) there is no model to apply them to yet — the
      // values still take effect the moment a key appears.
      push('Модели сохранены и применяются к новым ответам.')
    }
    catch (err) { push(err instanceof ApiError ? err.message : backendDownMessage()) }
  }
  const saveTariffs = async () => {
    try {
      await api.putAdminSettings({ tariffs: tariffsEdit })
      // Tariffs ARE applied now (stub-sweep): limits and subscribe
      // prices read the effective tariffs — the change is live at once.
      push('Тарифы сохранены и действуют сразу: лимиты и цены подписки берутся из этой таблицы.')
    }
    catch (err) { push(err instanceof ApiError ? err.message : backendDownMessage()) }
  }
  const actQuality = async (id: number, action: 'reviewed' | 'dismissed') => {
    try {
      await api.adminQualityAction(id, action)
      setQuality((prev) => prev.filter((q) => q.id !== id))
      push(action === 'reviewed' ? 'Ответ отмечен проверенным и убран из очереди.' : 'Ответ отклонён и убран из очереди.')
    }
    catch (err) { push(err instanceof ApiError ? err.message : backendDownMessage()) }
  }

  return (
    <div>
      <ToastHost toasts={toasts} />
      <h1>Панель администратора</h1>
      {error && <div className="alert alert-warn">{error} Раздел доступен только администраторам; данные требуют запущенного backend.</div>}
      <div className="tabs">
        {TABS.map((t) => (
          <NavLink key={t.id} to={`/admin/${t.id}`} className={({ isActive }) => (isActive || section === t.id ? 'active' : '')}>{t.label}</NavLink>
        ))}
      </div>
      {loading ? <p className="muted">Загрузка данных…</p> : !TABS.some((t) => t.id === section) ? (
        <div className="card empty">
          <p><strong>Раздел «{section}» не найден</strong></p>
          <p>Такого раздела в панели администратора нет.</p>
          <p><a href="/admin/stats">Перейти к статистике</a></p>
        </div>
      ) : (
        <>
          {section === 'stats' && (
            <div className="stat-grid">
              <div className="card"><div className="stat-num">{stats?.users ?? '—'}</div><p className="muted small">Пользователей</p></div>
              <div className="card"><div className="stat-num">{stats?.chats_today ?? '—'}</div><p className="muted small">Чатов сегодня</p></div>
              <div className="card"><div className="stat-num">{stats?.documents ?? '—'}</div><p className="muted small">Документов</p></div>
              <div className="card"><div className="stat-num">{stats?.reviews ?? '—'}</div><p className="muted small">Проверок договоров</p></div>
            </div>
          )}
          {section === 'users' && (
            <div className="card" style={{ padding: 0, overflowX: 'auto' }}>
              {users.length === 0 ? <div className="empty">Пользователей не найдено.</div> : (
                <table className="table"><thead><tr><th>Имя</th><th>Email</th><th>Тариф</th><th>Роль</th></tr></thead>
                <tbody>{users.map((u) => <tr key={u.email}><td>{u.name || '—'}</td><td>{u.email}</td><td>{u.tariff || 'free'}</td><td>{u.role === 'admin' ? 'Администратор' : 'Пользователь'}</td></tr>)}</tbody></table>
              )}
            </div>
          )}
          {section === 'quality' && (
            <>
              <p className="small muted">Ответы с низкими оценками. Проверенный или отклонённый ответ уходит из очереди, действие записывается в журнал аудита.</p>
              {quality.length === 0 ? <div className="card empty">Очередь качества пуста.</div> : quality.map((q) => (
                <div key={q.id} className="card" style={{ marginBottom: '1rem' }}>
                  <p><strong>Вопрос:</strong> {q.question || '—'}</p>
                  <p className="small muted">{q.content || '—'}</p>
                  <p className="small">Оценка: {q.rating === -1 ? 'Не полезно' : (q.rating ?? 'нет')} · Модель: {q.model || '—'}{q.reason ? ` · Причина: ${q.reason}` : ''} · {new Date(q.created_at).toLocaleString('ru-RU')}</p>
                  <div style={{ display: 'flex', gap: '0.5rem', marginTop: '0.5rem' }}>
                    <button className="btn btn-sm" onClick={() => actQuality(q.id, 'reviewed')}>Проверено</button>
                    <button className="btn btn-ghost btn-sm" onClick={() => actQuality(q.id, 'dismissed')}>Отклонить</button>
                  </div>
                </div>
              ))}
            </>
          )}
          {section === 'prompts' && (
            <div>
              {prompts.length === 0 ? <div className="card empty">Промптов пока нет.</div> : prompts.map((p) => (
                <div key={p.id} className="card" style={{ marginBottom: '1rem' }}><strong>{p.name}</strong> <span className="badge">v{p.version}</span><p className="small muted" style={{ whiteSpace: 'pre-wrap' }}>{p.text}</p></div>
              ))}
              <div className="card">
                <h3>Новый промпт</h3>
                <div className="field"><label htmlFor="pr-name">Название</label><input id="pr-name" className="input" value={promptName} onChange={(e) => setPromptName(e.target.value)} /></div>
                <div className="field"><label htmlFor="pr-text">Текст</label><textarea id="pr-text" className="textarea" rows={5} value={promptText} onChange={(e) => setPromptText(e.target.value)} /></div>
                <button className="btn" onClick={savePrompt}>Сохранить промпт</button>
              </div>
            </div>
          )}
          {section === 'models' && (
            <div className="card" style={{ maxWidth: 640 }}>
              <h3>Модели</h3>
              <p className="muted small">Модели из этих настроек применяются к новым ответам. В демо-режиме (без ключа OpenRouter) ответы строятся без модели — значения вступят в силу, как только появится ключ.</p>
              <div className="field"><label htmlFor="m-lawyer">Модель юриста</label>
                <input id="m-lawyer" className="input" value={models.lawyer_model} onChange={(e) => setModels((p) => ({ ...p, lawyer_model: e.target.value }))} placeholder="vendor/model-name" /></div>
              <div className="field"><label htmlFor="m-cheap">Дешёвая модель (обычный чат)</label>
                <input id="m-cheap" className="input" value={models.cheap_model} onChange={(e) => setModels((p) => ({ ...p, cheap_model: e.target.value }))} placeholder="vendor/model-name" /></div>
              <div className="field"><label htmlFor="m-temp-l">Температура юриста (0–1)</label>
                <input id="m-temp-l" className="input" type="number" min={0} max={1} step={0.05} value={models.lawyer_temperature} onChange={(e) => setModels((p) => ({ ...p, lawyer_temperature: Math.min(1, Math.max(0, Number(e.target.value) || 0)) }))} /></div>
              <div className="field"><label htmlFor="m-temp-g">Температура обычного чата (0–1)</label>
                <input id="m-temp-g" className="input" type="number" min={0} max={1} step={0.05} value={models.general_temperature} onChange={(e) => setModels((p) => ({ ...p, general_temperature: Math.min(1, Math.max(0, Number(e.target.value) || 0)) }))} /></div>
              <button className="btn" onClick={saveModels}>Сохранить модели</button>
            </div>
          )}
          {section === 'sources' && (
            <>
            <div className="card" style={{ maxWidth: 640 }}>
              <h3>Белый список источников поиска</h3>
              <p className="small muted">Поиск ходит только по этим доменам. Форумы, блоги и пересказы новостей не используются.</p>
              {(() => {
                const fromServer = ((adminSettings.search as Record<string, unknown> | undefined)?.whitelist) as string[] | undefined
                const groups: Record<string, string[]> = {}
                const list = fromServer && fromServer.length ? fromServer : Object.values(WHITELIST_FALLBACK).flat()
                for (const d of list) {
                  const g = WHITELIST_PRIORITY[d] || 'P2 — судебная практика и ведомства'
                  if (!groups[g]) groups[g] = []
                  if (!groups[g].includes(d)) groups[g].push(d)
                }
                return Object.entries(groups).map(([g, ds]) => (
                  <div key={g} style={{ marginBottom: '0.75rem' }}>
                    <strong className="small">{g}</strong>
                    <p className="small muted">{ds.join(', ')}</p>
                  </div>
                ))
              })()}
              <p className="small">sudact.ru — агрегатор судебных актов: его нормы сверяются с официальным источником и не могут быть единственным источником ответа.</p>
            </div>
            <div className="card" style={{ maxWidth: 640, marginTop: '1rem' }}>
              <h3>Доступность источников</h3>
              <p className="small muted">Проверка доступности каждого домена из белого списка (кэш ~15 минут). Если источник P0 недоступен — ответы юриста строятся без него.</p>
              {healthLoading ? <p className="muted">Проверка источников…</p> : sourceHealth ? (
                <>
                  <p className="small">Проверено: {new Date(sourceHealth.checked_at).toLocaleString('ru-RU')}{sourceHealth.cached ? ' (из кэша)' : ''} · Доступно {sourceHealth.summary.ok} из {sourceHealth.summary.total}{sourceHealth.summary.fail > 0 ? ` · Недоступно: ${sourceHealth.failed.join(', ')}` : ''}</p>
                  <table className="table"><thead><tr><th>Источник</th><th>Статус</th><th>Ответ</th></tr></thead>
                  <tbody>{sourceHealth.sources.map((s) => (
                    <tr key={s.domain}>
                      <td>{s.domain} <span className="badge">{s.tier}</span>{s.note ? <div className="small muted">{s.note}</div> : null}</td>
                      <td>{s.status === 'ok' ? 'Доступна' : s.status === 'scheduled' ? 'По расписанию' : 'Недоступна'}</td>
                      <td className="small muted">{s.http_status ? `HTTP ${s.http_status}` : '—'}{s.latency_ms !== null ? ` · ${s.latency_ms} мс` : ''}</td>
                    </tr>
                  ))}</tbody></table>
                </>
              ) : <p className="muted small">Данные о доступности не загружены.</p>}
              <button className="btn" style={{ marginTop: '0.75rem' }} onClick={refreshHealth} disabled={healthRefreshing}>{healthRefreshing ? 'Проверка…' : 'Перепроверить'}</button>
            </div>
            </>
          )}
          {section === 'templates' && (
            <div className="card"><h3>Шаблоны договоров</h3>
              <p className="muted">В каталоге {templateCount === null ? '…' : `${templateCount} шаблонов`}. Шаблоны управляются в backend (каталог шаблонов).</p>
              <p><a href="/app/contracts">Открыть каталог</a></p></div>
          )}
          {section === 'tariffs' && (
            <div className="card" style={{ maxWidth: 640 }}>
              <h3>Тарифы</h3>
              <p className="muted small">Значения применяются сразу: лимиты запросов и документов, а также цены подписки берутся из этой таблицы. −1 в документах — без лимита. Неверные значения отклоняются при сохранении.</p>
              {Object.entries(tariffsEdit).map(([id, t]) => (
                <div key={id} style={{ borderTop: '1px solid var(--border)', paddingTop: '0.75rem', marginBottom: '0.75rem' }}>
                  <strong>{id}</strong>
                  <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap', marginTop: '0.5rem' }}>
                    <label className="small">Цена, ₽/мес<br /><input className="input" style={{ width: 110 }} type="number" min={0} value={t.price} onChange={(e) => setTariffsEdit((p) => ({ ...p, [id]: { ...t, price: Math.max(0, Number(e.target.value) || 0) } }))} /></label>
                    <label className="small">Запросов юристу в день<br /><input className="input" style={{ width: 110 }} type="number" min={0} value={t.lawyer_per_day} onChange={(e) => setTariffsEdit((p) => ({ ...p, [id]: { ...t, lawyer_per_day: Math.max(0, Number(e.target.value) || 0) } }))} /></label>
                    <label className="small">Документов в месяц<br /><input className="input" style={{ width: 110 }} type="number" min={-1} value={t.docs_per_month} onChange={(e) => setTariffsEdit((p) => ({ ...p, [id]: { ...t, docs_per_month: Number(e.target.value) || 0 } }))} /></label>
                  </div>
                </div>
              ))}
              <button className="btn" onClick={saveTariffs}>Сохранить тарифы</button>
              <p style={{ marginTop: '0.75rem' }}><a href="/pricing">Открыть страницу тарифов</a></p>
            </div>
          )}
          {section === 'backups' && (
            <div className="card" style={{ maxWidth: 720 }}>
              <h3>Резервные копии базы</h3>
              <p className="muted small">Зашифрованный снимок всей базы (пользователи, чаты, документы). Парольная фраза вводится при каждом создании и восстановлении и нигде не хранится: потеряли фразу — бэкап не восстановить. Восстановление заменяет текущую базу снимком; запись этого бэкапа после этого может исчезнуть из списка (таблица бэкапов тоже возвращается к снимку), файл на диске сохраняется.</p>
              <div className="field"><label htmlFor="bk-pass">Парольная фраза (минимум 12 символов)</label>
                <input id="bk-pass" className="input" type="password" value={backupPass} onChange={(e) => setBackupPass(e.target.value)} autoComplete="off" /></div>
              <button className="btn" onClick={createBackup}>Создать бэкап</button>
              {backups.length === 0 ? <p className="muted" style={{ marginTop: '1rem' }}>Бэкапов пока нет.</p> : (
                <table className="table" style={{ marginTop: '1rem' }}><thead><tr><th>Файл</th><th>Размер</th><th>Создан</th><th></th></tr></thead>
                <tbody>{backups.map((b) => (
                  <tr key={b.id}>
                    <td className="small">{b.filename}<div className="small muted">{b.db_kind} · sha256 {b.sha256.slice(0, 12)}…</div></td>
                    <td className="small">{(b.size_bytes / 1024).toFixed(1)} КБ</td>
                    <td className="small">{new Date(b.created_at).toLocaleString('ru-RU')}</td>
                    <td style={{ whiteSpace: 'nowrap' }}>
                      <button className="btn btn-sm" onClick={() => downloadBackup(b)}>Скачать</button>{' '}
                      <button className="btn btn-sm" onClick={() => restoreBackup(b)}>Восстановить</button>{' '}
                      <button className="btn btn-ghost btn-sm" onClick={() => deleteBackup(b)}>Удалить</button>
                    </td>
                  </tr>
                ))}</tbody></table>
              )}
            </div>
          )}
        </>
      )}
    </div>
  )
}
