/**
 * SB-27D: the pure half of Shuffle's use-cases offered as templates (shuffleUsecases.ts): the answer read defensively,
 * the "SIEM → Cases" labels, where CoPilot cut a text, the footer lines, the category chips and what a failure means (the
 * body's `message` always first). The mirrored fixed texts are read from the backend's own source so they can't drift.
 */
import type { ShuffleCategory } from "@/types/playbooks.d"
import { readFileSync } from "node:fs"
import { join } from "node:path"
import { describe, expect, it } from "vitest"
import { SHARED_ORG_TEXT } from "../shuffle"
import {
	CACHED_TEXT,
	coversText,
	cutNote,
	kindLabel,
	kindPair,
	notOfferedMatches,
	readAtText,
	REMEMBERED_SECONDS,
	starterName,
	usecaseCache,
	usecaseChips,
	USECASES_FAILED_TEXT,
	USECASES_RATE_LIMITED,
	USECASES_TOO_LARGE,
	USECASES_UNSUPPORTED,
	usecasesFailure,
	usecasesFooter,
	usecasesView,
	usecaseTemplateMatches
} from "../shuffleUsecases"
import { pyText } from "./fixtures/backendTexts"

const USECASES_PY = readFileSync(join(__dirname, "../../../../../backend/app/playbooks/domain/shuffle_usecases.py"), "utf8").replace(/\r\n/g, "\n")

const GRAPH = { nodes: [{ id: "case", type: "case_from_alert", inputs: {} }], edges: [] }

function tpl(over: Record<string, unknown> = {}) {
	return {
		id: "shuffle-usecase:case",
		name: "Open a case from the alert",
		description: "Escalate the alert.",
		tags: ["shuffle", "usecase"],
		customer_code: null,
		enabled: true,
		is_template: true,
		node_count: 2,
		requires_shuffle_apps: [],
		requires_shuffle_categories: [],
		graph: GRAPH,
		source: "shuffle_usecase",
		based_on: null,
		usecases: [{ name: "Alert to case", group: "Cases", description: "d", type: "siem", last: "cases" }],
		...over
	}
}

function answer(over: Record<string, unknown> = {}) {
	return {
		success: true,
		message: "",
		templates: [tpl()],
		not_offered: [],
		listed: 3,
		dropped: 0,
		duplicates: 0,
		truncated: false,
		cached: false,
		note: "A note",
		checked_at: "2026-12-01T10:00:00Z",
		text_limits: { name: 100, group: 60, description: 500, type: 40, last: 40 },
		...over
	}
}

function refusal(status: number, data: Record<string, unknown>, headers: Record<string, string> = {}) {
	return Object.assign(new Error("x"), { response: { status, data, headers } })
}

describe("usecasesView (SB-27D)", () => {
	it("keeps a well-formed answer and fills defaults", () => {
		const v = usecasesView(answer())
		expect(v?.templates).toHaveLength(1)
		expect(v?.templates[0].usecases[0]).toEqual({
			name: "Alert to case",
			group: "Cases",
			description: "d",
			type: "siem",
			last: "cases",
			name_cut: false,
			group_cut: false,
			description_cut: false,
			type_cut: false,
			last_cut: false
		})
		expect(v?.templates[0].graph).toBe(GRAPH)
		expect(v?.templates[0].shuffle_missing_categories).toBeNull()
		expect(v?.listed).toBe(3)
		expect(v?.note).toBe("A note")
		expect(v?.textLimits.description).toBe(500)
		expect(usecasesView(null)).toBeNull()
		expect(usecasesView("x")).toBeNull()
	})

	it("drops a template outside the use-case prefix or without a graph, and starter links that aren't starters", () => {
		const v = usecasesView(
			answer({
				templates: [
					tpl({ id: "template:shuffle-any-communication-notify" }),
					tpl({ id: "12" }),
					tpl({ id: "shuffle-usecase:x", graph: { nodes: [] } }),
					tpl({ id: "shuffle-usecase:y", graph: null }),
					tpl({ id: "shuffle-usecase:notify", based_on: "12" }),
					tpl({ id: "shuffle-usecase:intel", based_on: "template:shuffle-any-intel-ioc-lookup", usecases: [{ group: "g" }, null, { name: "ok" }] })
				],
				not_offered: [
					{ name: "EDR", reason: "r", code: "usecase_action_unspecified", suggested_template: "http://evil" },
					{ name: "net", reason: "r2", suggested_template: "template:shuffle-any-network-block-ip" },
					{ reason: "no name" },
					{ name: "no reason" },
					"junk"
				],
				text_limits: { name: 100, group: "x", last: -1 }
			})
		)
		expect(v?.templates.map(t => t.id)).toEqual(["shuffle-usecase:notify", "shuffle-usecase:intel"])
		expect(v?.templates[0].based_on).toBeNull()
		expect(v?.templates[1].based_on).toBe("template:shuffle-any-intel-ioc-lookup")
		expect(v?.templates[1].usecases.map(u => u.name)).toEqual(["ok"])
		expect(v?.notOffered.map(n => [n.name, n.suggested_template])).toEqual([
			["EDR", null],
			["net", "template:shuffle-any-network-block-ip"]
		])
		expect(v?.textLimits).toEqual({ name: 100 })
	})
})

describe("labels and notes (SB-27D)", () => {
	it("names Shuffle's categories, keeps an unknown one as sent, and says when none is given", () => {
		expect(kindPair("siem", "cases")).toBe("SIEM → Cases")
		expect(kindPair("edr", "communication")).toBe("EDR → Communication")
		expect(kindLabel("Ticketing")).toBe("Ticketing")
		expect(kindLabel(null)).toBe("not given")
	})

	it("matches only CoPilot's own labels, never a name an object inherits", () => {
		for (const k of ["constructor", "toString", "valueOf", "hasOwnProperty", "__proto__", "__defineGetter__"]) {
			expect(kindLabel(k)).toBe(k)
			expect(typeof kindLabel(k)).toBe("string")
		}
		expect(kindPair("constructor", "__proto__")).toBe("constructor → __proto__")
		expect(kindLabel("SIEM")).toBe("SIEM")
		expect(kindLabel("Cases")).toBe("Cases")
	})

	it("counts the use-cases a template covers, singular and plural", () => {
		expect(coversText(1)).toBe("Covers 1 Shuffle use-case")
		expect(coversText(3)).toBe("Covers 3 Shuffle use-cases")
		expect(coversText(0)).toBe("Covers 0 Shuffle use-cases")
	})

	it("says when the list was read as a clock time, never as a claim that goes stale", () => {
		const iso = "2026-12-01T10:07:00Z"
		const d = new Date(iso)
		const at = `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`
		expect(readAtText({ cached: false, checkedAt: iso })).toBe(`Read from Shuffle at ${at}`)
		expect(readAtText({ cached: true, checkedAt: iso })).toBe(`Read at ${at} from CoPilot's copy of Shuffle's list (kept 5 minutes)`)
		expect(readAtText({ cached: true, checkedAt: null })).toBe(CACHED_TEXT)
		expect(readAtText({ cached: false, checkedAt: "not a time" })).toBe("")
		expect(CACHED_TEXT).not.toMatch(/last 5 minutes/)
	})

	it("says where CoPilot cut a field, with its limit when known", () => {
		expect(cutNote("description", { description: 500 })).toBe("Cut by CoPilot at 500 characters")
		expect(cutNote("group", {})).toBe("Cut by CoPilot")
	})

	it("lists what Shuffle listed, repeats, malformed ones, a cut list and the cache (the note apart)", () => {
		const base = usecasesView(answer())
		if (!base) throw new Error("no view")
		expect(usecasesFooter(base)).toEqual(["Shuffle listed 3 use-cases", readAtText(base)])
		expect(usecasesFooter({ ...base, checkedAt: null })).toEqual(["Shuffle listed 3 use-cases"])
		const all = usecasesView(answer({ listed: 1, duplicates: 2, dropped: 1, truncated: true, cached: true }))
		if (!all) throw new Error("no view")
		const lines = usecasesFooter(all)
		expect(lines[0]).toBe("Shuffle listed 1 use-case")
		expect(lines).toContain("2 repeated use-cases counted once")
		expect(lines).toContain("1 malformed use-case skipped")
		expect(lines.some(l => l.startsWith("Shuffle listed more than CoPilot reads"))).toBe(true)
		expect(lines[lines.length - 1]).toBe(readAtText(all))
		expect(lines[lines.length - 1]).toMatch(/^Read at \d\d:\d\d from CoPilot's copy/)
		expect(lines).not.toContain("A note")
	})

	it("finds a starter's name in the library listed", () => {
		const templates = [{ id: "template:a", name: "Starter A" }]
		expect(starterName("template:a", templates)).toBe("Starter A")
		expect(starterName("template:b", templates)).toBeNull()
		expect(starterName(null, templates)).toBeNull()
	})
})

describe("the library search (SB-27D)", () => {
	it("matches a template by its name, description, tags or a use-case's name or group, in any case", () => {
		const t = usecasesView(answer())?.templates[0]
		const u = t?.usecases[0]
		if (!t || !u) throw new Error("no template")
		const withUsecase = { ...t, usecases: [{ ...u, name: "Alert to Ticket", group: "Triage Group" }] }
		expect(usecaseTemplateMatches(t, "")).toBe(true)
		expect(usecaseTemplateMatches(t, "   ")).toBe(true)
		expect(usecaseTemplateMatches(t, null)).toBe(true)
		expect(usecaseTemplateMatches(t, "OPEN A CASE")).toBe(true)
		expect(usecaseTemplateMatches(t, "escalate")).toBe(true)
		expect(usecaseTemplateMatches(t, "usecase")).toBe(true)
		expect(usecaseTemplateMatches(withUsecase, "ticket")).toBe(true)
		expect(usecaseTemplateMatches(withUsecase, "triage group")).toBe(true)
		expect(usecaseTemplateMatches(withUsecase, "nothing like it")).toBe(false)
	})

	it("matches a not-offered use-case by its name or group", () => {
		const n = { name: "Isolate on EDR", group: "Respond", type: "siem", last: "edr", name_cut: false, group_cut: false, type_cut: false, last_cut: false, code: "x", reason: "r", suggested_template: null }
		expect(notOfferedMatches(n, "isolate")).toBe(true)
		expect(notOfferedMatches(n, "RESPOND")).toBe(true)
		expect(notOfferedMatches(n, "r")).toBe(true)
		expect(notOfferedMatches(n, "ticket")).toBe(false)
		expect(notOfferedMatches(n, "")).toBe(true)
	})
})

describe("usecaseChips (SB-27D)", () => {
	it("marks the categories the server says this customer's Shuffle has no tool for", () => {
		const t = usecasesView(answer({ templates: [tpl({ requires_shuffle_categories: ["Communication", "Intel"], shuffle_missing_categories: ["Communication"] })] }))
			?.templates[0]
		if (!t) throw new Error("no template")
		const { chips, missingTools } = usecaseChips(t, null)
		expect(chips.map(c => [c.name, c.missing])).toEqual([
			["Communication", true],
			["Intel", false]
		])
		expect(missingTools).toHaveLength(1)
	})

	it("falls back to the catalogue already read when the server makes no claim", () => {
		const u = usecasesView(answer({ templates: [tpl({ requires_shuffle_categories: ["EDR"], shuffle_missing_categories: null })] }))?.templates[0]
		if (!u) throw new Error("no template")
		const live: ShuffleCategory[] = [{ category: "EDR", key: "edr", app_id: null, app_name: null, app_installed: false }]
		expect(usecaseChips(u, live).chips[0].missing).toBe(true)
		expect(usecaseChips(u, null).chips[0].missing).toBe(false)
	})
})

describe("usecasesFailure (SB-27D): message first", () => {
	it("a shared org: SB-1D's text, the section blocked, no retry", () => {
		const f = usecasesFailure(refusal(409, { success: false, message: "Shared org, said by the server", code: "shuffle_org_shared" }))
		expect(f).toEqual({ kind: "shared", message: "Shared org, said by the server", retryable: false, holdSeconds: null, blocks: true })
		expect(usecasesFailure(refusal(409, { code: "shuffle_org_shared" })).message).toBe(SHARED_ORG_TEXT)
	})

	it("no Shuffle: its text, blocked, no retry", () => {
		const f = usecasesFailure(refusal(409, { success: false, message: "No Shuffle for acme", code: "no_shuffle" }))
		expect(f).toMatchObject({ kind: "no_shuffle", message: "No Shuffle for acme", retryable: false, blocks: true })
	})

	it("a rate limit waits retry_after_seconds, its message first", () => {
		const f = usecasesFailure(refusal(503, { success: false, message: "Slow down", code: "shuffle_rate_limited", retry_after_seconds: 12 }))
		expect(f).toEqual({ kind: "rate_limited", message: "Slow down", retryable: true, holdSeconds: 12, blocks: false })
		expect(usecasesFailure(refusal(503, { code: "shuffle_rate_limited", retry_after_seconds: 3 })).message).toBe(USECASES_RATE_LIMITED)
	})

	it("an unconfirmed org is retryable at once (the server never remembers it)", () => {
		const f = usecasesFailure(refusal(502, { success: false, message: "Can't tell", code: "shuffle_org_unconfirmed" }))
		expect(f).toMatchObject({ kind: "unconfirmed", message: "Can't tell", retryable: true, holdSeconds: null, blocks: false })
	})

	it("shuffle_failed is retryable after the server's 30 s memory", () => {
		const f = usecasesFailure(refusal(502, { success: false, message: "Shuffle failed", code: "shuffle_failed" }))
		expect(f).toMatchObject({ kind: "failed", message: "Shuffle failed", retryable: true, holdSeconds: REMEMBERED_SECONDS })
	})

	it("no use-case list and a list too large: the server's message, else the fixed text, 30 s", () => {
		expect(usecasesFailure(refusal(502, { success: false, message: "Server says none", code: "shuffle_usecases_unsupported" }))).toMatchObject({
			kind: "unsupported",
			message: "Server says none",
			retryable: true,
			holdSeconds: REMEMBERED_SECONDS
		})
		expect(usecasesFailure(refusal(502, { code: "shuffle_usecases_unsupported" })).message).toBe(USECASES_UNSUPPORTED)
		expect(usecasesFailure(refusal(502, { code: "shuffle_usecases_too_large" }))).toMatchObject({
			kind: "too_large",
			message: USECASES_TOO_LARGE,
			holdSeconds: REMEMBERED_SECONDS
		})
	})

	it("a timeout or a network error is retryable at once; a customer refusal is not retryable", () => {
		const timeout = usecasesFailure(Object.assign(new Error("t"), { code: "ECONNABORTED" }))
		expect(timeout.message.startsWith("Timed out after")).toBe(true)
		expect(timeout).toMatchObject({ kind: "failed", retryable: true, holdSeconds: null })
		expect(usecasesFailure(new Error("down"))).toMatchObject({ kind: "failed", message: USECASES_FAILED_TEXT, holdSeconds: null })
		expect(usecasesFailure(refusal(403, { success: false, message: "Not your customer", code: "customer_refused" }))).toMatchObject({
			kind: "customer",
			message: "Not your customer",
			retryable: false,
			blocks: false
		})
	})
})

describe("mirrors and the session cache (SB-27D)", () => {
	it("the fallback texts are the backend's own", () => {
		expect(USECASES_UNSUPPORTED).toBe(pyText("USECASES_UNSUPPORTED", USECASES_PY))
		expect(USECASES_TOO_LARGE).toBe(pyText("USECASES_TOO_LARGE", USECASES_PY))
		expect(USECASES_RATE_LIMITED).toBe(pyText("USECASES_RATE_LIMITED", USECASES_PY))
		expect(pyText("USECASE_ID_PREFIX", USECASES_PY)).toBe("shuffle-usecase:")
	})

	it("keeps one map per builder handle", () => {
		const a = {}
		const b = {}
		usecaseCache(a).set("acme", {})
		expect(usecaseCache(a).has("acme")).toBe(true)
		expect(usecaseCache(b).has("acme")).toBe(false)
	})
})
