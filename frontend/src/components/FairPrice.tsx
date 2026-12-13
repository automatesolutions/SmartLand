import { useEffect, useState } from 'react'
import { RotateCw, Search } from 'lucide-react'
import { ApiError, listingsApi, type Listing, type ListingEstimate } from '../lib/api'
import { formatPeso } from '../lib/format'
import { categoryByKey, pricePerSqm } from '../lib/listings'
import { useSlow } from '../lib/slow'
import { Button, ButtonLink } from './Button'
import { Skeleton } from './States'

const peso = (n: number) => formatPeso(Math.round(n))

/** How the asking price per sqm sits against SmartLand's likely range */
function comparison(asking: number, e: ListingEstimate & { predicted_price_sqm: number }): string {
  const low = e.price_low ?? e.predicted_price_sqm
  const high = e.price_high ?? e.predicted_price_sqm
  if (asking >= low && asking <= high) return 'The asking price is inside SmartLand’s likely range for this spot.'
  const pct = Math.round((Math.abs(asking - e.predicted_price_sqm) / e.predicted_price_sqm) * 100)
  return asking > high
    ? `The asking price is ${pct}% above SmartLand’s estimate. Ask the seller what makes this lot worth more.`
    : `The asking price is ${pct}% below SmartLand’s estimate. Low prices are worth a second look: check the title and the road access.`
}

/**
 * SmartLand's land price for the listing's pin, next to the asking price.
 * Loads on its own, so a slow map service never holds up the listing.
 */
export function FairPrice({ listing }: { listing: Listing }) {
  const [result, setResult] = useState<{ id: string; data: ListingEstimate } | null>(null)
  const [failure, setFailure] = useState<{ id: string; err: unknown } | null>(null)
  const [attempt, setAttempt] = useState(0)
  const id = listing.id

  useEffect(() => {
    const controller = new AbortController()
    listingsApi
      .estimate(id, controller.signal)
      .then((data) => setResult({ id, data }))
      .catch((err) => {
        if ((err as Error).name !== 'AbortError') setFailure({ id, err })
      })
    return () => controller.abort()
  }, [id, attempt])

  const data = result?.id === id ? result.data : null
  const failed = !data && failure?.id === id
  const slow = useSlow(!data && !failed)
  const rent = categoryByKey(listing.category).rent
  const asking = pricePerSqm(listing)
  // A building is in the asking price but not in a land estimate, so only bare lots compare
  const comparable = asking !== null && !listing.floor_sqm
  const checkUrl = `/check?lat=${listing.lat.toFixed(6)}&lon=${listing.lon.toFixed(6)}`

  return (
    <section aria-labelledby="fair-price-title" className="flex flex-col gap-xs rounded-lg border border-hairline bg-surface p-md">
      <h2 id="fair-price-title" className="font-semibold">
        SmartLand’s estimate for this spot
      </h2>
      {data && data.predicted_price_sqm ? (
        <>
          <p className="tabular-nums">
            <span className="text-tagline font-semibold">{peso(data.predicted_price_sqm)} per sqm</span>
            {data.price_low != null && data.price_high != null && (
              <span className="text-ink-secondary">
                {' '}
                · likely {peso(data.price_low)} to {peso(data.price_high)}
              </span>
            )}
          </p>
          <p className="text-caption text-ink-secondary">
            {rent
              ? 'What land here sells for. It doesn’t estimate rent.'
              : comparable
                ? comparison(asking, { ...data, predicted_price_sqm: data.predicted_price_sqm })
                : 'For the land only. The asking price includes the building, so the two won’t match.'}
          </p>
        </>
      ) : failed ? (
        <div role="alert" className="flex flex-col items-start gap-xs">
          <p className="text-caption text-ink-secondary">
            {failure.err instanceof ApiError && failure.err.kind === 'slow'
              ? 'The map service is slow right now. Try again in a minute, or check this spot for the full report.'
              : 'We couldn’t get the estimate for this spot. Try again, or check this spot for the full report.'}
          </p>
          <Button
            variant="secondary"
            onClick={() => {
              setFailure(null)
              setAttempt((n) => n + 1)
            }}
            icon={<RotateCw size={18} aria-hidden />}
          >
            Try again
          </Button>
        </div>
      ) : data ? (
        <p className="text-caption text-ink-secondary">We don’t have enough price data for this spot. The full report shows the nearest reference prices.</p>
      ) : (
        <div aria-busy className="flex flex-col gap-xs">
          <Skeleton className="h-7 w-2/3" />
          <p role="status" className="text-caption text-ink-secondary">
            {slow ? 'Still looking up this spot on the map. The rest of the listing is ready.' : 'Getting the estimate for this spot.'}
          </p>
        </div>
      )}
      <ButtonLink to={checkUrl} variant="plain" className="-ml-xs self-start" icon={<Search size={18} aria-hidden />}>
        Check this spot
      </ButtonLink>
    </section>
  )
}
