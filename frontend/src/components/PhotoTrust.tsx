import { useEffect, useState } from 'react'
import { BadgeCheck, CircleAlert, CircleCheck, CircleMinus, CircleX, Link2, Medal, ShieldCheck, ShieldX } from 'lucide-react'
import { listingsApi, type PhotoSeal, type PhotoVerification } from '../lib/api'
import { accuracyBand, sealHolds } from '../lib/trust'

const TIERS = {
  A: { short: 'Gold', long: 'Gold · Live site-verified', tone: 'bg-positive-soft text-positive', icon: Medal },
  B: { short: 'Silver', long: 'Silver · Offline or gallery verified', tone: 'bg-surface-raised text-ink-secondary', icon: BadgeCheck },
  flagged: { short: 'Review', long: 'Flagged for review', tone: 'bg-caution-soft text-caution', icon: CircleAlert },
} as const

const MODES: Record<PhotoVerification['capture_mode'], string> = {
  live: 'Taken live in SmartLand’s camera with a one-time ticket',
  offline_nonce: 'Taken in SmartLand’s camera with an offline ticket, uploaded later',
  reusable_pass: 'Taken in SmartLand’s camera, before one-time tickets',
  gallery: 'Chosen from the phone’s gallery',
}
const EXIF: Record<PhotoVerification['exif_status'], string> = {
  intact: 'Original camera details intact',
  stripped: 'No camera details in the file',
  stale: 'Camera says it’s older than 180 days, or future-dated',
  edited: 'Edited in an app',
}

/** Gold, Silver, or Flagged for one photo. `compact`: one word, for thumbnails. `overlay`: solid, to sit on a photo. */
export function TrustTierBadge({ v, compact = false, overlay = false, className = '' }: { v: PhotoVerification; compact?: boolean; overlay?: boolean; className?: string }) {
  const t = TIERS[v.tier]
  const badge = (
    <span className={`inline-flex max-w-full items-start gap-xxs rounded-sm px-xs py-xxs text-caption ${t.tone}`} title={`${t.long}. Photo Trust Score ${v.score} of 100. Location ${v.location_score}, integrity ${v.integrity_score}.`}>
      <t.icon size={14} className="mt-[3px] shrink-0" aria-hidden />
      <span className="min-w-0 font-semibold">{compact ? t.short : `${t.long} · ${v.score}/100 · Location ${v.location_score} · Integrity ${v.integrity_score}`}</span>
      {compact && <span className="sr-only">. {t.long}. Photo Trust Score {v.score} of 100.</span>}
    </span>
  )
  return overlay ? <span className={`inline-flex rounded-sm bg-surface shadow-sm ${className}`}>{badge}</span> : <span className={`inline-flex max-w-full ${className}`}>{badge}</span>
}

function Row({ label, value, tone }: { label: string; value: string; tone?: 'positive' | 'caution' }) {
  return (
    <div className="flex flex-wrap justify-between gap-x-sm border-b border-divider-soft py-xxs last:border-0">
      <dt className="text-ink-secondary">{label}</dt>
      <dd className={`text-right font-semibold ${tone === 'positive' ? 'text-positive' : tone === 'caution' ? 'text-caution' : ''}`}>{value}</dd>
    </div>
  )
}

/** The three checks against the listing's record: the file and its proof, the chain, and the seal */
export function SealPillars({ seal }: { seal: PhotoSeal }) {
  const pillars: { ok: boolean | null; text: string }[] = [
    { ok: seal.file_matches && seal.evidence_matches, text: seal.file_matches && seal.evidence_matches ? 'Photo and its proof match what was sealed' : 'Photo or its proof changed after it was sealed' },
    { ok: seal.chain_intact, text: seal.chain_intact ? 'Listing record unbroken from its first entry' : 'Listing record was changed' },
    {
      ok: !seal.sealed ? false : seal.signed ? true : null,
      text: !seal.sealed ? 'Not found in the listing’s record' : seal.signed ? `Sealed and signed by SmartLand${seal.event_seq ? ` (entry ${seal.event_seq})` : ''}` : `Sealed${seal.event_seq ? ` (entry ${seal.event_seq})` : ''}, not signed`,
    },
  ]
  return (
    <ul className="flex flex-col gap-xxs">
      {pillars.map((p) => {
        const Icon = p.ok === null ? CircleMinus : p.ok ? CircleCheck : CircleX
        return (
          <li key={p.text} className={`flex items-start gap-xxs ${p.ok === false ? 'text-critical' : ''}`}>
            <Icon size={16} className={`mt-[3px] shrink-0 ${p.ok === null ? 'text-ink-secondary' : p.ok ? 'text-positive' : 'text-critical'}`} aria-hidden />
            <span>{p.text}</span>
          </li>
        )
      })}
    </ul>
  )
}

function SealState({ listingId, photoId }: { listingId: string; photoId: string }) {
  const [seal, setSeal] = useState<PhotoSeal | null>(null)
  const [failed, setFailed] = useState(false)
  useEffect(() => {
    const ctrl = new AbortController()
    listingsApi.photoSeal(listingId, photoId, ctrl.signal).then(setSeal, (e) => {
      if (!ctrl.signal.aborted) setFailed(true)
      return e
    })
    return () => ctrl.abort()
  }, [listingId, photoId])
  if (failed) return <Row label="Audit chain" value="Couldn’t check right now" />
  if (!seal) return <Row label="Audit chain" value="Checking" />
  const ok = sealHolds(seal)
  return (
    <div className="flex flex-col gap-xxs pt-xs">
      <p className={`inline-flex items-start gap-xxs font-semibold ${ok ? 'text-positive' : 'text-critical'}`}>
        {ok ? <ShieldCheck size={16} className="mt-[3px] shrink-0" aria-hidden /> : <ShieldX size={16} className="mt-[3px] shrink-0" aria-hidden />}
        {ok ? 'Audit chain valid' : 'The listing’s record doesn’t match this photo any more. Ask SmartLand before you rely on it.'}
      </p>
      <SealPillars seal={seal} />
    </div>
  )
}

/** "How this photo was verified": every check and every deduction, and whether the photo still
 * matches the listing's record. The record is checked when the drawer opens. */
export function HowVerified({ listingId, photoId, v }: { listingId: string; photoId: string; v: PhotoVerification }) {
  const [open, setOpen] = useState(false)
  const distance = v.distance_to_pin_m
  const band = accuracyBand(v.accuracy_m)
  const deductions = v.flags.filter((f) => f.points < 0)
  const notes = v.flags.filter((f) => f.points === 0)
  return (
    <details onToggle={(e) => setOpen(e.currentTarget.open)} className="rounded-md border border-hairline bg-surface px-md py-xs text-caption">
      <summary className="press flex min-h-tap cursor-pointer list-none items-center justify-between gap-sm font-semibold">
        <span>How this photo was verified</span>
        <TrustTierBadge v={v} compact />
      </summary>
      <div className="flex flex-col gap-xs pb-xs">
        <dl>
          <Row label="Photo Trust Score" value={`${v.score} of 100`} tone={v.tier === 'A' ? 'positive' : v.tier === 'flagged' ? 'caution' : undefined} />
          <Row label="Location score" value={`${v.location_score} of 100`} tone={v.location_score >= 85 ? 'positive' : v.location_score < 55 ? 'caution' : undefined} />
          <Row label="Integrity score" value={`${v.integrity_score} of 100`} tone={v.integrity_score >= 85 ? 'positive' : v.integrity_score < 55 ? 'caution' : undefined} />
          <Row label="How it was taken" value={MODES[v.capture_mode]} />
          <Row label="GPS accuracy" value={band.label} tone={band.tone} />
          <Row
            label="Distance to the lot pin"
            value={distance === null ? 'Unknown' : `${distance.toLocaleString('en-PH')} m`}
            tone={distance !== null && distance <= 50 ? 'positive' : distance !== null && distance > 200 ? 'caution' : undefined}
          />
          <Row label="Camera details (EXIF)" value={v.camera ? `${EXIF[v.exif_status]}: ${v.camera}` : EXIF[v.exif_status]} tone={v.exif_status === 'edited' ? 'caution' : undefined} />
          <Row label="Same photo on another listing" value={v.duplicate ? 'Yes, a near match' : 'No match found'} tone={v.duplicate ? 'caution' : 'positive'} />
          {v.captured_at && <Row label="Taken" value={new Intl.DateTimeFormat('en-PH', { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(v.captured_at))} />}
        </dl>
        {deductions.length > 0 && (
          <ul className="flex flex-col gap-xxs">
            {deductions.map((f) => (
              <li key={f.code} className="flex justify-between gap-sm">
                <span>{f.text}</span>
                <span className="shrink-0 tabular-nums text-caution">{f.points}</span>
              </li>
            ))}
          </ul>
        )}
        {notes.map((f) => (
          <p key={f.code} className="text-ink-secondary">
            {f.text}.
          </p>
        ))}
        {v.tier !== 'A' && (
          <p className="text-ink-secondary">
            {v.tier === 'B'
              ? 'Silver is normal for lots with weak signal or photos taken earlier. It’s still checked, just with less proof than a live photo.'
              : 'Flagged photos aren’t hidden, but SmartLand couldn’t confirm them. Ask the seller for a new photo taken at the lot.'}
          </p>
        )}
        {open ? (
          <SealState listingId={listingId} photoId={photoId} />
        ) : (
          <p className="inline-flex items-center gap-xxs text-ink-secondary">
            <Link2 size={14} aria-hidden />
            Sealed in the listing’s record
          </p>
        )}
      </div>
    </details>
  )
}
