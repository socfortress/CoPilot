// PB-1: the library's Templates tab grouped by scenario, and its search. Pure: no Vue, no I/O.
//
// Every starter template carries one `scenario:<key>` tag and, when written for one product, `vendor:<key>` tags
// (backend/app/playbooks/domain/scenarios.py: SCENARIOS and VENDORS, mirrored here: change both together). Past
// GROUPING_MIN_TEMPLATES the tab shows "Suggested" first (the best SUGGESTED_LIMIT fits for the alert, ranked by the
// server's suggest_score), then one collapsible group per scenario with its count, holding every template of that
// scenario (the suggested ones too). PB-11: a template the alert's detection names but that isn't suggested (its
// Shuffle step can't run here) gets its own group right after Suggested. Suggested and that group start open, the
// scenarios closed; while a search is typed every group with a match starts open and counts "n of m". A header click flips its group from that start (the caller keeps one
// set of flips for browsing and another for the search in progress). Template names, descriptions and tags are
// untrusted text: callers show them as text, never as markup.
import type { PlaybookSummary } from "@/types/playbooks.d"

export const SCENARIO_PREFIX = "scenario:"
export const VENDOR_PREFIX = "vendor:"

/** The scenario groups, in the order shown ("other" last). domain/scenarios.py SCENARIOS. */
export const SCENARIO_GROUPS: readonly { key: string; label: string }[] = [
	{ key: "general", label: "General" },
	{ key: "windows", label: "Windows" },
	{ key: "linux", label: "Linux" },
	{ key: "edr", label: "EDR vendors" },
	{ key: "email-identity", label: "Email & identity" },
	{ key: "network", label: "Network" },
	{ key: "other", label: "Other" }
]

/** The group that lists the best fits for the alert: first, and open until closed by hand. */
export const SUGGESTED_KEY = "suggested"
export const SUGGESTED_LABEL = "Suggested"
/**
 * PB-11: the group that lists the templates the alert's own detection names but that aren't suggested (their Shuffle
 * step can't run for this customer, so a launch would be refused): right after Suggested, open until closed by hand, so
 * the template the detection points to is never only inside a closed scenario group.
 */
export const DETECTION_KEY = "detection"
export const DETECTION_LABEL = "Matches this alert's detection"
/** How many of the templates that fit the alert Suggested lists (the best first). Each stays in its scenario group. */
export const SUGGESTED_LIMIT = 8
/** Up to this many templates the tab stays one flat list. */
export const GROUPING_MIN_TEMPLATES = 12

/** A vendor tag's readable name. domain/scenarios.py VENDORS. */
export const VENDOR_LABELS: Readonly<Record<string, string>> = {
	crowdstrike: "CrowdStrike",
	defender: "Microsoft Defender",
	sentinelone: "SentinelOne",
	carbonblack: "Carbon Black",
	huntress: "Huntress",
	sophos: "Sophos",
	bitdefender: "Bitdefender",
	office365: "Office 365",
	mimecast: "Mimecast",
	duo: "Duo",
	beyondtrust: "BeyondTrust",
	sonicwall: "SonicWall",
	fortinet: "Fortinet",
	suricata: "Suricata",
	waf: "WAF",
	darktrace: "Darktrace",
	velociraptor: "Velociraptor",
	uba: "UBA"
}

const SCENARIO_LABELS: Readonly<Record<string, string>> = Object.fromEntries(SCENARIO_GROUPS.map(g => [g.key, g.label]))

function suffix(tag: string, prefix: string): string | null {
	return tag.toLowerCase().startsWith(prefix) ? tag.slice(prefix.length).trim().toLowerCase() : null
}

/** How a tag reads on a chip: a scenario or vendor tag by its name, any other tag as it is. */
export function tagLabel(tag: string): string {
	const scenario = suffix(tag, SCENARIO_PREFIX)
	if (scenario !== null && SCENARIO_LABELS[scenario]) return SCENARIO_LABELS[scenario]
	const vendor = suffix(tag, VENDOR_PREFIX)
	if (vendor !== null && VENDOR_LABELS[vendor]) return VENDOR_LABELS[vendor]
	return tag
}

/** The scenario group a template's tags name (case-insensitive); "other" when none or an unknown one. */
export function scenarioOf(tags: readonly string[] | null | undefined): string {
	for (const tag of tags ?? []) {
		const key = suffix(tag, SCENARIO_PREFIX)
		if (key !== null && SCENARIO_LABELS[key]) return key
	}
	return "other"
}

/**
 * Whether a library row matches the search: every word typed is found, case-insensitively, in its name, its
 * description, one of its tags or a tag's readable name ("crowdstrike isolate", "email"). A blank search matches all.
 */
export function templateMatches(p: Pick<PlaybookSummary, "name" | "description" | "tags">, query: string): boolean {
	const words = query.toLowerCase().split(/\s+/).filter(Boolean)
	if (!words.length) return true
	const tags = p.tags ?? []
	const haystack = [p.name ?? "", p.description ?? "", ...tags, ...tags.map(tagLabel)].map(s => String(s).toLowerCase())
	return words.every(w => haystack.some(h => h.includes(w)))
}

export interface TemplateGroup {
	key: string
	label: string
	/** The rows shown (the ones the search kept), in the order they came (Suggested: best fit first, at most SUGGESTED_LIMIT). */
	items: PlaybookSummary[]
	/** The group's size before the search ("n of m"); for Suggested, every template that fits the alert. */
	total: number
	open: boolean
	/** Suggested only: more templates fit than it lists (the rest are marked Suggested in their scenario groups). */
	limited?: boolean
}

export interface TemplateView {
	/** False up to GROUPING_MIN_TEMPLATES templates: one flat list, no headers. */
	grouped: boolean
	groups: TemplateGroup[]
}

/** The suggested templates of `list`, best fit first (`suggest_score`, higher first; ties keep their order). */
export function rankedSuggestions(list: readonly PlaybookSummary[]): PlaybookSummary[] {
	return list
		.map((p, i) => ({ p, i }))
		.filter(({ p }) => p.suggested)
		.sort((a, b) => (b.p.suggest_score ?? 0) - (a.p.suggest_score ?? 0) || a.i - b.i)
		.map(({ p }) => p)
}

/** PB-11: the templates the alert's detection names that aren't suggested (a Shuffle step that can't run here), in order. */
export function detectionOnly(list: readonly PlaybookSummary[]): PlaybookSummary[] {
	return list.filter(p => p.detection_match === true && !p.suggested)
}

/** Whether a group starts open: Suggested and the detection's own always, a scenario only while a search is typed. */
export function openByDefault(key: string, searching: boolean): boolean {
	return key === SUGGESTED_KEY || key === DETECTION_KEY || searching
}

/**
 * The Templates tab: `all` the templates listed, `shown` those the search kept (a subset, in order), `query` the search
 * and `flipped` the groups the analyst flipped from their start (`openByDefault`). Grouped: Suggested first (the best
 * SUGGESTED_LIMIT fits), then the detection's own templates that aren't suggested (PB-11), then the scenarios in order,
 * each holding every template of its scenario; a group with nothing shown is left out. Flat: one group holding `shown`.
 */
export function groupTemplates(
	all: readonly PlaybookSummary[],
	shown: readonly PlaybookSummary[],
	query: string,
	flipped: ReadonlySet<string>
): TemplateView {
	if (all.length <= GROUPING_MIN_TEMPLATES) {
		return { grouped: false, groups: [{ key: "all", label: "", items: [...shown], total: all.length, open: true }] }
	}
	const searching = query.trim().length > 0
	const open = (key: string) => openByDefault(key, searching) !== flipped.has(key)
	const groups: TemplateGroup[] = []
	const fits = rankedSuggestions(all)
	const suggested = rankedSuggestions(shown)
	if (suggested.length) {
		// The best few rows, not a text cut: every template that fits is also in its scenario group, marked Suggested.
		const items = suggested.slice(0, SUGGESTED_LIMIT) // rb-allow-slice: a list of rows, not text
		groups.push({
			key: SUGGESTED_KEY,
			label: SUGGESTED_LABEL,
			items,
			total: fits.length,
			open: open(SUGGESTED_KEY),
			limited: suggested.length > items.length
		})
	}
	// PB-11: the detection's own template that can't launch here yet, never left only in a closed scenario group
	const detected = detectionOnly(shown)
	if (detected.length) {
		groups.push({ key: DETECTION_KEY, label: DETECTION_LABEL, items: detected, total: detectionOnly(all).length, open: open(DETECTION_KEY) })
	}
	for (const { key, label } of SCENARIO_GROUPS) {
		const items = shown.filter(p => scenarioOf(p.tags) === key)
		if (!items.length) continue
		const total = all.filter(p => scenarioOf(p.tags) === key).length
		groups.push({ key, label, items, total, open: open(key) })
	}
	return { grouped: true, groups }
}
