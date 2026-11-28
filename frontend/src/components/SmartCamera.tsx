import { useEffect, useRef, useState } from 'react'
import { BadgeCheck, Camera, MapPin, SwitchCamera, X } from 'lucide-react'
import type { CaptureInfo } from '../lib/api'

const LONG_SIDE = 1920

/** SmartLand's own photo camera: full screen, live from the phone's camera, never the gallery.
 * The photo is made from the live picture, so it can't be a file edited somewhere else. */
export function SmartCamera({ capture, onShot, onClose }: { capture: CaptureInfo; onShot: (file: File) => void; onClose: () => void }) {
  const video = useRef<HTMLVideoElement>(null)
  const [facing, setFacing] = useState<'environment' | 'user'>('environment')
  const [problem, setProblem] = useState<string | null>(null)
  const [ready, setReady] = useState(false)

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
    canvas.toBlob(
      (blob) => {
        if (blob) onShot(new File([blob], `smartland-${Date.now()}.jpg`, { type: 'image/jpeg' }))
      },
      'image/jpeg',
      0.88,
    )
  }

  const located = capture.accuracy !== undefined
  return (
    <div role="dialog" aria-modal="true" aria-label="SmartLand camera" className="fixed inset-0 z-50 flex flex-col bg-black text-on-tile">
      <header className="flex items-center gap-sm px-md pt-[max(env(safe-area-inset-top),0.75rem)] pb-sm">
        <p className="inline-flex flex-1 items-center gap-xxs text-caption font-semibold">
          <BadgeCheck size={16} aria-hidden />
          Taken in SmartLand
        </p>
        <p className="inline-flex items-center gap-xxs text-caption text-on-tile-secondary">
          <MapPin size={14} aria-hidden />
          {located ? `Location within ${Math.round(capture.accuracy!)} m` : 'Location off'}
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
      </div>
      {!located && !problem && (
        <p className="px-md pt-xs text-center text-caption text-on-tile-secondary">
          Allow location to show buyers the photo was taken at the property.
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
