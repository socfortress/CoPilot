// SH8: Shuffle's whole public app library, as the Shuffle app page lists it (beside the apps already in the
// customer's org), and the small pieces the library, the documentation and the block config share: the Singul
// pseudo-app's explanation, the credential-setup link (an http(s) URL only), the activation confirmation.
// Everything Shuffle sends is untrusted text: read defensively here, shown through visibleText where it is drawn.
// This module imports nothing from catalog.ts or actionDoc.ts (both import it).
import type { ShuffleApp } from "@/types/playbooks.d"
import { hasHiddenChars, visibleText } from "./untrustedText"

/** The pseudo-app whose actions are Shuffle Singul's vendor-neutral category actions. */
export const SINGUL_APP_ID = "singul"
export const SINGUL_EXPLANATION = "Runs the action on whichever tool this customer has connected in Shuffle for that category."

/** One library app as the page shows it. */
export interface LibraryAppView {
	libraryId: string
	name: string
	description: string
	categories: string[]
	/** SH9: the action labels the app's actions carry (what the label filter matches). */
	labels: string[]
	installed: boolean
	/** The app's id in the customer's org, when installed. */
	appId: string | null
	actionsCount: number | null
	credentialRequired: boolean | null
}

/** One category or action label of the library's facets, with how many matching apps carry it. */
export interface FacetCount {
	name: string
	count: number
}

export interface LibraryPage {
	apps: LibraryAppView[]
	/** SH9: the categories and action labels of the matching apps, most common first. */
	facets: { categories: FacetCount[]; labels: FacetCount[] }
	/** SH9: the customer's Shuffle couldn't list its apps, so an app it has may read "Not activated". */
	installedUnknown: boolean
	/** SB-1: why the installed flags are unknown, as the server says it (a fixed text); null when it said nothing. */
	installedNote: string | null
	/** Rows of this answer left out because CoPilot covers them (coveredByCopilot). */
	leftOut: number
	total: number | null
	/** The page the server says it answered; null when it didn't say. */
	page: number | null
	hasMore: boolean
	/** SH11: how many apps the public library has (null: not said, an older backend). */
	libraryTotal: number | null
	/** SH11: CoPilot's copy of the library holds fewer apps than that (still being read); search covers the copy. */
	libraryPartial: boolean
}

function str(v: unknown): string {
	return typeof v === "string" ? v : ""
}

/** The non-empty strings of a list (anything else dropped). */
function strings(v: unknown): string[] {
	return (Array.isArray(v) ? v : []).filter((c): c is string => typeof c === "string" && c.trim() !== "")
}

function finite(v: unknown): number | null {
	return typeof v === "number" && Number.isFinite(v) ? v : null
}

/**
 * An http or https URL safe to put in a link's href, else null: no hidden characters, whitespace or backslash, no
 * user or password, a host. Anything else (javascript:, data:, ftp:…) is shown as text, never linked.
 */
export function safeWebUrl(url: unknown): string | null {
	if (typeof url !== "string" || !url) return null
	if (hasHiddenChars(url) || /[\s\\]/.test(url)) return null
	let parsed: URL
	try {
		parsed = new URL(url)
	} catch {
		return null
	}
	if ((parsed.protocol !== "https:" && parsed.protocol !== "http:") || parsed.username || parsed.password || !parsed.hostname) return null
	return parsed.href
}

/**
 * Case-management apps CoPilot itself covers (owner, 2026-11-24: "we don't care about hive and iris, we use copilot
 * for those"): never listed in the library, so never activated from here. Matched on the whole name, letters and
 * digits only, case ignored: "TheHive", "TheHive 5", "DFIR-IRIS", "IRIS"; never "DomainTools Iris".
 */
export const COPILOT_COVERED_TEXT = "TheHive and IRIS are left out: CoPilot covers cases and alerts"
export function coveredByCopilot(name: string): boolean {
	const n = name.toLowerCase().replace(/[^a-z0-9]/g, "")
	return /^thehive\d*$/.test(n) || /^(?:dfir)?iris\d*$/.test(n)
}

/** The HTTP status of a failed request, else null. */
export function httpStatus(err: unknown): number | null {
	const status = (err as { response?: { status?: unknown } } | null)?.response?.status
	return typeof status === "number" ? status : null
}

/** One library answer, read defensively: a row without a string id and name is dropped, an app CoPilot covers left out. */
export function libraryPage(data: unknown): LibraryPage {
	const d = (data && typeof data === "object" ? data : {}) as Record<string, unknown>
	const rows: unknown[] = Array.isArray(d.apps) ? d.apps : []
	const apps: LibraryAppView[] = []
	let leftOut = 0
	for (const row of rows) {
		if (!row || typeof row !== "object") continue
		const r = row as Record<string, unknown>
		const libraryId = str(r.library_id)
		const name = str(r.name)
		if (!libraryId || !name.trim()) continue
		if (coveredByCopilot(name)) {
			leftOut++
			continue
		}
		const appId = str(r.app_id)
		apps.push({
			libraryId,
			name,
			description: str(r.description),
			categories: strings(r.categories),
			labels: strings(r.labels),
			installed: r.installed === true,
			appId: appId.trim() ? appId : null,
			actionsCount: finite(r.actions_count),
			credentialRequired: typeof r.credential_required === "boolean" ? r.credential_required : null
		})
	}
	const total = finite(d.total)
	const libraryTotal = finite(d.library_total)
	const facets = (d.facets && typeof d.facets === "object" ? d.facets : {}) as Record<string, unknown>
	return {
		apps,
		leftOut,
		total: total !== null && total >= 0 ? total : null,
		page: finite(d.page),
		hasMore: d.has_more === true,
		facets: { categories: facetCounts(facets.categories), labels: facetCounts(facets.labels) },
		installedUnknown: d.installed_unknown === true,
		installedNote: str(d.installed_note).trim() ? str(d.installed_note) : null,
		libraryTotal: libraryTotal !== null && libraryTotal >= 0 && Number.isInteger(libraryTotal) ? libraryTotal : null,
		libraryPartial: d.library_partial === true
	}
}

/** SH11: why the library copy is partial, said after how much of it there is. */
export const LIBRARY_PARTIAL_REASON = "CoPilot is still reading Shuffle's library (it reads more about every 15 minutes)."

/**
 * SH11: the line said while CoPilot's copy of the library is partial; "" otherwise (or when the library's size isn't
 * known). `held` is how many apps the copy holds (the unfiltered total), unknown when null or not below the library's;
 * `filtered` says a search or filter is in force (its own total is then not the copy's size). Unfiltered with the
 * copy's size unknown, nothing is said: a "Search covers" line is only ever said while a search or filter is in force.
 */
export function partialLibraryText(o: { partial: boolean; libraryTotal: number | null; held: number | null; filtered: boolean }): string {
	const m = o.libraryTotal
	if (!o.partial || m === null || m <= 0) return ""
	const held = o.held !== null && o.held >= 0 && o.held < m ? o.held : null
	const all = m.toLocaleString()
	if (!o.filtered) return held === null ? "" : `Showing ${held.toLocaleString()} of the library's ${all} apps: ${LIBRARY_PARTIAL_REASON}`
	if (held !== null) return `Search covers ${held.toLocaleString()} of the library's ${all} apps: ${LIBRARY_PARTIAL_REASON}`
	return `Search covers part of the library's ${all} apps: ${LIBRARY_PARTIAL_REASON}`
}

/** The list so far with the next page appended; a row already listed (the same library id) is not repeated. */
export function mergeLibrary(prev: readonly LibraryAppView[], next: readonly LibraryAppView[]): LibraryAppView[] {
	const seen = new Set(prev.map(a => a.libraryId))
	const out = [...prev]
	for (const a of next) {
		if (seen.has(a.libraryId)) continue
		seen.add(a.libraryId)
		out.push(a)
	}
	return out
}

/**
 * The page to ask for next: the one after the page the server says it answered, else after the one asked (the first
 * request asks for no page: the server's own first, 0- or 1-based).
 */
export function nextPage(answeredPage: number | null, requestedPage: number | null): number {
	if (answeredPage !== null) return answeredPage + 1
	if (requestedPage !== null) return requestedPage + 1
	return 2
}

/** What an admin confirms before an app is added to a customer's Shuffle org. */
export function activateConfirmText(appName: string, customer: string): string {
	return `This adds ${appName} to ${customer}'s Shuffle organization.`
}

/** Whether an app needs a credential the customer's Shuffle has none of, and the safe link to add one there. */
export function credentialSetup(meta: { credentialRequired?: boolean | null; credentials?: readonly unknown[] | null; credentialSetupUrl?: string | null }): {
	needed: boolean
	href: string | null
} {
	const needed = meta.credentialRequired === true && !(Array.isArray(meta.credentials) && meta.credentials.length > 0)
	return { needed, href: needed ? safeWebUrl(meta.credentialSetupUrl) : null }
}

/** The catalogue app a library row stands for: by its org app id, else by its exact name. */
export function installedCatalogueApp(apps: readonly unknown[] | null | undefined, appId: string | null, name: string): ShuffleApp | null {
	const list = (Array.isArray(apps) ? apps : []).filter((a): a is ShuffleApp => !!a && typeof a === "object")
	if (appId) {
		const byId = list.find(a => a.app_id === appId)
		if (byId) return byId
	}
	return list.find(a => a.name === name) ?? null
}

// --- SH9: filters, the app preview, removal and the page's states ------------------------------------------------

/** The server's search limit (`q`): the box takes no more. */
export const LIBRARY_QUERY_MAX = 100
export const QUERY_LIMIT_TEXT = "Searches are limited to 100 characters"
/** The library route's 404 (the deployment turned it off). */
export const LIBRARY_OFF_TEXT = "The Shuffle app library is turned off in this deployment"
/** Said when a 503 carries no message of its own (the server's words win). */
export const LIBRARY_BUSY_TEXT = "Shuffle's app library is busy; try again in a few minutes"
/** SB-1: an app's installed tag while this customer's Shuffle organization is shared with another customer. */
export const SHARED_TAG = "Not known for this customer"
export const INSTALLED_UNKNOWN_TEXT = "This customer's Shuffle couldn't list its apps right now, so an app it has may show as Not activated"
/** Said when a preview carries no risk note of its own. */
export const RISK_NOTE_TEXT = "An action's risk is known once the app is in this customer's Shuffle"
/** An installed app's preview: its actions' risk is read from the activated app, shown in the catalogue. */
export const INSTALLED_RISK_TEXT = "This app is in this customer's Shuffle: its actions and their risk are in the catalogue"

/**
 * A search text cut to the server's limit, never between the two halves of a surrogate pair (an emoji cut in half is
 * a hidden character the server refuses).
 */
export function clampQuery(q: string, max = LIBRARY_QUERY_MAX): string {
	if (q.length <= max) return q
	const last = q.charCodeAt(max - 1)
	const end = last >= 0xD800 && last <= 0xDBFF ? max - 1 : max
	return q.slice(0, end) // rb-allow-slice: the server's search limit, not display
}

/** The status line of a removal; a forced one names the saved playbooks that still use the app. */
export function removedText(base: string, playbooks: unknown): string {
	const names = (Array.isArray(playbooks) ? playbooks : []).filter((n): n is string => typeof n === "string" && n.trim() !== "")
	return names.length ? `${base.replace(/[.\s]+$/, "")}. Saved playbooks that still use it: ${names.join(", ")}` : base
}

/**
 * A category or label the server takes as a filter. Keep in step with the backend's shuffle_library.FACET_VALUE: a
 * name it would refuse (400) is never offered.
 */
export const FACET_SENDABLE = /^[A-Z0-9][\w &/.,()+-]{0,63}$/i

/** A facet map read defensively: sendable names with whole, non-negative counts, most common first, then by name. */
export function facetCounts(v: unknown): FacetCount[] {
	if (!v || typeof v !== "object" || Array.isArray(v)) return []
	const out: FacetCount[] = []
	for (const [name, count] of Object.entries(v as Record<string, unknown>)) {
		if (typeof count !== "number" || !Number.isInteger(count) || count < 0) continue
		if (!FACET_SENDABLE.test(name) || hasHiddenChars(name)) continue
		out.push({ name, count })
	}
	return out.sort((a, b) => b.count - a.count || a.name.localeCompare(b.name))
}

/** A filter's options ("SIEM (49)"); a selected value the answer no longer lists stays first, so the filter in force is named. */
export function facetOptions(list: readonly FacetCount[], selected: string | null): { label: string; value: string }[] {
	const options = list.map(f => ({ label: `${visibleText(f.name)} (${f.count.toLocaleString()})`, value: f.name }))
	if (selected && !list.some(f => f.name === selected)) options.unshift({ label: visibleText(selected), value: selected })
	return options
}

/** One action of a library app's preview, as the row lists it. */
export interface LibraryActionView {
	name: string
	label: string
	description: string
	/** The names of the inputs the action requires. */
	required: string[]
	/** How many other inputs it lists. */
	optionalCount: number
	parametersTruncated: boolean
	excluded: boolean
	excludedReason: string | null
	/** SBD-9: the inputs that route the data to an address, recipient, URL or header (the server's `destination_inputs`). */
	destinationInputs: string[]
}

export interface LibraryPreview {
	libraryId: string
	name: string
	installed: boolean
	actions: LibraryActionView[]
	actionsTruncated: boolean
	riskNote: string
	/** SBD-9: the app's categories, as Shuffle lists them. */
	categories: string[]
	/** SBD-9: whether Shuffle lists a required credential for the app; null when the answer doesn't say. */
	credentialRequired: boolean | null
}

/** SBD-9: the preview's labels (CoPilot's own text). */
export const PREVIEW_DEST_LABEL = "Sends data to"
export const PREVIEW_DEST_HINT = "These are the action's input names: whatever each is set to (an address, recipient, URL or header) is where the data goes"
export const PREVIEW_CATEGORIES_LABEL = "Categories"
export const PREVIEW_CREDENTIAL_REQUIRED = "Needs a credential: once the app is activated, one is saved in Shuffle before its actions can run"
export const PREVIEW_NO_CREDENTIAL = "Shuffle lists no required credential for this app"

/** A preview answer read defensively: null without an app; an action without a string name is dropped. */
export function libraryPreview(data: unknown): LibraryPreview | null {
	const d = (data && typeof data === "object" ? data : {}) as Record<string, unknown>
	const app = d.app
	if (!app || typeof app !== "object" || Array.isArray(app)) return null
	const a = app as Record<string, unknown>
	const actions: LibraryActionView[] = []
	for (const raw of Array.isArray(a.actions) ? a.actions : []) {
		if (!raw || typeof raw !== "object") continue
		const r = raw as Record<string, unknown>
		const name = str(r.name)
		if (!name.trim()) continue
		const params: { name: string; required: boolean }[] = []
		for (const p of Array.isArray(r.parameters) ? r.parameters : []) {
			if (!p || typeof p !== "object") continue
			const pr = p as Record<string, unknown>
			if (typeof pr.name === "string" && pr.name.trim()) params.push({ name: pr.name, required: pr.required === true })
		}
		const required = params.filter(p => p.required).map(p => p.name)
		const label = str(r.label)
		const reason = str(r.excluded_reason)
		actions.push({
			name,
			label: label.trim() ? label : name,
			description: str(r.description),
			required,
			optionalCount: params.length - required.length,
			parametersTruncated: r.parameters_truncated === true,
			excluded: r.excluded === true,
			excludedReason: reason.trim() ? reason : null,
			destinationInputs: strings(r.destination_inputs)
		})
	}
	const note = str(a.risk_note)
	return {
		libraryId: str(a.library_id),
		name: str(a.name),
		installed: a.installed === true,
		actions,
		actionsTruncated: a.actions_truncated === true,
		riskNote: note.trim() ? note : RISK_NOTE_TEXT,
		categories: strings(a.categories),
		credentialRequired: typeof a.credential_required === "boolean" ? a.credential_required : null
	}
}

/** An excluded action's tag: "Excluded: runs code", or "Excluded" when the server gave no reason. */
export function excludedTag(reason: string | null): string {
	return reason ? `Excluded: ${reason}` : "Excluded"
}

/** What an admin confirms before an app is removed from a customer's Shuffle org. */
export function deactivateConfirmText(appName: string, customer: string): string {
	return `This removes ${appName} from ${customer}'s Shuffle organization.`
}

/** A 409 of the add / remove routes: which conflict (`code`), the server's words, and the playbooks using the app. */
export function libraryConflict(err: unknown): { code: string | null; message: string | null; playbooks: string[]; appId: string | null } {
	const data = (err as { response?: { data?: unknown } } | null)?.response?.data
	const d = (data && typeof data === "object" ? data : {}) as Record<string, unknown>
	const message = str(d.message)
	const appId = str(d.app_id)
	return {
		code: str(d.code) || null,
		message: message.trim() ? message : null,
		playbooks: (Array.isArray(d.playbooks) ? d.playbooks : []).filter((n): n is string => typeof n === "string" && n.trim() !== ""),
		appId: appId.trim() ? appId : null
	}
}

/**
 * How a failed library read is shown: turned off (the route's 404), busy (503), or failed (anything else, a timeout
 * included). A 404 that says something else (an unknown customer) is a failure shown in the server's words.
 */
export function libraryFailure(err: unknown): "off" | "busy" | "failed" {
	const status = httpStatus(err)
	if (status === 404) {
		const data = (err as { response?: { data?: { message?: unknown; detail?: unknown } } } | null)?.response?.data
		const msg = data && (data.message || data.detail)
		return typeof msg !== "string" || !msg.trim() || msg.trim() === LIBRARY_OFF_TEXT ? "off" : "failed"
	}
	if (status === 503) return "busy"
	return "failed"
}

/**
 * PB-11: on a starter template that matches the alert's detection but isn't suggested, because a Shuffle step it holds
 * can't run for this customer: a launch refuses the whole playbook until that step can resolve (the lines below it name
 * what is missing).
 */
export const DETECTION_NEEDS_SHUFFLE = "Needs Shuffle to launch here: its Shuffle step can't run for this customer yet, so it isn't suggested"
