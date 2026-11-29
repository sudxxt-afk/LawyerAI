import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api, backendDownMessage, ApiError, type ClauseDiff } from '../api'

type Risk = { clause: string; risk: string; level: 'high' | 'medium' | 'low'; norm: { act: string; article: string }; suggestion: string }

const LEVEL_LABEL: Record<string, string> = { high: 'Высокий риск', medium: 'Средний риск', low: 'Низкий риск' }
const LEVEL_BADGE: Record<string, string> = { high: 'badge-red', medium: 'badge-amber', low: 'badge-green' }

export default function Review() {
  const [file, setFile] = useState<File | null>(null)
  const [templateSlug, setTemplateSlug] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [score, setScore] = useState<number | null>(null)
  const [risks, setRisks] = useState<Risk[]>([])
  const [clauseDiff, setClauseDiff] = useState<ClauseDiff | null>(null)
  const [reviewId, setReviewId] = useState<string | null>(null)

  // 5 МБ — лимит бесплатного тарифа из подписи к полю; сервер тоже
  // проверяет размер по тарифу, но ранняя проверка не тратит загрузку.
  const MAX_FILE_BYTES = 5 * 1024 * 1024

  const submit = async () => {
    if (!file) { setError('Выберите файл DOCX или PDF.'); return }
    if (file.size > MAX_FILE_BYTES) { setError(`Файл больше 5 МБ (${(file.size / 1024 / 1024).toFixed(1)} МБ). Загрузите файл меньшего размера.`); return }
    // H11: clear the previous file's results FIRST — if this upload or
    // getReview fails, the old score/risks/clause-diff must not stay on
    // screen as if they belonged to the new file.
    setScore(null); setRisks([]); setClauseDiff(null); setReviewId(null)
    setBusy(true); setError('')
    try {
      const { id } = await api.uploadReview(file, templateSlug.trim() || undefined)
      setReviewId(id)
      const res = await api.getReview(id)
      setScore(res.score); setRisks(res.risks)
      setClauseDiff(res.clause_diff || null)
    } catch (err) {
      // H11 (error path): the results were already cleared at submit
      // start; clear again so a half-filled state can never survive a
      // failure between uploadReview and getReview.
      setScore(null); setRisks([]); setClauseDiff(null); setReviewId(null)
      setError(err instanceof ApiError ? err.message : backendDownMessage())
    } finally { setBusy(false) }
  }

  const exportPdf = async () => {
    if (!reviewId) return
    try {
      // Fetched (not window.open): an expired session shows an honest
      // error / refreshes the token instead of opening a tab with the
      // backend's bare 401 JSON.
      await api.downloadReviewPdf(reviewId)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : backendDownMessage())
    }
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
        <div className="field">
          <label htmlFor="review-template">Шаблон для сравнения (необязательно)</label>
          <input id="review-template" type="text" placeholder="например: rent-nonresidential"
            value={templateSlug} onChange={(e) => setTemplateSlug(e.target.value)} />
          <div className="hint">Slug шаблона из каталога. Если не указать, сервис сам подберёт похожий шаблон и покажет, каких его пунктов нет в договоре.</div>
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
          {clauseDiff && (
            <div className="card" style={{ marginBottom: '1.5rem' }}>
              <h3>Недостающие пункты шаблона</h3>
              {clauseDiff.no_template_found ? (
                <p className="muted">{clauseDiff.message || 'Подходящий шаблон не найден — сравнить договор с эталонным шаблоном не удалось.'}</p>
              ) : clauseDiff.template ? (
                <>
                  <p>
                    Эталонный шаблон: <Link to={clauseDiff.template.url}>{clauseDiff.template.title}</Link>
                    {' '}· {clauseDiff.matched_by === 'explicit' ? 'выбран вручную' : `подобран автоматически (уверенность ${Math.round(clauseDiff.confidence * 100)}%)`}
                  </p>
                  {clauseDiff.explicit_slug_unknown && (
                    <p className="small muted">Шаблон «{clauseDiff.requested_slug}» не найден — выполнен автоматический подбор.</p>
                  )}
                  <p className="small muted">В договоре найдены {clauseDiff.clauses_present} из {clauseDiff.clauses_checked} пунктов шаблона.</p>
                  {clauseDiff.missing.length === 0 ? (
                    <p><strong>Все пункты шаблона есть в договоре.</strong></p>
                  ) : (
                    <ul>
                      {clauseDiff.missing.map((m) => (
                        <li key={m.clause_id} style={{ marginBottom: '0.5rem' }}>
                          <Link to={m.template_url}>{m.title}</Link>
                          <span className="muted"> — пункт отсутствует в загруженном договоре</span>
                        </li>
                      ))}
                    </ul>
                  )}
                </>
              ) : null}
            </div>
          )}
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
