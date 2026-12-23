// The library page's left navigation and what each entry lists. Pure: no Vue, no I/O.
//
// The page has one entry per place a playbook can come from: "For this alert" (only with an alert: the best starter
// templates for it, the ones its detection names that can't launch here yet (PB-11), and the saved playbooks that
// fit), "Saved playbooks", "Recent runs", then one entry per scenario the starter templates carry (templateGroups.ts)
// and Shuffle's use-cases. A typed search lists every match at once, section by section (VIEW_SEARCH), until an entry
// is picked. Names, descriptions and tags are untrusted text: callers show them as text, never as markup.
import type { PlaybookSummary } from "@/types/playbooks.d"
import { DETECTION_KEY, DETECTION_LABEL, detectionOnly, rankedSuggestions, SCENARIO_GROUPS, scenarioOf, SUGGESTED_KEY, SUGGESTED_LIMIT } from "./templateGroups"

export const ENTRY_ALERT = "alert"
export const ENTRY_SAVED = "saved"
export const ENTRY_RUNS = "runs"
export const ENTRY_USECASES = "usecases"
/** What the main column lists while a search is typed and no entry was picked since: every match. */
export const VIEW_SEARCH = "search"
export const SAVED_FIT_KEY = "saved-fit"

const SCENARIO_ICONS: Readonly<Record<string, string>> = {
	"general": "carbon:folder",
	"windows": "carbon:laptop",
	"linux": "carbon:terminal",
	"edr": "carbon:security",
	"email-identity": "carbon:email",
	"network": "carbon:network-3",
	"other": "carbon:folder"
}

export interface LibraryLists {
	/** Every starter template listed, and the ones the search kept (a subset, in order). */
	templates: readonly PlaybookSummary[]
	shownTemplates: readonly PlaybookSummary[]
	saved: readonly PlaybookSummary[]
	shownSaved: readonly PlaybookSummary[]
	searching: boolean
}

export interface LibraryEntry {
	key: string
	label: string
	icon: string
	/** The entry's count as shown ("16", "3 of 16" while searching, "30+" when older runs exist); "" for none. */
	count: string
	/** The main column's title while the entry is open. */
	title: string
}

export interface LibrarySection {
	key: string
	label: string
	count: string
	items: PlaybookSummary[]
	/** Its rows are saved playbooks (their customer, who uses them, Delete), not starter templates. */
	saved?: boolean
	/** A line under the head (Suggested: more templates fit than it lists). */
	note?: string
}

/** "n" while browsing, "n of m" while a search narrows the list. */
export function countText(shown: number, total: number, searching: boolean): string {
	return searching && total > 0 ? `${shown} of ${total}` : String(total)
}

function scenarioEntryKey(scenario: string): string {
	return `scenario:${scenario}`
}

/** One section per scenario that has templates, in order; `items` the ones the search kept. */
export function scenarioSections(lists: LibraryLists): LibrarySection[] {
	const out: LibrarySection[] = []
	for (const { key, label } of SCENARIO_GROUPS) {
		const total = lists.templates.filter(p => scenarioOf(p.tags) === key).length
		if (!total) continue
		const items = lists.shownTemplates.filter(p => scenarioOf(p.tags) === key)
		out.push({ key: scenarioEntryKey(key), label, count: countText(items.length, total, lists.searching), items })
	}
	return out
}

/**
 * "For this alert": the best SUGGESTED_LIMIT templates that fit (every one that fits is also in its scenario, marked
 * Suggested), then the detection's own templates that aren't suggested (PB-11), then the saved playbooks that fit.
 * A section with nothing to list is left out.
 */
export function alertSections(lists: LibraryLists): LibrarySection[] {
	const out: LibrarySection[] = []
	const fits = rankedSuggestions(lists.templates)
	const suggested = rankedSuggestions(lists.shownTemplates)
	if (suggested.length) {
		const items = suggested.slice(0, SUGGESTED_LIMIT) // rb-allow-slice: a list of rows, not text
		const limited = suggested.length > items.length
		out.push({
			key: SUGGESTED_KEY,
			label: "Suggested for this alert",
			count: lists.searching || limited ? `${items.length} of ${fits.length}` : String(items.length),
			items,
			note: limited && !lists.searching ? `The ${items.length} best fits for this alert. All ${fits.length} that fit are tagged with the reason in their scenario.` : undefined
		})
	}
	const detected = detectionOnly(lists.shownTemplates)
	if (detected.length) {
		out.push({ key: DETECTION_KEY, label: DETECTION_LABEL, count: countText(detected.length, detectionOnly(lists.templates).length, lists.searching), items: detected })
	}
	const savedFit = lists.shownSaved.filter(p => p.suggested)
	if (savedFit.length) {
		const total = lists.saved.filter(p => p.suggested).length
		out.push({ key: SAVED_FIT_KEY, label: "Saved playbooks that fit", count: countText(savedFit.length, total, lists.searching), items: savedFit, saved: true })
	}
	return out
}

function savedSection(lists: LibraryLists): LibrarySection {
	return {
		key: ENTRY_SAVED,
		label: "Saved playbooks",
		count: countText(lists.shownSaved.length, lists.saved.length, lists.searching),
		items: [...lists.shownSaved],
		saved: true
	}
}

/** The sections the main column lists for a view (an entry's key, or VIEW_SEARCH); none for Recent runs and the use-cases. */
export function sectionsFor(view: string, lists: LibraryLists): LibrarySection[] {
	if (view === ENTRY_ALERT) return alertSections(lists)
	if (view === ENTRY_SAVED) return [savedSection(lists)]
	if (view === VIEW_SEARCH) {
		const saved = savedSection(lists)
		return [...(saved.items.length ? [saved] : []), ...scenarioSections(lists).filter(s => s.items.length)]
	}
	return scenarioSections(lists).filter(s => s.key === view)
}

export interface NavOptions {
	/** A playbook is being chosen for an alert: "For this alert" is offered, first. */
	alert: boolean
	/** Recent runs' count as shown ("12", "30+"). */
	runs: string
}

/** The entries above the "Templates" label, then the ones under it (the scenarios with templates, then the use-cases). */
export function navEntries(lists: LibraryLists, opts: NavOptions): { top: LibraryEntry[]; templates: LibraryEntry[] } {
	const top: LibraryEntry[] = []
	if (opts.alert) {
		const rows = alertSections(lists).reduce((n, s) => n + s.items.length, 0)
		top.push({ key: ENTRY_ALERT, label: "For this alert", icon: "carbon:idea", count: String(rows), title: "Playbooks for this alert" })
	}
	top.push({
		key: ENTRY_SAVED,
		label: "Saved playbooks",
		icon: "carbon:save",
		count: countText(lists.shownSaved.length, lists.saved.length, lists.searching),
		title: "Saved playbooks"
	})
	top.push({ key: ENTRY_RUNS, label: "Recent runs", icon: "carbon:time", count: opts.runs, title: "Recent runs" })
	const templates: LibraryEntry[] = scenarioSections(lists).map(s => ({
		key: s.key,
		label: s.label,
		icon: SCENARIO_ICONS[s.key.replace(/^scenario:/, "")] ?? "carbon:folder",
		count: s.count,
		title: `Templates · ${s.label}`
	}))
	templates.push({ key: ENTRY_USECASES, label: "Shuffle use-cases", icon: "carbon:flow-connection", count: "", title: "Shuffle use-cases" })
	return { top, templates }
}

/** The entry opened until one is picked: the alert's when there is one, else the saved playbooks, else the first scenario. */
export function defaultEntry(nav: { top: LibraryEntry[]; templates: LibraryEntry[] }, savedCount: number): string {
	if (nav.top.some(e => e.key === ENTRY_ALERT)) return ENTRY_ALERT
	if (savedCount > 0) return ENTRY_SAVED
	return nav.templates.find(e => e.key !== ENTRY_USECASES)?.key ?? ENTRY_SAVED
}

export interface RowTile {
	/** A console category class suffix (`rbc-cat-<category>`). */
	category: "investigate" | "write" | "change" | "logic" | "playbook"
	icon: string
}

const TILE_RULES: readonly { tags: readonly string[]; tile: RowTile }[] = [
	{ tags: ["containment", "response", "quarantine", "isolation", "block"], tile: { category: "change", icon: "carbon:locked" } },
	{ tags: ["phishing", "identity", "notification", "email"], tile: { category: "write", icon: "carbon:email" } },
	{ tags: ["logic", "composition"], tile: { category: "logic", icon: "carbon:branch" } },
	{ tags: ["enrichment", "triage", "hunt", "endpoint", "pivot", "investigation"], tile: { category: "investigate", icon: "carbon:search" } },
	{ tags: ["shuffle", "any-tool"], tile: { category: "playbook", icon: "carbon:flow-connection" } }
]

/**
 * A row's tile. The list doesn't say which blocks a playbook holds, so the tile goes by what its tags say it is for
 * (containment before investigation: a playbook that changes something is marked as one); without a telling tag, the
 * plain flow tile.
 */
export function rowTile(tags: readonly string[] | null | undefined, template: boolean): RowTile {
	const named = new Set((tags ?? []).map(t => String(t).toLowerCase()))
	for (const rule of TILE_RULES) {
		if (rule.tags.some(t => named.has(t))) return rule.tile
	}
	return { category: template ? "write" : "playbook", icon: "carbon:flow" }
}
