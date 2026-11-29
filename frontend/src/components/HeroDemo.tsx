import { useRef } from 'react'
import gsap from 'gsap'
import { useGSAP } from '@gsap/react'
import { Check, FileText, Send } from 'lucide-react'

const QUESTION = 'Можно ли вернуть товар через 10 дней, если не подошёл размер?'

/**
 * Hero illustration: a staged mini-UI of the LawyerAI app itself, not a
 * screenshot. Corner-bleed framing (stageshow): the window fills most of
 * the stage and runs off its bottom edge; the contract card straddles the
 * window's right edge as the satellite. Real words only on the story
 * (the question, the short answer, the source); the rest is quiet chrome.
 * The loop: cursor types the question, the answer streams in, the source
 * appears, the contract card confirms. Under prefers-reduced-motion the
 * poster (final frame) is shown with no animation.
 */
export default function HeroDemo() {
  const stageRef = useRef<HTMLDivElement | null>(null)

  useGSAP(
    () => {
      const mm = gsap.matchMedia()
      mm.add('(prefers-reduced-motion: no-preference)', () => {
        const stage = stageRef.current
        if (!stage) return
        const q = gsap.utils.selector(stage)
        const composer = q('.hd-composer-text')[0] as HTMLElement
        const cursor = q('.hd-cursor')[0] as HTMLElement
        // Cursor travel is measured from the real layout, never hard-coded.
        // The cursor's CSS anchor is the stage's top-left corner, so all
        // targets are absolute stage coordinates.
        const stageRect = stage.getBoundingClientRect()
        const composerRect = (q('.hd-composer')[0] as HTMLElement).getBoundingClientRect()
        const sendRect = (q('.hd-send')[0] as HTMLElement).getBoundingClientRect()
        const rel = (r: DOMRect) => ({ x: r.left - stageRect.left, y: r.top - stageRect.top })
        const rest = { x: stageRect.width - 90, y: rel(composerRect).y + 46 }
        const textAt = { x: rel(composerRect).x + 8, y: rel(composerRect).y + 2 }
        const sendAt = { x: rel(sendRect).x + 4, y: rel(sendRect).y - 2 }
        const proxy = { n: 0 }
        const tl = gsap.timeline({ repeat: -1, repeatDelay: 1.4, defaults: { ease: 'power2.out' } })
        tl.set(q('.hd-user-bubble, .hd-answer, .hd-source'), { autoAlpha: 0, y: 8 })
          .set(q('.hd-sat-check'), { autoAlpha: 0, scale: 0.4 })
          .set(composer, { textContent: '', autoAlpha: 1 })
          .set(cursor, { autoAlpha: 1, x: rest.x, y: rest.y, scale: 1 })
          .to(cursor, { x: textAt.x, y: textAt.y, duration: 0.9, ease: 'power2.inOut' })
          .to(proxy, {
            n: QUESTION.length,
            duration: 2.1,
            ease: 'none',
            onUpdate: () => { composer.textContent = QUESTION.slice(0, Math.round(proxy.n)) },
          }, '-=0.1')
          .to(cursor, { x: sendAt.x, y: sendAt.y, duration: 0.55, ease: 'power2.inOut' }, '+=0.15')
          .to(cursor, { scale: 0.85, duration: 0.15, yoyo: true, repeat: 1 })
          .to(composer, { autoAlpha: 0, duration: 0.25 }, '+=0.1')
          .to(q('.hd-user-bubble'), { autoAlpha: 1, y: 0, duration: 0.45 }, '<')
          .to(q('.hd-answer'), { autoAlpha: 1, y: 0, duration: 0.5, stagger: 0.18 }, '+=0.25')
          .to(q('.hd-source'), { autoAlpha: 1, y: 0, duration: 0.4 }, '+=0.15')
          .to(q('.hd-sat-check'), { autoAlpha: 1, scale: 1, duration: 0.45, ease: 'back.out(2)' }, '+=0.2')
          .to(cursor, { autoAlpha: 0, duration: 0.3 }, '<')
          .to({}, { duration: 2.4 })
        return () => { tl.kill() }
      })
      return () => mm.revert()
    },
    { scope: stageRef },
  )

  return (
    <div className="hero-demo" ref={stageRef} aria-hidden="true">
      <div className="hd-window">
        <div className="hd-bar">
          <span className="hd-dot" style={{ background: '#ff5f57' }} />
          <span className="hd-dot" style={{ background: '#febc2e' }} />
          <span className="hd-dot" style={{ background: '#28c840' }} />
          <span className="hd-tab">Чат с юристом — LawyerAI</span>
        </div>
        <div className="hd-body">
          <div className="hd-user-bubble">{QUESTION}</div>
          <div className="hd-answer">
            <strong>Короткий вывод: да, 14 дней.</strong>
            <span>Обменять можно, если товар не был в употреблении и сохранён чек.</span>
          </div>
          <div className="hd-source">ст. 25 Закона о защите прав потребителей · pravo.gov.ru</div>
          <div className="hd-composer">
            <span className="hd-composer-text" />
            <span className="hd-caret" />
            <span className="hd-send"><Send size={15} /></span>
          </div>
        </div>
      </div>
      <div className="hd-satellite">
        <FileText size={18} />
        <span className="hd-sat-title">Договор аренды</span>
        <span className="hd-sat-meta">DOCX · PDF</span>
        <span className="hd-sat-check"><Check size={14} /></span>
      </div>
      <svg className="hd-cursor" width="20" height="20" viewBox="0 0 20 20" aria-hidden="true">
        <path d="M3 2 L3 15 L7 11.5 L9.5 17 L12 16 L9.5 10.5 L15 10.5 Z" fill="#111827" stroke="#fff" strokeWidth="1.2" />
      </svg>
    </div>
  )
}
