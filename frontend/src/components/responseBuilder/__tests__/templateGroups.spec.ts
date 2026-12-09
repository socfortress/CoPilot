/**
 * PB-1: the Templates tab grouped by scenario (templateGroups.ts): the scenario a template's tags name, the group order
 * with Suggested first (the best fits, ranked and capped) and every template in its scenario group, counts before and
 * after a search, which groups are open and how a flip changes that, the word-by-word search over names, descriptions,
 * tags and their readable names, and how tags read on a chip.
 */
import type { PlaybookSummary } from "@/types/playbooks.d"
import { describe, expect, it } from "vitest"
import {
	DETECTION_KEY,
	DETECTION_LABEL,
	detectionOnly,
	GROUPING_MIN_TEMPLATES,
	groupTemplates,
	openByDefault,
	rankedSuggestions,
	SCENARIO_GROUPS,
	scenarioOf,
	SUGGESTED_KEY,
	SUGGESTED_LIMIT,
	tagLabel,
	templateMatches
} from "../templateGroups"

function tpl(slug: string, tags: string[], over: Partial<PlaybookSummary> = {}): PlaybookSummary {
	return {
		id: `template:${slug}`,
		name: slug.replace(/-/g, " "),
		description: `Description of ${slug}.`,
		tags,
		customer_code: null,
		enabled: true,
		is_template: true,
		node_count: 3,
		suggested: false,
		...over
	}
}

/** 16 templates over every scenario, two of them suggested. */
function pack(): PlaybookSummary[] {
	return [
		tpl("ioc-triage", ["enrichment", "scenario:general"], { suggested: true }),
		tpl("hash-triage", ["enrichment", "scenario:general"]),
		tpl("host-deep-dive", ["endpoint", "scenario:general"]),
		tpl("windows-suspicious-powershell", ["endpoint", "scenario:windows"], { suggested: true }),
		tpl("windows-persistence-review", ["hunt", "scenario:windows"]),
		tpl("linux-host-triage", ["endpoint", "scenario:linux"]),
		tpl("crowdstrike-detection-triage", ["response", "scenario:edr", "vendor:crowdstrike"], { description: "Isolate the host on the EDR." }),
		tpl("crowdstrike-critical-containment", ["response", "scenario:edr", "vendor:crowdstrike"]),
		tpl("defender-block-file-hash", ["response", "scenario:edr", "vendor:defender"]),
		tpl("o365-suspicious-sign-in", ["identity", "scenario:email-identity", "vendor:office365"]),
		tpl("duo-mfa-fatigue", ["identity", "scenario:email-identity", "vendor:duo"]),
		tpl("firewall-c2-block", ["response", "scenario:network", "vendor:sonicwall", "vendor:fortinet"]),
		tpl("suricata-ids-triage", ["triage", "scenario:network", "vendor:suricata"]),
		tpl("branch-and-rejoin", ["logic", "scenario:other"]),
		tpl("untagged", ["logic"]),
		tpl("unknown-scenario", ["SCENARIO:Mainframe"])
	]
}

describe("scenarioOf / tagLabel (PB-1)", () => {
	it("reads the scenario tag case-insensitively, and falls back to Other", () => {
		expect(scenarioOf(["triage", "scenario:windows"])).toBe("windows")
		expect(scenarioOf(["SCENARIO:Email-Identity"])).toBe("email-identity")
		expect(scenarioOf(["scenario:mainframe"])).toBe("other")
		expect(scenarioOf([])).toBe("other")
		expect(scenarioOf(undefined)).toBe("other")
	})

	it("names scenario and vendor tags, and leaves every other tag as it is", () => {
		expect(tagLabel("scenario:email-identity")).toBe("Email & identity")
		expect(tagLabel("vendor:crowdstrike")).toBe("CrowdStrike")
		expect(tagLabel("vendor:office365")).toBe("Office 365")
		expect(tagLabel("vendor:bitdefender")).toBe("Bitdefender")
		expect(tagLabel("vendor:nope")).toBe("vendor:nope")
		expect(tagLabel("enrichment")).toBe("enrichment")
		expect(SCENARIO_GROUPS.map(g => g.key)).toEqual(["general", "windows", "linux", "edr", "email-identity", "network", "other"])
	})
})

describe("templateMatches (PB-1)", () => {
	const cs = tpl("crowdstrike-detection-triage", ["response", "scenario:edr", "vendor:crowdstrike"], { description: "Isolate the host on the EDR." })

	it("needs every word, each found in the name, description, a tag or a tag's readable name", () => {
		expect(templateMatches(cs, "")).toBe(true)
		expect(templateMatches(cs, "   ")).toBe(true)
		expect(templateMatches(cs, "crowdstrike isolate")).toBe(true)
		expect(templateMatches(cs, "CROWDSTRIKE   Isolate")).toBe(true)
		expect(templateMatches(cs, "crowdstrike phishing")).toBe(false)
		expect(templateMatches(cs, "EDR vendors")).toBe(true) // the group's name
		const o365 = tpl("sign-in", ["identity", "vendor:office365", "scenario:email-identity"])
		expect(templateMatches(o365, "office 365")).toBe(true) // the vendor's name, not its key
		expect(templateMatches(o365, "email")).toBe(true)
		expect(templateMatches(o365, "linux")).toBe(false)
	})

	it("still finds what a whole-phrase search found", () => {
		expect(templateMatches(cs, "detection triage")).toBe(true)
		expect(templateMatches(cs, "on the edr")).toBe(true)
	})
})

describe("groupTemplates (PB-1)", () => {
	it("stays one flat list up to a dozen templates", () => {
		const few = pack().slice(0, GROUPING_MIN_TEMPLATES)
		const view = groupTemplates(few, few.slice(0, 3), "x", new Set())
		expect(view.grouped).toBe(false)
		expect(view.groups).toHaveLength(1)
		expect(view.groups[0].items.map(t => t.id)).toEqual(few.slice(0, 3).map(t => t.id))
		expect(view.groups[0].open).toBe(true)
	})

	it("puts Suggested first, then the scenarios in order, each template in its scenario group, empty groups left out", () => {
		const all = pack()
		const view = groupTemplates(all, all, "", new Set())
		expect(view.grouped).toBe(true)
		expect(view.groups.map(g => g.key)).toEqual([SUGGESTED_KEY, "general", "windows", "linux", "edr", "email-identity", "network", "other"])
		expect(view.groups[0].label).toBe("Suggested")
		expect(view.groups[0].items.map(t => t.id)).toEqual(["template:ioc-triage", "template:windows-suspicious-powershell"])
		expect(view.groups[0].limited).toBe(false)
		// every template is in exactly one scenario group, the suggested ones too
		const ids = view.groups.filter(g => g.key !== SUGGESTED_KEY).flatMap(g => g.items.map(t => t.id))
		expect(ids).toHaveLength(all.length)
		expect(new Set(ids).size).toBe(all.length)
		expect(view.groups.find(g => g.key === "general")?.items.map(t => t.id)).toContain("template:ioc-triage")
		const counts = Object.fromEntries(view.groups.map(g => [g.key, g.total]))
		expect(counts).toEqual({ suggested: 2, general: 3, windows: 2, linux: 1, edr: 3, "email-identity": 2, network: 2, other: 3 })
		// the order the rows came in is kept inside a group
		expect(view.groups.find(g => g.key === "edr")?.items.map(t => t.id)).toEqual([
			"template:crowdstrike-detection-triage",
			"template:crowdstrike-critical-containment",
			"template:defender-block-file-hash"
		])
		// untagged and unknown scenarios land in Other
		expect(view.groups.at(-1)?.items.map(t => t.id)).toEqual(["template:branch-and-rejoin", "template:untagged", "template:unknown-scenario"])
	})

	it("starts Suggested open and the scenarios closed, every matching group open while searching, and a flip reverses that", () => {
		const all = pack()
		expect([openByDefault(SUGGESTED_KEY, false), openByDefault("linux", false), openByDefault("linux", true)]).toEqual([true, false, true])
		const closed = groupTemplates(all, all, "", new Set())
		expect(closed.groups.filter(g => g.open).map(g => g.key)).toEqual([SUGGESTED_KEY])
		const opened = groupTemplates(all, all, "", new Set(["linux"]))
		expect(opened.groups.filter(g => g.open).map(g => g.key)).toEqual([SUGGESTED_KEY, "linux"])
		// Suggested can be closed by hand
		const noSuggested = groupTemplates(all, all, "", new Set([SUGGESTED_KEY, "linux"]))
		expect(noSuggested.groups.filter(g => g.open).map(g => g.key)).toEqual(["linux"])
		const shown = all.filter(t => templateMatches(t, "crowdstrike"))
		const searching = groupTemplates(all, shown, "crowdstrike", new Set())
		expect(searching.groups.map(g => [g.key, g.items.length, g.total, g.open])).toEqual([["edr", 2, 3, true]])
		// a flip while searching closes a matching group
		const flipped = groupTemplates(all, shown, "crowdstrike", new Set(["edr"]))
		expect(flipped.groups.map(g => [g.key, g.open])).toEqual([["edr", false]])
	})

	it("ranks Suggested by the server's fit, keeps ties in order, and lists only the best few", () => {
		const fits = Array.from({ length: SUGGESTED_LIMIT + 3 }, (_v, i) =>
			tpl(`fit-${String(i).padStart(2, "0")}`, ["enrichment", "scenario:general"], { suggested: true, suggest_score: i === 5 ? 104 : i === 9 ? 51 : 1 }))
		const all = [...pack().map(t => ({ ...t, suggested: false })), ...fits]
		expect(rankedSuggestions(all).slice(0, 3).map(t => t.id)).toEqual(["template:fit-05", "template:fit-09", "template:fit-00"])
		const view = groupTemplates(all, all, "", new Set())
		const suggested = view.groups[0]
		expect(suggested.key).toBe(SUGGESTED_KEY)
		expect(suggested.items).toHaveLength(SUGGESTED_LIMIT)
		expect(suggested.total).toBe(SUGGESTED_LIMIT + 3)
		expect(suggested.limited).toBe(true)
		expect(suggested.items.map(t => t.id).slice(0, 3)).toEqual(["template:fit-05", "template:fit-09", "template:fit-00"])
		// every one that fits is still in its scenario group
		expect(view.groups.find(g => g.key === "general")?.items.filter(t => t.suggested)).toHaveLength(SUGGESTED_LIMIT + 3)
		// a template without a score ranks after those with one
		expect(rankedSuggestions([tpl("a", [], { suggested: true }), tpl("b", [], { suggested: true, suggest_score: 2 })]).map(t => t.id)).toEqual([
			"template:b",
			"template:a"
		])
	})
	it("lists the detection's own template that isn't suggested in its own open group right after Suggested (PB-11)", () => {
		const all = pack().map(t =>
			t.id === "template:crowdstrike-detection-triage" ? { ...t, suggested: false, suggest_score: null, detection_match: true } : t
		)
		// a suggested template with the tag stays in Suggested only (it can launch)
		const withSuggestedMatch = all.map(t => (t.id === "template:ioc-triage" ? { ...t, detection_match: true } : t))
		expect(detectionOnly(withSuggestedMatch).map(t => t.id)).toEqual(["template:crowdstrike-detection-triage"])
		const view = groupTemplates(withSuggestedMatch, withSuggestedMatch, "", new Set())
		expect(view.groups.map(g => g.key).slice(0, 3)).toEqual([SUGGESTED_KEY, DETECTION_KEY, "general"])
		const det = view.groups[1]
		expect([det.label, det.items.map(t => t.id), det.total, det.open]).toEqual([DETECTION_LABEL, ["template:crowdstrike-detection-triage"], 1, true])
		expect(openByDefault(DETECTION_KEY, false)).toBe(true)
		// still in its scenario group too, and closable by hand
		expect(view.groups.find(g => g.key === "edr")?.items.map(t => t.id)).toContain("template:crowdstrike-detection-triage")
		expect(groupTemplates(all, all, "", new Set([DETECTION_KEY])).groups.find(g => g.key === DETECTION_KEY)?.open).toBe(false)
		// a search that doesn't match it leaves the group out; one that does counts it
		expect(groupTemplates(all, all.filter(t => templateMatches(t, "linux")), "linux", new Set()).groups.some(g => g.key === DETECTION_KEY)).toBe(false)
		const shown = all.filter(t => templateMatches(t, "crowdstrike"))
		const searching = groupTemplates(all, shown, "crowdstrike", new Set())
		expect(searching.groups.map(g => [g.key, g.items.length, g.total, g.open])).toEqual([
			[DETECTION_KEY, 1, 1, true],
			["edr", 2, 3, true]
		])
	})
})
