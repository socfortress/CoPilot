// PB-1: which scenario a template belongs to, which ones fit the alert, and the library's search. Pure: no Vue, no I/O.
//
// Every starter template carries one `scenario:<key>` tag and, when written for one product, `vendor:<key>` tags
// (backend/app/playbooks/domain/scenarios.py: SCENARIOS and VENDORS, mirrored here: change both together). The library's
// sections built from them are libraryNav.ts's. Template names, descriptions and tags are untrusted text: callers show
// them as text, never as markup.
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

/** The section that lists the best fits for the alert: first. */
export const SUGGESTED_KEY = "suggested"
/**
 * PB-11: the section that lists the templates the alert's own detection names but that aren't suggested (their Shuffle
 * step can't run for this customer, so a launch would be refused): right after Suggested, so the template the detection
 * points to is never only in its scenario.
 */
export const DETECTION_KEY = "detection"
export const DETECTION_LABEL = "Matches this alert's detection"
/** How many of the templates that fit the alert Suggested lists (the best first). Each stays in its scenario group. */
export const SUGGESTED_LIMIT = 8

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
