/**
 * RB-3 in the Run inputs: "Clear alert" is offered once, beside the alert number and Load (DebuggerPanel's `run` half,
 * DebuggerPanel-run-variant.spec.ts), above this editor; the editor itself holds no alert banner and no second Clear.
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

describe("runInputsPanel: Clear alert moved beside the alert number (RB-3)", () => {
	it("the editor holds no alert banner and no Clear alert of its own, with or without an alert", async () => {
		for (const withAlert of [true, false]) {
			const c = ctx(withAlert)
			const w = await render(c)
			expect(w.find('[data-test="ri-clear-alert"]').exists()).toBe(false)
			expect(w.find(".rb-alert-id").exists()).toBe(false)
			expect(w.findAll("button").some(b => b.text() === "Clear alert")).toBe(false)
			// the customer and the entities are still here
			expect(w.find('[data-run-input="customer"]').exists()).toBe(true)
			expect(w.findAll(".rb-field").length).toBe(ENTITY_TYPES.length + 1)
			w.unmount()
		}
	})
})
