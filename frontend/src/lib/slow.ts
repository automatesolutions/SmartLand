import { useEffect, useState } from 'react'

/**
 * True once `active` has stayed true for `ms`, so a wait that runs long can say
 * so instead of spinning quietly. Resets when `active` turns false.
 */
export function useSlow(active: boolean, ms = 8000): boolean {
  const [slowSince, setSlowSince] = useState<number | null>(null)

  useEffect(() => {
    if (!active) return
    const timer = window.setTimeout(() => setSlowSince(Date.now()), ms)
    return () => {
      window.clearTimeout(timer)
      setSlowSince(null)
    }
  }, [active, ms])

  return active && slowSince !== null
}

/** Whole seconds since `active` turned true, ticking while it stays true. 0 when inactive. */
export function useElapsed(active: boolean): number {
  const [seconds, setSeconds] = useState(0)

  useEffect(() => {
    if (!active) return
    const start = Date.now()
    const timer = window.setInterval(() => setSeconds(Math.floor((Date.now() - start) / 1000)), 500)
    return () => {
      window.clearInterval(timer)
      setSeconds(0)
    }
  }, [active])

  return active ? seconds : 0
}
