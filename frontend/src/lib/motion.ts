import { useLayoutEffect, type RefObject } from 'react'

/**
 * DESIGN.md easing, cubic-bezier(0.25, 0.1, 0.25, 1), for animations driven from
 * script (CountUp). Solves the curve's x for t by Newton's method, as browsers do.
 */
export function appleEase(t: number): number {
  const [x1, y1, x2, y2] = [0.25, 0.1, 0.25, 1]
  const bez = (u: number, a: number, b: number) => 3 * a * u * (1 - u) ** 2 + 3 * b * u ** 2 * (1 - u) + u ** 3
  const slope = (u: number, a: number, b: number) => 3 * a * (1 - u) ** 2 + 6 * (b - a) * u * (1 - u) + 3 * (1 - b) * u ** 2
  let u = t
  for (let i = 0; i < 6; i++) {
    const d = slope(u, x1, x2)
    if (Math.abs(d) < 1e-6) break
    u -= (bez(u, x1, x2) - t) / d
  }
  return bez(Math.min(1, Math.max(0, u)), y1, y2)
}

/**
 * Holds the CSS animations inside `scope` (rings, growing bars) until it
 * scrolls into view, so people see them play instead of finding them done.
 */
export function usePlayOnView(scope: RefObject<HTMLElement | null>) {
  useLayoutEffect(() => {
    const node = scope.current
    if (!node || typeof IntersectionObserver === 'undefined') return
    node.setAttribute('data-play', 'off')
    const io = new IntersectionObserver(
      ([entry]) => {
        if (entry.isIntersecting) {
          node.setAttribute('data-play', 'on')
          io.disconnect()
        }
      },
      { threshold: 0.35 },
    )
    io.observe(node)
    return () => io.disconnect()
  }, [scope])
}

/**
 * Fades up every [data-reveal] element inside `scope` once, as it scrolls in.
 * Plain CSS transitions (index.css, .reveal-pending and .reveal-in), so pages
 * don't load an animation library for a fade. Does nothing when the person
 * prefers reduced motion.
 */
export function useReveal(scope: RefObject<HTMLElement | null>, deps: unknown[] = []) {
  useLayoutEffect(() => {
    const root = scope.current
    if (!root || typeof IntersectionObserver === 'undefined') return
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return
    const items = [...root.querySelectorAll<HTMLElement>('[data-reveal]')].filter((el) => !el.classList.contains('reveal-in'))
    const io = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (!entry.isIntersecting) continue
          const el = entry.target as HTMLElement
          el.classList.replace('reveal-pending', 'reveal-in')
          io.unobserve(el)
        }
      },
      // Starts when the top of the element is 10% above the bottom of the screen
      { rootMargin: '0px 0px -10% 0px' },
    )
    for (const el of items) {
      el.style.setProperty('--reveal-delay', `${Number(el.dataset.revealDelay ?? 0)}s`)
      el.classList.add('reveal-pending')
      io.observe(el)
    }
    return () => {
      io.disconnect()
      // Anything not revealed yet shows at once, so nothing stays hidden
      for (const el of items) el.classList.remove('reveal-pending')
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps)
}
