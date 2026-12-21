import { useState } from 'react'
import { Check, Link as LinkIcon, MessageCircle } from 'lucide-react'

const PILL = 'press inline-flex min-h-tap items-center gap-xs rounded-pill border border-accent px-btn-x text-accent'

// Messenger's web share needs a Facebook app ID. Phones open the app instead.
const onPhone = () => /Android|iPhone|iPad|iPod/i.test(navigator.userAgent)

/**
 * Copy link, Messenger, Viber, and WhatsApp, for anyone looking at a listing or a shared report.
 * `link` gives the URL to send for each app, so listing links can credit where a visit came from.
 */
export function ShareRow({ title, link }: { title: string; link: (source: string) => string }) {
  const [copied, setCopied] = useState(false)
  const [note, setNote] = useState<string | null>(null)
  // The link to copy by hand when the browser blocks the clipboard
  const [manual, setManual] = useState<string | null>(null)

  async function copy(url: string): Promise<boolean> {
    try {
      await navigator.clipboard.writeText(url)
      setManual(null)
      return true
    } catch {
      setManual(url)
      return false
    }
  }

  async function copyLink() {
    setNote(null)
    setCopied(await copy(link('copy')))
  }

  async function messengerOnComputer() {
    setCopied(false)
    if (await copy(link('messenger'))) setNote('Link copied. Paste it in the Messenger chat.')
    window.open('https://www.messenger.com/', '_blank', 'noopener')
  }

  const text = (source: string) => encodeURIComponent(`${title} ${link(source)}`)

  return (
    <section aria-labelledby="share-row-heading" className="flex flex-col gap-xs">
      <h2 id="share-row-heading" className="text-tagline font-semibold">
        Share
      </h2>
      <div className="flex flex-wrap gap-xs">
        <button type="button" onClick={copyLink} className={PILL} aria-label={copied ? 'Link copied' : 'Copy link'}>
          {copied ? <Check size={18} aria-hidden /> : <LinkIcon size={18} aria-hidden />}
          {copied ? 'Copied' : 'Copy link'}
        </button>
        {onPhone() ? (
          <a href={`fb-messenger://share/?link=${encodeURIComponent(link('messenger'))}`} className={PILL}>
            <MessageCircle size={18} aria-hidden />
            Messenger
          </a>
        ) : (
          <button type="button" onClick={messengerOnComputer} className={PILL}>
            <MessageCircle size={18} aria-hidden />
            Messenger
          </button>
        )}
        <a href={`viber://forward?text=${text('viber')}`} className={PILL}>
          <MessageCircle size={18} aria-hidden />
          Viber
        </a>
        <a href={`https://wa.me/?text=${text('whatsapp')}`} target="_blank" rel="noreferrer" className={PILL}>
          <MessageCircle size={18} aria-hidden />
          WhatsApp
          <span className="sr-only">(opens in a new tab)</span>
        </a>
      </div>
      {note && (
        <p role="status" className="text-caption text-ink-secondary">
          {note}
        </p>
      )}
      {manual && (
        <label className="flex flex-col gap-xxs">
          <span className="text-caption text-ink-secondary">Your browser didn’t let us copy. Select the link and copy it.</span>
          <input
            readOnly
            value={manual}
            onFocus={(e) => e.currentTarget.select()}
            autoFocus
            className="h-tap w-full rounded-sm border border-hairline bg-surface px-sm text-caption text-ink focus-visible:border-focus"
          />
        </label>
      )}
    </section>
  )
}
