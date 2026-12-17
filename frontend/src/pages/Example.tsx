import { useRef } from 'react'
import { Search } from 'lucide-react'
import { EXAMPLE_REPORT } from '../lib/exampleReport'
import { useReveal } from '../lib/motion'
import { ButtonLink } from '../components/Button'
import { ReportBody, ReportHero } from '../components/ReportBody'

/** A full sample report, linked from Home, so people see what they get before they check */
export function ExamplePage() {
  const pageRef = useRef<HTMLDivElement>(null)
  useReveal(pageRef)

  return (
    <div ref={pageRef}>
      <ReportHero report={EXAMPLE_REPORT} eyebrow="Example report" />
      <div className="border-b border-hairline print:hidden">
        <div className="gutter mx-auto flex max-w-reading flex-col items-start gap-sm py-lg">
          <p className="text-ink-secondary">
            This example is for Sabang, Lipa, Batangas. The numbers aren’t about your land. Check your own lot to get its price.
          </p>
          <ButtonLink to="/check" icon={<Search size={18} aria-hidden />}>
            Check a price
          </ButtonLink>
        </div>
      </div>
      <ReportBody report={EXAMPLE_REPORT} />
    </div>
  )
}
