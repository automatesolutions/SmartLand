import { useCallback, useEffect, useMemo, useRef, useState, type ChangeEvent } from 'react'
import { Camera, ChevronLeft, ChevronRight, CloudOff, ImagePlus, LoaderCircle, Ticket, Trash2, UploadCloud } from 'lucide-react'
import { ApiError, requestErrorCopy, listingsApi, type CaptureNonce, type Listing, type ListingPhoto, type ListingSchema, type PhotoCapture } from '../lib/api'
import type { GpsLock } from '../lib/capture'
import { removeShot, saveShot, saveTickets, shotsFor, takeTicket, ticketsFor, type OfflineShot } from '../lib/offlineShots'
import { Button } from './Button'
import { HowVerified, TrustTierBadge } from './PhotoTrust'
import { ProofBadge } from './Proof'
import { SmartCamera } from './SmartCamera'
import { VerifyOnOpen } from './VerifyOnOpen'

/** A thin progress bar for an upload, with its percentage for screen readers */
export function UploadBar({ fraction, label }: { fraction: number; label: string }) {
  const pct = Math.round(fraction * 100)
  return (
    <div role="progressbar" aria-label={label} aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct} className="h-1 w-full overflow-hidden rounded-pill bg-surface-raised">
      <div className="h-full bg-accent-fill transition-[width] duration-200 ease-apple" style={{ width: `${pct}%` }} />
    </div>
  )
}

/** Gold, Silver, or Flagged when the photo was checked; the older proof label otherwise */
function PhotoBadge({ photo, compact = false, overlay = false, className = '' }: { photo: ListingPhoto; compact?: boolean; overlay?: boolean; className?: string }) {
  return photo.verification ? (
    <TrustTierBadge v={photo.verification} compact={compact} overlay={overlay} className={className} />
  ) : (
    <ProofBadge proof={photo.proof} compact={compact} overlay={overlay} className={className} />
  )
}

/** The listing's photos: one large, with buttons and thumbnails to move between them, and how the shown photo was verified */
export function PhotoGallery({ listingId, photos }: { listingId: string; photos: ListingPhoto[] }) {
  const [index, setIndex] = useState(0)
  if (photos.length === 0) return null
  const i = Math.min(index, photos.length - 1)
  const photo = photos[i]
  const step = (d: number) => setIndex((i + d + photos.length) % photos.length)

  return (
    <section aria-label="Photos" className="flex flex-col gap-xs">
      <VerifyOnOpen key={photo.id} listingId={listingId} photo={photo} frameClassName="rounded-lg border border-hairline bg-surface-raised">
        <PhotoBadge photo={photo} overlay className="absolute bottom-xs left-xs max-w-[calc(100%-1rem)]" />
        {photos.length > 1 && (
          <>
            <button
              type="button"
              onClick={() => step(-1)}
              aria-label="Previous photo"
              className="press frosted absolute left-xs top-1/2 inline-flex size-tap -translate-y-1/2 items-center justify-center rounded-pill text-ink"
            >
              <ChevronLeft size={20} aria-hidden />
            </button>
            <button
              type="button"
              onClick={() => step(1)}
              aria-label="Next photo"
              className="press frosted absolute right-xs top-1/2 inline-flex size-tap -translate-y-1/2 items-center justify-center rounded-pill text-ink"
            >
              <ChevronRight size={20} aria-hidden />
            </button>
          </>
        )}
      </VerifyOnOpen>
      {photos.length > 1 && (
        <div className="flex items-center justify-between gap-sm">
          <ul className="flex gap-xs overflow-x-auto">
            {photos.map((p, n) => (
              <li key={p.id} className="shrink-0">
                <button
                  type="button"
                  onClick={() => setIndex(n)}
                  aria-label={`Photo ${n + 1}: ${p.alt}`}
                  aria-current={n === i}
                  className={`press block overflow-hidden rounded-sm ${n === i ? 'border-2 border-focus' : 'border border-hairline'}`}
                >
                  <img src={p.url} alt="" loading="lazy" className="block size-tap object-cover" />
                </button>
              </li>
            ))}
          </ul>
          <p aria-live="polite" className="shrink-0 text-caption tabular-nums text-ink-secondary">
            {i + 1} of {photos.length}
          </p>
        </div>
      )}
      {photo.verification && <HowVerified key={photo.id} listingId={listingId} photoId={photo.id} v={photo.verification} />}
    </section>
  )
}

const untilTime = (iso: string) => new Intl.DateTimeFormat('en-PH', { weekday: 'short', hour: 'numeric', minute: '2-digit' }).format(new Date(iso))

/** A photo just taken in SmartLand's camera, waiting for its description */
interface Shot {
  file: File
  /** Live: a 15-minute ticket fetched as the camera opened. Offline: one fetched earlier, in town. */
  ticket: CaptureNonce
  lock: GpsLock
  capturedAt: string
}

/** The seller adds or removes photos on their own listing */
export function PhotoManager({ listing, schema, onChange }: { listing: Listing; schema: ListingSchema; onChange: (photos: ListingPhoto[]) => void }) {
  const [file, setFile] = useState<File | null>(null)
  const [shot, setShot] = useState<Shot | null>(null)
  // The ticket for the camera that's open, and whether it's an offline one
  const [camera, setCamera] = useState<{ ticket: CaptureNonce; offline: boolean } | null>(null)
  const [opening, setOpening] = useState(false)
  const [alt, setAlt] = useState('')
  const [progress, setProgress] = useState<number | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [result, setResult] = useState<ListingPhoto | null>(null)
  const [tickets, setTickets] = useState<CaptureNonce[]>([])
  const [waiting, setWaiting] = useState<OfflineShot[]>([])
  const [online, setOnline] = useState(() => navigator.onLine)
  const fileRef = useRef<HTMLInputElement>(null)
  const photos = listing.photos
  const free = schema.max_photos - photos.length - waiting.length
  const full = free <= 0

  const preview = useMemo(() => (shot ? URL.createObjectURL(shot.file) : null), [shot])
  useEffect(() => () => {
    if (preview) URL.revokeObjectURL(preview)
  }, [preview])

  // Private browsing can block the phone's storage; offline capture just isn't offered then
  const load = useCallback(() => Promise.all([ticketsFor(listing.id), shotsFor(listing.id)]).catch(() => [[], []] as [CaptureNonce[], OfflineShot[]]), [listing.id])
  const refresh = useCallback(async () => {
    const [t, w] = await load()
    setTickets(t)
    setWaiting(w)
  }, [load])
  useEffect(() => {
    let live = true
    void load().then(([t, w]) => {
      if (!live) return
      setTickets(t)
      setWaiting(w)
    })
    const on = () => setOnline(true)
    const off = () => setOnline(false)
    window.addEventListener('online', on)
    window.addEventListener('offline', off)
    return () => {
      live = false
      window.removeEventListener('online', on)
      window.removeEventListener('offline', off)
    }
  }, [load])

  function pick(e: ChangeEvent<HTMLInputElement>) {
    const f = e.target.files?.[0]
    e.target.value = ''
    if (!f) return
    if (f.size > schema.max_photo_mb * 1024 * 1024) {
      setError(`This photo is too large. Photos can be up to ${schema.max_photo_mb} MB.`)
      return
    }
    setError(null)
    setResult(null)
    setShot(null)
    setFile(f)
  }

  /** Live with a fresh ticket when there's signal; otherwise with one of the offline tickets */
  async function openCamera() {
    setOpening(true)
    setError(null)
    setResult(null)
    try {
      if (navigator.onLine) {
        try {
          setCamera({ ticket: await listingsApi.captureNonce(listing.id, 'live'), offline: false })
          return
        } catch (err) {
          if (!(err instanceof ApiError) || err.kind !== 'offline') throw err
          // No real connection after all: fall through to an offline ticket
        }
      }
      const ticket = await takeTicket(listing.id)
      if (!ticket) {
        setError('There’s no signal, and no offline tickets on this phone. Get offline tickets in town before you go to the lot.')
        return
      }
      await refresh()
      setCamera({ ticket, offline: true })
    } catch (err) {
      setError(err instanceof ApiError && err.detail ? err.detail : 'SmartLand’s camera didn’t open. Check your connection, then try again.')
    } finally {
      setOpening(false)
    }
  }

  async function getOfflineTickets() {
    setError(null)
    try {
      const n = Math.max(1, free - tickets.length)
      const got: CaptureNonce[] = []
      for (let i = 0; i < n; i++) got.push(await listingsApi.captureNonce(listing.id, 'offline'))
      await saveTickets(got)
      await refresh()
    } catch (err) {
      setError(err instanceof ApiError && err.detail ? err.detail : 'We couldn’t get offline tickets. Check your connection, then try again.')
    }
  }

  function captureOf(s: { ticket: CaptureNonce; lock: GpsLock; capturedAt: string }): PhotoCapture {
    return { mode: s.ticket.mode === 'live' ? 'live' : 'offline_nonce', nonce_id: s.ticket.nonce_id, samples: s.lock.samples, captured_at: s.capturedAt }
  }

  function done(photo: ListingPhoto) {
    onChange([...photos, photo])
    setResult(photo)
    setFile(null)
    setShot(null)
    setAlt('')
  }

  async function send() {
    const f = shot?.file ?? file
    if (!f) return
    if (alt.trim().length < 3) {
      setError('Describe the photo in a few words, such as “Front of the lot from the road”.')
      return
    }
    setError(null)
    // An offline photo stays on the phone until there's signal
    if (shot && shot.ticket.mode === 'offline' && !navigator.onLine) {
      try {
        await saveShot({ listingId: listing.id, blob: shot.file, alt: alt.trim(), nonce_id: shot.ticket.nonce_id, samples: shot.lock.samples, captured_at: shot.capturedAt, expires_at: shot.ticket.expires_at })
        setShot(null)
        setAlt('')
        await refresh()
      } catch {
        setError('We couldn’t keep this photo on your phone. Free up some space, then try again.')
      }
      return
    }
    setProgress(0)
    try {
      done(await listingsApi.uploadPhoto(listing.id, f, alt.trim(), setProgress, shot ? captureOf(shot) : undefined))
    } catch (err) {
      setError(err instanceof ApiError && err.detail ? err.detail : `${requestErrorCopy(err).title}. Try again.`)
    } finally {
      setProgress(null)
    }
  }

  async function uploadWaiting() {
    setError(null)
    let current = photos
    for (const w of waiting) {
      setProgress(0)
      try {
        const file = new File([w.blob], `smartland-${w.id}.jpg`, { type: w.blob.type || 'image/jpeg' })
        const photo = await listingsApi.uploadPhoto(listing.id, file, w.alt, setProgress, {
          mode: 'offline_nonce',
          nonce_id: w.nonce_id,
          samples: w.samples,
          captured_at: w.captured_at,
        })
        current = [...current, photo]
        onChange(current)
        setResult(photo)
        await removeShot(w.id!)
      } catch (err) {
        // A used, expired, or refused ticket won't work later either, so the photo goes; a lost connection waits for a retry
        if (err instanceof ApiError && (err.kind === 'conflict' || err.kind === 'invalid' || (err.kind === 'server' && err.detail))) await removeShot(w.id!)
        setError(err instanceof ApiError && err.detail ? err.detail : `${requestErrorCopy(err).title}. Your photos are still on this phone; try again.`)
        break
      } finally {
        setProgress(null)
      }
    }
    await refresh()
  }

  async function remove(photo: ListingPhoto) {
    try {
      await listingsApi.deletePhoto(listing.id, photo.id)
      onChange(photos.filter((p) => p.id !== photo.id))
    } catch {
      setError('We couldn’t remove that photo. Try again.')
    }
  }

  const pending = shot?.file ?? file
  const v = result?.verification
  return (
    <section aria-labelledby="photos-title" className="flex flex-col gap-md rounded-lg border border-hairline bg-surface p-md sm:p-lg">
      <div className="flex flex-col gap-xxs">
        <h2 id="photos-title" className="text-tagline font-semibold">
          Photos
        </h2>
        <p className="text-caption text-ink-secondary">
          Anyone can see these. Take them with SmartLand’s camera at the lot for the Gold badge. No signal at the lot? Get offline tickets here first, and
          your photos earn Silver when you upload them back in town. Gallery photos with their original camera details can earn Silver too. Don’t add the
          title or other documents here; add those under Documents, where they stay private.
        </p>
      </div>
      {photos.length > 0 && (
        <ul className="grid grid-cols-3 gap-xs sm:grid-cols-4">
          {photos.map((p) => (
            <li key={p.id} className="relative min-w-0">
              <img src={p.url} alt={p.alt} loading="lazy" className="block aspect-square w-full rounded-sm border border-hairline object-cover" />
              <PhotoBadge photo={p} compact className="mt-xxs" />
              <button
                type="button"
                onClick={() => void remove(p)}
                aria-label={`Remove photo: ${p.alt}`}
                className="press frosted absolute right-xxs top-xxs inline-flex size-tap items-center justify-center rounded-pill text-critical"
              >
                <Trash2 size={16} aria-hidden />
              </button>
            </li>
          ))}
        </ul>
      )}

      {v && result && (
        <div role="status" className="flex flex-col gap-xxs rounded-md border border-hairline bg-surface-raised p-sm text-caption">
          <TrustTierBadge v={v} />
          <p className="text-ink-secondary">
            {v.tier === 'A'
              ? 'Buyers see this photo as live site-verified.'
              : v.tier === 'B'
                ? 'Buyers see this photo as verified, with less proof than a live photo.'
                : 'Buyers see this photo as flagged for review. Take a new one at the lot with SmartLand’s camera to replace it.'}
          </p>
          {v.flags
            .filter((f) => f.points < 0)
            .map((f) => (
              <p key={f.code}>
                {f.text} <span className="tabular-nums text-caution">({f.points})</span>
              </p>
            ))}
        </div>
      )}

      {waiting.length > 0 && (
        <div className="flex flex-col gap-xs rounded-md border border-hairline p-sm">
          <p className="inline-flex items-center gap-xxs font-semibold">
            <CloudOff size={16} aria-hidden />
            {waiting.length === 1 ? '1 photo is waiting on this phone' : `${waiting.length} photos are waiting on this phone`}
          </p>
          <p className="text-caption text-ink-secondary">Upload them before their tickets run out, {untilTime(waiting[0].expires_at)}.</p>
          {progress !== null && !pending && <UploadBar fraction={progress} label="Uploading photos from this phone" />}
          <Button disabled={!online || progress !== null} onClick={() => void uploadWaiting()} icon={<UploadCloud size={18} aria-hidden />}>
            {online ? 'Upload them now' : 'Waiting for signal'}
          </Button>
        </div>
      )}

      <input ref={fileRef} type="file" accept={schema.photo_types.join(',')} onChange={pick} className="sr-only" tabIndex={-1} aria-label="Choose a photo" />
      {pending ? (
        <div className="flex flex-col gap-xs">
          {preview && <img src={preview} alt="" className="max-h-48 self-start rounded-sm border border-hairline object-contain" />}
          {shot && (
            <p className="text-caption text-ink-secondary">
              {shot.lock.accuracy === null ? 'No GPS fix' : `GPS within ${Math.round(shot.lock.accuracy)} m from ${shot.lock.samples.length} reads`}
              {' · '}
              {shot.ticket.mode === 'live' ? 'Live ticket' : `Offline ticket, good until ${untilTime(shot.ticket.expires_at)}`}
            </p>
          )}
          <label htmlFor="photo-alt" className="font-semibold">
            {shot ? 'Describe the photo you took' : `Describe ${pending.name}`}
          </label>
          <input
            id="photo-alt"
            value={alt}
            maxLength={200}
            onChange={(e) => setAlt(e.target.value)}
            placeholder="Front of the lot from the road"
            className="h-tap w-full rounded-sm border border-hairline bg-surface px-md text-ink focus-visible:border-focus"
          />
          {progress !== null && <UploadBar fraction={progress} label={`Uploading ${pending.name}`} />}
          <div className="flex flex-wrap gap-xs">
            <Button
              disabled={progress !== null}
              onClick={() => void send()}
              icon={progress !== null ? <LoaderCircle size={18} className="animate-spin" aria-hidden /> : undefined}
            >
              {progress !== null ? 'Uploading' : shot?.ticket.mode === 'offline' && !online ? 'Keep it to upload later' : 'Upload photo'}
            </Button>
            <Button
              variant="plain"
              disabled={progress !== null}
              onClick={() => {
                setFile(null)
                setShot(null)
              }}
            >
              Cancel
            </Button>
          </div>
        </div>
      ) : (
        <div className="flex flex-wrap gap-xs">
          <Button
            disabled={full || opening}
            onClick={() => void openCamera()}
            icon={opening ? <LoaderCircle size={18} className="animate-spin" aria-hidden /> : <Camera size={18} aria-hidden />}
          >
            {full ? `${schema.max_photos} photos added` : 'Take a photo'}
          </Button>
          {!full && (
            <Button variant="secondary" onClick={() => fileRef.current?.click()} icon={<ImagePlus size={18} aria-hidden />}>
              Choose from gallery
            </Button>
          )}
          {!full && online && (
            <Button variant="plain" onClick={() => void getOfflineTickets()} icon={<Ticket size={18} aria-hidden />}>
              {tickets.length ? `Offline tickets: ${tickets.length} ready` : 'Get offline tickets'}
            </Button>
          )}
        </div>
      )}
      {tickets.length > 0 && !pending && (
        <p className="text-caption text-ink-secondary">
          {tickets.length === 1 ? '1 offline ticket' : `${tickets.length} offline tickets`} on this phone, good until {untilTime(tickets[0].expires_at)}. Each one works for one
          photo at a lot with no signal.
        </p>
      )}
      {camera && (
        <SmartCamera
          offline={camera.offline}
          pin={{ lat: listing.lat, lon: listing.lon }}
          onClose={() => {
            // An unused offline ticket goes back for the next photo
            if (camera.offline) void saveTickets([camera.ticket]).then(refresh)
            setCamera(null)
          }}
          onShot={(f, lock) => {
            setShot({ file: f, ticket: camera.ticket, lock, capturedAt: new Date().toISOString() })
            setFile(null)
            setCamera(null)
          }}
        />
      )}
      <p className="text-caption text-ink-secondary">
        JPG, PNG, or WebP, up to {schema.max_photo_mb} MB each, {schema.max_photos} photos at most. The first photo is the cover. Buyers get a copy without your
        phone’s hidden details (EXIF); SmartLand keeps them privately as proof.
      </p>
      {error && (
        <p role="alert" className="text-caption text-critical">
          {error}
        </p>
      )}
    </section>
  )
}
