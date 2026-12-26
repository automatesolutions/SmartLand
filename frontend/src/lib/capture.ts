import { listingsApi, type CaptureInfo, type GpsSample } from './api'

/** Photos need 3 to 5 GPS reads, taken over 3 to 8 seconds, and a fix better than 50 m for Gold */
export const GPS_SAMPLES = 5
export const GPS_MIN_SAMPLES = 3
export const GPS_GOOD_M = 50
const SAMPLE_GAP_MS = 800
const SAMPLE_WINDOW_MS = 8000

export interface GpsLock {
  /** The latest read's accuracy, in meters */
  accuracy: number | null
  /** The latest reads, oldest first, from the last 8 seconds */
  samples: GpsSample[]
  /** Enough reads, and accurate enough, for a Gold photo */
  ready: boolean
  problem: string | null
}

/** Watches the phone's GPS while SmartLand's camera is open. Works with no signal: GPS doesn't
 * need the internet. Returns a function that stops watching. */
export function watchGps(onChange: (lock: GpsLock) => void): () => void {
  if (!navigator.geolocation) {
    onChange({ accuracy: null, samples: [], ready: false, problem: 'This browser can’t share your location.' })
    return () => {}
  }
  let samples: GpsSample[] = []
  const id = navigator.geolocation.watchPosition(
    (p) => {
      const read = { lat: p.coords.latitude, lng: p.coords.longitude, accuracy_m: p.coords.accuracy, timestamp: p.timestamp || Date.now() }
      const last = samples[samples.length - 1]
      if (last && read.timestamp - last.timestamp < SAMPLE_GAP_MS) samples = samples.slice(0, -1)
      samples = [...samples, read].filter((s) => read.timestamp - s.timestamp <= SAMPLE_WINDOW_MS).slice(-GPS_SAMPLES)
      onChange({ accuracy: read.accuracy_m, samples, ready: samples.length >= GPS_MIN_SAMPLES && read.accuracy_m < GPS_GOOD_M, problem: null })
    },
    (e) =>
      onChange({
        accuracy: null,
        samples,
        ready: false,
        problem: e.code === e.PERMISSION_DENIED ? 'Allow location so buyers can see the photo was taken at the lot.' : 'Still looking for your location.',
      }),
    { enableHighAccuracy: true, maximumAge: 0, timeout: 20_000 },
  )
  return () => navigator.geolocation.clearWatch(id)
}

/** Where the phone is, or null if the person says no, the phone can't tell, or it takes too long */
function position(): Promise<GeolocationPosition | null> {
  if (!navigator.geolocation) return Promise.resolve(null)
  return new Promise((resolve) =>
    navigator.geolocation.getCurrentPosition(resolve, () => resolve(null), { enableHighAccuracy: true, timeout: 10_000, maximumAge: 30_000 }),
  )
}

/** Gets SmartLand's camera pass and the phone's position together. The position is sent with the
 * photo so the server can work out the distance to the pin; the server doesn't keep the position. */
export async function startCapture(listingId: string): Promise<CaptureInfo> {
  const [{ pass }, where] = await Promise.all([listingsApi.capturePass(listingId), position()])
  return where ? { pass, lat: where.coords.latitude, lon: where.coords.longitude, accuracy: where.coords.accuracy } : { pass }
}
