/**
 * The dialog that changes a criticality rule (#1434): nothing is written before its review, what is written is
 * what the review on screen answered, and nobody else's change is undone.
 */
import type { DOMWrapper } from "@vue/test-utils"
import type { RuleAction } from "../rules"
import type { CriticalityRule, RuleReview } from "@/types/criticality-rules"
import { enableAutoUnmount, flushPromises, mount } from "@vue/test-utils"
import { NInput, NSelect, NSwitch } from "naive-ui"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import RuleModal from "../RuleModal.vue"

const api = vi.hoisted(() => ({
	preview: vi.fn(),
	apply: vi.fn(),
	getAssetContextOptions: vi.fn(),
	getCustomers: vi.fn()
}))
const message = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn() }))

vi.mock("@/api", () => ({
	default: {
		criticalityRules: { preview: api.preview, apply: api.apply },
		agents: { getAssetContextOptions: api.getAssetContextOptions },
		customers: { getCustomers: api.getCustomers }
	}
}))
vi.mock("naive-ui", async original => ({
	...(await original<typeof import("naive-ui")>()),
	useMessage: () => message
}))

enableAutoUnmount(afterEach)

const ModalStub = { props: ["title"], template: '<div><h2>{{ title }}</h2><slot /><slot name="footer" /></div>' }

const BODY = {
	name: "Database servers",
	level: "Critical" as const,
	tags: [{ key: "database", value: "" }],
	servers_only: true,
	listening_only: true,
	customer_scope: "all" as const,
	customer_codes: [],
	enabled: false
}
const RULE: CriticalityRule = {
	...BODY,
	id: 3,
	version: 7,
	updated_at: null,
	updated_by: null,
	matching: 5,
	setting: 0
}

function agent(hostname: string, criticality: "Low" | "Medium" | "High" | null = null) {
	return {
		agent_id: "001",
		hostname,
		customer_code: "ACME",
		criticality
	}
}

const GROUPS: RuleReview["groups"] = [
	{
		by_hand: false,
		criticality: null,
		rule: null,
		new_criticality: "Critical",
		new_rule: "Database servers",
		agents: 2,
		shown: [agent("db01"), agent("db02")]
	},
	{
		by_hand: false,
		criticality: "High",
		rule: "Web and application servers",
		new_criticality: "Critical",
		new_rule: "Database servers",
		agents: 1,
		shown: [agent("web01", "High")]
	},
	{
		by_hand: false,
		criticality: "Critical",
		rule: "Domain controllers",
		new_criticality: "Critical",
		new_rule: "Domain controllers",
		agents: 1,
		shown: [agent("dc01")]
	},
	{
		by_hand: true,
		criticality: null,
		rule: null,
		new_criticality: null,
		new_rule: null,
		agents: 1,
		shown: [agent("sql-test", "Low")]
	}
]

function review(changes: Partial<RuleReview> = {}) {
	const counts = { matching: 5, changing: 3, alerts_up: 6, alerts_down: 0 }
	return {
		data: { success: true, message: "", review: { ...counts, groups: GROUPS, review: "token-1", ...changes } }
	}
}

function refused(status: number, text: string) {
	return { response: { status, data: { message: text } } }
}

async function open(action: RuleAction, rule: CriticalityRule | null = RULE) {
	const automaticTags = [{ key: "database", value: "PostgreSQL" }]
	const w = mount(RuleModal, {
		props: { rule, action, automaticTags, show: false },
		global: { stubs: { NModal: ModalStub, Modal: ModalStub } }
	})
	await w.setProps({ show: true })
	await flushPromises()
	return w
}

type Wrapper = Awaited<ReturnType<typeof open>>

const byId = (w: Wrapper, id: string) => w.find(`[data-testid="rule-${id}"]`)

/** The words on screen, element by element. */
function words(element: DOMWrapper<Element>) {
	const leaves = element.findAll("*").filter(({ element }) => !element.children.length)
	return leaves
		.map(leaf => leaf.text())
		.filter(Boolean)
		.join(" ")
}

const groups = (w: Wrapper) => w.findAll('[data-testid="rule-review-group"]').map(words)

async function choose(w: Wrapper, id: string, value: unknown) {
	const fields = [...w.findAllComponents(NSelect), ...w.findAllComponents(NInput), ...w.findAllComponents(NSwitch)]
	fields.find(field => field.attributes("data-testid") === `rule-${id}`)?.vm.$emit("update:value", value)
	await flushPromises()
}

async function click(w: Wrapper, id: string) {
	await byId(w, id).trigger("click")
	await flushPromises()
}

beforeEach(() => {
	for (const fn of [...Object.values(api), ...Object.values(message)]) fn.mockReset()
	api.preview.mockResolvedValue(review())
	api.apply.mockResolvedValue({ data: { success: true, message: "", rule_id: 3, changed: 3 } })
	api.getAssetContextOptions.mockResolvedValue({ data: { tags: [{ key: "PCI", values: [] }], automatic_tags: [] } })
	api.getCustomers.mockResolvedValue({ data: { customers: [{ customer_code: "ACME", customer_name: "Acme" }] } })
})

describe("ruleModal (#1434)", () => {
	it("shows what switching a rule on does, and then does that", async () => {
		const w = await open("switch")
		const change = { rule_id: 3, version: 7, rule: { ...BODY, enabled: true } }
		expect(api.preview).toHaveBeenCalledExactlyOnceWith(change, expect.any(AbortSignal))
		expect(w.get("h2").text()).toBe("Switch on “Database servers”")
		expect(words(byId(w, "conditions"))).toBe(
			"Critical for servers with database Only software that listens on the network"
		)
		expect(byId(w, "review-change").text()).toBe("5 agents match. 3 agents change level.")
		expect(groups(w)).toEqual([
			"2 agents Not set → Critical db01, db02",
			"1 agent High by “Web and application servers” → Critical web01",
			"1 agent Stays Critical by “Domain controllers” dc01",
			"1 agent Set by hand, so the level stays sql-test (Low)"
		])
		expect(byId(w, "review-alerts").text()).toBe("6 open alerts get a higher priority.")
		expect(api.apply).not.toHaveBeenCalled()

		expect(byId(w, "apply").text()).toBe("Switch on")
		await click(w, "apply")
		expect(api.apply).toHaveBeenCalledExactlyOnceWith(change, "token-1")
		expect(message.success).toHaveBeenCalledWith("Rule switched on: 3 agents changed level")
		expect(w.emitted("changed")).toHaveLength(1)
		expect(w.emitted("update:show")).toEqual([[false]])
	})

	it("switches off a rule that is on", async () => {
		const w = await open("switch", { ...RULE, enabled: true })
		expect(api.preview.mock.calls[0]?.[0].rule.enabled).toBe(false)
		expect([w.get("h2").text(), byId(w, "apply").text()]).toEqual(["Switch off “Database servers”", "Switch off"])
	})

	it("says what takes over when a rule is deleted", async () => {
		const group = {
			by_hand: false,
			criticality: "Critical" as const,
			rule: RULE.name,
			agents: 1,
			shown: [agent("web01")]
		}
		const lost = [
			{ ...group, new_criticality: "High" as const, new_rule: "Web and application servers" },
			{ ...group, new_criticality: null, new_rule: null }
		]
		api.preview.mockResolvedValue(review({ groups: lost, changing: 2, alerts_up: 0, alerts_down: 1 }))
		const w = await open("delete")
		expect(api.preview.mock.calls[0]?.[0]).toEqual({ rule_id: 3, version: 7, rule: null })
		expect(byId(w, "review-change").text()).toBe("2 agents change level.")
		expect(groups(w)).toEqual([
			"1 agent Critical → High by “Web and application servers” web01",
			"1 agent Critical → Not set web01"
		])
		await click(w, "apply")
		expect(message.success).toHaveBeenCalledWith("Rule deleted: 3 agents changed level")
	})

	it("adds a rule once it is complete, after its review", async () => {
		const w = await open("edit", null)
		expect(w.get("h2").text()).toBe("Add a criticality rule")
		expect(byId(w, "customers").exists()).toBe(false)
		const tags = w.findAllComponents(NSelect).find(select => select.attributes("data-testid") === "rule-tags")
		expect(tags?.props("options")?.map(option => option.value)).toEqual(["database", "database=PostgreSQL", "PCI"])

		await choose(w, "name", "Crown jewels")
		await choose(w, "level", "Critical")
		expect(byId(w, "next").attributes("disabled")).toBeDefined()
		await choose(w, "tags", ["PCI", "env=prod"])
		await choose(w, "scope", "only")
		expect(byId(w, "next").attributes("disabled")).toBeDefined()
		await choose(w, "customers", ["ACME"])
		await choose(w, "servers_only", true)
		expect(api.preview).not.toHaveBeenCalled()
		await click(w, "next")

		const rule = {
			name: "Crown jewels",
			level: "Critical",
			tags: [
				{ key: "PCI", value: "" },
				{ key: "env", value: "prod" }
			],
			servers_only: true,
			listening_only: false,
			customer_scope: "only",
			customer_codes: ["ACME"],
			enabled: true
		}
		const change = { rule_id: null, version: null, rule }
		expect(api.preview).toHaveBeenCalledExactlyOnceWith(change, expect.any(AbortSignal))

		// Back to the form with everything in it.
		await click(w, "back")
		expect(byId(w, "form").exists()).toBe(true)
		await click(w, "next")
		await click(w, "apply")
		expect(api.apply).toHaveBeenCalledExactlyOnceWith(change, "token-1")
		expect(message.success).toHaveBeenCalledWith("Rule added: 3 agents changed level")
	})

	it("keeps the form when the rule is refused", async () => {
		const w = await open("edit")
		expect(w.get("h2").text()).toBe("Edit “Database servers”")
		await choose(w, "name", "Domain controllers")
		api.preview.mockRejectedValueOnce(refused(422, "Another rule has this name"))
		await click(w, "next")
		expect(message.error).toHaveBeenCalledWith("Another rule has this name.", expect.anything())
		expect(byId(w, "form").exists()).toBe(true)
		expect(w.emitted("update:show")).toBeUndefined()

		// The save can find out later than the review.
		await click(w, "next")
		api.apply.mockRejectedValueOnce(refused(422, "Another rule has this name"))
		await click(w, "apply")
		expect(byId(w, "form").exists()).toBe(true)
		await choose(w, "name", "Databases")
		await click(w, "next")
		expect(api.preview.mock.calls.at(-1)?.[0]).toMatchObject({
			rule_id: 3,
			version: 7,
			rule: { name: "Databases" }
		})
	})

	it("says why a 409 changed nothing, and shows a new review", async () => {
		const w = await open("switch")
		api.apply.mockRejectedValueOnce(refused(409, "One of these agents changed"))
		api.preview.mockResolvedValue(review({ changing: 2, review: "token-2" }))
		await click(w, "apply")

		expect(message.error).toHaveBeenCalledWith("One of these agents changed.", expect.anything())
		expect(byId(w, "review-change").text()).toContain("2 agents change level.")
		expect(w.emitted("changed")).toBeUndefined()
		await click(w, "apply")
		expect(api.apply.mock.calls.map(([, token]) => token)).toEqual(["token-1", "token-2"])
	})

	it.each([
		["edit" as const, 409, "Someone else changed this rule"],
		["edit" as const, 404, "Rule not found"],
		["switch" as const, 409, "Someone else changed this rule"],
		["switch" as const, 500, "The database is away"]
	])("goes back to the list when there is nothing to review (%s, %i)", async (action, status, text) => {
		api.preview.mockRejectedValue(refused(status, text))
		const w = await open(action)
		if (action === "edit") await click(w, "next")
		expect(message.error).toHaveBeenCalledExactlyOnceWith(`${text}.`, expect.anything())
		expect(w.emitted("update:show")).toEqual([[false]])
		expect(w.emitted("changed")).toHaveLength(1)
		expect(api.apply).not.toHaveBeenCalled()
	})
})
