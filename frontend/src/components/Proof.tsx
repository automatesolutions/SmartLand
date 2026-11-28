import { BadgeCheck, CircleAlert, ImageUp, Sparkles } from 'lucide-react'
import type { MediaProof } from '../lib/api'

const day = (iso: string) => new Intl.DateTimeFormat('en-PH', { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(iso))

/** What buyers are told about one photo or video, from strongest proof to none */
function proofText(p: MediaProof): { tone: 'positive' | 'neutral' | 'caution' | 'critical'; short: string; long: string } {
  if (p.label === 'ai') return { tone: 'critical', short: 'Made with AI', long: `${p.detail ?? 'Its file says it was made with AI'}. It may not show the real property.` }
  if (p.label === 'ai_edited') return { tone: 'critical', short: 'Changed with AI', long: `${p.detail ?? 'Its file says it was changed with AI'}. Parts may not be real.` }
  if (p.source === 'camera') {
    const where = p.at_property === true ? ' at the property' : p.at_property === false ? ', away from the property' : ''
    return {
      tone: 'positive',
      short: p.at_property ? 'Taken in SmartLand at the property' : 'Taken in SmartLand',
      long: `Taken with SmartLand’s camera${where}${p.taken_at ? ` on ${day(p.taken_at)}` : ''}. It wasn’t picked from a gallery.`,
    }
  }
  if (p.label === 'edited') return { tone: 'caution', short: p.detail ?? 'Edited', long: `${p.detail ?? 'Edited'}. Uploaded from the seller’s phone, not taken in SmartLand.` }
  return {
    tone: 'neutral',
    short: 'Uploaded',
    long: `Uploaded from the seller’s phone${p.label === 'camera' && p.detail ? `, taken with a ${p.detail}` : ''}. We can’t confirm when or where it was taken.`,
  }
}

const tones = {
  positive: 'bg-positive-soft text-positive',
  neutral: 'bg-surface-raised text-ink-secondary',
  caution: 'bg-caution-soft text-caution',
  critical: 'bg-critical-soft text-critical',
}
const icons = { positive: BadgeCheck, neutral: ImageUp, caution: CircleAlert, critical: Sparkles }

const COMPACT = { positive: 'SmartLand', neutral: 'Uploaded', caution: 'Edited', critical: 'AI' }

/** A small label on a photo or video. `compact`: one word, for thumbnails. `overlay`: solid, to sit on a photo. */
export function ProofBadge({ proof, compact = false, overlay = false, className = '' }: { proof?: MediaProof; compact?: boolean; overlay?: boolean; className?: string }) {
  if (!proof) return null
  const t = proofText(proof)
  const Icon = icons[t.tone]
  const badge = (
    <span className={`inline-flex max-w-full items-start gap-xxs rounded-sm px-xs py-xxs text-caption ${tones[t.tone]}`} title={t.long}>
      <Icon size={14} className="mt-[3px] shrink-0" aria-hidden />
      <span className="min-w-0 font-semibold">{compact ? COMPACT[t.tone] : t.short}</span>
      <span className="sr-only">. {t.long}</span>
    </span>
  )
  // The soft tints are see-through; on a photo they sit on a solid backing so they stay readable
  return overlay ? <span className={`inline-flex rounded-sm bg-surface shadow-sm ${className}`}>{badge}</span> : <span className={`inline-flex max-w-full ${className}`}>{badge}</span>
}
