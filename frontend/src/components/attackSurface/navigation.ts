/**
 * The Attack Surface page's place in the URL (#1468). Pure.
 *
 * `?customer=` opens a customer, `?tab=` one of its lists, and `?asset=`, `?service=` or `?scan=` one thing over
 * it in a drawer. Opening is a new place (push) and closing replaces it, so browser back closes a drawer and
 * never reopens one. `?certificate=` narrows the services to the ports that show one certificate. Without a customer,
 * `?view=fixes` lists what to fix first over all of them. It stays while one of them is open, for the way back.
 */
import type { LocationQuery, LocationQueryRaw } from "vue-router"

export const VIEWS = ["customers", "fixes"] as const
export type EveryoneView = (typeof VIEWS)[number]
export const DEFAULT_VIEW: EveryoneView = "customers"

export const VIEW_LABELS: Record<EveryoneView, string> = { customers: "Customers", fixes: "Fix first" }

export const TABS = ["fixes", "assets", "services", "exposures", "changes", "scans"] as const
export type CustomerTab = (typeof TABS)[number]
export const DEFAULT_TAB: CustomerTab = "fixes"

export const TAB_LABELS: Record<CustomerTab, string> = {
	fixes: "Fix first",
	assets: "Assets",
	services: "Services",
	exposures: "Exposures",
	changes: "Changes",
	scans: "Scans"
}

/** What opens over the customer's lists. */
export const DRAWERS = ["asset", "service", "scan"] as const
export type Drawer = (typeof DRAWERS)[number]

/** The keys the customer's view owns: going back to every customer drops them all. */
export const CUSTOMER_KEYS = ["customer", "tab", "certificate", ...DRAWERS]

export function isView(value: unknown): value is EveryoneView {
	return typeof value === "string" && (VIEWS as readonly string[]).includes(value)
}

export function isTab(value: unknown): value is CustomerTab {
	return typeof value === "string" && (TABS as readonly string[]).includes(value)
}

/** A whole number above zero, or null. */
export function positiveId(value: unknown): number | null {
	const number = typeof value === "string" && /^\d{1,15}$/.test(value) ? Number(value) : Number.NaN
	return Number.isSafeInteger(number) && number > 0 ? number : null
}

/** The query with one drawer open: another drawer that was open closes. */
export function withDrawer(query: LocationQuery, drawer: Drawer, id: number): LocationQueryRaw {
	const next: LocationQueryRaw = { ...query }
	for (const key of DRAWERS) delete next[key]
	next[drawer] = String(id)
	return next
}

/** The query with no drawer open. */
export function withoutDrawers(query: LocationQuery): LocationQueryRaw {
	const next: LocationQueryRaw = { ...query }
	for (const key of DRAWERS) delete next[key]
	return next
}

/** The query on another tab, drawers closed; the certificate filter only stays on the services. */
export function withTab(query: LocationQuery, tab: CustomerTab, more: LocationQueryRaw = {}): LocationQueryRaw {
	const next: LocationQueryRaw = { ...withoutDrawers(query), ...more }
	if (tab === DEFAULT_TAB) delete next.tab
	else next.tab = tab
	if (tab !== "services") delete next.certificate
	return next
}

/** The query on the other view of every customer. */
export function withView(query: LocationQuery, view: EveryoneView): LocationQueryRaw {
	const next: LocationQueryRaw = { ...query }
	if (view === DEFAULT_VIEW) delete next.view
	else next.view = view
	return next
}
