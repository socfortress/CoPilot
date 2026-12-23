/**
 * libraryNav: the library page's navigation and what each entry lists (pure). "For this alert" only with an alert,
 * holding the best fits, the detection's own templates that can't launch here and the saved playbooks that fit; one
 * entry per scenario that has templates; counts "n of m" while a search narrows them; every match section by section
 * for a search; the entry opened until one is picked; a row's tile from what its tags say it is for.
 */
import type { PlaybookSummary } from "@/types/playbooks.d"
import { describe, expect, it } from "vitest"
import { alertSections, countText, defaultEntry, ENTRY_ALERT, ENTRY_RUNS, ENTRY_SAVED, ENTRY_USECASES, navEntries, rowTile, SAVED_FIT_KEY, sectionsFor, VIEW_SEARCH } from "../libraryNav"
import { DETECTION_KEY, SUGGESTED_KEY, SUGGESTED_LIMIT } from "../templateGroups"

function row(id: string, tags: string[], over: Partial<PlaybookSummary> = {}): PlaybookSummary {
	return { id, name: id, description: "", tags, enabled: true, is_template: id.startsWith("template:"), node_count: 1, ...over }
}
function lists(templates: PlaybookSummary[], saved: PlaybookSummary[] = [], shown?: { templates?: PlaybookSummary[]; saved?: PlaybookSummary[] }) {
	return { templates, shownTemplates: shown?.templates ?? templates, saved, shownSaved: shown?.saved ?? saved, searching: !!shown }
}

const WIN = row("template:win", ["scenario:windows"], { suggested: true, suggest_score: 9 })
const LIN = row("template:lin", ["scenario:linux"])
const LOOSE = row("template:loose", ["logic"])
const MINE = row("7", [], { suggested: true })
const THEIRS = row("8", [])

describe("libraryNav: the navigation", () => {
	it("lists Saved playbooks, Recent runs, the scenarios that have templates (in order) and the use-cases", () => {
		const nav = navEntries(lists([LIN, WIN, LOOSE], [MINE, THEIRS]), { alert: false, runs: "12" })
		expect(nav.top.map(e => [e.key, e.label, e.count])).toEqual([
			[ENTRY_SAVED, "Saved playbooks", "2"],
			[ENTRY_RUNS, "Recent runs", "12"]
		])
		expect(nav.templates.map(e => [e.key, e.label, e.count, e.icon])).toEqual([
			["scenario:windows", "Windows", "1", "carbon:laptop"],
			["scenario:linux", "Linux", "1", "carbon:terminal"],
			["scenario:other", "Other", "1", "carbon:folder"],
			[ENTRY_USECASES, "Shuffle use-cases", "", "carbon:flow-connection"]
		])
		expect(nav.templates[0].title).toBe("Templates · Windows")
	})

	it("offers For this alert first only with an alert, counting the rows it lists", () => {
		const nav = navEntries(lists([LIN, WIN], [MINE, THEIRS]), { alert: true, runs: "0" })
		expect(nav.top[0]).toMatchObject({ key: ENTRY_ALERT, label: "For this alert", count: "2", title: "Playbooks for this alert" })
		expect(navEntries(lists([LIN], []), { alert: true, runs: "0" }).top[0].count).toBe("0")
	})

	it("counts n of m while a search narrows a list, and plainly when there is nothing to narrow", () => {
		expect(countText(3, 16, false)).toBe("16")
		expect(countText(3, 16, true)).toBe("3 of 16")
		expect(countText(0, 0, true)).toBe("0")
		const nav = navEntries(lists([LIN, WIN], [], { templates: [LIN] }), { alert: false, runs: "0" })
		expect(nav.templates.map(e => e.count)).toEqual(["0 of 1", "1 of 1", ""])
		expect(nav.top[0].count).toBe("0")
	})

	it("opens on the alert's entry, else the saved playbooks, else the first scenario", () => {
		const withAlert = navEntries(lists([WIN], [MINE]), { alert: true, runs: "0" })
		expect(defaultEntry(withAlert, 1)).toBe(ENTRY_ALERT)
		const plain = navEntries(lists([LIN, WIN], [THEIRS]), { alert: false, runs: "0" })
		expect(defaultEntry(plain, 1)).toBe(ENTRY_SAVED)
		expect(defaultEntry(plain, 0)).toBe("scenario:windows")
		// nothing listed at all: the saved playbooks (their empty or loading line)
		expect(defaultEntry(navEntries(lists([]), { alert: false, runs: "0" }), 0)).toBe(ENTRY_SAVED)
	})
})

describe("libraryNav: what an entry lists", () => {
	it("for this alert: the best fits, the detection's own that can't launch here, the saved playbooks that fit", () => {
		const demoted = row("template:demoted", ["scenario:windows"], { detection_match: true, suggested: false })
		const sections = alertSections(lists([LIN, WIN, demoted], [MINE, THEIRS]))
		expect(sections.map(s => [s.key, s.label, s.count, s.items.map(p => p.id), !!s.saved])).toEqual([
			[SUGGESTED_KEY, "Suggested for this alert", "1", ["template:win"], false],
			[DETECTION_KEY, "Matches this alert's detection", "1", ["template:demoted"], false],
			[SAVED_FIT_KEY, "Saved playbooks that fit", "1", ["7"], true]
		])
		// nothing fits: no section at all
		expect(alertSections(lists([LIN], [THEIRS]))).toEqual([])
	})

	it("suggested lists the best few by score and says how many fit", () => {
		const many = Array.from({ length: SUGGESTED_LIMIT + 3 }, (_, i) => row(`template:f${i}`, ["scenario:windows"], { suggested: true, suggest_score: i }))
		const [suggested] = alertSections(lists(many))
		expect(suggested.items).toHaveLength(SUGGESTED_LIMIT)
		expect(suggested.items[0].id).toBe(`template:f${SUGGESTED_LIMIT + 2}`)
		expect(suggested.count).toBe(`${SUGGESTED_LIMIT} of ${SUGGESTED_LIMIT + 3}`)
		expect(suggested.note).toContain(`All ${SUGGESTED_LIMIT + 3} that fit are tagged with the reason in their scenario.`)
	})

	it("saved playbooks and a scenario each list their own rows, with their head even when the search keeps none", () => {
		const all = lists([LIN, WIN], [MINE, THEIRS])
		expect(sectionsFor(ENTRY_SAVED, all).map(s => [s.label, s.count, s.items.length, s.saved])).toEqual([["Saved playbooks", "2", 2, true]])
		expect(sectionsFor("scenario:linux", all).map(s => [s.label, s.count, s.items.map(p => p.id)])).toEqual([["Linux", "1", ["template:lin"]]])
		const narrowed = lists([LIN, WIN], [MINE], { templates: [WIN], saved: [] })
		expect(sectionsFor("scenario:linux", narrowed).map(s => [s.count, s.items.length])).toEqual([["0 of 1", 0]])
		expect(sectionsFor(ENTRY_SAVED, narrowed).map(s => [s.count, s.items.length])).toEqual([["0 of 1", 0]])
		// Recent runs and the use-cases list no playbooks
		expect(sectionsFor(ENTRY_RUNS, all)).toEqual([])
		expect(sectionsFor(ENTRY_USECASES, all)).toEqual([])
	})

	it("a search lists every match: the saved playbooks, then each scenario with one, never an empty section", () => {
		const found = lists([LIN, WIN, LOOSE], [MINE, THEIRS], { templates: [LIN, LOOSE], saved: [THEIRS] })
		expect(sectionsFor(VIEW_SEARCH, found).map(s => [s.label, s.count, s.items.map(p => p.id)])).toEqual([
			["Saved playbooks", "1 of 2", ["8"]],
			["Linux", "1 of 1", ["template:lin"]],
			["Other", "1 of 1", ["template:loose"]]
		])
		expect(sectionsFor(VIEW_SEARCH, lists([LIN], [MINE], { templates: [], saved: [] }))).toEqual([])
	})
})

describe("libraryNav: a row's tile", () => {
	it("goes by what the tags say the playbook is for, a change before an investigation", () => {
		expect(rowTile(["endpoint", "response", "containment"], true)).toEqual({ category: "change", icon: "carbon:locked" })
		expect(rowTile(["Phishing", "enrichment"], true)).toEqual({ category: "write", icon: "carbon:email" })
		expect(rowTile(["logic"], true)).toEqual({ category: "logic", icon: "carbon:branch" })
		expect(rowTile(["enrichment", "scenario:general"], true)).toEqual({ category: "investigate", icon: "carbon:search" })
		expect(rowTile(["shuffle", "any-tool"], true)).toEqual({ category: "playbook", icon: "carbon:flow-connection" })
	})

	it("without a telling tag: the plain flow tile, a saved playbook's in the playbook tone", () => {
		expect(rowTile(["scenario:windows"], true)).toEqual({ category: "write", icon: "carbon:flow" })
		expect(rowTile([], false)).toEqual({ category: "playbook", icon: "carbon:flow" })
		expect(rowTile(null, false)).toEqual({ category: "playbook", icon: "carbon:flow" })
	})
})
