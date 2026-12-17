/**
 * The alert page's priority strip (#1412): the priority large, the P1–P5 scale with the step an asset moved
 * it from, why, and what it was worked out from. Every fact is text as well as colour.
 */
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import AlertPriorityStrip from "../AlertPriorityStrip.vue"
import { basePriority } from "../priority"

vi.mock("@/components/common/Icon.vue", () => ({ default: { props: ["name"], template: "<i :data-icon='name' />" } }))

describe("basePriority", () => {
	it("undoes the one step an asset's criticality moved, and stays inside P1–P5", () => {
		expect(basePriority("P1", "raised")).toBe("P2")
		expect(basePriority("P4", "lowered")).toBe("P3")
		expect(basePriority("P3", null)).toBe("P3")
		expect(basePriority("P5", "raised")).toBe("P5")
		expect(basePriority("P1", "lowered")).toBe("P1")
	})
})

/** The facts list's terms and values, in order, each with its whitespace collapsed. */
function facts(wrapper: ReturnType<typeof mount>): string[] {
	return wrapper.findAll('[data-testid="alert-priority-facts"] > *').map(item => item.text().replace(/\s+/g, " "))
}

describe("alertPriorityStrip", () => {
	const raised = {
		priority: "P1",
		change: "raised",
		reason: "Raised from P2 (High severity): acme-dc-01 is a Critical asset.",
		severity: "High",
		assetCriticality: "Critical"
	} as const

	it("shows the priority, the step it moved and why", () => {
		const wrapper = mount(AlertPriorityStrip, { props: raised })
		expect(wrapper.get('[data-testid="priority-tag"]').attributes("data-priority")).toBe("P1")
		const change = wrapper.get('[data-testid="priority-change"]')
		expect(change.attributes("aria-label")).toBe("Raised one step by an asset's criticality")
		expect(change.text()).toBe("from P2")
		expect(wrapper.get('[data-testid="alert-priority-reason"]').text()).toBe(raised.reason)
	})

	it("marks the current and the base step on the scale, and names them for screen readers", () => {
		const wrapper = mount(AlertPriorityStrip, { props: raised })
		const scale = wrapper.get('[data-testid="alert-priority-scale"]')
		expect(scale.findAll("[data-step]").map(step => step.attributes("data-step"))).toEqual([
			"current",
			"base",
			"other",
			"other",
			"other"
		])
		expect(scale.attributes("aria-label")).toBe(
			"Priority P1, 1 of 5; raised one step by an asset's criticality, from P2"
		)
	})

	it("lists the severity's priority and the deciding asset's criticality", () => {
		expect(facts(mount(AlertPriorityStrip, { props: raised }))).toEqual(["Base", "P2 · High", "Asset", "Critical"])
	})

	it("says Not set when no assessed asset decided it, and no arrow when nothing moved it", () => {
		const wrapper = mount(AlertPriorityStrip, {
			props: { priority: "P3", change: null, reason: null, severity: null, assetCriticality: null }
		})
		expect(wrapper.find('[data-testid="priority-change"]').exists()).toBe(false)
		expect(wrapper.find('[data-testid="alert-priority-reason"]').exists()).toBe(false)
		expect(wrapper.findAll("[data-step]").map(step => step.attributes("data-step"))).toEqual([
			"other",
			"other",
			"current",
			"other",
			"other"
		])
		expect(facts(wrapper)).toEqual(["Base", "P3", "Asset", "Not set"])
	})
})
