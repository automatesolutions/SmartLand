import { listingsApi, type CaptureInfo } from './api'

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
