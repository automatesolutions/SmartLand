import type { GpsSample, PhotoSeal } from './api'

/**
 * The Photo Trust Score a photo taken now in SmartLand's camera would get, from the phone's GPS
 * alone. Mirrors preview_live_score() in backend/listing_rules.py: same deductions, same tiers, so
 * the preview matches the score sealed on upload for the same GPS reads.
 */
const POINTS = {
  missing_live_gps: 35,
  few_samples: 10,
  pin_far: 28,
  pin_near: 14,
  weak_accuracy: 18,
  fair_accuracy: 8,
  gps_zero_jitter: 22,
  offline_nonce: 12,
} as const
type Code = keyof typeof POINTS
const INTEGRITY = new Set<Code>(['offline_nonce'])
const HARD = new Set<Code>(['pin_far', 'gps_zero_jitter'])
const GOLD_BLOCKERS = new Set<Code>([...HARD, 'missing_live_gps', 'weak_accuracy'])
export const MIN_SAMPLES = 3
const ZERO_JITTER_M = 0.2
const WEAK_M = 100
const FAIR_M = 50

export type Tier = 'A' | 'B' | 'flagged'

export interface LiveTrustInput {
  hasFix: boolean
  sampleCount: number
  accuracyM: number | null
  distanceToPinM: number | null
  /** The largest gap between any two GPS reads */
  spreadM: number | null
  mode: 'live' | 'offline_nonce'
}

export interface LiveTrust {
  score: number
  locationScore: number
  integrityScore: number
  projectedTier: Tier
  /** One thing the seller can do now */
  hint: string
}

const clamp = (n: number) => Math.max(0, Math.min(100, n))

export function previewLiveTrust({ hasFix, sampleCount, accuracyM, distanceToPinM, spreadM, mode }: LiveTrustInput): LiveTrust {
  const codes: Code[] = []
  if (mode === 'offline_nonce') codes.push('offline_nonce')
  if (!hasFix) codes.push('missing_live_gps')
  else {
    if (sampleCount < MIN_SAMPLES) codes.push('few_samples')
    if (distanceToPinM !== null && distanceToPinM > 200) codes.push('pin_far')
    else if (distanceToPinM !== null && distanceToPinM > 50) codes.push('pin_near')
    const acc = accuracyM ?? 0
    if (acc >= WEAK_M) codes.push('weak_accuracy')
    else if (acc >= FAIR_M) codes.push('fair_accuracy')
    if (sampleCount >= MIN_SAMPLES && (spreadM ?? 0) < ZERO_JITTER_M) codes.push('gps_zero_jitter')
  }
  // With no fix there's no location at all, which the server scores as no_location too
  const noLocation = !hasFix ? 50 : 0
  const lost = (only?: boolean) => codes.filter((c) => only === undefined || INTEGRITY.has(c) === only).reduce((sum, c) => sum + POINTS[c], 0)
  const raw = clamp(100 - lost() - noLocation)

  let projectedTier: Tier
  let score: number
  if (!hasFix || codes.some((c) => HARD.has(c)) || raw < 55) [projectedTier, score] = ['flagged', Math.min(raw, 54)]
  else if (mode === 'live' && raw >= 85 && !codes.some((c) => GOLD_BLOCKERS.has(c))) [projectedTier, score] = ['A', raw]
  else [projectedTier, score] = ['B', Math.min(Math.max(raw, 55), 79)]

  const acc = Math.round(accuracyM ?? 0)
  const more = MIN_SAMPLES - sampleCount
  const hint = !hasFix
    ? 'Waiting for GPS lock'
    : sampleCount < MIN_SAMPLES
      ? `Hold steady for ${more} more GPS ${more === 1 ? 'reading' : 'readings'}`
      : codes.includes('gps_zero_jitter')
        ? 'Every GPS reading is identical. Turn off any fake-location app'
        : codes.includes('pin_far') || codes.includes('pin_near')
          ? 'Move closer to the listing pin'
          : codes.includes('weak_accuracy')
            ? `Accuracy ${acc} m, step into open sky for Gold`
            : mode === 'offline_nonce'
              ? `GPS accuracy ${acc} m. Offline photos can earn Silver`
              : `GPS accuracy ${acc} m, ready for Gold`

  return {
    score,
    locationScore: clamp(100 - lost(false) - noLocation),
    integrityScore: clamp(100 - lost(true)),
    projectedTier,
    hint,
  }
}

/** Meters between two points on the Earth */
export function distanceM(lat1: number, lon1: number, lat2: number, lon2: number): number {
  const rad = Math.PI / 180
  const a = Math.sin(((lat2 - lat1) * rad) / 2) ** 2 + Math.cos(lat1 * rad) * Math.cos(lat2 * rad) * Math.sin(((lon2 - lon1) * rad) / 2) ** 2
  return 2 * 6_371_000 * Math.asin(Math.sqrt(a))
}

const median = (xs: number[]) => {
  const s = [...xs].sort((a, b) => a - b)
  const m = s.length >> 1
  return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2
}

/** The same summary of the GPS reads the server makes: median position and accuracy, and how far they wandered */
export function summarizeReads(samples: GpsSample[], pin: { lat: number; lon: number } | null, mode: LiveTrustInput['mode']): LiveTrustInput {
  if (samples.length === 0) return { hasFix: false, sampleCount: 0, accuracyM: null, distanceToPinM: null, spreadM: null, mode }
  let spread = 0
  samples.forEach((a, i) => samples.slice(i + 1).forEach((b) => (spread = Math.max(spread, distanceM(a.lat, a.lng, b.lat, b.lng)))))
  const lat = median(samples.map((s) => s.lat))
  const lng = median(samples.map((s) => s.lng))
  return {
    hasFix: true,
    sampleCount: samples.length,
    accuracyM: median(samples.map((s) => s.accuracy_m)),
    distanceToPinM: pin ? distanceM(lat, lng, pin.lat, pin.lon) : null,
    spreadM: spread,
    mode,
  }
}

/** How sure the phone was of where it was: under 50 m strong, 50 to 99 m fair (still Gold-eligible), 100 m or more weak */
export function accuracyBand(m: number | null): { label: string; tone?: 'positive' | 'caution' } {
  if (m === null) return { label: 'No live GPS' }
  if (m < 50) return { label: `${m} m, strong`, tone: 'positive' }
  if (m < 100) return { label: `${m} m, fair (can still be Gold)` }
  return { label: `${m} m, weak (can’t be Gold)`, tone: 'caution' }
}

/** True when the photo and its proof are exactly as sealed, and the record is unbroken */
export const sealHolds = (seal: PhotoSeal) => seal.sealed && seal.chain_intact && seal.file_matches && seal.evidence_matches
