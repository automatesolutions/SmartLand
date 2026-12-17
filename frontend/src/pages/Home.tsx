import { useRef, useState, type FormEvent } from 'react'
import { useNavigate } from 'react-router-dom'
import { ArrowRight, Search } from 'lucide-react'
import { Button, ButtonLink } from '../components/Button'
import { TextField } from '../components/Fields'
import { EXAMPLE_REPORT } from '../lib/exampleReport'
import { formatPeso, parseGrade } from '../lib/format'
import { useReveal } from '../lib/motion'

// The same report /example shows in full, so the numbers here always match it
const EXAMPLE = [
  {
    value: formatPeso(EXAMPLE_REPORT.result.predicted_price_sqm),
    title: 'Price per sqm',
    body: 'An estimate in pesos, plus the total for your lot size.',
  },
  {
    value: String(EXAMPLE_REPORT.result.growth_score),
    title: 'Growth score',
    body: 'From 0 to 100. How strongly local conditions point to rising prices.',
  },
  {
    value: parseGrade(EXAMPLE_REPORT.result.category).grade,
    title: 'Investment grade',
    body: 'A+ to C-, with the reasons behind it and the risks to check.',
  },
]

const STEPS = [
  { n: '01', title: 'Enter the location', body: 'Any city, town, or barangay in the Philippines.' },
  { n: '02', title: 'Check the details', body: 'We fill in roads, flood risk, and distances from map data. Change anything you know better.' },
  { n: '03', title: 'Read the report', body: 'See the price, nearby reference prices, and the grade. Save, share, or download it.' },
]

/** The first task on the first screen: type a place and go straight to the check */
function HeroSearch() {
  const navigate = useNavigate()
  const [query, setQuery] = useState('')
  function onSubmit(ev: FormEvent) {
    ev.preventDefault()
    const q = query.trim()
    // Nothing typed: open the map, where you can pin the lot instead
    navigate(q ? `/check?${new URLSearchParams({ q })}` : '/check')
  }
  return (
    <form role="search" onSubmit={onSubmit} className="flex w-full max-w-form flex-col gap-sm pt-xs text-left">
      <TextField
        label="Where is the land?"
        hint="A city, town, or barangay. You can pin the exact lot on the next screen."
        search
        type="search"
        placeholder="Sabang, Lipa, Batangas"
        autoComplete="address-level2"
        value={query}
        onChange={(e) => setQuery(e.target.value)}
      />
      <Button type="submit" className="xs:self-start" icon={<Search size={18} aria-hidden />}>
        Check a price
      </Button>
      <ButtonLink to="/listings" variant="plain" className="-ml-xs self-start">
        Or browse listings by town
      </ButtonLink>
    </form>
  )
}

export function HomePage() {
  const pageRef = useRef<HTMLDivElement>(null)
  useReveal(pageRef)

  return (
    <div ref={pageRef}>
      {/* First screen shows at once: no fade, so the headline and field paint first */}
      <section aria-labelledby="home-title" className="pb-xxl pt-xxl sm:pt-section">
        <div className="gutter mx-auto flex max-w-reading flex-col items-center gap-md text-center">
          <h1 id="home-title" className="text-display-md xs:text-display-lg lg:text-hero">
            Know what land is worth before you buy.
          </h1>
          <p className="max-w-prose text-lead-airy text-ink-secondary">
            Check the price, then deal with owners and licensed brokers who show the title.
          </p>
          <HeroSearch />
        </div>
        <div className="gutter mx-auto mt-xxl max-w-reading">
          <img
            src="/img/hero-land.jpg"
            alt="Aerial view of farm lots, houses, and coconut palms on both sides of a provincial road"
            width={1344}
            height={576}
            fetchPriority="high"
            className="block h-auto w-full rounded-lg"
          />
        </div>
      </section>

      <section id="example" aria-labelledby="example-title" className="py-xxl sm:py-section">
        <div className="gutter mx-auto flex max-w-grid flex-col items-center gap-xxl text-center">
          <div data-reveal className="flex max-w-reading flex-col gap-sm">
            <h2 id="example-title" className="text-display-md">
              Example report: Sabang, Lipa, Batangas
            </h2>
            <p className="text-ink-secondary">Every report shows these three numbers for your lot.</p>
          </div>
          <ul className="grid w-full gap-xxl md:grid-cols-3">
            {EXAMPLE.map((item, i) => (
              <li key={item.title} data-reveal data-reveal-delay={i * 0.08} className="flex flex-col gap-xs">
                <p className="text-display-lg tabular-nums">{item.value}</p>
                <h3 className="text-tagline font-semibold">{item.title}</h3>
                <p className="mx-auto max-w-prose text-ink-secondary">{item.body}</p>
              </li>
            ))}
          </ul>
          <ButtonLink to="/example" variant="plain" iconAfter={<ArrowRight size={18} aria-hidden />}>
            See a full example report
          </ButtonLink>
        </div>
      </section>

      <section id="how" aria-labelledby="how-title" className="py-xxl sm:py-section">
        <div className="gutter mx-auto flex max-w-grid flex-col gap-xxl">
          <h2 id="how-title" data-reveal className="text-center text-display-md">
            How it works
          </h2>
          <ol className="grid gap-xxl md:grid-cols-3">
            {STEPS.map((step, i) => (
              <li key={step.n} data-reveal data-reveal-delay={i * 0.08} className="flex flex-col items-center gap-sm text-center">
                <p className="text-caption font-semibold text-ink-secondary">{step.n}</p>
                <h3 className="text-tagline font-semibold">{step.title}</h3>
                <p className="max-w-prose text-ink-secondary">{step.body}</p>
              </li>
            ))}
          </ol>
        </div>
      </section>

      <section id="title-check" aria-labelledby="title-check-title" className="py-xxl sm:py-section">
        <div data-reveal className="gutter mx-auto flex max-w-reading flex-col items-center gap-md text-center">
          <h2 id="title-check-title" className="text-display-md">
            If the seller won’t show the title, you’re probably paying five people who never owned the land.
          </h2>
          <p className="max-w-prose text-ink-secondary">
            On SmartLand, owners post their own land, brokers show their PRC license number, and sellers attach the title so our
            reviewers can check it with the office that issued it.
          </p>
          <ButtonLink to="/listings" variant="plain" iconAfter={<ArrowRight size={18} aria-hidden />}>
            Browse listings by town
          </ButtonLink>
        </div>
      </section>
    </div>
  )
}
