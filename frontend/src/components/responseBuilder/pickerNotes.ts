// RB-11: the pick lists a block's typed inputs are fed from (GET /playbooks/pickers, one customer), and what a picker
// says about its list: no customer yet, a list that couldn't be read (with Retry), an empty one, or one cut at the
// server's cap. Pure: the lists and their names are the server's; every text here is CoPilot's own.
import type { PickerAssignee, PickerEventSource, PickerList } from "@/types/playbooks.d"
import { SHUFFLE_CUSTOMER_WHERE } from "./catalog"

/** The pick lists the block panel loads for the run's customer. */
export interface Pickers {
	event_sources: PickerEventSource[]
	assignees: PickerAssignee[]
	tags: string[]
	/** The lists the server cut at its cap (it lists the first ones only). */
	truncated: PickerList[]
	/** The lists the server could not read (each comes back empty). */
	unavailable: PickerList[]
	loading: boolean
	error: string
	customerCode: string
	/** Asks for the lists again (the block panel's); absent where nothing can ask. */
	reload?: (() => void) | null
	/**
	 * Whether asking again could help: false for a refusal that will answer the same (400, 403, 404 on the customer),
	 * so no Retry is offered then. Absent reads as true.
	 */
	retryable?: boolean
}

export type PickerKind = "event_source" | "assignee" | "alert_tag"

/** The list each picker reads. */
export const PICKER_LIST: Readonly<Record<PickerKind, PickerList>> = {
	event_source: "event_sources",
	assignee: "assignees",
	alert_tag: "tags"
}

const LIST_NAMES: readonly PickerList[] = ["event_sources", "assignees", "tags"]

const NOUN: Readonly<Record<PickerKind, string>> = {
	event_source: "event sources",
	assignee: "analysts",
	alert_tag: "alert tags"
}

/** The pickers a block's value may be typed past (a hint list); an assignee must be one of the listed users. */
const TAGGABLE: ReadonlySet<string> = new Set(["event_source", "alert_tag"])

/** What the panel says before the lists ask for the run's customer. */
export const NO_PICKER_CUSTOMER = "Pick the run's customer first"

/** No lists, for a customer (or none). */
export function emptyPickers(code: string): Pickers {
	return { event_sources: [], assignees: [], tags: [], truncated: [], unavailable: [], loading: false, error: "", customerCode: code }
}

function names(v: unknown): PickerList[] {
	if (!Array.isArray(v)) return []
	return LIST_NAMES.filter(n => v.includes(n))
}

/** The server's answer as the pickers read it: the three lists, and which were cut or unreadable (known names only). */
export function pickersFromResponse(data: unknown, code: string): Pickers {
	const d = (data && typeof data === "object" ? data : {}) as Record<string, unknown>
	return {
		event_sources: Array.isArray(d.event_sources) ? (d.event_sources as PickerEventSource[]) : [],
		assignees: Array.isArray(d.assignees) ? (d.assignees as PickerAssignee[]) : [],
		tags: Array.isArray(d.tags) ? (d.tags as string[]) : [],
		truncated: names(d.truncated),
		unavailable: names(d.unavailable),
		loading: false,
		error: "",
		customerCode: code
	}
}

/** The whole request failed: no list is known, each says it couldn't be loaded, with why (and whether to retry). */
export function pickersFailed(code: string, error: string, retryable = true): Pickers {
	return { ...emptyPickers(code), unavailable: [...LIST_NAMES], error, retryable }
}

/**
 * A failed GET /pickers as the pickers say it: the API's message first (then its detail); without one, the cause
 * (no answer, or the status). Retry only where asking again could answer differently: no answer, a timeout, a 408,
 * 429 or 5xx; never CoPilot's fixed refusals for the customer (400, 403, 404), which answer the same every time.
 */
export function pickersFailure(err: unknown, code: string): Pickers {
	const e = err as { code?: string; response?: { status?: unknown; data?: { message?: unknown; detail?: unknown } } } | null
	const status = typeof e?.response?.status === "number" ? e.response.status : 0
	const data = e?.response?.data
	const msg = [data?.message, data?.detail].find((m): m is string => typeof m === "string" && !!m.trim())
	const timedOut = e?.code === "ECONNABORTED" || e?.code === "ETIMEDOUT"
	const cause = timedOut ? "no answer from CoPilot in time" : status ? `CoPilot answered ${status}` : "no answer from CoPilot"
	const retryable = !status || status === 408 || status === 429 || status >= 500
	return pickersFailed(code, msg ?? cause, retryable)
}

export interface PickerNote {
	text: string
	tone: "help" | "warn"
	/** Whether a Retry is offered (only when the panel can ask again). */
	retry: boolean
}

function isKind(kind: string): kind is PickerKind {
	return kind === "event_source" || kind === "assignee" || kind === "alert_tag"
}

/**
 * The line under a picker, or null. In order: no lists handed (a legacy, generic hint for the typeable pickers);
 * loading (nothing); no customer (every picker, assignees included, asks for one first); the list couldn't be loaded
 * (never "none yet", which would be false); an empty list; a list cut at the server's cap.
 */
export function pickerNote(kind: string, p: Pickers | null | undefined, count: number): PickerNote | null {
	if (!isKind(kind)) return null
	const taggable = TAGGABLE.has(kind)
	if (!p) {
		if (!taggable) return null
		return { text: kind === "event_source" ? "No event sources yet: type one" : "No tags yet: type one", tone: "help", retry: false }
	}
	if (p.loading) return null
	const noun = NOUN[kind]
	const code = p.customerCode
	if (!code) return { text: `${NO_PICKER_CUSTOMER} to list its ${noun}: ${SHUFFLE_CUSTOMER_WHERE}`, tone: "help", retry: false }
	const list = PICKER_LIST[kind]
	if ((p.unavailable ?? []).includes(list)) {
		const why = p.error ? `: ${p.error}` : ""
		const retry = typeof p.reload === "function" && p.retryable !== false
		const then = taggable ? (retry ? ". Type one, or retry" : ". Type one") : ""
		return { text: `Couldn't load the ${noun} for ${code}${why}${then}`, tone: "warn", retry }
	}
	if (count === 0) {
		if (kind === "event_source") return { text: `No event sources for ${code} yet: type one`, tone: "help", retry: false }
		if (kind === "alert_tag") return { text: `No tags used on ${code}'s alerts yet: type one`, tone: "help", retry: false }
		return { text: `No analyst, responder or admin can see ${code}`, tone: "help", retry: false }
	}
	if ((p.truncated ?? []).includes(list)) {
		const n = count.toLocaleString()
		if (kind === "event_source") return { text: `Showing the first ${n} event sources for ${code}: type one to use another`, tone: "help", retry: false }
		if (kind === "alert_tag") return { text: `Showing the ${n} most used tags on ${code}'s alerts: type one to use another`, tone: "help", retry: false }
		return { text: `Showing the first ${n} analysts who can see ${code}; the rest aren't listed`, tone: "help", retry: false }
	}
	return null
}

/** The picker's placeholder: the customer first, a list that couldn't be loaded, else what it lists. */
export function pickerPlaceholder(kind: string, p: Pickers | null | undefined): string {
	const code = p?.customerCode || ""
	if (p && !code && isKind(kind)) return NO_PICKER_CUSTOMER
	if (kind === "assignee" && p && (p.unavailable ?? []).includes("assignees")) return "Couldn't load the analysts"
	if (kind === "event_source") return code ? `Event sources on ${code}, or type one` : "Pick an event source, or type one"
	if (kind === "assignee") return "Pick an analyst"
	if (kind === "alert_tag") return code ? `Tags used on ${code}'s alerts` : "Pick or type a tag"
	return "Pick or type a value"
}
