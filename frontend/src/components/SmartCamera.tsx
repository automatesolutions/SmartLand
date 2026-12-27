import { useEffect, useRef, useState } from 'react'
import { BadgeCheck, Camera, CloudOff, MapPin, SwitchCamera, X } from 'lucide-react'
import { watchGps, type GpsLock } from '../lib/capture'
import { previewLiveTrust, summarizeReads, type Tier } from '../lib/trust'

const LONG_SIDE = 1920
const TIER_NAME: Record<Tier, string> = { A: 'Gold', B: 'Silver', flagged: 'Flagged' }
const TIER_DOT: Record<Tier, string> = { A: 'bg-positive-on-tile', B: 'bg-on-tile', flagged: 'bg-caution-on-tile' }

/** SmartLand's own photo camera: full screen, live from the phone's camera, never the gallery.
 * The photo is made from the live picture, so it can't be a file edited somewhere else. While it's
 * open it reads the phone's GPS, and each photo goes out with the last few reads. `offline`: the
 * photo stays on the phone and is uploaded later, for lots with no signal. `pin`: the listing's pin,
 * for the live Trust Preview of what the next photo would score. */
export function SmartCamera({
  offline,
  pin,
  onShot,
  onClose,
}: {
  offline: boolean
  pin: { lat: number; lon: number } | null
  onShot: (file: File, lock: GpsLock) => void
  onClose: () => void
}) {
  const video = useRef<HTMLVideoElement>(null)
  const [facing, setFacing] = useState<'environment' | 'user'>('environment')
  const [problem, setProblem] = useState<string | null>(null)
  const [ready, setReady] = useState(false)
  const [lock, setLock] = useState<GpsLock>({ accuracy: null, samples: [], ready: false, problem: null })
  useEffect(() => watchGps(setLock), [])

  useEffect(() => {
    let stream: MediaStream | null = null
    let stopped = false
    navigator.mediaDevices
      ?.getUserMedia({ video: { facingMode: facing, width: { ideal: 1920 }, height: { ideal: 1080 } }, audio: false })
      .then((s) => {
        if (stopped) return s.getTracks().forEach((t) => t.stop())
        stream = s
        if (video.current) video.current.srcObject = s
      })
      .catch(() => setProblem('We couldn’t open your camera. Allow it in your browser’s settings, then try again.'))
    return () => {
      stopped = true
      stream?.getTracks().forEach((t) => t.stop())
    }
  }, [facing])

  function shoot() {
    const v = video.current
    if (!v || !v.videoWidth) return
    const scale = Math.min(1, LONG_SIDE / Math.max(v.videoWidth, v.videoHeight))
    const canvas = document.createElement('canvas')
    canvas.width = Math.round(v.videoWidth * scale)
    canvas.height = Math.round(v.videoHeight * scale)
    canvas.getContext('2d')!.drawImage(v, 0, 0, canvas.width, canvas.height)
    // The GPS reads as they were when the shutter was pressed
    const taken = lock
    canvas.toBlob(
      (blob) => {
        if (blob) onShot(new File([blob], `smartland-${Date.now()}.jpg`, { type: 'image/jpeg' }), taken)
      },
      'image/jpeg',
      0.88,
    )
  }

  const preview = previewLiveTrust(summarizeReads(lock.samples, pin, offline ? 'offline_nonce' : 'live'))
  const gps = lock.accuracy === null ? (lock.problem ?? 'Finding your location') : `Accuracy: ${Math.round(lock.accuracy)} m · ${lock.ready ? 'Ready' : 'Hold still'}`
  return (
    <div role="dialog" aria-modal="true" aria-label="SmartLand camera" className="fixed inset-0 z-50 flex flex-col bg-black text-on-tile">
      <header className="flex items-center gap-sm px-md pt-[max(env(safe-area-inset-top),0.75rem)] pb-sm">
        <p className="inline-flex flex-1 items-center gap-xxs text-caption font-semibold">
          {offline ? <CloudOff size={16} aria-hidden /> : <BadgeCheck size={16} aria-hidden />}
          {offline ? 'Offline capture' : 'Live capture'}
        </p>
        <p role="status" className={`inline-flex items-center gap-xxs text-caption ${lock.ready ? 'text-positive-on-tile' : 'text-on-tile-secondary'}`}>
          <MapPin size={14} aria-hidden />
          {gps}
        </p>
        <button type="button" onClick={onClose} aria-label="Close the camera" className="press inline-flex size-tap items-center justify-center rounded-pill">
          <X size={22} aria-hidden />
        </button>
      </header>
      <div className="relative min-h-0 flex-1">
        {problem ? (
          <p role="alert" className="p-md text-center">
            {problem}
          </p>
        ) : (
          <video ref={video} autoPlay playsInline muted onLoadedMetadata={() => setReady(true)} className="absolute inset-0 size-full object-contain" />
        )}
        {!problem && (
          <div aria-live="polite" className="absolute left-md top-sm flex max-w-[calc(100%-2rem)] flex-col gap-xxs rounded-md bg-black/75 px-sm py-xs text-caption">
            <p className="inline-flex items-center gap-xs font-semibold">
              <span className={`inline-block size-2 shrink-0 rounded-pill ${TIER_DOT[preview.projectedTier]}`} aria-hidden />
              <span className="tabular-nums">Trust Preview {preview.score}</span>
              <span>· {TIER_NAME[preview.projectedTier]}</span>
            </p>
            <p className="tabular-nums text-on-tile-secondary">
              Location {preview.locationScore} · Integrity {preview.integrityScore}
            </p>
            <p>{preview.hint}</p>
          </div>
        )}
      </div>
      {!problem && (
        <p className="px-md pt-xs text-center text-caption text-on-tile-secondary">
          {offline
            ? 'Photos stay on this phone with their GPS reads. Upload them when you have signal again.'
            : preview.projectedTier === 'A'
              ? 'Ready. Photos taken now can earn the Gold badge.'
              : 'Hold the phone still for a few seconds so GPS can lock on.'}
        </p>
      )}
      <footer className="flex items-center justify-center gap-xl px-md pt-sm pb-[max(env(safe-area-inset-bottom),1.25rem)]">
        <span className="size-tap" />
        <button
          type="button"
          onClick={shoot}
          disabled={!ready}
          aria-label="Take the photo"
          className="press inline-flex size-20 items-center justify-center rounded-pill border-4 border-on-tile bg-on-tile/20 disabled:opacity-40"
        >
          <Camera size={28} aria-hidden />
        </button>
        <button
          type="button"
          onClick={() => {
            setReady(false)
            setFacing((f) => (f === 'environment' ? 'user' : 'environment'))
          }}
          aria-label="Switch camera"
          className="press inline-flex size-tap items-center justify-center rounded-pill"
        >
          <SwitchCamera size={22} aria-hidden />
        </button>
      </footer>
    </div>
  )
}
