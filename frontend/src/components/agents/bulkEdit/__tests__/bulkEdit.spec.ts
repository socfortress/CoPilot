/** Editing many agents at once (#1430): what is sent, what is refused before sending, and the review in words. */
import type { Agent, AssetContextSummary, BulkFieldReview } from "@/types/agents"
import { describe, expect, it } from "vitest"
import { summariesByAgent, UNSAFE_TEXT } from "../../assetContext/assetContext"
import {
	agentsText,
	changesFrom,
	customersOf,
	draftProblems,
	emptyDraft,
	itemsInUse,
	loweredWarning,
	MAX_ITEMS,
	reviewRows
} from "../bulkEdit"

function draft(changes: Partial<ReturnType<typeof emptyDraft>> = {}) {
	return { ...emptyDraft(), ...changes }
}

function texts(changes: Partial<ReturnType<typeof emptyDraft>["texts"]>) {
	return draft({ texts: { ...emptyDraft().texts, ...changes } })
}

const ELEVEN = Array.from({ length: MAX_ITEMS + 1 }, (_, index) => `item ${index}`)

describe("what is sent", () => {
	it("is nothing until something is chosen", () => {
		expect(changesFrom(draft(), true)).toBeNull()
		expect(changesFrom(texts({ role: { text: "   ", clear: false } }), true)).toBeNull()
	})

	it("holds only the fields chosen, Not set and Clear as null", () => {
		expect(changesFrom(draft({ criticality: "Low" }), true)).toEqual({ criticality: "Low" })
		expect(changesFrom(draft({ criticality: "not_set" }), true)).toEqual({ criticality: null })
		expect(
			changesFrom(
				texts({ role: { text: " Domain   controller ", clear: false }, owner: { text: "", clear: true } }),
				true
			)
		).toEqual({ role: "Domain controller", owner: null })
	})

	it("reads typed tags as key=value or a label", () => {
		expect(
			changesFrom(
				draft({ addServices: [" DNS "], addTags: ["site = denver", "PCI"], removeTags: ["env=a=b"] }),
				true
			)
		).toEqual({
			services: { add: ["DNS"], remove: [] },
			tags: {
				add: [
					{ key: "site", value: "denver" },
					{ key: "PCI", value: "" }
				],
				remove: [{ key: "env", value: "a=b" }]
			}
		})
	})

	it("leaves out what one customer's portal users read when the agents are several customers'", () => {
		const everything = {
			...texts({ role: { text: "Kiosk", clear: false } }),
			addServices: ["DNS"],
			addTags: ["PCI"]
		}
		expect(changesFrom({ ...everything, criticality: "High" }, false)).toEqual({
			criticality: "High",
			tags: { add: [{ key: "PCI", value: "" }], remove: [] }
		})
		expect(changesFrom(texts({ role: { text: "Kiosk", clear: false } }), false)).toBeNull()
	})
})

describe("what is refused before it is sent", () => {
	it("accepts an ordinary draft", () => {
		expect(draftProblems(draft({ criticality: "Low", addServices: ["DNS"], addTags: ["env=prod"] }))).toEqual({})
	})

	it("names the field that holds what the backend refuses", () => {
		expect(draftProblems(texts({ owner: { text: "<b>", clear: false } }))).toEqual({ owner: UNSAFE_TEXT })
		expect(draftProblems(draft({ addServices: ["x".repeat(65)] })).addServices).toContain("64 characters")
		expect(draftProblems(draft({ addTags: ["=prod"] })).addTags).toBeTruthy()
	})

	it(`takes ${MAX_ITEMS} services or tags at a time`, () => {
		expect(draftProblems(draft({ addTags: ELEVEN.slice(1), removeServices: ELEVEN.slice(1) }))).toEqual({})
		for (const field of ["addServices", "removeServices", "addTags", "removeTags"] as const) {
			expect(draftProblems(draft({ [field]: ELEVEN }))).toEqual({ [field]: `At most ${MAX_ITEMS} at a time` })
		}
	})

	it("refuses to add and remove the same value, ignoring case", () => {
		expect(draftProblems(draft({ addTags: ["ENV=Prod"], removeTags: ["env=prod"] })).addTags).toBeTruthy()
		expect(draftProblems(draft({ addServices: ["dns"], removeServices: ["DNS"] })).addServices).toBeTruthy()
		expect(draftProblems(draft({ addTags: ["env=prod"], removeTags: ["env=test"] }))).toEqual({})
	})
})

describe("the selected agents", () => {
	const agent = (agentId: string, customerCode: string | null, hostname: string) =>
		({ agent_id: agentId, customer_code: customerCode, hostname }) as Agent

	it("lists their customers once each", () => {
		expect(
			customersOf([
				agent("1", "globex", "a"),
				agent("2", "acme", "b"),
				agent("3", "acme", "c"),
				agent("4", null, "d")
			])
		).toEqual(["acme", "globex"])
	})

	it("counts the services and tags they hold, and no other agent's", () => {
		const summary = (agentId: string, hostname: string, services: string[], tags: AssetContextSummary["tags"]) =>
			({ agent_id: agentId, customer_code: "acme", hostname, role: null, services, tags }) as AssetContextSummary
		const held = itemsInUse(
			[agent("1", "acme", "a"), agent("2", "acme", "b")],
			summariesByAgent([
				summary("1", "a", ["DNS"], [{ key: "env", value: "prod" }]),
				summary("2", "b", ["dns", "AD"], [{ key: "PCI", value: "" }]),
				summary("3", "c", ["Backup"], [{ key: "old", value: "" }])
			])
		)
		expect(held.services).toEqual([
			{ label: "DNS (2)", value: "DNS" },
			{ label: "AD (1)", value: "AD" }
		])
		expect(held.tags.map(option => option.value)).toEqual(["env=prod", "PCI"])
	})
})

describe("the review in words", () => {
	const field = (changes: Partial<BulkFieldReview>): BulkFieldReview => ({
		field: "role",
		value: "Workstation",
		filled: 0,
		replaced: 0,
		unchanged: 0,
		kept: 0,
		by_rule: 0,
		replaced_values: [],
		...changes
	})

	it("says what each field does to how many agents, and which values go", () => {
		const replaced_values = [
			{ value: "Laptop", agents: 2 },
			{ value: "Kiosk", agents: 1 }
		]
		const [row] = reviewRows({
			fields: [field({ filled: 1400, replaced: 5, replaced_values, unchanged: 1, kept: 2 })],
			items: [],
			rules: []
		})
		expect(row).toEqual({
			key: "role",
			label: "Role",
			value: "Workstation",
			lines: [
				`Set on ${(1400).toLocaleString()}`,
				"Replaced on 5: 2 Laptop, 1 Kiosk, 2 other",
				"Already on 1",
				"Kept on 2"
			]
		})
	})

	it("says Not set for a cleared criticality and None for a cleared text", () => {
		const cleared = { value: null, replaced: 1, unchanged: 3 }
		const rows = reviewRows({
			fields: [
				field({ ...cleared, field: "criticality", replaced_values: [{ value: "High", agents: 1 }] }),
				field({ ...cleared, replaced_values: [{ value: "Kiosk", agents: 1 }] })
			],
			items: [],
			rules: []
		})
		expect(rows.map(row => [row.value, row.criticality])).toEqual([
			["Not set", null],
			["None", undefined]
		])
		expect(rows[1]?.lines).toEqual(["Cleared on 1: 1 Kiosk", "Nothing to clear on 3"])
	})

	it("says what adding and removing an item does", () => {
		const rows = reviewRows({
			fields: [],
			items: [
				{ field: "services", action: "add", value: "DNS", changed: 2, unchanged: 1 },
				{ field: "tags", action: "remove", value: "env=test", changed: 1, unchanged: 0 },
				{ field: "tags", action: "remove", value: "old", changed: 0, unchanged: 3 }
			],
			rules: []
		})
		expect(rows.map(row => [row.label, row.value, ...row.lines])).toEqual([
			["Add service", "DNS", "Added to 2", "Already on 1"],
			["Remove tag", "env=test", "Removed from 1"],
			["Remove tag", "old", "Not on 3"]
		])
	})

	it("says what becomes of the levels the criticality rules gave (#1434)", () => {
		const level = (value: string | null) => field({ field: "criticality", value, by_rule: 2 })
		const rows = reviewRows({
			fields: [level("High"), level(null)],
			items: [],
			rules: [
				{ criticality: "Critical", rule: "PCI", agents: 3 },
				{ criticality: "High", rule: "Web servers", agents: 1 },
				{ criticality: null, rule: null, agents: 2 },
				{ criticality: null, rule: null, agents: 1 }
			]
		})
		expect(rows.map(row => row.lines)).toEqual([
			["Already on 2 by a rule, which no longer changes it"],
			["Stays on 2, where a rule sets it"],
			[
				"3 agents get Critical from “PCI”",
				"1 agent gets High from “Web servers”",
				"2 agents go back to Not set",
				"1 agent goes back to Not set"
			]
		])
	})

	it("names the agents that leave Critical or High", () => {
		const lowered = [{ agent_id: "1", customer_code: "acme", hostname: "dc01", criticality: "Critical" as const }]
		expect(loweredWarning({ lowered, lowered_total: 1 })).toBe(
			"1 agent drops from Critical or High, which can lower the priority of its alerts: dc01 (Critical)"
		)
		expect(loweredWarning({ lowered, lowered_total: 3 })).toBe(
			"3 agents drop from Critical or High, which can lower the priority of their alerts: dc01 (Critical) and 2 more"
		)
	})

	it("counts agents", () => {
		expect([agentsText(0), agentsText(1), agentsText(2)]).toEqual(["0 agents", "1 agent", "2 agents"])
	})
})
