import { useState, type ReactNode } from 'react'
import { LoaderCircle, ShieldAlert, ShieldCheck } from 'lucide-react'
import { listingsApi, type ListingPhoto, type PhotoSeal } from '../lib/api'
import { CountUp } from './CountUp'
import { sealHolds } from '../lib/trust'
import { SealPillars } from './PhotoTrust'

type State = { step: 'idle' | 'checking' } | { step: 'done'; seal: PhotoSeal } | { step: 'failed' }

const score = (n: number) => String(Math.round(n))

/**
 * A listing photo a buyer can check against the listing's record before relying on it. The check
 * (GET .../photos/{id}/verification) confirms the file and its Evidence Bundle are the ones sealed,
 * the record is unbroken from GENESIS, and the seal is there (signed, when AUDIT_HMAC_SECRET is set).
 *
 * `requireVerifyClick`: the photo stays frosted until the buyer taps "Verify and open", for proof
 * views and shared photos. Without it the photo shows at once, with a smaller "Verify" button, so
 * browsing isn't held up. `children` sit over the photo, like a badge or arrows; `frameClassName`
 * styles the photo's frame.
 */
export function VerifyOnOpen({
  listingId,
  photo,
  requireVerifyClick = false,
  className = '',
  frameClassName = '',
  imgClassName = 'block aspect-[4/3] w-full object-cover',
  children,
}: {
  listingId: string
  photo: ListingPhoto
  requireVerifyClick?: boolean
  className?: string
  frameClassName?: string
  imgClassName?: string
  children?: ReactNode
}) {
  const [state, setState] = useState<State>({ step: 'idle' })
  const covered = requireVerifyClick && (state.step === 'idle' || state.step === 'checking')

  async function verify() {
    setState({ step: 'checking' })
    try {
      setState({ step: 'done', seal: await listingsApi.photoSeal(listingId, photo.id) })
    } catch {
      setState({ step: 'failed' })
    }
  }

  return (
    <div className={`flex flex-col gap-xs ${className}`}>
      <div className={`relative overflow-hidden ${frameClassName}`}>
        <img
          src={photo.url}
          alt={photo.alt}
          aria-hidden={covered || undefined}
          className={`${imgClassName} transition-[filter,transform] duration-500 ease-apple ${covered ? 'scale-105 blur-xl' : ''}`}
        />
        {!covered && children}
        {covered ? (
          <div className="absolute inset-0 flex flex-col items-center justify-center gap-sm bg-black/30 p-md text-center text-on-tile">
            <p className="text-caption font-semibold">Check this photo against the listing’s record before you open it</p>
            <button
              type="button"
              onClick={verify}
              disabled={state.step === 'checking'}
              className="press frosted inline-flex min-h-tap items-center gap-xs rounded-pill px-md font-semibold text-ink disabled:opacity-70"
            >
              {state.step === 'checking' ? <LoaderCircle size={18} className="animate-spin" aria-hidden /> : <ShieldCheck size={18} aria-hidden />}
              {state.step === 'checking' ? 'Checking' : 'Verify and open'}
            </button>
          </div>
        ) : (
          !requireVerifyClick &&
          state.step !== 'done' && (
            <button
              type="button"
              onClick={verify}
              disabled={state.step === 'checking'}
              aria-label="Verify this photo against the listing’s record"
              className="press frosted absolute right-xs top-xs inline-flex min-h-tap items-center gap-xxs rounded-pill px-sm text-caption font-semibold text-ink disabled:opacity-70"
            >
              {state.step === 'checking' ? <LoaderCircle size={16} className="animate-spin" aria-hidden /> : <ShieldCheck size={16} aria-hidden />}
              {state.step === 'checking' ? 'Checking' : 'Verify'}
            </button>
          )
        )}
      </div>
      <div aria-live="polite">
        {state.step === 'failed' && (
          <p role="alert" className="inline-flex items-start gap-xxs text-caption text-caution">
            <ShieldAlert size={16} className="mt-[3px] shrink-0" aria-hidden />
            We couldn’t check this photo right now. Try again in a moment.
          </p>
        )}
        {state.step === 'done' && <SealResult seal={state.seal} />}
      </div>
    </div>
  )
}

function SealResult({ seal }: { seal: PhotoSeal }) {
  const ok = sealHolds(seal)
  return (
    <div className="flex flex-col gap-xs rounded-md border border-hairline bg-surface px-md py-sm text-caption">
      <p className={`inline-flex items-start gap-xxs font-semibold ${ok ? 'text-positive' : 'text-critical'}`}>
        {ok ? <ShieldCheck size={16} className="mt-[3px] shrink-0" aria-hidden /> : <ShieldAlert size={16} className="mt-[3px] shrink-0" aria-hidden />}
        {ok ? 'Verified. This photo and its proof are exactly as sealed.' : 'Warning: this photo doesn’t match the listing’s record. Ask SmartLand before you rely on it.'}
      </p>
      {seal.score !== null ? (
        <div className="flex flex-wrap items-baseline gap-x-md gap-y-xxs">
          <p>
            <span className="text-ink-secondary">Photo Trust Score </span>
            <CountUp value={seal.score} format={score} className="text-tagline font-semibold" />
            <span className="text-ink-secondary"> of 100</span>
          </p>
          {seal.location_score !== null && (
            <p>
              <span className="text-ink-secondary">Location </span>
              <CountUp value={seal.location_score} format={score} className="font-semibold" />
            </p>
          )}
          {seal.integrity_score !== null && (
            <p>
              <span className="text-ink-secondary">Integrity </span>
              <CountUp value={seal.integrity_score} format={score} className="font-semibold" />
            </p>
          )}
        </div>
      ) : (
        <p className="text-ink-secondary">Added before SmartLand scored photos, so it has no Trust Score.</p>
      )}
      <SealPillars seal={seal} />
    </div>
  )
}
