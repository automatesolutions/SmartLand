import type { CaptureNonce, GpsSample } from './api'

/**
 * For lots with no signal. In town, the seller fetches offline tickets (each lasts 24 hours and
 * works for one photo). At the lot, SmartLand's camera and GPS work without the internet, and
 * each photo is kept here, in the browser, with its ticket and GPS reads. Back in town, they're
 * uploaded and earn the Silver badge.
 */
export interface OfflineShot {
  id?: number
  listingId: string
  blob: Blob
  alt: string
  nonce_id: string
  samples: GpsSample[]
  captured_at: string
  expires_at: string
}

const DB = 'smartland-offline'
const TICKETS = 'tickets'
const SHOTS = 'shots'

function open(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open(DB, 1)
    req.onupgradeneeded = () => {
      req.result.createObjectStore(TICKETS, { keyPath: 'nonce_id' })
      req.result.createObjectStore(SHOTS, { keyPath: 'id', autoIncrement: true })
    }
    req.onsuccess = () => resolve(req.result)
    req.onerror = () => reject(req.error)
  })
}

async function run<T>(store: string, mode: IDBTransactionMode, fn: (s: IDBObjectStore) => IDBRequest<T>): Promise<T> {
  const db = await open()
  return new Promise((resolve, reject) => {
    const req = fn(db.transaction(store, mode).objectStore(store))
    req.onsuccess = () => resolve(req.result)
    req.onerror = () => reject(req.error)
  }).finally(() => db.close()) as Promise<T>
}

const fresh = (expiresAt: string) => new Date(expiresAt).getTime() > Date.now()

export async function saveTickets(tickets: CaptureNonce[]): Promise<void> {
  for (const t of tickets) await run(TICKETS, 'readwrite', (s) => s.put(t))
}

/** Unused tickets for a listing that haven't run out, soonest to expire first */
export async function ticketsFor(listingId: string): Promise<CaptureNonce[]> {
  const all = await run<CaptureNonce[]>(TICKETS, 'readonly', (s) => s.getAll())
  const stale = all.filter((t) => !fresh(t.expires_at))
  for (const t of stale) await run(TICKETS, 'readwrite', (s) => s.delete(t.nonce_id))
  return all.filter((t) => t.listing_id === listingId && fresh(t.expires_at)).sort((a, b) => a.expires_at.localeCompare(b.expires_at))
}

/** Takes one ticket out, so no two photos ever share it */
export async function takeTicket(listingId: string): Promise<CaptureNonce | null> {
  const [ticket] = await ticketsFor(listingId)
  if (!ticket) return null
  await run(TICKETS, 'readwrite', (s) => s.delete(ticket.nonce_id))
  return ticket
}

export async function saveShot(shot: OfflineShot): Promise<void> {
  await run(SHOTS, 'readwrite', (s) => s.add(shot))
}

export async function shotsFor(listingId: string): Promise<OfflineShot[]> {
  const all = await run<OfflineShot[]>(SHOTS, 'readonly', (s) => s.getAll())
  return all.filter((s) => s.listingId === listingId)
}

export async function removeShot(id: number): Promise<void> {
  await run(SHOTS, 'readwrite', (s) => s.delete(id))
}
