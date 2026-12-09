/**
 * An alert's priority (#1412): P1 (act first) to P5, from its severity and the criticality of the agents its
 * assets are. The badge always says the priority in text, and a change in words as well as an arrow: never
 * colour alone.
 */
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { isPriority, PRIORITIES, priorityChangeLabel } from "../priority"
import PriorityTag from "../PriorityTag.vue"

vi.mock("@/components/common/Icon.vue", () => ({ default: { props: ["name"], template: "<i :data-icon='name' />" } }))

describe("priority", () => {
	it("knows the five priorities, P1 first, and nothing else", () => {
		expect(PRIORITIES).toEqual(["P1", "P2", "P3", "P4", "P5"])
		expect(["P1", "P5", "P0", "p1", "High", null].map(isPriority)).toEqual([true, true, false, false, false, false])
	})

	it("says what moved it in words", () => {
		expect(priorityChangeLabel("raised")).toBe("Raised one step by an asset's criticality")
		expect(priorityChangeLabel("lowered")).toBe("Lowered one step by its assets' criticality")
		expect([priorityChangeLabel(null), priorityChangeLabel(undefined)]).toEqual([null, null])
	})
})

describe("priorityTag", () => {
	it("shows the priority as text, with an arrow named in words when an asset moved it", () => {
		const raised = mount(PriorityTag, { props: { priority: "P1", change: "raised" } })
		expect(raised.text()).toBe("P1")
		expect(raised.attributes("data-priority")).toBe("P1")
		const arrow = raised.get('[data-testid="priority-change"]')
		expect(arrow.attributes("aria-label")).toBe("Raised one step by an asset's criticality")
		expect(arrow.attributes("role")).toBe("img")
		expect(arrow.get("i").attributes("data-icon")).toBe("carbon:arrow-up")

		const lowered = mount(PriorityTag, { props: { priority: "P4", change: "lowered" } })
		expect(lowered.get('[data-testid="priority-change"] i').attributes("data-icon")).toBe("carbon:arrow-down")
	})

	it("shows no arrow when the severity alone set it", () => {
		const wrapper = mount(PriorityTag, { props: { priority: "P3" } })
		expect(wrapper.text()).toBe("P3")
		expect(wrapper.find('[data-testid="priority-change"]').exists()).toBe(false)
	})
})
