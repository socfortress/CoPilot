/** The criticality rules (#1434): what the editor sends, what it refuses, and a rule and its review in words. */
import type { AssetContextOptions } from "@/types/agents"
import type { CriticalityRule, RuleReview, RuleReviewGroup } from "@/types/criticality-rules"
import { describe, expect, it } from "vitest"
import { UNSAFE_TEXT } from "../../assetContext/assetContext"
import {
	alertsText,
	bodyFrom,
	changeText,
	countText,
	draftFrom,
	draftProblems,
	MAX_TAGS,
	namesText,
	ruleLimits,
	tagChoices
} from "../rules"

const RULE: CriticalityRule = {
	id: 3,
	name: "Database servers",
	level: "Critical",
	tags: [
		{ key: "database", value: "" },
		{ key: "env", value: "prod" }
	],
	servers_only: true,
	listening_only: true,
	customer_scope: "except",
	customer_codes: ["ACME"],
	enabled: false,
	version: 2,
	updated_at: null,
	updated_by: null,
	matching: 14,
	setting: 9
}

const NEW = { ...draftFrom(null), name: "PCI", level: "High" as const, tags: ["pci"] }

describe("what the editor sends", () => {
	it("is a stored rule's own fields, and nothing else", () => {
		const { id, version, updated_at, updated_by, matching, setting, ...body } = RULE
		expect([id, version, updated_at, updated_by, matching, setting]).toHaveLength(6)
		expect(bodyFrom(draftFrom(RULE))).toEqual(body)
	})

	it("is a new rule that is on and covers every customer", () => {
		expect(bodyFrom({ ...NEW, name: "  PCI   scope ", tags: ["pci", "env = prod"] })).toEqual({
			name: "PCI scope",
			level: "High",
			tags: [
				{ key: "pci", value: "" },
				{ key: "env", value: "prod" }
			],
			servers_only: false,
			listening_only: false,
			customer_scope: "all",
			customer_codes: [],
			enabled: true
		})
	})

	it("is nothing while a name, a level, a tag or the customers are missing", () => {
		expect(bodyFrom(draftFrom(null))).toBeNull()
		for (const missing of [{ name: " " }, { level: null }, { tags: [] }, { customer_scope: "only" as const }]) {
			expect(bodyFrom({ ...NEW, ...missing }), JSON.stringify(missing)).toBeNull()
		}
	})

	it("names no customer once the rule covers them all", () => {
		expect(bodyFrom({ ...NEW, customer_scope: "only", customer_codes: ["ACME"] })?.customer_codes).toEqual(["ACME"])
		expect(bodyFrom({ ...NEW, customer_scope: "all", customer_codes: ["ACME"] })?.customer_codes).toEqual([])
	})

	it("is refused field by field before it is sent", () => {
		expect(draftProblems(NEW)).toEqual({})
		expect(draftProblems({ ...NEW, name: "<b>PCI</b>" })).toEqual({ name: UNSAFE_TEXT })
		expect(draftProblems({ ...NEW, tags: ["pci", "=prod"] }).tags).toBeTruthy()
		const many = Array.from({ length: MAX_TAGS + 1 }, (_, index) => `tag ${index}`)
		expect(draftProblems({ ...NEW, tags: many })).toEqual({ tags: `At most ${MAX_TAGS} tags` })
		expect(draftProblems({ ...NEW, tags: many.slice(1) })).toEqual({})
	})

	it("offers every automatic tag, its key alone too, and the tags in use, each once", () => {
		const automatic = [
			{ key: "database", value: "SQL Server" },
			{ key: "database", value: "PostgreSQL" },
			{ key: "public-ip", value: "" }
		]
		const inUse = {
			tags: [{ key: "PCI", values: [] }],
			automatic_tags: [{ key: "Database", values: ["PostgreSQL"] }]
		} as unknown as AssetContextOptions
		expect(tagChoices(automatic, inUse).map(choice => choice.value)).toEqual([
			"database",
			"database=PostgreSQL",
			"database=SQL Server",
			"PCI",
			"public-ip"
		])
		expect(tagChoices(automatic, null)).toHaveLength(4)
	})
})

describe("a rule in words", () => {
	it("says what narrows it down", () => {
		expect(ruleLimits(RULE)).toEqual(["Only software that listens on the network", "Customers: all but ACME"])
		expect(ruleLimits({ ...RULE, listening_only: false, customer_scope: "all" })).toEqual([])
		const customer_codes = ["A", "B", "C", "D", "E", "F", "G"]
		expect(ruleLimits({ ...RULE, customer_scope: "only", customer_codes })[1]).toBe(
			"Customers: only A, B, C, D, E and 2 more"
		)
	})

	it("counts the agents it matches, and those it sets while it is on", () => {
		expect(countText(RULE)).toBe("14 agents match")
		expect(countText({ ...RULE, enabled: true })).toBe("14 agents match, 9 get their level from it")
		expect(countText({ ...RULE, enabled: true, matching: 1, setting: 1 })).toBe(
			"1 agent matches, 1 gets its level from it"
		)
		expect(countText({ ...RULE, enabled: true, matching: 0, setting: 0 })).toBe("No agent matches")
	})
})

describe("the review in words", () => {
	const review = (counts: Partial<RuleReview>) =>
		({ matching: 0, changing: 0, alerts_up: 0, alerts_down: 0, ...counts }) as RuleReview
	const on = { ...RULE, enabled: true }

	it("says how many agents match and change", () => {
		expect(changeText(review({ matching: 14, changing: 12 }), on)).toBe("14 agents match. 12 agents change level.")
		expect(changeText(review({ matching: 1, changing: 1 }), on)).toBe("1 agent matches. 1 agent changes level.")
		expect(changeText(review({}), on)).toBe("No agent matches. No agent changes level.")
		expect(changeText(review({ matching: 14 }), RULE)).toBe(
			"14 agents match. No agent changes level while the rule is switched off."
		)
		// Deleted: what it matched no longer matters.
		expect(changeText(review({ matching: 14, changing: 12 }), null)).toBe("12 agents change level.")
		expect(changeText(review({ matching: 14 }), null)).toBe("No agent changes level.")
	})

	it("says which way the open alerts go", () => {
		expect(alertsText(review({ alerts_up: 6 }))).toBe("6 open alerts get a higher priority.")
		expect(alertsText(review({ alerts_up: 1, alerts_down: 2 }))).toBe(
			"1 open alert gets a higher priority, 2 open alerts get a lower priority."
		)
		expect(alertsText(review({}))).toBe("No open alert changes priority.")
	})

	it("names the agents: their customers when there are several, their levels when set by hand", () => {
		const agent = (hostname: string, customer_code: string | null = "ACME", criticality: "Low" | null = null) => ({
			agent_id: "001",
			hostname,
			customer_code,
			criticality
		})
		const group = (changes: Partial<RuleReviewGroup>) =>
			({ by_hand: false, agents: 2, ...changes }) as RuleReviewGroup
		const shown = [agent("dc01"), agent("sql-02")]
		expect(namesText(group({ shown }))).toBe("dc01, sql-02")
		expect(namesText(group({ shown, agents: 1500 }))).toBe(`dc01, sql-02 and ${(1498).toLocaleString()} more`)
		expect(
			namesText(group({ shown: [agent("dc01"), agent("dc01", "GLOBEX"), agent("lab", null)], agents: 3 }))
		).toBe("dc01 (ACME), dc01 (GLOBEX), lab")
		expect(namesText(group({ by_hand: true, shown: [agent("dc01", "ACME", "Low")], agents: 1 }))).toBe("dc01 (Low)")
		expect(
			namesText(group({ by_hand: true, shown: [agent("dc01", "ACME", "Low"), agent("dc01", "GLOBEX", "Low")] }))
		).toBe("dc01 (ACME, Low), dc01 (GLOBEX, Low)")
	})
})
