// The Response Builder's per-user preferences in the browser: the Apps & Actions pane's width, starred
// and recently used actions, and how the browser lists them. This is the only builder file that touches
// localStorage. Every access is wrapped: a private window, blocked storage or a full quota falls back to
// memory, so the toggles still work for the session and nothing throws.
//
// A stored value is never trusted: each read checks its type and size and picks only the fields it knows.

// The left pane (the catalogue in Build, the run in Run): 304px by default, as the Console layout draws it.
export const PANE_WIDTH = { def: 304, min: 280, max: 640, step: 16 } as const
/**
 * The right pane (D07, section 2.4): 360px by default, at least 340px. Its live maximum is 60% of the
 * window (useWorkspace); 1600px is only the ceiling a stored width is clamped to when it is read.
 */
export const RIGHT_PANE = { def: 360, min: 340, max: 1600, step: 16 } as const
export const MAX_FAVOURITES = 14
/** What the browser says when a 15th star is refused. */
export const FAVOURITES_FULL_TEXT = `You can star up to ${MAX_FAVOURITES} actions; unstar one first`
export const MAX_RECENTS = 8
const MAX_KEY_LENGTH = 300

export type ViewMode = "app" | "action"
export type DescriptionMode = "off" | "short" | "full"

export interface ViewPrefs {
	mode: ViewMode
	descriptions: DescriptionMode
	/** Apps opened or collapsed by hand (app id → open). */
	openApps: Record<string, boolean>
}

/**
 * rb.layout.v1.<user>: `leftWidth` (the Build pane, D04), `appsListWidth` (the Apps page's list, D05),
 * `rightWidth` (the Data pane), `leftCollapsed` / `rightCollapsed` (a pane folded to its rail) and
 * `runInputsOpen` (the Run inputs section of the Build pane), all D07. Keys this file doesn't know are kept.
 */
export interface LayoutPrefs {
	leftWidth?: number
	rightWidth?: number
	leftCollapsed?: boolean
	rightCollapsed?: boolean
	runInputsOpen?: boolean
	[key: string]: unknown
}

interface KeyValueStore {
	getItem: (key: string) => string | null
	setItem: (key: string, value: string) => void
}

const memory = new Map<string, string>()
const memoryStore: KeyValueStore = {
	getItem: key => (memory.has(key) ? (memory.get(key) as string) : null),
	setItem: (key, value) => {
		memory.set(key, value)
	}
}

/** localStorage when it answers, else an in-memory map (each call probes again: storage can come back). */
function safeStorage(): KeyValueStore {
	try {
		const ls = globalThis.localStorage
		if (!ls) return memoryStore
		const probe = "rb.probe"
		ls.setItem(probe, "1")
		ls.removeItem(probe)
		return ls
	} catch {
		return memoryStore
	}
}

/** A stored JSON value that passes `isValid`, else the fallback (missing, corrupt or the wrong shape). */
export function readJson<T>(key: string, isValid: (v: unknown) => v is T, fallback: T): T {
	try {
		const raw = safeStorage().getItem(key)
		if (raw === null) return fallback
		const parsed: unknown = JSON.parse(raw)
		return isValid(parsed) ? parsed : fallback
	} catch {
		return fallback
	}
}

/** Stores a value as JSON; a failing store keeps it in memory instead. */
export function writeJson(key: string, value: unknown): void {
	let text: string
	try {
		text = JSON.stringify(value)
	} catch {
		return
	}
	try {
		safeStorage().setItem(key, text)
	} catch {
		memoryStore.setItem(key, text)
	}
}

/** Removes a stored value, from localStorage and from the in-memory fallback (never throws). */
export function removeKey(key: string): void {
	memory.delete(key)
	try {
		globalThis.localStorage?.removeItem(key)
	} catch {
		// a blocked store: the memory copy is gone, which is all that can be done
	}
}

function userKey(prefix: string, user: string): string {
	return `${prefix}${user || "anonymous"}`
}

export const layoutKey = (user: string) => userKey("rb.layout.v1.", user)
export const favouritesKey = (user: string) => userKey("rb.catalog.favs.", user)
export const recentsKey = (user: string) => userKey("rb.catalog.recent.", user)
export const viewKey = (user: string) => userKey("rb.catalog.view.v1.", user)
/** rb.clipboard.v1.<user>: the block clipboard (D19), per user so the next analyst on a shared browser never reads it. */
export const clipboardKey = (user: string) => userKey("rb.clipboard.v1.", user)

function isRecord(v: unknown): v is Record<string, unknown> {
	return !!v && typeof v === "object" && !Array.isArray(v)
}

export interface WidthRange {
	def: number
	min: number
	max: number
}

/** A width within `range`; anything unreadable is the range's default. */
export function clampWidth(n: unknown, range: WidthRange): number {
	const v = typeof n === "number" ? n : Number(n)
	if (!Number.isFinite(v)) return range.def
	return Math.round(Math.min(range.max, Math.max(range.min, v)))
}

/** A width within the Build pane's range; anything unreadable is the default. */
export function clampPaneWidth(n: unknown): number {
	return clampWidth(n, PANE_WIDTH)
}

/**
 * The width after a key press on a resize handle (←/→ by `step`, Home and End), or null for any other key.
 * `direction` -1 is a pane on the right: its handle is on its left edge, so ← widens it.
 */
export function stepWidth(width: number, key: string, range: { min: number; max: number; step: number }, direction: 1 | -1 = 1): number | null {
	const clamp = (v: number) => Math.round(Math.min(range.max, Math.max(range.min, v)))
	if (key === "ArrowLeft") return clamp(width - range.step * direction)
	if (key === "ArrowRight") return clamp(width + range.step * direction)
	if (key === "Home") return range.min
	if (key === "End") return range.max
	return null
}

/** The Build pane's width after a key press on its handle, or null for any other key. */
export function stepPaneWidth(width: number, key: string): number | null {
	return stepWidth(width, key, PANE_WIDTH, 1)
}

export function readLayout(user: string): LayoutPrefs {
	const stored = readJson<Record<string, unknown>>(layoutKey(user), isRecord, {})
	const out: LayoutPrefs = { ...stored }
	if ("leftWidth" in stored) out.leftWidth = clampPaneWidth(stored.leftWidth)
	return out
}

/** A stored layout flag (a collapsed pane, an open section): a real boolean, else undefined. */
export function readLayoutFlag(user: string, key: string): boolean | undefined {
	const v = readJson<Record<string, unknown>>(layoutKey(user), isRecord, {})[key]
	return typeof v === "boolean" ? v : undefined
}

/** Merges a change into the stored layout, keeping keys it doesn't know. */
export function writeLayout(user: string, patch: LayoutPrefs): void {
	const current = readJson<Record<string, unknown>>(layoutKey(user), isRecord, {})
	writeJson(layoutKey(user), { ...current, ...patch })
}

function stringList(v: unknown, max: number): string[] {
	if (!Array.isArray(v)) return []
	const out: string[] = []
	for (const item of v) {
		if (typeof item !== "string" || !item || item.length > MAX_KEY_LENGTH || out.includes(item)) continue
		out.push(item)
		if (out.length >= max) break
	}
	return out
}

/** Starred entry keys. Keys of entries not loaded yet are kept (CoPilot Actions arrive later). */
export function readFavourites(user: string): string[] {
	return stringList(readJson<unknown[]>(favouritesKey(user), Array.isArray, []), MAX_FAVOURITES)
}

export function writeFavourites(user: string, list: string[]): void {
	writeJson(favouritesKey(user), stringList(list, MAX_FAVOURITES))
}

/** Stars or unstars a key; a 15th star is refused (the list comes back unchanged). */
export function toggleFavourite(list: readonly string[], key: string): { list: string[]; refused: boolean } {
	if (list.includes(key)) return { list: list.filter(k => k !== key), refused: false }
	if (list.length >= MAX_FAVOURITES || !key || key.length > MAX_KEY_LENGTH) return { list: [...list], refused: true }
	return { list: [...list, key], refused: false }
}

export function readRecents(user: string): string[] {
	return stringList(readJson<unknown[]>(recentsKey(user), Array.isArray, []), MAX_RECENTS)
}

/** The key first, without its earlier place, at most 8 kept. */
export function pushRecent(list: readonly string[], key: string): string[] {
	if (!key || key.length > MAX_KEY_LENGTH) return [...list]
	return [key, ...list.filter(k => k !== key)].slice(0, MAX_RECENTS) // rb-allow-slice: recents cap, not display
}

export function writeRecents(user: string, list: string[]): void {
	writeJson(recentsKey(user), stringList(list, MAX_RECENTS))
}

export const DEFAULT_VIEW: ViewPrefs = { mode: "app", descriptions: "short", openApps: {} }

export function readViewPrefs(user: string): ViewPrefs {
	const stored = readJson<Record<string, unknown>>(viewKey(user), isRecord, {})
	const mode: ViewMode = stored.mode === "action" ? "action" : "app"
	const descriptions: DescriptionMode =
		stored.descriptions === "off" || stored.descriptions === "full" ? stored.descriptions : "short"
	const openApps: Record<string, boolean> = {}
	if (isRecord(stored.openApps)) {
		for (const [k, v] of Object.entries(stored.openApps)) {
			if (typeof v === "boolean" && k !== "__proto__" && k.length <= MAX_KEY_LENGTH && Object.keys(openApps).length < 64) openApps[k] = v
		}
	}
	return { mode, descriptions, openApps }
}

export function writeViewPrefs(user: string, prefs: ViewPrefs): void {
	writeJson(viewKey(user), { mode: prefs.mode, descriptions: prefs.descriptions, openApps: prefs.openApps })
}

/** Forgets what memory holds (tests). */
export function resetMemoryPrefs(): void {
	memory.clear()
}
