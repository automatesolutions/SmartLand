import { useEffect, useRef, useState, type KeyboardEvent as ReactKeyboardEvent } from 'react'
import { Link, Outlet, useLocation } from 'react-router-dom'
import { Bookmark, Briefcase, ChevronDown, LandPlot, MessageCircle, Moon, Sun, UserRound } from 'lucide-react'
import { useTheme } from '../lib/theme'
import { useUser } from '../lib/auth'
import { MESSAGES_READ, messagesApi, workspaceApi } from '../lib/api'
import { WORKSPACE_READ, useVisibleInterval } from '../lib/workspace'
import { useMadeReport } from '../lib/reports'
import { ButtonLink, MENU_ITEM } from './Button'
import { InstallAppButton } from './InstallAppButton'
import { GoogleAutoSignIn } from './GoogleSignIn'

// Which nav item a path belongs to. Posting a listing is its own item, so
// /listings/new doesn't also light up Listings.
const NAV_MATCH: Record<string, (path: string) => boolean> = {
  '/listings': (p) => (p === '/listings' || p.startsWith('/listings/') || p.startsWith('/listing/')) && !p.startsWith('/listings/new'),
  '/listings/new': (p) => p.startsWith('/listings/new'),
  '/check': (p) => p.startsWith('/check'),
  '/account': (p) => ['/account', '/reports', '/messages', '/business'].some((s) => p.startsWith(s)),
}

// Three links fit on one line from 360px: 12px text, tighter padding on phones
const navLink = (isActive: boolean) =>
  `press inline-flex min-h-tap items-center whitespace-nowrap px-xxs text-fine-print xs:px-xs sm:px-sm ${
    isActive ? 'font-semibold text-ink' : 'text-ink-secondary hover:text-ink'
  }`

/** Seller replies you haven't read, checked again on each page change */
function useUnreadMessages(pathname: string): number {
  const user = useUser()
  const [state, setState] = useState<{ userId: string; count: number } | null>(null)
  const [readAt, setReadAt] = useState(0)
  // A thread you open marks its replies as read: count again once it has
  useEffect(() => {
    const onRead = () => setReadAt(Date.now())
    window.addEventListener(MESSAGES_READ, onRead)
    return () => window.removeEventListener(MESSAGES_READ, onRead)
  }, [])
  useEffect(() => {
    if (!user) return
    const controller = new AbortController()
    messagesApi
      .unread(controller.signal)
      .then(({ count }) => setState({ userId: user.id, count }))
      .catch(() => {
        // The count is a hint; the Messages page shows the real list
      })
    return () => controller.abort()
  }, [user, pathname, readAt])
  return state && user && state.userId === user.id ? state.count : 0
}

/** New DMs and @mentions in your team chats, checked on each page change and every 30 seconds */
function useTeamUnread(pathname: string): number {
  const user = useUser()
  const [state, setState] = useState<{ userId: string; count: number } | null>(null)
  const [tick, setTick] = useState(0)
  useVisibleInterval(() => setTick((n) => n + 1), 30000, !!user)
  useEffect(() => {
    const onRead = () => setTick((n) => n + 1)
    window.addEventListener(WORKSPACE_READ, onRead)
    return () => window.removeEventListener(WORKSPACE_READ, onRead)
  }, [])
  useEffect(() => {
    if (!user) return
    const controller = new AbortController()
    workspaceApi
      .unread(controller.signal)
      .then(({ count }) => setState({ userId: user.id, count }))
      .catch(() => {
        // The count is a hint; the team chat shows the real list
      })
    return () => controller.abort()
  }, [user, pathname, tick])
  return state && user && state.userId === user.id ? state.count : 0
}

/** Moves focus between the menu's items with the arrow keys, Home, and End */
function onMenuKey(e: ReactKeyboardEvent<HTMLDivElement>) {
  const items = [...e.currentTarget.querySelectorAll<HTMLElement>('[role="menuitem"]')]
  const at = items.indexOf(document.activeElement as HTMLElement)
  const next = { ArrowDown: at + 1, ArrowUp: at - 1, Home: 0, End: items.length - 1 }[e.key]
  if (next === undefined || items.length === 0) return
  e.preventDefault()
  items[(next + items.length) % items.length].focus()
}

/** Account, saved reports, messages, business, install, and dark mode, in one menu */
function AccountMenu({ pathname }: { pathname: string }) {
  const user = useUser()
  const unread = useUnreadMessages(pathname)
  const teamUnread = useTeamUnread(pathname)
  const { choice, cycle } = useTheme()
  // The menu belongs to the page it was opened on, so navigating closes it
  const [openOn, setOpenOn] = useState<string | null>(null)
  const open = openOn === pathname
  const wrap = useRef<HTMLDivElement>(null)
  const button = useRef<HTMLButtonElement>(null)
  const close = (refocus: boolean) => {
    setOpenOn(null)
    if (refocus) button.current?.focus()
  }

  useEffect(() => {
    if (!open) return
    wrap.current?.querySelector<HTMLElement>('[role="menuitem"]')?.focus()
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && close(true)
    const onDown = (e: PointerEvent) => !wrap.current?.contains(e.target as Node) && close(false)
    window.addEventListener('keydown', onKey)
    window.addEventListener('pointerdown', onDown)
    return () => {
      window.removeEventListener('keydown', onKey)
      window.removeEventListener('pointerdown', onDown)
    }
  }, [open])

  const news = unread + teamUnread
  const label = user ? 'Account' : 'Sign in'
  const active = NAV_MATCH['/account'](pathname)
  const ThemeIcon = choice === 'light' ? Moon : Sun

  return (
    <div ref={wrap} className="relative">
      <button
        ref={button}
        type="button"
        onClick={() => setOpenOn(open ? null : pathname)}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls="account-menu"
        aria-label={news ? `${label}, new messages` : label}
        className={`relative ${navLink(active)} min-w-tap justify-center gap-xxs`}
      >
        <UserRound size={18} strokeWidth={1.75} aria-hidden className="sm:hidden" />
        <span className="hidden sm:inline">{label}</span>
        <ChevronDown size={14} strokeWidth={1.75} aria-hidden className="hidden sm:inline" />
        {news > 0 && <span aria-hidden className="absolute right-xxs top-xs size-2 rounded-pill bg-critical" />}
      </button>
      {open && (
        <div
          id="account-menu"
          role="menu"
          aria-label={label}
          onKeyDown={onMenuKey}
          className="absolute right-0 top-full mt-xxs flex w-64 flex-col rounded-lg border border-hairline bg-surface p-xxs text-ink"
        >
          <Link role="menuitem" to="/account" className={MENU_ITEM}>
            <UserRound size={18} strokeWidth={1.75} className="shrink-0 text-ink-secondary" aria-hidden />
            {label}
          </Link>
          <Link role="menuitem" to="/reports" className={MENU_ITEM}>
            <Bookmark size={18} strokeWidth={1.75} className="shrink-0 text-ink-secondary" aria-hidden />
            Saved reports
          </Link>
          {user && (
            <>
              <Link role="menuitem" to="/messages" className={MENU_ITEM}>
                <MessageCircle size={18} strokeWidth={1.75} className="shrink-0 text-ink-secondary" aria-hidden />
                <span className="flex-1">Messages</span>
                {unread > 0 && <span className="text-caption font-semibold tabular-nums text-critical">{unread} new</span>}
              </Link>
              <Link role="menuitem" to="/business" className={MENU_ITEM}>
                <Briefcase size={18} strokeWidth={1.75} className="shrink-0 text-ink-secondary" aria-hidden />
                <span className="flex-1">Business</span>
                {teamUnread > 0 && <span className="text-caption font-semibold tabular-nums text-critical">{teamUnread} new</span>}
              </Link>
            </>
          )}
          <InstallAppButton variant="menu" onPrompted={() => close(false)} />
          <div role="separator" className="my-xxs border-t border-hairline" />
          <button type="button" role="menuitem" onClick={cycle} className={MENU_ITEM}>
            <ThemeIcon size={18} strokeWidth={1.75} className="shrink-0 text-ink-secondary" aria-hidden />
            {choice === 'light' ? 'Dark mode' : 'Light mode'}
          </button>
        </div>
      )}
    </div>
  )
}

const NAV_LINKS = [
  { to: '/listings', label: 'Listings' },
  { to: '/check', label: 'Check a price' },
  { to: '/listings/new', label: 'Post a listing' },
]

function GlobalNav() {
  const { pathname } = useLocation()
  return (
    <header className="frosted sticky top-0 z-50 border-b border-hairline pt-[env(safe-area-inset-top)] print:hidden">
      <nav aria-label="Main" className="gutter mx-auto flex h-nav max-w-grid items-center justify-between gap-xxs">
        <Link
          to="/"
          aria-label="SmartLand home"
          className="press -ml-xs inline-flex min-h-tap min-w-tap shrink-0 items-center justify-center gap-xs px-xs text-fine-print font-semibold text-ink"
        >
          <LandPlot size={18} strokeWidth={1.75} aria-hidden />
          <span className="hidden sm:inline">SmartLand</span>
        </Link>
        <div className="flex min-w-0 items-center">
          {NAV_LINKS.map((l) => {
            const active = NAV_MATCH[l.to](pathname)
            return (
              <Link key={l.to} to={l.to} aria-current={active ? 'page' : undefined} className={navLink(active)}>
                {l.label}
              </Link>
            )
          })}
          <AccountMenu pathname={pathname} />
        </div>
      </nav>
    </header>
  )
}

/** Google signs returning people in on any page; Account and Post a listing run their own */
function AutoSignIn() {
  const user = useUser()
  const { pathname } = useLocation()
  const own = pathname.startsWith('/account') || pathname.startsWith('/listings/new')
  return <GoogleAutoSignIn enabled={!user && !own} />
}

/** The install offer waits until someone has finished a report, and never sits on the Check map */
function InstallBar() {
  const { pathname } = useLocation()
  const made = useMadeReport()
  if (!made || pathname.startsWith('/check')) return null
  return <InstallAppButton variant="bar" />
}

const SUBNAV_TITLES: [RegExp, string][] = [
  [/^\/reports\/.+/, 'Report'],
  [/^\/reports/, 'Saved reports'],
  [/^\/shared/, 'Shared report'],
  [/^\/account/, 'Account'],
  [/^\/check/, 'Check a price'],
  [/^\/example/, 'Example report'],
  [/^\/listings\/new/, 'Post a listing'],
  [/^\/listings\/mine/, 'Your listings'],
  [/^\/listings(\/|$)/, 'Listings'],
  [/^\/listing\//, 'Listing'],
  [/^\/reviews/, 'Document reviews'],
  [/^\/business\/leads/, 'Leads'],
  [/^\/business\/team/, 'Team'],
  [/^\/business\/workspace/, 'Team chat'],
  [/^\/business\/tasks/, 'Tasks'],
  [/^\/business\/performance/, 'Performance'],
  [/^\/business/, 'Business'],
  [/^\/messages/, 'Messages'],
  [/^\/invite/, 'Join a business account'],
  [/^\/privacy/, 'Privacy notice'],
]

/**
 * The SubNav's one button: the next thing people on this page usually want.
 * Null where the page already has that button, so it isn't shown twice.
 */
function subNavAction(pathname: string, search: string): { to: string; label: string } | null {
  // The example page has its own Check a price button
  if (['/check', '/example', '/listings/new', '/listings/mine'].some((p) => pathname.startsWith(p))) return null
  if (pathname === '/listings' || pathname.startsWith('/listings/')) {
    // Results pages (with a town) have their own Post button; the town search links to it
    return new URLSearchParams(search).has('lat') ? null : { to: '/listings/new', label: 'Post a listing' }
  }
  if (pathname.startsWith('/listing/')) return { to: '/listings', label: 'Find listings by town' }
  return { to: '/check', label: 'Check a price' }
}

function SubNav() {
  const { pathname, search } = useLocation()
  if (pathname === '/') return null
  const title = SUBNAV_TITLES.find(([re]) => re.test(pathname))?.[1] ?? 'SmartLand'
  const action = subNavAction(pathname, search)
  return (
    <div className="frosted print:hidden sticky top-[calc(var(--spacing-nav)+env(safe-area-inset-top))] z-40">
      <div className="gutter mx-auto flex h-subnav max-w-grid items-center justify-between gap-sm">
        <p className="truncate text-tagline font-semibold">{title}</p>
        {action && (
          <ButtonLink to={action.to} className="shrink-0">
            {action.label}
          </ButtonLink>
        )}
      </div>
    </div>
  )
}

const YEAR = new Date().getFullYear()

const FOOTER = [
  {
    heading: 'Listings',
    links: [
      { to: '/listings', label: 'Find listings by town' },
      { to: '/listings/new', label: 'Post a listing' },
      { to: '/listings/mine', label: 'Your listings' },
    ],
  },
  {
    heading: 'Check land',
    links: [
      { to: '/check', label: 'Check a price' },
      { to: '/example', label: 'Example report' },
      { to: '/reports', label: 'Saved reports' },
      { to: '/#how', label: 'How it works' },
    ],
  },
  {
    heading: 'SmartLand',
    links: [
      { to: '/account', label: 'Account' },
      { to: '/privacy', label: 'Privacy notice' },
    ],
  },
]

function Footer() {
  return (
    <footer className="print:hidden border-t border-hairline pb-[max(4rem,env(safe-area-inset-bottom))] pt-footer text-ink-secondary">
      <div className="gutter mx-auto flex max-w-reading flex-col gap-xl">
        <p className="text-fine-print">
          SmartLand estimates come from reference prices for nearby areas, OpenStreetMap, regional figures, and news.
          They are not an appraisal. Check with a licensed appraiser and the local assessor before you buy.
        </p>
        <div className="grid gap-xl sm:grid-cols-3">
          {FOOTER.map((col) => (
            <div key={col.heading}>
              <p className="text-caption font-semibold text-ink">{col.heading}</p>
              <ul className="mt-xs">
                {col.links.map((l) => (
                  <li key={l.label}>
                    <Link to={l.to} className="press inline-flex min-h-tap items-center text-body leading-[2.41] text-ink-secondary hover:text-ink">
                      {l.label}
                    </Link>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>
        {/* ink-secondary, not ink-disabled: small text on parchment needs 4.5:1 (DESIGN.md) */}
        <div className="flex flex-col gap-xs border-t border-hairline pt-lg text-fine-print text-ink-secondary xs:flex-row xs:justify-between">
          <p>Copyright © {YEAR} SmartLand. All rights reserved. Prices in Philippine pesos.</p>
          <p>Map data © OpenStreetMap contributors · Icons by Lucide</p>
        </div>
      </div>
    </footer>
  )
}

export function Layout() {
  const { pathname } = useLocation()
  const mainRef = useRef<HTMLElement>(null)
  const first = useRef(true)

  useEffect(() => {
    window.scrollTo(0, 0)
    if (first.current) {
      first.current = false
      return
    }
    mainRef.current?.focus({ preventScroll: true })
  }, [pathname])

  return (
    <div className="flex min-h-dvh flex-col">
      <a
        href="#main"
        className="press sr-only z-50 rounded-pill bg-accent-fill px-btn-x py-sm text-on-accent focus:not-sr-only focus:fixed focus:left-md focus:top-md"
      >
        Skip to content
      </a>
      <GlobalNav />
      <SubNav />
      <main id="main" ref={mainRef} tabIndex={-1} className="flex-1 outline-none">
        <Outlet />
      </main>
      <Footer />
      <InstallBar />
      <AutoSignIn />
    </div>
  )
}
