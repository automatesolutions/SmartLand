import { useEffect, useRef } from 'react'
import { appleEase } from '../lib/motion'

/**
 * A number that counts up when it first appears and rolls to each new value.
 * It renders the final text from the start, so print, screen readers, and
 * reduced motion always see the real number.
 */
export function CountUp({
  value,
  format,
  className = '',
}: {
  value: number
  format: (n: number) => string
  className?: string
}) {
  const el = useRef<HTMLSpanElement>(null)
  const shown = useRef(0)
  const formatRef = useRef(format)

  useEffect(() => {
    formatRef.current = format
  }, [format])

  useEffect(() => {
    const node = el.current
    if (!node) return
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
      shown.current = value
      node.textContent = formatRef.current(value)
      return
    }
    const from = shown.current
    const start = performance.now()
    let frame = 0
    const step = (now: number) => {
      const t = Math.min(1, (now - start) / 900)
      shown.current = from + (value - from) * appleEase(t)
      node.textContent = formatRef.current(shown.current)
      if (t < 1) frame = requestAnimationFrame(step)
    }
    frame = requestAnimationFrame(step)
    return () => cancelAnimationFrame(frame)
  }, [value])

  return (
    <span ref={el} className={`tabular-nums ${className}`}>
      {format(value)}
    </span>
  )
}
