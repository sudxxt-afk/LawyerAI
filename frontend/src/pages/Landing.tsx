import { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { Check, MessageSquare, Scale } from 'lucide-react'
import { Header, Footer } from '../components/ui'
import HeroDemo from '../components/HeroDemo'
import { usePageReveal } from '../motion'
import { api, shortTemplateDescription, type Tariff, type Template } from '../api'
import { VERIFIED_SOURCES, FALLBACK_TEMPLATES, FAQ, DEMO_CHAT } from '../data'

export default function Landing() {
  const nav = useNavigate()
  const pageRef = usePageReveal<HTMLDivElement>()
  const [tariffs, setTariffs] = useState<Tariff[]>([])
  const [tariffsDown, setTariffsDown] = useState(false)
  const [templates, setTemplates] = useState<Template[]>([])
  const [templatesStale, setTemplatesStale] = useState(false)
  useEffect(() => {
    api.tariffs().then((t) => { if (t.length) setTariffs(t) }).catch(() => setTariffsDown(true))
  }, [])
  useEffect(() => {
    // Live catalogue from the server; guests (no auth) get the public
    // catalogue — the built-in list is only a last resort when the
    // backend is down, and it says so.
    api.listTemplates({ sort: 'popular' })
      .then((list) => { if (list.length) setTemplates(list.slice(0, 6)); else setTemplatesStale(true) })
      .catch(() => api.listPublicTemplates({ sort: 'popular' })
        .then((list) => { if (list.length) setTemplates(list.slice(0, 6)); else setTemplatesStale(true) })
        .catch(() => { setTemplates(FALLBACK_TEMPLATES.slice(0, 6) as unknown as Template[]); setTemplatesStale(true) }))
  }, [])
  return (
    <div ref={pageRef}>
      <Header />
      <section className="hero">
        <div className="container hero-grid">
          <div data-reveal>
            <h1>Юридические ответы с ссылками на законы и суды</h1>
            <p className="lead">Задайте вопрос и получите структурированный ответ с указанием акта, статьи и судебной практики. Составьте договор за 10 минут и проверьте чужой договор на риски.</p>
            <div className="hero-cta">
              <button className="btn" onClick={() => nav('/app/lawyer')}>Задать вопрос юристу</button>
              <Link className="btn btn-outline" to="/app/contracts">Составить договор</Link>
            </div>
            <p className="small muted hero-note">Бесплатно: 10 запросов юристу в день и 1 документ в месяц.</p>
          </div>
          <div data-reveal>
            <HeroDemo />
          </div>
        </div>
      </section>

      <section className="section" id="modes">
        <div className="container">
          <h2 data-reveal>Два режима чата</h2>
          <div className="grid grid-2">
            <Link className="card mode-card" data-reveal to="/app/lawyer" style={{ color: 'var(--text)' }}>
              <div className="card-head">
                <Scale size={20} aria-hidden="true" />
                <div className="card-head-text">
                  <h3>Режим «Юрист»</h3>
                  <p className="muted">Полный ответ по структуре: короткий вывод, что говорит закон, что говорят суды, что делать, риски и список источников. Настройки глубины, области и региона.</p>
                </div>
              </div>
              <span className="btn btn-outline btn-sm" style={{ marginTop: '0.75rem' }}>Открыть чат юриста</span>
            </Link>
            <Link className="card mode-card" data-reveal to="/app/chat" style={{ color: 'var(--text)' }}>
              <div className="card-head">
                <MessageSquare size={20} aria-hidden="true" />
                <div className="card-head-text">
                  <h3>Обычный чат</h3>
                  <p className="muted">Короткий ответ на общий юридический вопрос без лишних деталей. Подходит, чтобы быстро разобраться в ситуации.</p>
                </div>
              </div>
              <span className="btn btn-outline btn-sm" style={{ marginTop: '0.75rem' }}>Открыть обычный чат</span>
            </Link>
          </div>

          <div className="card" data-reveal style={{ marginTop: '1.5rem' }}>
            <h3>Пример ответа <span className="badge">демо</span></h3>
            <p><strong>Вопрос:</strong> {DEMO_CHAT.question}</p>
            <p style={{ whiteSpace: 'pre-wrap' }}>{DEMO_CHAT.answer}</p>
            <p className="demo-note">Демонстрационный пример ответа. Реальные ответы формируются по вашей ситуации и актуальной базе норм.</p>
          </div>
        </div>
      </section>

      <section className="section" id="sources" style={{ background: 'var(--bg-soft)' }}>
        <div className="container">
          <h2 data-reveal>Только проверенные источники</h2>
          <p className="muted section-lead" data-reveal>Ответы строятся по официальным ресурсам. Форумы, блоги и пересказы новостей не используются.</p>
          <ul className="source-list">
            {VERIFIED_SOURCES.map((s) => (
              <li key={s.name} data-reveal>
                <span><strong>{s.name}</strong><br /><span className="muted small">{s.desc}</span></span>
                <a href={s.url} target="_blank" rel="noreferrer">Открыть ↗</a>
              </li>
            ))}
          </ul>
        </div>
      </section>

      <section className="section" id="contracts">
        <div className="container">
          <h2 data-reveal>Конструктор договоров</h2>
          <p className="muted section-lead" data-reveal>Ответьте на вопросы анкеты, и документ соберётся сам. Скачивание в DOCX и PDF.</p>
          {templatesStale && <p className="small muted">Показаны не все шаблоны. Каталог недоступен, пока backend не запущен.</p>}
          <div className="grid grid-3">
            {templates.map((t) => {
              const desc = shortTemplateDescription(t.description)
              return (
              <Link key={t.slug} to={`/app/contracts/${t.slug}`} className="card mode-card" data-reveal style={{ color: 'var(--text)' }}>
                <span className="badge">{t.category_name || t.category}</span>
                <h3 style={{ marginTop: '0.6rem' }}>{t.title}</h3>
                {desc && desc !== t.title && (
                  <p className="small muted" style={{ display: '-webkit-box', WebkitLineClamp: 2, WebkitBoxOrient: 'vertical', overflow: 'hidden' }}>{desc}</p>
                )}
                <p className="small muted">Версия {t.version}</p>
              </Link>
              )
            })}
          </div>
          <p style={{ marginTop: '1.25rem' }}><Link className="btn btn-outline" to="/app/contracts">Все шаблоны</Link></p>
        </div>
      </section>

      <section className="section" style={{ background: 'var(--bg-soft)' }}>
        <div className="container">
          <h2 data-reveal>Как это работает</h2>
          <div className="grid grid-3">
            <div className="card" data-reveal><span className="step-num">1</span><h3 style={{ marginTop: '0.75rem' }}>Задайте вопрос</h3><p className="muted">Опишите ситуацию своими словами.</p></div>
            <div className="card" data-reveal><span className="step-num">2</span><h3 style={{ marginTop: '0.75rem' }}>Получите ответ с источниками</h3><p className="muted">Вывод, нормы закона, судебная практика, шаги и риски. Ссылки ведут на официальные ресурсы.</p></div>
            <div className="card" data-reveal><span className="step-num">3</span><h3 style={{ marginTop: '0.75rem' }}>Составьте или проверьте документ</h3><p className="muted">Соберите договор в конструкторе или загрузите чужой договор на проверку рисков.</p></div>
          </div>
        </div>
      </section>

      <section className="section" id="pricing">
        <div className="container">
          <h2 data-reveal>Тарифы</h2>
          {tariffsDown || tariffs.length === 0 ? (
            <p className="muted">Тарифы недоступны, backend не запущен. Цены и лимиты берутся только с сервера.</p>
          ) : (
          <div className="grid grid-4">
            {tariffs.map((t) => (
              <div key={t.id} className="card" data-reveal>
                <h3>{t.name}</h3>
                <p style={{ fontSize: '1.6rem', fontWeight: 800 }}>{t.price === 0 ? '0 ₽' : `${t.price.toLocaleString('ru-RU')} ₽/мес`}</p>
                <ul className="small muted" style={{ paddingLeft: 0, listStyle: 'none', display: 'grid', gap: '0.35rem' }}>
                  {(t.features ?? []).map((f) => <li key={f} style={{ display: 'flex', gap: '0.45rem', alignItems: 'flex-start' }}><Check size={15} aria-hidden="true" style={{ flex: 'none', marginTop: '0.2rem', color: 'var(--accent)' }} />{f}</li>)}
                </ul>
                <Link className="btn btn-outline btn-sm" to="/pricing" style={{ marginTop: '0.75rem' }}>Подробнее</Link>
              </div>
            ))}
          </div>
          )}
        </div>
      </section>

      <section className="section" id="faq">
        <div className="container">
          <h2 data-reveal>Частые вопросы</h2>
          {FAQ.map((f) => (
            <details key={f.q} className="faq-item" data-reveal><summary>{f.q}</summary><p className="muted" style={{ marginTop: '0.5rem' }}>{f.a}</p></details>
          ))}
        </div>
      </section>
      <Footer />
    </div>
  )
}
