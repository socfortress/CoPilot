/**
 * PB-10 in the Run inputs: when the server dropped some of the alert's indicators as run inputs (a hidden character,
 * too long, or misshapen), the alert banner says how many, never which; with none dropped it says nothing.
 */
import { flushPromises, mount } from "@vue/test-utils"
import { describe, expect, it } from "vitest"
import { reactive, ref } from "vue"
import { BuilderKey, ENTITY_TYPES } from "@/views/responseBuilder/useBuilder"
import { droppedIocsNote } from "../alertAssets"
import RunInputsPanel from "../RunInputsPanel.vue"

function ctx(dropped?: number) {
	return {
		alertSummary: ref({ alert_id: 310, alert_name: "Phishing", source: "Wazuh", customer_code: "acme", status: "OPEN", dropped_iocs: dropped }),
		alertCollectors: ref<string[]>([]),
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

describe("runInputsPanel dropped indicators note (PB-10)", () => {
	it("says how many indicators can't be used, whole", async () => {
		const w = await render(ctx(3))
		const note = w.find('[data-test="ri-dropped-iocs"]')
		expect(note.exists()).toBe(true)
		expect(note.text()).toBe(
			"3 indicators from this alert can't be used as run inputs: they hold a character or a length a command could misread. Type a value yourself if you need it."
		)
		w.unmount()
	})

	it("says nothing when none was dropped or the server didn't say", async () => {
		for (const n of [0, undefined]) {
			const w = await render(ctx(n))
			expect(w.find('[data-test="ri-dropped-iocs"]').exists()).toBe(false)
			w.unmount()
		}
	})

	it("words one indicator in the singular and ignores a value that isn't a count", () => {
		expect(droppedIocsNote(1)).toBe(
			"1 indicator from this alert can't be used as a run input: it holds a character or a length a command could misread. Type a value yourself if you need it."
		)
		for (const bad of [-1, 1.5, Number.NaN, "2", null]) expect(droppedIocsNote(bad)).toBe("")
	})
})
