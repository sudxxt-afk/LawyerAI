import { useState } from 'react'
import { api, backendDownMessage, ApiError } from '../api'

type Risk = { clause: string; risk: string; level: 'high' | 'medium' | 'low'; norm: { act: string; article: string }; suggestion: string }

const LEVEL_LABEL: Record<string, string> = { high: 'Высокий риск', medium: 'Средний риск', low: 'Низкий риск' }
const LEVEL_BADGE: Record<string, string> = { high: 'badge-red', medium: 'badge-amber', low: 'badge-green' }

export default function Review() {
  const [file, setFile] = useState<File | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [score, setScore] = useState<number | null>(null)
  const [risks, setRisks] = useState<Risk[]>([])
  const [reviewId, setReviewId] = useState<string | null>(null)

  const submit = async () => {
    if (!file) { setError('Выберите файл DOCX или PDF.'); return }
    setBusy(true); setError('')
    try {
      const { id } = await api.uploadReview(file)
      setReviewId(id)
      const res = await api.getReview(id)
      setScore(res.score); setRisks(res.risks)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : backendDownMessage())
    } finally { setBusy(false) }
  }

  const exportPdf = () => {
    if (!reviewId) return
    window.open(`/api/review/${reviewId}/export?format=pdf`, '_blank')
  }

  return (
    <div>
      <h1>Проверка договора</h1>
      <p className="muted">Загрузите договор в DOCX или PDF — сервис найдёт рискованные пункты, укажет норму закона и предложит исправление.</p>
      {error && <div className="alert alert-error">{error}</div>}
      <div className="card" style={{ marginBottom: '1.5rem' }}>
        <div className="field">
          <label htmlFor="review-file">Файл договора (DOCX или PDF, до 5 МБ на бесплатном тарифе)</label>
          <input id="review-file" type="file" accept=".docx,.pdf,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
            onChange={(e) => setFile(e.target.files?.[0] || null)} />
          {file && <div className="hint">Выбран файл: {file.name} ({(file.size / 1024).toFixed(0)} КБ)</div>}
        </div>
        <button className="btn" onClick={submit} disabled={busy || !file}>{busy ? 'Проверка…' : 'Проверить договор'}</button>
      </div>

      {score !== null && (
        <>
          <div className="card" style={{ marginBottom: '1.5rem' }}>
            <h3>Итоговая оценка: {score} из 100</h3>
            <div className="progress"><div style={{ width: `${score}%` }} /></div>
            <p className="small muted" style={{ marginTop: '0.5rem' }}>Найдено рисков: {risks.length} · высоких: {risks.filter((r) => r.level === 'high').length}</p>
            <button className="btn btn-outline btn-sm" onClick={exportPdf}>Скачать отчёт в PDF</button>
          </div>
          {risks.length === 0 ? (
            <div className="card empty"><p><strong>Рисков не найдено</strong></p><p>В загруженном договоре явных рискованных пунктов не обнаружено.</p></div>
          ) : risks.map((r, i) => (
            <div key={i} className={`card risk-${r.level}`} style={{ marginBottom: '1rem' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', gap: '1rem', flexWrap: 'wrap' }}>
                <strong>{r.clause}</strong>
                <span className={`badge ${LEVEL_BADGE[r.level]}`}>{LEVEL_LABEL[r.level]}</span>
              </div>
              <p style={{ marginTop: '0.5rem' }}>{r.risk}</p>
              <p className="small muted">Норма: {r.norm.act}, ст. {r.norm.article}</p>
              <p className="small"><strong>Как исправить:</strong> {r.suggestion}</p>
            </div>
          ))}
        </>
      )}
    </div>
  )
}
