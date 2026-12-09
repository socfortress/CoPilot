/**
 * The Criticality rules page (#1434): the list, and what opens the dialog that changes a rule. A list that
 * couldn't be read never looks like one without rules.
 */
import type { CriticalityRule } from "@/types/criticality-rules"
import { enableAutoUnmount, flushPromises, mount } from "@vue/test-utils"
import { NSwitch } from "naive-ui"
import { createPinia, setActivePinia } from "pinia"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import RuleModal from "@/components/agents/criticalityRules/RuleModal.vue"
import CriticalityRules from "../CriticalityRules.vue"

const list = vi.hoisted(() => vi.fn())

vi.mock("@/api", () => ({ default: { criticalityRules: { list } } }))

enableAutoUnmount(afterEach)

const RULE: CriticalityRule = {
	id: 1,
	name: "Domain controllers",
	level: "Critical",
	tags: [{ key: "domain-controller", value: "" }],
	servers_only: false,
	listening_only: false,
	customer_scope: "all",
	customer_codes: [],
	enabled: false,
	version: 1,
	updated_at: "2026-12-08T10:00:00Z",
	updated_by: null,
	matching: 2,
	setting: 0
}
const CHANGED: CriticalityRule = { ...RULE, id: 2, name: "Databases", enabled: true, updated_by: "jane", setting: 1 }
const AUTOMATIC_TAGS = [{ key: "database", value: "PostgreSQL" }]

const answer = (rules: CriticalityRule[]) => ({ data: { rules, automatic_tags: AUTOMATIC_TAGS } })

async function open() {
	const w = mount(CriticalityRules, { global: { stubs: { RuleModal: true } } })
	await flushPromises()
	return w
}

const byId = (w: Awaited<ReturnType<typeof open>>, id: string) => w.findAll(`[data-testid="${id}"]`)

beforeEach(() => {
	setActivePinia(createPinia())
	list.mockReset().mockResolvedValue(answer([RULE, CHANGED]))
})

describe("the criticality rules page (#1434)", () => {
	it("lists the rules, with who changed them", async () => {
		const w = await open()
		expect(byId(w, "rule-count").map(count => count.text())).toEqual([
			"2 agents match",
			"2 agents match, 1 gets its level from it"
		])
		expect(w.findAllComponents(NSwitch).map(toggle => toggle.props("value"))).toEqual([false, true])
		expect(byId(w, "rule-updated").map(updated => updated.text())).toEqual([expect.stringMatching(/by jane$/)])
	})

	it("opens the dialog for the rule, and reads the list again once something changed", async () => {
		const w = await open()
		const dialog = w.findComponent(RuleModal)
		const opened = () => [dialog.props("show"), dialog.props("action"), dialog.props("rule")?.name]

		// The switch stays where it is until the change has been made.
		w.findAllComponents(NSwitch)[1]?.vm.$emit("update:value", false)
		await flushPromises()
		expect(opened()).toEqual([true, "switch", "Databases"])
		expect(w.findAllComponents(NSwitch)[1]?.props("value")).toBe(true)
		expect(dialog.props("automaticTags")).toEqual(AUTOMATIC_TAGS)

		await byId(w, "rule-edit")[0]?.trigger("click")
		expect(opened()).toEqual([true, "edit", "Domain controllers"])
		await byId(w, "rule-delete")[0]?.trigger("click")
		expect(opened()).toEqual([true, "delete", "Domain controllers"])
		await byId(w, "rule-add")[0]?.trigger("click")
		expect(opened()).toEqual([true, "edit", undefined])

		expect(list).toHaveBeenCalledTimes(1)
		list.mockResolvedValue(answer([RULE]))
		dialog.vm.$emit("changed")
		await flushPromises()
		expect(byId(w, "criticality-rule")).toHaveLength(1)
	})

	it("says the rules couldn't be read, rather than that there are none", async () => {
		list.mockRejectedValueOnce({ response: { status: 500, data: { message: "The database is away" } } })
		const w = await open()
		expect(byId(w, "rules-failure")[0]?.text()).toContain("The database is away")
		expect(w.text()).not.toContain("No rules yet")

		list.mockResolvedValueOnce(answer([]))
		await byId(w, "rules-failure")[0]?.get("button").trigger("click")
		await flushPromises()
		expect(byId(w, "rules-failure")).toHaveLength(0)
		expect(w.text()).toContain("No rules yet")
	})
})
