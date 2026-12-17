import type { Alert } from "@/types/incidentManagement/alerts"
import { flushPromises, mount } from "@vue/test-utils"
import { beforeEach, describe, expect, it, vi } from "vitest"
import AlertVerdictSwitch from "../AlertVerdictSwitch.vue"

const api = vi.hoisted(() => ({
	closeOpeningWithoutSuppression: vi.fn(),
	updateAlertVerdict: vi.fn(),
	getAlertContext: vi.fn(),
	newAlertComment: vi.fn(),
	error: vi.fn(),
	success: vi.fn()
}))
vi.mock("@/api", () => ({ default: { uba: api, incidentManagement: { alerts: api } } }))
vi.mock("@/stores/auth", () => ({ useAuthStore: () => ({ userName: "test-analyst" }) }))
vi.mock("naive-ui", async importOriginal => ({
	...(await importOriginal<typeof import("naive-ui")>()),
	useMessage: () => ({ success: api.success, error: api.error, warning: api.error })
}))

// Native controls exercise the component's bindings without Naive UI's teleported menus.
const choice = {
	props: ["value", "options", "disabled"],
	emits: ["update:value"],
	template: `<select :value="value" :disabled="disabled" @change="$emit('update:value', options.find(o => String(o.value) === $event.target.value)?.value)">
		<option value=""></option><option v-for="o in options" :value="o.value" :disabled="o.disabled">{{ o.label }}</option></select>`
}
const stubs = {
	Popselect: choice,
	Select: choice,
	Modal: { props: ["show"], template: '<div v-if="show"><slot/><slot name="footer"/></div>' },
	FormItem: { props: ["label"], template: "<label>{{ label }}<slot/></label>" },
	Input: {
		props: ["value"],
		template: '<textarea :value="value" @input="$emit(\'update:value\', $event.target.value)"/>'
	},
	Checkbox: {
		props: ["checked", "disabled"],
		template:
			'<label><input type="checkbox" :checked="checked" :disabled="disabled" @change="$emit(\'update:checked\', $event.target.checked)"/><slot/></label>'
	},
	Button: { props: ["disabled", "loading"], template: "<button :disabled='disabled || loading'><slot/></button>" }
}
function incident(source = "uba") {
	return {
		id: 41,
		customer_code: "ACME",
		source,
		verdict: null,
		comments: [],
		assets: [
			{ asset_name: "host", alert_context_id: 11, index_id: "same", index_name: "wazuh_acme_1" },
			{ asset_name: "host", alert_context_id: 12, index_id: "same", index_name: "wazuh_acme_2" }
		]
	} as unknown as Alert
}
async function dialog(alert = incident(), selectedUbaContext?: number) {
	const wrapper = mount(AlertVerdictSwitch, { props: { alert, selectedUbaContext }, global: { stubs } })
	await wrapper.get("select").setValue("FALSE_POSITIVE")
	await wrapper.findAll("select")[1].setValue("EXPECTED_ACTIVITY")
	return wrapper
}
beforeEach(() => {
	vi.resetAllMocks()
	localStorage.clear()
	api.getAlertContext.mockImplementation(async (id: number) => ({
		data: { success: true, alert_context: { context: { uba_alert_id: `opening-${id}` } } }
	}))
	api.closeOpeningWithoutSuppression.mockResolvedValue({ data: { success: true, uba_alert_id: "opening-12" } })
	api.updateAlertVerdict.mockResolvedValue({ data: { success: true } })
	api.newAlertComment.mockResolvedValue({ data: { success: true, comment: { id: 1 } } })
})

describe("incident Management UBA false positives", () => {
	it("requires a specific merged opening and closes only that opening without suppression", async () => {
		const wrapper = await dialog()
		await wrapper.findAll("input")[0].setValue(false)
		const save = wrapper.get<HTMLButtonElement>('[data-testid="incident-verdict-save"]')
		expect(save.element.disabled).toBe(true)
		const select = wrapper.findAll("select")[2]
		expect(select.text()).toContain("wazuh_acme_2/same")
		await select.setValue("12")
		await flushPromises()
		expect(wrapper.text()).toContain("opening-12")
		await wrapper.get("textarea").setValue("Scheduled inventory")
		await wrapper.findAll("input")[1].setValue(true)
		await save.trigger("click")
		await flushPromises()
		expect(api.closeOpeningWithoutSuppression.mock.calls).toEqual([
			["ACME", 41, 12, "opening-12", "EXPECTED_ACTIVITY", "Scheduled inventory"]
		])
		expect(api.updateAlertVerdict).not.toHaveBeenCalled()
		expect(api.newAlertComment).toHaveBeenCalledWith(
			expect.objectContaining({ alert_id: 41, comment: expect.stringContaining("opening-12") })
		)
		expect(wrapper.emitted("openingClosed")).toEqual([[12]])
		expect(wrapper.emitted("updated")?.[0]?.[0]).toMatchObject({ verdict: null })
	})
	it("honors the source selected in the overview and keeps an unsuccessful closure in the dialog", async () => {
		api.closeOpeningWithoutSuppression.mockResolvedValue({ data: { success: false, message: "Already triaged" } })
		const wrapper = await dialog(incident(), 12)
		await wrapper.findAll("input")[0].setValue(false)
		await flushPromises()
		await wrapper.get<HTMLButtonElement>('[data-testid="incident-verdict-save"]').trigger("click")
		await flushPromises()
		expect(api.error).toHaveBeenCalledWith("Already triaged")
		expect(api.updateAlertVerdict).not.toHaveBeenCalled()
		expect(api.newAlertComment).not.toHaveBeenCalled()
		expect(wrapper.emitted("openingClosed")).toBeUndefined()
		expect(wrapper.text()).toContain("Close this UBA opening")
	})
	it("refuses a stale lookup and a source document missing its UBA opening ID", async () => {
		let finish!: (value: unknown) => void
		api.getAlertContext
			.mockImplementationOnce(
				() =>
					new Promise(resolve => {
						finish = resolve
					})
			)
			.mockResolvedValueOnce({ data: { success: true, alert_context: { context: {} } } })
		const wrapper = await dialog(incident(), 11)
		await wrapper.findAll("input")[0].setValue(false)
		await wrapper.findAll("select")[2].setValue("12")
		finish({ data: { success: true, alert_context: { context: { uba_alert_id: "opening-11" } } } })
		await flushPromises()
		expect(wrapper.text()).toContain("no linked UBA opening")
		expect(wrapper.text()).not.toContain("opening-11")
		expect(wrapper.get<HTMLButtonElement>('[data-testid="incident-verdict-save"]').element.disabled).toBe(true)
		expect(api.closeOpeningWithoutSuppression).not.toHaveBeenCalled()
	})
	it.each(["uba", "wazuh"])("preserves the ordinary incident verdict for source %s", async source => {
		const wrapper = await dialog(incident(source))
		expect(wrapper.text().includes("Suppress contributing UBA rules")).toBe(source === "uba")
		await wrapper.get<HTMLButtonElement>('[data-testid="incident-verdict-save"]').trigger("click")
		await flushPromises()
		expect(api.updateAlertVerdict.mock.calls).toEqual([[41, "FALSE_POSITIVE", "EXPECTED_ACTIVITY", null]])
		expect(api.closeOpeningWithoutSuppression).not.toHaveBeenCalled()
	})
})
