import { useRef } from 'react'
import gsap from 'gsap'
import { useGSAP } from '@gsap/react'

gsap.registerPlugin(useGSAP)

/**
 * Page entrance: elements marked [data-reveal] rise 14px and fade in,
 * staggered. Under prefers-reduced-motion nothing animates — the content
 * is simply there. Scoped to the returned ref; useGSAP reverts on unmount.
 */
export function usePageReveal<T extends HTMLElement>() {
  const ref = useRef<T | null>(null)
  useGSAP(
    () => {
      const mm = gsap.matchMedia()
      mm.add('(prefers-reduced-motion: reduce)', () => {
        gsap.set('[data-reveal]', { clearProps: 'all' })
      })
      mm.add('(prefers-reduced-motion: no-preference)', () => {
        gsap.from('[data-reveal]', {
          y: 14,
          autoAlpha: 0,
          duration: 0.5,
          ease: 'power2.out',
          stagger: 0.07,
          clearProps: 'transform,opacity,visibility',
        })
      })
      return () => mm.revert()
    },
    { scope: ref },
  )
  return ref
}
