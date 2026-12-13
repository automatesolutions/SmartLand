import { useLocation, useNavigate } from 'react-router-dom'

/**
 * A Back button that never leaves SmartLand. If this page was opened from
 * another SmartLand page it goes back there; if it's the first page of the
 * visit (a shared link, a search result) it goes to `fallback` instead.
 */
export function useBack(fallback: string): () => void {
  const navigate = useNavigate()
  // React Router gives the first page of a visit the key "default"
  const cameFromSmartLand = useLocation().key !== 'default'
  return () => (cameFromSmartLand ? navigate(-1) : navigate(fallback))
}
