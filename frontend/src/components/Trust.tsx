import { useEffect, useRef, useState, type ChangeEvent } from 'react'
import {
  BadgeCheck,
  Briefcase,
  Building2,
  CircleAlert,
  CircleCheck,
  CircleDashed,
  Clock,
  ExternalLink,
  FileUp,
  FileX2,
  Fingerprint,
  Landmark,
  LoaderCircle,
  RotateCw,
  ShieldCheck,
  ShieldX,
  UserRound,
  type LucideIcon,
} from 'lucide-react'
import {
  requestErrorCopy,
  listingsApi,
  type Credibility,
  type DocumentType,
  type Listing,
  type ListingDocument,
  type ListingEvent,
  type ListingSchema,
  type TitleState,
} from '../lib/api'
import { formatDate, formatPeso, type Tone } from '../lib/format'
import { categoryByKey, fingerprint, openDocument, shortHash } from '../lib/listings'
import { Button } from './Button'
import { Ring } from './Grade'
import { Skeleton } from './States'

const LEVEL_STYLE: Record<Credibility['level'], string> = {
  Strong: 'bg-positive-soft text-positive',
  Good: 'bg-positive-soft text-positive',
  Fair: 'bg-caution-soft text-caution',
  Low: 'bg-critical-soft text-critical',
}

const LEVEL_TONE: Record<Credibility['level'], Tone> = { Strong: 'positive', Good: 'positive', Fair: 'caution', Low: 'critical' }

// Trust badges: who's selling and where the title stands, shown before the
// credibility score. Status colours always come with an icon and words.
const BADGE_TONE = {
  positive: 'bg-positive-soft text-positive',
  caution: 'bg-caution-soft text-caution',
  critical: 'bg-critical-soft text-critical',
  neutral: 'border border-hairline bg-surface-raised text-ink',
} as const

function Badge({ icon: Icon, tone, children }: { icon: LucideIcon; tone: keyof typeof BADGE_TONE; children: string }) {
  return (
    <span className={`inline-flex items-center gap-xxs rounded-pill px-sm py-xxs text-caption font-semibold ${BADGE_TONE[tone]}`}>
      <Icon size={14} strokeWidth={2.25} aria-hidden />
      {children}
    </span>
  )
}

const TITLE_BADGE: Record<TitleState, { text: string; icon: LucideIcon; tone: keyof typeof BADGE_TONE }> = {
  checked: { text: 'Title checked by SmartLand', icon: ShieldCheck, tone: 'positive' },
  shown: { text: 'Title uploaded, waiting for review', icon: Clock, tone: 'neutral' },
  rejected: { text: 'Title didn’t pass review', icon: ShieldX, tone: 'critical' },
  none: { text: 'No title shown', icon: FileX2, tone: 'caution' },
}

/** "Owner", "Licensed broker · PRC 1234567", the business account, and the title's status */
export function TrustBadges({ listing }: { listing: Pick<Listing, 'seller_type' | 'prc_license' | 'title_state' | 'category'> & { org?: Listing['org'] } }) {
  const rent = categoryByKey(listing.category).rent
  const title = TITLE_BADGE[listing.title_state]
  // Rentals don't need a title to be shown, so they only get the badge when there is one
  const showTitle = !rent || listing.title_state === 'checked' || listing.title_state === 'shown'
  return (
    <span className="flex flex-wrap gap-xxs">
      {listing.seller_type === 'owner' && (
        <Badge icon={UserRound} tone="neutral">
          Owner
        </Badge>
      )}
      {listing.seller_type === 'broker' && (
        <Badge icon={BadgeCheck} tone="neutral">
          {listing.prc_license ? `Licensed broker · PRC ${listing.prc_license}` : 'Broker'}
        </Badge>
      )}
      {listing.seller_type === 'developer' && (
        <Badge icon={Building2} tone="neutral">
          Developer
        </Badge>
      )}
      {listing.seller_type === 'bank' && (
        <Badge icon={Landmark} tone="neutral">
          Bank or Pag-IBIG
        </Badge>
      )}
      {listing.org && (
        <Badge icon={Briefcase} tone="neutral">
          {listing.org.prc_license ? `${listing.org.name} · PRC ${listing.org.prc_license}` : listing.org.name}
        </Badge>
      )}
      {showTitle && (
        <Badge icon={title.icon} tone={title.tone}>
          {title.text}
        </Badge>
      )}
    </span>
  )
}

/** The warning a sale listing without a title gets on its own page */
export function NoTitleNote() {
  return (
    <div className="flex items-start gap-sm rounded-lg bg-caution-soft p-md">
      <FileX2 size={22} strokeWidth={2} className="mt-px shrink-0 text-caution" aria-hidden />
      <div className="flex flex-col gap-xxs">
        <p className="font-semibold">No title shown</p>
        <p>
          The seller hasn’t added a land title or proof of rights. If the seller won’t show the title, you’re probably paying five people who never
          owned the land. Ask to see it before you pay anything.
        </p>
      </div>
    </div>
  )
}

/** Small "Credibility 55 · Fair" chip for listing cards */
export function CredibilityChip({ credibility }: { credibility: Credibility }) {
  return (
    <span className={`inline-flex items-center gap-xxs rounded-pill px-sm py-xxs text-caption font-semibold tabular-nums ${LEVEL_STYLE[credibility.level]}`}>
      <ShieldCheck size={14} strokeWidth={2.25} aria-hidden />
      Credibility {credibility.score} · {credibility.level}
    </span>
  )
}

const STATE_COPY: Record<Credibility['items'][number]['state'], { text: string; icon: typeof CircleCheck; tone: string }> = {
  verified: { text: 'Checked by SmartLand', icon: CircleCheck, tone: 'text-positive' },
  complete: { text: 'Given', icon: CircleCheck, tone: 'text-positive' },
  uploaded: { text: 'Uploaded, waiting for review', icon: Clock, tone: 'text-caution' },
  partial: { text: 'Partly given', icon: Clock, tone: 'text-caution' },
  rejected: { text: "Didn't pass review", icon: ShieldX, tone: 'text-critical' },
  missing: { text: 'Not given', icon: CircleDashed, tone: 'text-ink-secondary' },
}

/** The score, a ring, and what each part is worth */
export function CredibilityCard({ credibility }: { credibility: Credibility }) {
  return (
    <section aria-labelledby="credibility-title" className="flex flex-col gap-md rounded-lg border border-hairline bg-surface p-md sm:p-lg">
      <div className="flex flex-col gap-xxs">
        <h2 id="credibility-title" className="text-tagline font-semibold">
          Credibility score
        </h2>
        <p className="text-caption text-ink-secondary">
          How much of this listing has documents behind it, 0 to 100. Documents SmartLand checked with the issuing office count most. It isn’t a guarantee.
        </p>
      </div>
      <div className="flex flex-col items-center gap-md">
        <Ring label="Credibility score" value={credibility.score} max={100} status={{ tone: LEVEL_TONE[credibility.level], word: credibility.level }} />
        <ul className="flex w-full flex-col">
          {credibility.items.map((item) => {
            const s = STATE_COPY[item.state]
            return (
              <li key={item.key} className="flex items-start justify-between gap-sm border-b border-hairline py-xs last:border-b-0">
                <span className="flex items-start gap-xs">
                  <s.icon size={18} strokeWidth={2} className={`mt-0.5 shrink-0 ${s.tone}`} aria-hidden />
                  <span className="flex flex-col">
                    <span>{item.label}</span>
                    <span className="text-caption text-ink-secondary">{s.text}</span>
                  </span>
                </span>
                <span className="shrink-0 tabular-nums text-ink-secondary">
                  {item.points}
                  <span className="text-caption"> of {item.max}</span>
                </span>
              </li>
            )
          })}
        </ul>
      </div>
    </section>
  )
}

const DOC_STATUS: Record<ListingDocument['status'], { text: string; icon: typeof CircleCheck; tone: string }> = {
  verified: { text: 'Checked by SmartLand', icon: CircleCheck, tone: 'text-positive' },
  pending: { text: 'Waiting for review', icon: Clock, tone: 'text-caution' },
  rejected: { text: "Didn't pass review", icon: ShieldX, tone: 'text-critical' },
}

/** The documents behind a listing: kind, review status, and fingerprint for everyone; the file for the seller */
export function DocumentList({
  listing,
  schema,
  onChange,
}: {
  listing: Listing
  schema: ListingSchema
  onChange: (docs: ListingDocument[]) => void
}) {
  const [addType, setAddType] = useState<DocumentType>('title')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const fileRef = useRef<HTMLInputElement>(null)
  const docs = listing.documents

  async function onFile(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0]
    e.target.value = ''
    if (!file) return
    setBusy(true)
    setError(null)
    try {
      const doc = await listingsApi.uploadDocument(listing.id, addType, file)
      onChange([...docs, doc])
    } catch (err) {
      const copy = requestErrorCopy(err)
      setError((err as { detail?: string }).detail ?? copy.body)
    } finally {
      setBusy(false)
    }
  }

  return (
    <section aria-labelledby="documents-title" className="flex flex-col gap-md rounded-lg border border-hairline bg-surface p-md sm:p-lg">
      <div className="flex flex-col gap-xxs">
        <h2 id="documents-title" className="text-tagline font-semibold">
          Documents
        </h2>
        <p className="text-caption text-ink-secondary">
          {listing.mine
            ? 'Only you and SmartLand reviewers can open these files. Buyers see each document’s kind, whether it was checked, and its fingerprint.'
            : 'The files are private to the seller and SmartLand reviewers. Ask the seller for copies, then check them below.'}
        </p>
      </div>
      {docs.length === 0 ? (
        <p className="text-ink-secondary">{listing.mine ? 'No documents yet. Add the land title first; it counts the most.' : 'The seller hasn’t added any documents.'}</p>
      ) : (
        <ul className="flex flex-col">
          {docs.map((d) => {
            const s = DOC_STATUS[d.status]
            return (
              <li key={d.id} className="flex flex-col gap-xxs border-b border-hairline py-sm last:border-b-0">
                <span className="flex flex-wrap items-center justify-between gap-x-sm gap-y-xxs">
                  <span className="font-semibold">{schema.documents[d.type]?.label ?? d.type}</span>
                  <span className={`inline-flex items-center gap-xxs text-caption font-semibold ${s.tone}`}>
                    <s.icon size={14} strokeWidth={2.25} aria-hidden />
                    {s.text}
                  </span>
                </span>
                <span className="inline-flex items-center gap-xxs text-caption text-ink-secondary">
                  <Fingerprint size={14} aria-hidden />
                  <span className="tabular-nums" title={d.sha256}>
                    {shortHash(d.sha256)}
                  </span>
                  <span aria-hidden>·</span>
                  Added {formatDate(d.uploaded_at)}
                </span>
                {listing.mine && (
                  <span className="flex flex-wrap items-center gap-x-sm text-caption text-ink-secondary">
                    {d.filename}
                    <button
                      type="button"
                      onClick={() => void openDocument(listing.id, d.id).catch(() => setError("We couldn't open that file. Try again."))}
                      className="press inline-flex min-h-tap items-center gap-xxs text-accent"
                    >
                      Open
                      <ExternalLink size={14} aria-hidden />
                    </button>
                  </span>
                )}
                {listing.mine && d.status === 'rejected' && d.review_note && (
                  <span className="text-caption text-critical">Reviewer’s note: {d.review_note}</span>
                )}
              </li>
            )
          })}
        </ul>
      )}
      {listing.mine && (
        <div className="flex flex-col gap-xs border-t border-hairline pt-md">
          <label htmlFor="add-doc-type" className="font-semibold">
            Add a document
          </label>
          <div className="flex flex-col gap-xs sm:flex-row">
            <select
              id="add-doc-type"
              value={addType}
              onChange={(e) => setAddType(e.target.value as DocumentType)}
              className="h-tap min-w-0 flex-1 rounded-sm border border-hairline bg-surface px-md text-ink focus-visible:border-focus"
            >
              {(Object.keys(schema.documents) as DocumentType[]).map((t) => (
                <option key={t} value={t}>
                  {schema.documents[t].label}
                </option>
              ))}
            </select>
            <input ref={fileRef} type="file" accept={schema.document_types.join(',')} onChange={(e) => void onFile(e)} className="sr-only" tabIndex={-1} />
            <Button
              variant="secondary"
              disabled={busy}
              onClick={() => fileRef.current?.click()}
              icon={busy ? <LoaderCircle size={18} className="animate-spin" aria-hidden /> : <FileUp size={18} aria-hidden />}
            >
              {busy ? 'Uploading' : 'Choose file'}
            </Button>
          </div>
          <p className="text-caption text-ink-secondary">
            PDF, JPG, PNG, or WebP, up to {schema.max_document_mb} MB. {schema.documents[addType]?.hint}
          </p>
        </div>
      )}
      {error && (
        <p role="alert" className="inline-flex items-center gap-xxs text-caption text-critical">
          <CircleAlert size={16} aria-hidden />
          {error}
        </p>
      )}
    </section>
  )
}

/** Lets a buyer check a copy the seller sent against the fingerprints on the listing */
export function CopyCheck({ documents, schema }: { documents: ListingDocument[]; schema: ListingSchema }) {
  const [result, setResult] = useState<{ name: string; match: ListingDocument | null } | null>(null)
  const [busy, setBusy] = useState(false)
  const fileRef = useRef<HTMLInputElement>(null)

  async function onFile(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0]
    e.target.value = ''
    if (!file) return
    setBusy(true)
    const hash = await fingerprint(file)
    setResult({ name: file.name, match: documents.find((d) => d.sha256 === hash) ?? null })
    setBusy(false)
  }

  if (documents.length === 0) return null
  return (
    <section aria-labelledby="copy-title" className="flex flex-col gap-sm rounded-lg border border-hairline bg-surface p-md sm:p-lg">
      <h2 id="copy-title" className="inline-flex items-center gap-xs text-tagline font-semibold">
        <Fingerprint size={20} className="text-ink-secondary" aria-hidden />
        Check a copy you received
      </h2>
      <p className="text-caption text-ink-secondary">
        If the seller sent you a file, choose it here. Your browser works out its fingerprint and compares it with the documents on this listing. The file stays on
        your device.
      </p>
      <input ref={fileRef} type="file" onChange={(e) => void onFile(e)} className="sr-only" tabIndex={-1} />
      <Button
        variant="secondary"
        className="self-start"
        disabled={busy}
        onClick={() => fileRef.current?.click()}
        icon={busy ? <LoaderCircle size={18} className="animate-spin" aria-hidden /> : <Fingerprint size={18} aria-hidden />}
      >
        Choose a file to check
      </Button>
      {result && (
        <p role="status" className={`flex items-start gap-xs rounded-md p-sm ${result.match ? 'bg-positive-soft text-positive' : 'bg-caution-soft text-caution'}`}>
          {result.match ? <CircleCheck size={18} className="mt-0.5 shrink-0" aria-hidden /> : <CircleAlert size={18} className="mt-0.5 shrink-0" aria-hidden />}
          <span className="text-ink">
            {result.match ? (
              <>
                <span className="font-semibold">{result.name} matches.</span> It’s the same file as the {shortDocName(schema, result.match.type)} on this
                listing
                {result.match.status === 'verified' ? ', which SmartLand checked.' : result.match.status === 'pending' ? ', which isn’t reviewed yet.' : ', which didn’t pass review.'}
              </>
            ) : (
              <>
                <span className="font-semibold">{result.name} doesn’t match</span> any document on this listing. Even a rescan changes the fingerprint, so ask the
                seller to upload this exact file, or to send you the one they uploaded.
              </>
            )}
          </span>
        </p>
      )}
    </section>
  )
}

/** "land title", "tax declaration": the short name, for the middle of a sentence */
function shortDocName(schema: ListingSchema, type: DocumentType): string {
  const name = schema.scoring[type]?.label ?? schema.documents[type]?.label ?? type
  return name[0].toLowerCase() + name.slice(1)
}

const EVENT_COPY: Record<ListingEvent['kind'], (e: ListingEvent, docLabel: (t: string) => string) => string> = {
  listed: (e) => `Listed at ${formatPeso(Number(e.payload.price))}`,
  price: (e) => `Price changed from ${formatPeso(Number(e.payload.from))} to ${formatPeso(Number(e.payload.to))}`,
  status: (e) => (e.payload.status === 'sold' ? 'Marked as sold' : e.payload.status === 'active' ? 'Put back on sale' : 'Removed'),
  document: (e, label) => `${label(String(e.payload.type))} added`,
  review: (e, label) => `${label(String(e.payload.type))} ${e.payload.status === 'verified' ? 'checked by SmartLand' : 'didn’t pass review'}`,
  photo: (e) => mediaCopy('Photo', e),
  video: (e) => mediaCopy('Video', e),
}

function mediaCopy(what: string, e: ListingEvent): string {
  if (e.payload.source !== 'camera') return `${what} uploaded`
  const d = e.payload.distance_m
  return typeof d === 'number' ? `${what} taken in SmartLand, ${d < 1000 ? `${d} m` : `${(d / 1000).toFixed(1)} km`} from the pin` : `${what} taken in SmartLand`
}

/** Price history and the full fingerprinted record of every change */
export function ListingRecord({ listingId, schema, version }: { listingId: string; schema: ListingSchema; version: string }) {
  const [loaded, setLoaded] = useState<{ key: string; intact: boolean; events: ListingEvent[] } | null>(null)
  const [failedKey, setFailedKey] = useState<string | null>(null)
  const [attempt, setAttempt] = useState(0)
  const key = `${listingId}:${version}`

  useEffect(() => {
    const controller = new AbortController()
    listingsApi
      .record(listingId, controller.signal)
      .then((r) => setLoaded({ key, ...r }))
      .catch((err) => {
        if ((err as Error).name !== 'AbortError') setFailedKey(key)
      })
    return () => controller.abort()
    // version changes whenever the listing does, so the record refreshes
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, attempt])

  // An older record stays on screen while a newer one loads
  const record = loaded
  const failed = failedKey === key && loaded?.key !== key
  const label = (t: string) => schema.documents[t as DocumentType]?.label ?? t
  const prices = record?.events.filter((e) => e.kind === 'listed' || e.kind === 'price') ?? []

  const heading = (
    <div className="flex flex-col gap-xxs">
      <h2 id="record-title" className="text-tagline font-semibold">
        Price history
      </h2>
      <p className="text-caption text-ink-secondary">Every asking price this listing has had. Changes can’t be hidden or backdated.</p>
    </div>
  )
  const box = 'flex flex-col gap-md rounded-lg border border-hairline bg-surface p-md sm:p-lg'

  if (failed && !record) {
    return (
      <section aria-labelledby="record-title" className={box}>
        {heading}
        <div role="alert" className="flex flex-col items-start gap-sm">
          <p className="text-ink-secondary">We couldn’t load the price history. The rest of the listing is up to date.</p>
          <Button
            variant="secondary"
            onClick={() => {
              setFailedKey(null)
              setAttempt((n) => n + 1)
            }}
            icon={<RotateCw size={18} aria-hidden />}
          >
            Try again
          </Button>
        </div>
      </section>
    )
  }
  if (!record) {
    return (
      <section aria-labelledby="record-title" aria-busy className={box}>
        {heading}
        <p role="status" className="sr-only">
          Loading the price history
        </p>
        <Skeleton className="h-6 w-2/3" />
        <Skeleton className="h-6 w-1/2" />
      </section>
    )
  }

  return (
    <section aria-labelledby="record-title" className={box}>
      {heading}
      {prices.length === 0 && <p className="text-ink-secondary">No asking price has been recorded for this listing yet.</p>}
      <ol className="flex flex-col">
        {prices.map((e) => (
          <li key={e.seq} className="flex flex-wrap justify-between gap-x-sm border-b border-hairline py-xs tabular-nums last:border-b-0">
            <span>{EVENT_COPY[e.kind](e, label)}</span>
            <span className="text-caption text-ink-secondary">{formatDate(e.created_at)}</span>
          </li>
        ))}
      </ol>

      <details className="group flex flex-col gap-sm border-t border-hairline pt-md">
        <summary className="press inline-flex min-h-tap cursor-pointer list-none items-center gap-xs font-semibold text-accent">
          <Fingerprint size={18} aria-hidden />
          See the full record ({record.events.length} {record.events.length === 1 ? 'entry' : 'entries'})
        </summary>
        <div className="flex flex-col gap-sm pt-sm">
          <p className={`inline-flex items-start gap-xs text-caption ${record.intact ? 'text-positive' : 'text-critical'}`}>
            {record.intact ? <ShieldCheck size={16} className="mt-0.5 shrink-0" aria-hidden /> : <ShieldX size={16} className="mt-0.5 shrink-0" aria-hidden />}
            <span>
              {record.intact
                ? 'Record intact. Each entry’s fingerprint covers the entry before it, so changing any past entry would break every fingerprint after it.'
                : 'This record was changed after the fact. Treat this listing with care and contact SmartLand.'}
            </span>
          </p>
          <ol className="flex flex-col">
            {record.events.map((e) => (
              <li key={e.seq} className="flex flex-col gap-xxs border-b border-hairline py-xs last:border-b-0">
                <span className="flex flex-wrap justify-between gap-x-sm">
                  <span>
                    <span className="tabular-nums text-ink-secondary">{e.seq}. </span>
                    {EVENT_COPY[e.kind](e, label)}
                  </span>
                  <span className="text-caption text-ink-secondary">{formatDate(e.created_at)}</span>
                </span>
                <span className="text-fine-print tabular-nums text-ink-secondary" title={e.hash}>
                  Fingerprint {shortHash(e.hash)}
                </span>
              </li>
            ))}
          </ol>
        </div>
      </details>
    </section>
  )
}
