import { useEffect, useMemo, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { api, backendDownMessage, ApiError, type Template } from '../api'
import { FALLBACK_TEMPLATES } from '../data'
import { SLUG_ALIASES } from '../researchTemplates'
import { ContractPreview } from '../components/chat'

export default function Constructor() {
  const { slug = '' } = useParams()
  const [template, setTemplate] = useState<Template | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [answers, setAnswers] = useState<Record<string, string>>({})
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({})
  const [step, setStep] = useState(0)
  const [docId, setDocId] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [savedMsg, setSavedMsg] = useState('')

  useEffect(() => {
    setLoading(true)
    api.getTemplate(slug)
      .then((t) => { setTemplate(t); setLoading(false) })
      .catch(() => {
        const local = FALLBACK_TEMPLATES.find((t) => t.slug === slug)
          || FALLBACK_TEMPLATES.find((t) => t.slug === SLUG_ALIASES[slug]) || null
        setTemplate(local)
        if (!local) setError('Шаблон не найден.')
        else setError(backendDownMessage())
        setLoading(false)
      })
  }, [slug])

  // Шаги анкеты: группируем поля по 4 на шаг
  const steps = useMemo(() => {
    if (!template) return []
    const chunk = 4
    const out: Template['fields'][] = []
    for (let i = 0; i < template.fields.length; i += chunk) out.push(template.fields.slice(i, i + chunk))
    return out
  }, [template])

  const filled = template ? template.fields.filter((f) => answers[f.key]?.trim()).length : 0
  const total = template?.fields.length || 0
  const progress = total ? Math.round((filled / total) * 100) : 0

  const validateStep = (): boolean => {
    if (!template) return false
    const errs: Record<string, string> = {}
    for (const f of steps[step] || []) {
      const v = (answers[f.key] || '').trim()
      if (f.required && !v) errs[f.key] = 'Заполните это поле.'
      else if (f.type === 'number' && v && Number.isNaN(Number(v))) errs[f.key] = 'Введите число.'
      else if (f.type === 'date' && v && !/^\d{4}-\d{2}-\d{2}$/.test(v)) errs[f.key] = 'Введите дату.'
      else if (v && ((f.validation || f.type) === 'passport')) {
        const head = v.split(/выдан[ао]?/i)[0].replace(/серия|№|номер/gi, ' ')
        const run = head.match(/(\d[\d\s-]*\d)/)
        if (!run || run[1].replace(/\D/g, '').length < 10) errs[f.key] = 'Паспорт: серия 4 цифры + номер 6 цифр.'
      }
      else if (v && ((f.validation || f.type) === 'phone')) {
        const digits = v.replace(/\D/g, '')
        if (!(digits.length === 11 && (digits[0] === '7' || digits[0] === '8'))) errs[f.key] = 'Телефон: +7 XXX XXX-XX-XX.'
      } else if (v && ((f.validation || f.type) === 'email') && !/^[^@\s]+@[^@\s]+\.[^@\s]{2,}$/.test(v)) errs[f.key] = 'Введите корректный e-mail.'
    }
    setFieldErrors(errs)
    return Object.keys(errs).length === 0
  }

  // Опции select-поля: [{value, label}] или plain strings.
  const selectOptions = (f: Template['fields'][number]) =>
    (f.options || []).map((o) => (typeof o === 'string' ? { value: o, label: o } : o))

  // Ответы для предпросмотра: коды select -> человекочитаемые подписи,
  // чекбоксы true/false -> да/нет, чтобы в предпросмотре не было кодов.
  const previewAnswers = useMemo(() => {
    if (!template) return answers
    const out: Record<string, string> = { ...answers }
    for (const f of template.fields) {
      const v = answers[f.key]
      if (!v) continue
      if (f.type === 'select') {
        const opt = selectOptions(f).find((o) => o.value === v)
        if (opt) out[f.key] = opt.label
      } else if (f.type === 'checkbox') {
        out[f.key] = v === 'true' || v === 'да' ? 'да' : 'нет'
      }
    }
    return out
  }, [template, answers])

  const generate = async () => {
    if (!template) return
    const errs: Record<string, string> = {}
    for (const f of template.fields) if (f.required && !(answers[f.key] || '').trim()) errs[f.key] = 'Заполните это поле.'
    setFieldErrors(errs)
    if (Object.keys(errs).length) { setError('Заполните обязательные поля — они отмечены ниже.'); return }
    setBusy(true); setError('')
    try {
      const doc = await api.createDocument(template.slug, answers)
      setDocId(doc.id)
      setSavedMsg('Документ создан и сохранён в разделе «Мои документы».')
    } catch (err) {
      setError(err instanceof ApiError ? err.message : backendDownMessage())
    } finally { setBusy(false) }
  }

  const download = async (format: 'docx' | 'pdf') => {
    if (!docId) return
    try {
      const a = document.createElement('a')
      a.href = await api.downloadUrl(docId, format)
      a.download = `${slug}.${format}`
      document.body.appendChild(a); a.click(); a.remove()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : backendDownMessage())
    }
  }

  if (loading) return <div className="page"><p className="muted">Загрузка шаблона…</p><div className="card" style={{ height: 200 }} /></div>
  if (!template) return <div className="page"><div className="alert alert-error">{error || 'Шаблон не найден.'}</div><Link to="/app/contracts">← К каталогу шаблонов</Link></div>

  const currentFields = steps[step] || []
  return (
    <div>
      <p className="small"><Link to="/app/contracts">← Каталог шаблонов</Link></p>
      <h1>{template.title}</h1>
      <p className="muted">{template.description} · Версия {template.version}{template.updated_at ? ` · обновлён ${new Date(template.updated_at).toLocaleDateString('ru-RU')}` : ''}</p>
      {error && <div className="alert alert-warn">{error}</div>}
      {savedMsg && <div className="alert alert-info">{savedMsg}</div>}

      <div style={{ marginBottom: '1rem' }}>
        <div style={{ display: 'flex', justifyContent: 'space-between' }} className="small muted">
          <span>Заполнено: {filled} из {total} полей</span><span>{progress}%</span>
        </div>
        <div className="progress"><div style={{ width: `${progress}%` }} /></div>
        <div style={{ display: 'flex', gap: '0.5rem', marginTop: '0.75rem', flexWrap: 'wrap' }}>
          {steps.map((_, i) => (
            <button key={i} className={`chip${i === step ? ' active' : ''}`} onClick={() => setStep(i)}>Шаг {i + 1}</button>
          ))}
        </div>
      </div>

      <div className="constructor-layout">
        <div className="card">
          <h3>Шаг {step + 1} из {steps.length}</h3>
          {currentFields.map((f) => (
            <div className="field" key={f.key}>
              {f.type !== 'checkbox' && <label htmlFor={f.key}>{f.label}{f.required ? ' *' : ''}</label>}
              {f.type === 'textarea' ? (
                <textarea id={f.key} className="textarea" rows={3} placeholder={f.placeholder} value={answers[f.key] || ''} onChange={(e) => setAnswers((p) => ({ ...p, [f.key]: e.target.value }))} />
              ) : f.type === 'checkbox' ? (
                <label style={{ display: 'flex', gap: '0.5rem', alignItems: 'center' }}>
                  <input id={f.key} type="checkbox" checked={answers[f.key] === 'true'} onChange={(e) => setAnswers((p) => ({ ...p, [f.key]: e.target.checked ? 'true' : 'false' }))} />
                  <span>{f.label}{f.required ? ' *' : ''}</span>
                </label>
              ) : f.type === 'select' ? (
                <select id={f.key} className="select" value={answers[f.key] || ''} onChange={(e) => setAnswers((p) => ({ ...p, [f.key]: e.target.value }))}>
                  <option value="">Выберите…</option>
                  {selectOptions(f).map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
                </select>
              ) : (
                <input id={f.key} className="input" type={f.type} placeholder={f.placeholder} value={answers[f.key] || ''} onChange={(e) => setAnswers((p) => ({ ...p, [f.key]: e.target.value }))} />
              )}
              {f.hint && <div className="hint">{f.hint}</div>}
              {fieldErrors[f.key] && <div className="error">{fieldErrors[f.key]}</div>}
            </div>
          ))}
          <div style={{ display: 'flex', gap: '0.5rem', justifyContent: 'space-between', flexWrap: 'wrap' }}>
            <button className="btn btn-ghost" disabled={step === 0} onClick={() => setStep(step - 1)}>← Назад</button>
            {step < steps.length - 1 ? (
              <button className="btn" onClick={() => { if (validateStep()) setStep(step + 1) }}>Далее →</button>
            ) : (
              <button className="btn" onClick={generate} disabled={busy}>{busy ? 'Создание…' : 'Сформировать документ'}</button>
            )}
          </div>
          {docId && (
            <div style={{ marginTop: '1rem', display: 'flex', gap: '0.5rem', flexWrap: 'wrap' }}>
              <button className="btn btn-outline" onClick={() => download('docx')}>Скачать DOCX</button>
              <button className="btn btn-outline" onClick={() => download('pdf')}>Скачать PDF</button>
              <Link className="btn btn-ghost" to="/app/documents">Мои документы →</Link>
            </div>
          )}
        </div>
        <div>
          <h3 className="small muted" style={{ textTransform: 'uppercase' }}>Предпросмотр документа</h3>
          <ContractPreview title={template.title} fields={template.fields} answers={previewAnswers} clauses={template.clauses} />
        </div>
      </div>
    </div>
  )
}
