/**
 * RB-3 in the Run inputs: the alert banner offers "Clear alert", which calls the builder's clearAlert; with no alert
 * there is no banner and no button.
 */
import { flushPromises, mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { reactive, ref } from "vue"
import { BuilderKey, ENTITY_TYPES } from "@/views/responseBuilder/useBuilder"
import RunInputsPanel from "../RunInputsPanel.vue"

function ctx(withAlert: boolean) {
	return {
		alertSummary: ref(withAlert ? { alert_id: 12, alert_name: "Suspicious logon", source: "wazuh", customer_code: "acme", status: "OPEN" } : null),
		customerCode: ref(withAlert ? "acme" : ""),
		customerLocked: ref(withAlert),
		ENTITY_TYPES,
		entities: reactive(Object.fromEntries(ENTITY_TYPES.map(e => [e.key, ""]))),
		candidatesFor: () => [],
		clearAlert: vi.fn()
	}
}

async function render(c: ReturnType<typeof ctx>) {
	const w = mount(RunInputsPanel, { global: { provide: { [BuilderKey]: c } } })
	await flushPromises()
	return w
}

describe("runInputsPanel Clear alert (RB-3)", () => {
	it("the banner's Clear alert calls clearAlert", async () => {
		const c = ctx(true)
		const w = await render(c)
		const b = w.find('[data-test="ri-clear-alert"]')
		expect(b.exists()).toBe(true)
		expect(b.text()).toBe("Clear alert")
		expect(w.find(".rb-alert-id").text()).toBe("#12")
		await b.trigger("click")
		expect(c.clearAlert).toHaveBeenCalledTimes(1)
		w.unmount()
	})

	it("no alert, no button", async () => {
		const w = await render(ctx(false))
		expect(w.find('[data-test="ri-clear-alert"]').exists()).toBe(false)
		w.unmount()
	})
})
