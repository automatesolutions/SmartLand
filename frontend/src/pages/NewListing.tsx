import { useRef, useState, type FormEvent, type ReactNode } from 'react'
import { Link, useLocation, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { ChevronLeft, ChevronRight, FileCheck2, FileUp, ImagePlus, LoaderCircle, Lock, MapPin, RefreshCw, RotateCw, UserRound, X } from 'lucide-react'
import {
  ApiError,
  requestErrorCopy,
  listingsApi,
  type DetailValue,
  type DocumentType,
  type FieldSpec,
  type ListingInput,
  type ListingSchema,
  type Place,
  type SellerType,
} from '../lib/api'
import { useUser } from '../lib/auth'
import { useGoogleAvailable } from '../lib/google'
import { pickOrg, useMyOrgs } from '../lib/business'
import { CATEGORIES, SELLER_LABEL, categoryBySlug, readNear, useListingSchema, type CategorySpec } from '../lib/listings'
import { Button, ButtonLink } from '../components/Button'
import { TextArea, TextField } from '../components/Fields'
import { PinMapView } from '../components/Map'
import { Banner, EmptyState, Skeleton } from '../components/States'
import { GoogleSignIn } from '../components/GoogleSignIn'
import { UploadBar } from '../components/Photos'

const control =
  'h-tap w-full rounded-sm border border-hairline bg-surface px-md text-body text-ink transition-colors duration-200 ease-apple focus-visible:border-focus aria-[invalid=true]:border-critical'

// Documents in the order sellers usually have them
const DOC_ORDER: DocumentType[] = ['title', 'rights', 'tax_declaration', 'tax_clearance', 'survey_plan', 'other']

function placeLabel(place: Place): string {
  const parts = [place.barangay, place.locality, place.province].filter((p, i, all): p is string => !!p && all.indexOf(p) === i)
  return parts.length > 0 ? parts.join(', ') : place.display_name.split(',').slice(0, 3).join(',').trim()
}

const num = (s: string) => (s.trim() === '' ? null : Number(s.replace(/,/g, '')))
const formatMb = (bytes: number) => `${(bytes / 1024 / 1024).toFixed(1)} MB`

function Section({ title, hint, children }: { title: string; hint?: ReactNode; children: ReactNode }) {
  return (
    <section className="flex flex-col gap-md rounded-lg border border-hairline bg-surface p-md sm:p-lg">
      <div className="flex flex-col gap-xxs">
        <h2 className="text-tagline font-semibold">{title}</h2>
        {hint && <p className="text-caption text-ink-secondary">{hint}</p>}
      </div>
      {children}
    </section>
  )
}

function SignInFirst() {
  const { pathname, search } = useLocation()
  const google = useGoogleAvailable()
  return (
    <div className="gutter mx-auto flex max-w-form flex-col gap-lg py-xxl sm:py-section">
      <h1 className="text-display-md">Post a listing</h1>
      <div className="flex flex-col gap-md rounded-lg border border-hairline bg-surface p-md sm:p-lg">
        <UserRound size={28} strokeWidth={1.75} className="text-ink-secondary" aria-hidden />
        <p className="text-tagline font-semibold">Sign in to post</p>
        <p className="text-ink-secondary">Every listing belongs to an account, so you can change the price, add documents, or mark it sold later.</p>
        {google !== false && <GoogleSignIn oneTap />}
        {google === false ? (
          <ButtonLink to="/account" state={{ from: pathname + search }} className="self-start">
            Sign in or create an account
          </ButtonLink>
        ) : (
          <ButtonLink to="/account" state={{ from: pathname + search }} variant="plain" className="-ml-xs self-start">
            Use your email instead
          </ButtonLink>
        )}
      </div>
    </div>
  )
}

/** /listings/new: pick what you're posting */
export function NewListingPickerPage() {
  const [params] = useSearchParams()
  const user = useUser()
  if (!user) return <SignInFirst />
  const qs = params.toString()
  return (
    <div className="gutter mx-auto flex max-w-reading flex-col gap-lg py-xxl sm:py-section">
      <header className="flex flex-col gap-xs">
        <h1 className="text-display-md">What are you posting?</h1>
        <p className="text-ink-secondary">
          Each kind asks for what buyers and renters need to know. Properties with documents behind them get a higher credibility score.
        </p>
      </header>
      <ul className="grid gap-sm sm:grid-cols-2">
        {CATEGORIES.map((c) => (
          <li key={c.key} className="flex">
            <Link
              to={`/listings/new/${c.slug}${qs ? `?${qs}` : ''}`}
              className="press flex w-full items-center gap-md rounded-lg border border-hairline bg-surface p-md transition-colors hover:bg-surface-raised"
            >
              <span aria-hidden className="flex size-12 shrink-0 items-center justify-center rounded-pill bg-surface-raised text-ink">
                <c.icon size={22} strokeWidth={1.75} />
              </span>
              <span className="flex min-w-0 flex-1 flex-col">
                <span className="font-semibold">{c.label}</span>
                <span className="text-caption text-ink-secondary">{c.blurb}</span>
              </span>
              <ChevronRight size={18} className="shrink-0 text-ink-secondary" aria-hidden />
            </Link>
          </li>
        ))}
      </ul>
    </div>
  )
}

/** /listings/new/:slug: the form for one kind of property */
export function NewListingPage() {
  const { slug = '' } = useParams()
  const user = useUser()
  const schema = useListingSchema()
  const category = categoryBySlug(slug)
  if (!user) return <SignInFirst />
  if (!category) {
    return (
      <EmptyState
        as="h1"
        icon={FileCheck2}
        title="We don't list this kind of property"
        body="Pick one of the kinds we support."
        action={<ButtonLink to="/listings/new">See the kinds</ButtonLink>}
      />
    )
  }
  if (!schema) {
    return (
      <div aria-busy className="gutter mx-auto flex max-w-form flex-col gap-md py-xxl">
        <Skeleton className="h-10 w-2/3" />
        <Skeleton className="h-96 w-full rounded-lg" />
      </div>
    )
  }
  return <ListingForm key={category.key} category={category} schema={schema} />
}

function DetailInput({
  field,
  value,
  error,
  onChange,
}: {
  field: FieldSpec
  value: string | boolean | undefined
  error?: string
  onChange: (v: string | boolean | undefined) => void
}) {
  const id = `f-${field.key}`
  const label = `${field.label}${field.unit ? ` (${field.unit})` : ''}${field.required ? '' : ' (optional)'}`
  if (field.type === 'bool') {
    return (
      <fieldset className="flex flex-col gap-xs">
        <legend className="pb-xs font-semibold">{label}</legend>
        <div className="flex gap-xs">
          {[
            ['Yes', true],
            ['No', false],
          ].map(([text, v]) => (
            <label
              key={String(v)}
              className={`press inline-flex min-h-tap cursor-pointer items-center rounded-pill bg-surface px-md text-ink has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-focus ${value === v ? 'border-2 border-focus font-semibold' : 'border border-hairline'}`}
            >
              <input type="radio" name={id} checked={value === v} onChange={() => onChange(v as boolean)} className="sr-only" />
              {text as string}
            </label>
          ))}
        </div>
      </fieldset>
    )
  }
  return (
    <div className="flex flex-col gap-xs">
      <label htmlFor={id} className="font-semibold">
        {label}
      </label>
      {field.hint && <p className="text-caption text-ink-secondary">{field.hint}</p>}
      {field.type === 'select' ? (
        <select id={id} value={(value as string) ?? ''} onChange={(e) => onChange(e.target.value || undefined)} aria-invalid={!!error} className={control}>
          <option value="">{field.required ? 'Choose one' : 'Not sure or not applicable'}</option>
          {field.options?.map((o) => (
            <option key={o} value={o}>
              {o}
            </option>
          ))}
        </select>
      ) : (
        <input
          id={id}
          type={field.type === 'date' ? 'date' : 'text'}
          inputMode={field.type === 'number' ? 'decimal' : undefined}
          value={(value as string) ?? ''}
          onChange={(e) => onChange(e.target.value)}
          aria-invalid={!!error}
          className={control}
        />
      )}
      {error && <p className="text-caption text-critical">{error}</p>}
    </div>
  )
}

function ListingForm({ category, schema }: { category: CategorySpec; schema: ListingSchema }) {
  const navigate = useNavigate()
  const [params] = useSearchParams()
  const near = readNear(params)
  const spec = schema.categories[category.key]
  const fields = spec.fields
  const [title, setTitle] = useState('')
  const [price, setPrice] = useState('')
  const [details, setDetails] = useState<Record<string, string | boolean | undefined>>({})
  const [description, setDescription] = useState('')
  const [pin, setPin] = useState<{ lat: number; lon: number } | null>(null)
  const [place, setPlace] = useState('')
  const [area, setArea] = useState<{
    town: string | null
    province: string | null
  }>({ town: null, province: null })
  const [naming, setNaming] = useState(false)
  const [seller, setSeller] = useState<SellerType>(category.key === 'foreclosure' ? 'bank' : 'owner')
  const [license, setLicense] = useState('')
  const [contactName, setContactName] = useState('')
  const [phone, setPhone] = useState('')
  const [authorized, setAuthorized] = useState(false)
  // Business accounts you may post for. Guests can't post.
  const postable = (useMyOrgs().orgs ?? []).filter((o) => o.role !== 'guest')
  const [postAs, setPostAs] = useState('')
  const postOrg = postable.find((o) => o.id === postAs) ?? null
  const [staged, setStaged] = useState<Partial<Record<DocumentType, File>>>({})
  // Sale listings: the seller confirmed they have no title or proof of rights to show
  const [noTitle, setNoTitle] = useState(false)
  const [photos, setPhotos] = useState<{ key: number; file: File; alt: string; preview: string }[]>([])
  const [uploadFraction, setUploadFraction] = useState<number | null>(null)
  const [errors, setErrors] = useState<Record<string, string | undefined>>({})
  const [failure, setFailure] = useState<string | null>(null)
  const [progress, setProgress] = useState<string | null>(null)
  const nameAbort = useRef<AbortController | null>(null)
  const fileInputs = useRef<Partial<Record<DocumentType, HTMLInputElement | null>>>({})
  const photoInput = useRef<HTMLInputElement>(null)
  const replaceInput = useRef<HTMLInputElement>(null)
  // Which photo the replace picker is for
  const replacing = useRef<number | null>(null)
  const photoKey = useRef(0)
  const hasTitleDoc = !!(staged.title || staged.rights)
  // Four short steps instead of one long page. Every step stays mounted (hidden),
  // so typed values and chosen files survive moving back and forth.
  const steps = ['The property', 'Where it is', spec.rent ? 'Documents and photos' : 'Title, documents, and photos', spec.rent ? 'Who’s renting it out' : 'Who’s selling']
  // For the buttons: "Continue to the location", "Back to the property"
  const stepNouns = ['the property', 'the location', spec.rent ? 'documents and photos' : 'the title and photos', spec.rent ? 'the owner’s details' : 'the seller’s details']
  const [step, setStep] = useState(0)
  const stepLabel = useRef<HTMLParagraphElement>(null)
  // Posted, but some files didn't upload: the form stays, with those files ready to try again
  const [posted, setPosted] = useState<{ id: string; docs: DocumentType[]; photoKeys: number[] } | null>(null)

  async function onPin(lat: number, lon: number) {
    setPin({ lat, lon })
    setErrors((e) => ({ ...e, pin: undefined }))
    nameAbort.current?.abort()
    const controller = new AbortController()
    nameAbort.current = controller
    setNaming(true)
    try {
      const found = await listingsApi.reverse(lat, lon, controller.signal)
      setPlace(placeLabel(found))
      setArea({
        town: found.locality ?? null,
        province: found.province ?? null,
      })
      setErrors((e) => ({ ...e, place: undefined }))
    } catch {
      // The pin still counts; the seller types the place instead
    } finally {
      if (nameAbort.current === controller) setNaming(false)
    }
  }

  /** Sets a field and clears its error, so a fixed field stops showing one */
  function edit(key: string, set: (v: string) => void, v: string) {
    set(v)
    if (errors[key]) setErrors((e) => ({ ...e, [key]: undefined }))
  }

  function setDetail(key: string, v: string | boolean | undefined) {
    setDetails((d) => ({ ...d, [key]: v }))
    if (errors[key]) setErrors((e) => ({ ...e, [key]: undefined }))
  }

  function stage(type: DocumentType, file: File | undefined) {
    if (file && file.size > schema.max_document_mb * 1024 * 1024) {
      setErrors((e) => ({
        ...e,
        [`doc-${type}`]: `This file is ${formatMb(file.size)}. Files can be up to ${schema.max_document_mb} MB.`,
      }))
      return
    }
    setErrors((e) => ({ ...e, [`doc-${type}`]: undefined, ...(type === 'title' || type === 'rights' ? { title_doc: undefined } : {}) }))
    setStaged((s) => ({ ...s, [type]: file }))
  }

  function addPhotos(files: FileList | null) {
    if (!files) return
    const room = schema.max_photos - photos.length
    const next = [...files].slice(0, room)
    const tooBig = next.filter((f) => f.size > schema.max_photo_mb * 1024 * 1024)
    setErrors((e) => ({
      ...e,
      photos:
        tooBig.length > 0
          ? `${tooBig.map((f) => f.name).join(', ')} ${tooBig.length === 1 ? 'is' : 'are'} over ${schema.max_photo_mb} MB.`
          : files.length > room
            ? `A listing can have up to ${schema.max_photos} photos.`
            : undefined,
    }))
    setPhotos((ps) => [...ps, ...next.filter((f) => !tooBig.includes(f)).map((file) => ({ key: photoKey.current++, file, alt: '', preview: URL.createObjectURL(file) }))])
  }

  /** Swaps one photo's file, keeping its place in the order and its description */
  function replacePhoto(file: File | undefined) {
    const key = replacing.current
    replacing.current = null
    if (!file || key === null) return
    if (file.size > schema.max_photo_mb * 1024 * 1024) {
      setErrors((e) => ({ ...e, [`photo-${key}`]: `${file.name} is over ${schema.max_photo_mb} MB. Choose a smaller photo.` }))
      return
    }
    setErrors((e) => ({ ...e, [`photo-${key}`]: undefined }))
    setPhotos((ps) =>
      ps.map((x) => {
        if (x.key !== key) return x
        URL.revokeObjectURL(x.preview)
        return { ...x, file, preview: URL.createObjectURL(file) }
      }),
    )
  }

  /** Field values as the API wants them, plus any errors */
  function collect(): {
    values: Record<string, DetailValue>
    lot: number | null
    floor: number | null
    errs: Record<string, string>
  } {
    const values: Record<string, DetailValue> = {}
    const errs: Record<string, string> = {}
    let lot: number | null = null
    let floor: number | null = null
    for (const f of fields) {
      const raw = details[f.key]
      if (raw === undefined || raw === '') {
        if (f.required) errs[f.key] = `Enter the ${f.label.toLowerCase()}.`
        continue
      }
      if (f.type === 'number') {
        const n = num(String(raw))
        if (n === null || !Number.isFinite(n)) errs[f.key] = `${f.label} must be a number.`
        else if ((f.min !== undefined && n < f.min) || (f.max !== undefined && n > f.max))
          errs[f.key] = `Enter a number from ${f.min ?? 0} to ${f.max ?? 'any'}.`
        else if (f.key === 'lot_sqm') lot = n
        else if (f.key === 'floor_sqm') floor = n
        else values[f.key] = n
      } else {
        values[f.key] = raw
      }
    }
    return { values, lot, floor, errs }
  }

  /** Which step a field's error belongs to */
  function stepOf(key: string): number {
    if (key === 'title' || key === 'price' || fields.some((f) => f.key === key)) return 0
    if (key === 'pin' || key === 'place') return 1
    if (key === 'title_doc' || key.startsWith('doc-') || key.startsWith('photo')) return 2
    return 3
  }

  /** Every error in the form, and the listing to send when there are none */
  function check(): { errs: Record<string, string>; input: ListingInput | null } {
    const { values, lot, floor, errs } = collect()
    if (title.trim().length < 5) errs.title = 'Enter a title of at least 5 characters.'
    const p = num(price)
    if (p === null || !Number.isFinite(p) || p <= 0) errs.price = spec.rent ? 'Enter the monthly rent in pesos.' : 'Enter the asking price in pesos.'
    if (!pin) errs.pin = 'Put the pin on the property.'
    if (place.trim().length < 2) errs.place = 'Enter the barangay and town.'
    if (seller === 'broker' && !/^\d{4,10}$/.test(license.trim())) errs.prc_license = 'Enter your PRC license number, digits only.'
    if (contactName.trim().length < 2) errs.contact_name = 'Enter the name people should ask for.'
    if (!/^[0-9+()\-\s]{7,20}$/.test(phone.trim())) errs.contact_phone = 'Enter a phone number, such as 0917 123 4567.'
    if (!authorized) errs.authorized = `Confirm that you may ${spec.rent ? 'rent out' : 'sell'} this property.`
    if (!spec.rent && !hasTitleDoc && !noTitle)
      errs.title_doc = 'Add the land title or proof of rights, or tick the box below if you have none to show.'
    photos.forEach((ph) => {
      if (ph.alt.trim().length < 3) errs[`photo-${ph.key}`] = 'Describe this photo in a few words.'
    })
    if (Object.keys(errs).length > 0 || !pin || p === null) return { errs, input: null }
    return {
      errs,
      input: {
        category: category.key,
        title: title.trim(),
        description: description.trim(),
        price: Math.round(p),
        lot_sqm: lot,
        floor_sqm: floor,
        lat: pin.lat,
        lon: pin.lon,
        place: place.trim(),
        town: area.town,
        province: area.province,
        seller_type: seller,
        prc_license: seller === 'broker' ? license.trim() : null,
        contact_name: contactName.trim(),
        contact_phone: phone.trim(),
        details: values,
        authorized,
        title_status: spec.rent ? null : hasTitleDoc ? 'attached' : 'none',
        org_id: postOrg?.id ?? null,
      },
    }
  }

  /** Shows a step and moves focus to its label, so screen readers hear where they are */
  function goTo(n: number, focusInvalid = false) {
    setStep(n)
    // Two frames: one to show the step, one for its fields to be focusable
    requestAnimationFrame(() =>
      requestAnimationFrame(() => {
        const invalid = focusInvalid ? document.querySelector<HTMLElement>('[data-step]:not([hidden]) [aria-invalid="true"]') : null
        if (invalid) invalid.focus()
        else {
          window.scrollTo({ top: 0 })
          stepLabel.current?.focus()
        }
      }),
    )
  }

  /** Checks only this step's fields, then moves on */
  function onContinue() {
    const mine = Object.fromEntries(Object.entries(check().errs).filter(([k]) => stepOf(k) === step))
    setErrors(mine)
    if (Object.keys(mine).length > 0) goTo(step, true)
    else goTo(step + 1)
  }

  /** Uploads the files, one at a time, with one bar for all of them. Returns the ones that failed. */
  async function upload(listingId: string, docs: DocumentType[], photoKeys: number[]) {
    const total = docs.length + photoKeys.length
    let done = 0
    const failed: { docs: DocumentType[]; photoKeys: number[] } = { docs: [], photoKeys: [] }
    const track = (f: number) => setUploadFraction((done + f) / total)
    for (const t of docs) {
      setProgress(`Uploading file ${done + 1} of ${total}, ${schema.documents[t].label.toLowerCase()}`)
      track(0)
      try {
        await listingsApi.uploadDocument(listingId, t, staged[t]!, track)
      } catch {
        failed.docs.push(t)
      }
      done += 1
    }
    for (const key of photoKeys) {
      const ph = photos.find((x) => x.key === key)
      if (!ph) continue
      setProgress(`Uploading file ${done + 1} of ${total}, a photo`)
      track(0)
      try {
        await listingsApi.uploadPhoto(listingId, ph.file, ph.alt.trim(), track)
      } catch {
        failed.photoKeys.push(key)
      }
      done += 1
    }
    setProgress(null)
    setUploadFraction(null)
    return failed
  }

  /** Opens the listing, or stays here to retry when files didn't upload */
  function finish(id: string, failed: { docs: DocumentType[]; photoKeys: number[] }) {
    if (failed.docs.length === 0 && failed.photoKeys.length === 0) {
      navigate(`/listing/${id}`, { replace: true, state: { posted: true, uploadFailed: 0, photosFailed: 0 } })
      return
    }
    setPosted({ id, ...failed })
    requestAnimationFrame(() => {
      window.scrollTo({ top: 0 })
      stepLabel.current?.focus()
    })
  }

  async function onSubmit(ev: FormEvent) {
    ev.preventDefault()
    // Enter in a field moves on a step, like Continue
    if (step < steps.length - 1) {
      onContinue()
      return
    }
    const { errs, input } = check()
    setErrors(errs)
    if (!input) {
      goTo(Math.min(...Object.keys(errs).map(stepOf)), true)
      return
    }
    setFailure(null)
    setProgress('Posting your listing')
    try {
      const listing = await listingsApi.create(input)
      const failed = await upload(
        listing.id,
        DOC_ORDER.filter((t) => staged[t]),
        photos.map((ph) => ph.key),
      )
      finish(listing.id, failed)
    } catch (err) {
      setFailure(err instanceof ApiError && err.kind === 'invalid' && err.detail ? err.detail : requestErrorCopy(err).body)
      setProgress(null)
      setUploadFraction(null)
    }
  }

  async function retryUploads() {
    if (!posted) return
    finish(posted.id, await upload(posted.id, posted.docs, posted.photoKeys))
  }

  const busy = progress !== null
  const qs = params.toString()
  const fieldError = (k: string) => errors[k]

  return (
    <form onSubmit={onSubmit} noValidate className="gutter mx-auto flex max-w-form flex-col gap-lg py-xxl sm:py-section">
      <header className="flex flex-col gap-xs">
        {/* Hidden once posted: leaving would drop the files waiting to upload */}
        {!posted && (
          <Link to={`/listings/new${qs ? `?${qs}` : ''}`} className="press -ml-xs inline-flex min-h-tap items-center gap-xxs self-start px-xs text-accent">
            <ChevronLeft size={20} aria-hidden />
            Change what you’re posting
          </Link>
        )}
        <p className="inline-flex items-center gap-xs text-caption text-ink-secondary">
          <category.icon size={16} aria-hidden />
          {category.label}
        </p>
        <h1 className="text-display-md">Post {category.one}</h1>
      </header>

      <div className="flex flex-col gap-xs">
        <p ref={stepLabel} tabIndex={-1} aria-live="polite" className="font-semibold outline-none">
          {posted ? 'Your listing is live' : `Step ${step + 1} of ${steps.length}: ${steps[step]}`}
        </p>
        <ol aria-hidden className="grid grid-cols-4 gap-xxs">
          {steps.map((label, i) => (
            <li key={label} className={`h-1 rounded-pill ${posted || i <= step ? 'bg-accent-fill' : 'bg-surface-raised'}`} />
          ))}
        </ol>
      </div>

      {posted && (
        <div className="flex flex-col gap-md">
          <Banner tone="caution" title="Some files didn’t upload">
            {[
              posted.docs.length > 0 && `${posted.docs.length} ${posted.docs.length === 1 ? 'document' : 'documents'}`,
              posted.photoKeys.length > 0 && `${posted.photoKeys.length} ${posted.photoKeys.length === 1 ? 'photo' : 'photos'}`,
            ]
              .filter(Boolean)
              .join(' and ')}{' '}
            didn’t upload. Your listing is posted, and the files are still here, so you can try again now.
          </Banner>
          <div className="flex flex-col items-stretch gap-xs sm:flex-row sm:items-center">
            <Button onClick={retryUploads} disabled={busy} icon={busy ? <LoaderCircle size={18} className="animate-spin" aria-hidden /> : <RotateCw size={18} aria-hidden />}>
              {busy ? 'Uploading' : 'Try the uploads again'}
            </Button>
            <ButtonLink
              to={`/listing/${posted.id}`}
              replace
              state={{ posted: true, uploadFailed: posted.docs.length, photosFailed: posted.photoKeys.length }}
              variant="secondary"
            >
              Open the listing without them
            </ButtonLink>
          </div>
        </div>
      )}

      <div data-step hidden={!!posted || step !== 0} className="flex flex-col gap-lg">
        <Section title="The property">
          <TextField
            label="Title"
            hint="What a buyer should know first, such as “1-hectare coconut farm by the national highway”."
            value={title}
            maxLength={120}
            onChange={(e) => edit('title', setTitle, e.target.value)}
            error={fieldError('title')}
          />
          <TextField
            label={spec.rent ? 'Monthly rent (₱)' : 'Asking price (₱)'}
            hint={spec.rent ? undefined : 'The full price. It’s shown publicly, and every change to it stays on the listing’s record.'}
            inputMode="numeric"
            placeholder={spec.rent ? '15,000' : '2,500,000'}
            value={price}
            onChange={(e) => edit('price', setPrice, e.target.value)}
            error={fieldError('price')}
          />
          <div className="grid gap-md sm:grid-cols-2">
            {fields.map((f) => (
              <div key={f.key} className={f.type === 'bool' || f.hint ? 'sm:col-span-2' : ''}>
                <DetailInput field={f} value={details[f.key]} error={fieldError(f.key)} onChange={(v) => setDetail(f.key, v)} />
              </div>
            ))}
          </div>
          <TextArea
            label="Description (optional)"
            hint="Anything the fields above don’t cover: what’s included, nearby landmarks, or the history of the property."
            value={description}
            maxLength={4000}
            onChange={(e) => setDescription(e.target.value)}
          />
        </Section>

      </div>

      <div data-step hidden={!!posted || step !== 1}>
        <Section title="Where it is" hint="Tap the map where the property is. Drag the pin to move it.">
          {/* Only drawn on its own step: Leaflet can't size a map inside a hidden element */}
          {step === 1 && (
            <PinMapView point={pin} center={near ?? undefined} onPick={(lat, lon) => void onPin(lat, lon)} className="h-80 rounded-lg border border-hairline" />
          )}
          {errors.pin && (
            <p role="alert" className="text-caption text-critical">
              {errors.pin}
            </p>
          )}
          {pin && (
            <p className="inline-flex items-center gap-xxs text-caption tabular-nums text-ink-secondary">
              {naming ? <LoaderCircle size={14} className="animate-spin" aria-hidden /> : <MapPin size={14} aria-hidden />}
              {naming ? 'Finding the barangay and town' : `Pinned at ${pin.lat.toFixed(5)}, ${pin.lon.toFixed(5)}`}
            </p>
          )}
          <TextField
            label="Barangay and town"
            hint="Filled in from the pin. Add a street or landmark if it helps."
            value={place}
            maxLength={200}
            onChange={(e) => edit('place', setPlace, e.target.value)}
            error={fieldError('place')}
          />
        </Section>
      </div>

      <div data-step hidden={!!posted || step !== 2} className="flex flex-col gap-lg">
        <Section
          title={spec.rent ? 'Documents (optional)' : 'Land title and documents'}
          hint={
            <>
              {!spec.rent && (
                <span className="block pb-xs font-semibold text-ink">
                  Buyers see whether your listing shows a land title before they see anything else. Start with the title.
                </span>
              )}
              Documents raise the listing’s credibility score, and a SmartLand reviewer checks each one with the office that issued it. Checked documents count
              the most.{' '}
              <span className="inline-flex items-center gap-xxs font-semibold text-ink">
                <Lock size={12} aria-hidden />
                Only you and our reviewers can open the files.
              </span>{' '}
              Buyers see which documents you added, whether we checked them, and each file’s fingerprint.
            </>
          }
        >
          <ul className="flex flex-col">
            {DOC_ORDER.map((t) => {
              const d = schema.documents[t]
              const pts = schema.scoring[t]
              const file = staged[t]
              return (
                <li key={t} className="flex flex-col gap-xs border-b border-hairline py-sm first:pt-0 last:border-b-0 last:pb-0">
                  <div className="flex items-start justify-between gap-sm">
                    <span className="flex min-w-0 flex-col">
                      <span className="font-semibold">{d.label}</span>
                      <span className="text-caption text-ink-secondary">{d.hint}</span>
                      {pts && (
                        <span className="text-caption tabular-nums text-ink-secondary">
                          +{pts.uploaded} points now, {pts.verified} once checked
                        </span>
                      )}
                    </span>
                    <input
                      ref={(el) => {
                        fileInputs.current[t] = el
                      }}
                      type="file"
                      accept={schema.document_types.join(',')}
                      onChange={(e) => {
                        stage(t, e.target.files?.[0])
                        e.target.value = ''
                      }}
                      className="sr-only"
                      tabIndex={-1}
                      aria-label={`Choose a file for ${d.label}`}
                    />
                    {!file && (
                      <Button variant="secondary" className="shrink-0" onClick={() => fileInputs.current[t]?.click()} icon={<FileUp size={18} aria-hidden />}>
                        Add
                      </Button>
                    )}
                  </div>
                  {file && (
                    <p className="flex items-center justify-between gap-sm rounded-md bg-surface-raised px-sm text-caption">
                      <span className="inline-flex min-w-0 items-center gap-xxs">
                        <FileCheck2 size={16} className="shrink-0 text-positive" aria-hidden />
                        <span className="truncate">{file.name}</span>
                        <span className="shrink-0 tabular-nums text-ink-secondary">· {formatMb(file.size)}</span>
                      </span>
                      <button
                        type="button"
                        onClick={() => stage(t, undefined)}
                        className="press inline-flex size-tap shrink-0 items-center justify-center text-ink-secondary"
                        aria-label={`Remove ${file.name}`}
                      >
                        <X size={18} aria-hidden />
                      </button>
                    </p>
                  )}
                  {errors[`doc-${t}`] && <p className="text-caption text-critical">{errors[`doc-${t}`]}</p>}
                </li>
              )
            })}
          </ul>
          <p className="text-caption text-ink-secondary">
            PDF, JPG, PNG, or WebP, up to {schema.max_document_mb} MB each. Upload clear photos or scans of the whole page. You can add documents later too.
          </p>
          {!spec.rent && !hasTitleDoc && (
            <div className="flex flex-col gap-xs border-t border-hairline pt-md">
              {errors.title_doc && (
                <p role="alert" className="text-caption text-critical">
                  {errors.title_doc}
                </p>
              )}
              <label className="flex cursor-pointer items-start gap-sm">
                <input
                  type="checkbox"
                  checked={noTitle}
                  onChange={(e) => {
                    setNoTitle(e.target.checked)
                    setErrors((x) => ({ ...x, title_doc: undefined }))
                  }}
                  aria-invalid={!!errors.title_doc}
                  className="mt-1 size-5 shrink-0 accent-accent-fill"
                />
                <span className="flex flex-col">
                  <span>I don’t have a land title or proof of rights to show</span>
                  <span className="text-caption text-ink-secondary">
                    Your listing will say “No title shown” where buyers see it first. Many buyers skip those listings. You can add the title later.
                  </span>
                </span>
              </label>
            </div>
          )}
        </Section>

        <Section
          title="Photos (optional)"
          hint="Anyone can see these. Show the land, the road in front, and any buildings. Don’t upload the title here: add it under Documents, where it stays private."
        >
          {photos.length > 0 && (
            <ul className="flex flex-col gap-sm">
              {photos.map((ph, i) => (
                <li key={ph.key} className="flex gap-sm">
                  <img src={ph.preview} alt="" className="size-20 shrink-0 rounded-sm border border-hairline object-cover" />
                  <div className="flex min-w-0 flex-1 flex-col gap-xxs">
                    <label htmlFor={`photo-${ph.key}`} className="text-caption font-semibold">
                      {i === 0 ? 'Cover photo. ' : ''}Describe it for people who can’t see it
                    </label>
                    <input
                      id={`photo-${ph.key}`}
                      value={ph.alt}
                      maxLength={200}
                      placeholder="Front of the lot from the road"
                      onChange={(e) => {
                        const alt = e.target.value
                        setPhotos((ps) => ps.map((x) => (x.key === ph.key ? { ...x, alt } : x)))
                        setErrors((x) => ({ ...x, [`photo-${ph.key}`]: undefined }))
                      }}
                      aria-invalid={!!errors[`photo-${ph.key}`]}
                      className={control}
                    />
                    {errors[`photo-${ph.key}`] && <p className="text-caption text-critical">{errors[`photo-${ph.key}`]}</p>}
                    <button
                      type="button"
                      onClick={() => {
                        replacing.current = ph.key
                        replaceInput.current?.click()
                      }}
                      className="press inline-flex min-h-tap items-center gap-xxs self-start text-caption text-accent"
                    >
                      <RefreshCw size={14} aria-hidden />
                      Replace photo<span className="sr-only"> {i + 1}</span>
                    </button>
                  </div>
                  <button
                    type="button"
                    onClick={() => {
                      URL.revokeObjectURL(ph.preview)
                      setPhotos((ps) => ps.filter((x) => x.key !== ph.key))
                    }}
                    className="press inline-flex size-tap shrink-0 items-center justify-center text-ink-secondary"
                    aria-label={`Remove ${ph.file.name}`}
                  >
                    <X size={18} aria-hidden />
                  </button>
                </li>
              ))}
            </ul>
          )}
          <input
            ref={photoInput}
            type="file"
            multiple
            accept={schema.photo_types.join(',')}
            onChange={(e) => {
              addPhotos(e.target.files)
              e.target.value = ''
            }}
            className="sr-only"
            tabIndex={-1}
            aria-label="Choose photos"
          />
          <input
            ref={replaceInput}
            type="file"
            accept={schema.photo_types.join(',')}
            onChange={(e) => {
              replacePhoto(e.target.files?.[0])
              e.target.value = ''
            }}
            className="sr-only"
            tabIndex={-1}
            aria-label="Choose a replacement photo"
          />
          <Button
            variant="secondary"
            className="self-start"
            disabled={photos.length >= schema.max_photos}
            onClick={() => photoInput.current?.click()}
            icon={<ImagePlus size={18} aria-hidden />}
          >
            Add photos
          </Button>
          {errors.photos && <p className="text-caption text-critical">{errors.photos}</p>}
          <p className="text-caption text-ink-secondary">
            JPG, PNG, or WebP, up to {schema.max_photo_mb} MB each, {schema.max_photos} at most. The first one is the cover.
          </p>
        </Section>

      </div>

      <div data-step hidden={!!posted || step !== 3}>
        <Section title={spec.rent ? 'Who’s renting it out' : 'Who’s selling'}>
          {postable.length > 0 && (
            <fieldset className="flex flex-col gap-xs">
              <legend className="pb-xs font-semibold">Post as</legend>
              <div className="flex flex-wrap gap-xs">
                {[{ id: '', name: 'Yourself' }, ...postable].map((o) => (
                  <label
                    key={o.id || 'me'}
                    className={`press inline-flex min-h-tap cursor-pointer items-center rounded-pill bg-surface px-md text-ink has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-focus ${postAs === o.id ? 'border-2 border-focus font-semibold' : 'border border-hairline'}`}
                  >
                    <input
                      type="radio"
                      name="post-as"
                      value={o.id}
                      checked={postAs === o.id}
                      onChange={() => {
                        setPostAs(o.id)
                        if (o.id) pickOrg(o.id)
                      }}
                      className="sr-only"
                    />
                    {o.name}
                  </label>
                ))}
              </div>
              <p className="text-caption text-ink-secondary">
                {postOrg
                  ? `Buyers see ${postOrg.name}${postOrg.prc_license ? ` and PRC license ${postOrg.prc_license}` : ''} on the listing. ${postOrg.name}’s owner and admins can change it too.`
                  : 'Only you can change this listing.'}
              </p>
            </fieldset>
          )}
          <fieldset className="flex flex-col gap-xs">
            <legend className="pb-xs font-semibold">You are the</legend>
            <div className="flex flex-wrap gap-xs">
              {(Object.keys(SELLER_LABEL) as SellerType[]).map((s) => (
                <label
                  key={s}
                  className={`press inline-flex min-h-tap cursor-pointer items-center rounded-pill bg-surface px-md text-ink has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-focus ${seller === s ? 'border-2 border-focus font-semibold' : 'border border-hairline'}`}
                >
                  <input type="radio" name="seller" value={s} checked={seller === s} onChange={() => setSeller(s)} className="sr-only" />
                  {SELLER_LABEL[s]}
                </label>
              ))}
            </div>
          </fieldset>
          {seller === 'broker' && (
            <TextField
              label="PRC license number"
              hint="Buyers can look it up on the PRC website. Only licensed brokers may sell for someone else."
              inputMode="numeric"
              value={license}
              onChange={(e) => edit('prc_license', setLicense, e.target.value)}
              error={fieldError('prc_license')}
            />
          )}
          <TextField
            label="Contact name"
            autoComplete="name"
            value={contactName}
            maxLength={80}
            onChange={(e) => edit('contact_name', setContactName, e.target.value)}
            error={fieldError('contact_name')}
          />
          <TextField
            label="Phone number"
            hint="Signed-in buyers see it when they choose Show phone number. It isn’t in search results or on the open page."
            type="tel"
            autoComplete="tel"
            value={phone}
            onChange={(e) => edit('contact_phone', setPhone, e.target.value)}
            error={fieldError('contact_phone')}
          />
          <label className="flex cursor-pointer items-start gap-sm">
            <input
              type="checkbox"
              checked={authorized}
              onChange={(e) => {
                setAuthorized(e.target.checked)
                setErrors((x) => ({ ...x, authorized: undefined }))
              }}
              aria-invalid={!!errors.authorized}
              className="mt-1 size-5 shrink-0 accent-accent-fill"
            />
            <span className="flex flex-col">
              <span>
                I own this property, or I’m authorized by the owner to {spec.rent ? 'rent it out' : 'sell it'}. The documents I add are real and unaltered.
              </span>
              {errors.authorized && <span className="text-caption text-critical">{errors.authorized}</span>}
            </span>
          </label>
        </Section>

      </div>

      {failure && (
        <Banner tone="critical" title="We couldn't post your listing">
          {failure} Everything you entered is still here.
        </Banner>
      )}

      {progress && (
        <div className="flex flex-col gap-xxs">
          <p role="status" className="text-caption text-ink-secondary">
            {progress}.
          </p>
          {uploadFraction !== null && <UploadBar fraction={uploadFraction} label={progress} />}
        </div>
      )}

      {!posted && (
        <div className="flex flex-col-reverse items-stretch gap-xs sm:flex-row sm:items-center sm:justify-between">
          {step > 0 ? (
            <Button variant="secondary" disabled={busy} onClick={() => goTo(step - 1)} icon={<ChevronLeft size={18} aria-hidden />}>
              Back to {stepNouns[step - 1]}
            </Button>
          ) : (
            <span />
          )}
          {step < steps.length - 1 ? (
            <Button type="submit" iconAfter={<ChevronRight size={18} aria-hidden />}>
              Continue to {stepNouns[step + 1]}
            </Button>
          ) : (
            <Button type="submit" size="large" disabled={busy} icon={busy ? <LoaderCircle size={20} className="animate-spin" aria-hidden /> : undefined}>
              {busy ? 'Posting' : 'Post listing'}
            </Button>
          )}
        </div>
      )}
    </form>
  )
}
