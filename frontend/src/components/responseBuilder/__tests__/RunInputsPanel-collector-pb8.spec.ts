/**
 * PB-8 in the Run inputs: when the alert's only asset is the server that received its log (a collector), the Host field
 * says why that server isn't offered as the host; with no collector it says nothing.
 */
import { flushPromises, mount } from "@vue/test-utils"
import { describe, expect, it } from "vitest"
import { reactive, ref } from "vue"
import { BuilderKey, ENTITY_TYPES } from "@/views/responseBuilder/useBuilder"
import RunInputsPanel from "../RunInputsPanel.vue"

function ctx(collectors: string[]) {
	return {
		alertSummary: ref({ alert_id: 100, alert_name: "DELL SWITCHES - MULTIPLE AUTH FAILURES", source: "DELLSWITCH", customer_code: "acme", status: "OPEN" }),
		alertCollectors: ref(collectors),
		customerCode: ref("acme"),
		customerLocked: ref(true),
		ENTITY_TYPES,
		entities: reactive(Object.fromEntries(ENTITY_TYPES.map(e => [e.key, ""]))),
		candidatesFor: () => [],
		clearAlert: () => {}
	}
}

async function render(c: ReturnType<typeof ctx>) {
	const w = mount(RunInputsPanel, { global: { provide: { [BuilderKey]: c } } })
	await flushPromises()
	return w
}

describe("runInputsPanel collector note (PB-8)", () => {
	it("names the log server once, under the Host field", async () => {
		const w = await render(ctx(["soc-grlog02"]))
		const notes = w.findAll('[data-test="ri-collector-note"]')
		expect(notes).toHaveLength(1)
		expect(notes[0].text()).toBe(
			"soc-grlog02 is the server that received this alert's log, not the device it is about, so it is not offered as the host."
		)
		w.unmount()
	})

	it("says nothing when the alert has no collector", async () => {
		const w = await render(ctx([]))
		expect(w.find('[data-test="ri-collector-note"]').exists()).toBe(false)
		w.unmount()
	})
})
