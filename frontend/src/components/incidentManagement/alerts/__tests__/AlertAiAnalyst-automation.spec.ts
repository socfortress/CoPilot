/**
 * The alert's AI Analyst panel and its "Automated actions" sub-tab (talon-analyst plans AP-5 and
 * AP-2b, SPEC D106, D104): with the "Talon v2" setting on, the proposals of the alert's
 * investigation (its cards, by the alert's id) above its automated starts and dry runs to decide
 * on (under the job's customer and the alert's id); off, no such tab.
 */
import { enableAutoUnmount, flushPromises, mount } from "@vue/test-utils"
import { createPinia, setActivePinia } from "pinia"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import { resetTalonV2Availability } from "@/composables/useTalonV2Availability"
import { useAuthStore } from "@/stores/auth"
import { AuthUserRole } from "@/types/auth"
import AlertAiAnalyst from "../AlertAiAnalyst.vue"

const getAvailability = vi.fn()
const getJob = vi.fn()

vi.mock("@/api", () => ({
	default: {
		talonV2: { getAvailability: (signal?: AbortSignal) => getAvailability(signal) },
		talon: { getJob: (...a: unknown[]) => getJob(...a) }
	}
}))

function report(id: number, jobId: string, createdAt: string) {
	return {
		id,
		job_id: jobId,
		alert_id: 840,
		customer_code: "ACME",
		severity_assessment: "High",
		summary: `summary ${id}`,
		report_markdown: "report",
		recommended_actions: "actions",
		created_at: createdAt
	}
}

const JOB = {
	id: "copilot-inv-840-2",
	alert_id: 840,
	customer_code: "ACME",
	status: "completed",
	alert_type: null,
	triggered_by: "auto",
	template_used: null,
	created_at: "2026-10-16T08:00:00",
	started_at: null,
	completed_at: null,
	error_message: null,
	reports: [
		report(1, "copilot-inv-840-1", "2026-10-15T08:00:00Z"),
		report(2, "copilot-inv-840-2", "2026-10-16T08:00:00Z")
	]
}

const Tabs = defineComponent({
	setup:
		(_, { slots }) =>
		() =>
			h("div", { "data-testid": "tabs" }, slots.default?.())
})
const TabPane = defineComponent({
	props: { name: { type: String, default: "" }, tab: { type: String, default: "" } },
	setup:
		(props, { slots }) =>
		() =>
			h("section", { "data-pane": props.name }, [h("header", props.tab), slots.default?.()])
})
const CostStub = defineComponent({
	name: "TalonJobCostRun",
	props: { jobId: { type: String, required: true } },
	setup: props => () => h("div", { "data-testid": "cost-stub", "data-job-id": props.jobId })
})
const StartsStub = defineComponent({
	name: "TalonAutomationStarts",
	props: { customerCode: { type: String, required: true }, alertId: { type: Number, default: null } },
	setup: props => () =>
		h("div", { "data-testid": "starts-stub", "data-customer": props.customerCode, "data-alert": props.alertId })
})
const CardsStub = defineComponent({
	name: "TalonInvestigationCards",
	props: { alertId: { type: Number, required: true } },
	setup: props => () => h("div", { "data-testid": "cards-stub", "data-alert": props.alertId })
})
const MarkdownStub = defineComponent({
	props: { source: { type: String, default: "" } },
	setup: props => () => h("div", props.source)
})

function render() {
	return mount(AlertAiAnalyst, {
		props: { alertId: 840 },
		global: {
			stubs: {
				Tabs,
				TabPane,
				Markdown: MarkdownStub,
				TalonJobCostRun: CostStub,
				TalonAutomationStarts: StartsStub,
				TalonInvestigationCards: CardsStub
			}
		}
	})
}

async function settle() {
	await flushPromises()
	await vi.dynamicImportSettled()
	await flushPromises()
}

function signInAs(role: AuthUserRole) {
	useAuthStore().user = { access_token: "t", username: "u", email: "", role }
}

enableAutoUnmount(afterEach)

describe("alert AI analyst automated actions", () => {
	beforeEach(() => {
		setActivePinia(createPinia())
		signInAs(AuthUserRole.Responder)
		resetTalonV2Availability()
		getAvailability.mockReset()
		getJob.mockReset().mockResolvedValue({ data: { success: true, data: JOB } })
	})

	it("on: an Automated actions sub-tab for the alert, under the job's customer", async () => {
		getAvailability.mockResolvedValue({ data: { success: true, enabled: true, run_view: false } })
		const wrapper = render()
		await settle()
		expect(wrapper.findAll("[data-pane]").map(p => p.attributes("data-pane"))).toEqual([
			"report",
			"actions",
			"cost",
			"automation"
		])
		expect(wrapper.get('[data-pane="automation"] header').text()).toBe("Automated actions")
		const stub = wrapper.get('[data-testid="starts-stub"]')
		expect(stub.attributes("data-customer")).toBe("ACME")
		expect(stub.attributes("data-alert")).toBe("840")
		// The investigation's proposals come first, for the same alert.
		const pane = wrapper.get('[data-pane="automation"]')
		const order = pane.findAll('[data-testid$="-stub"]').map(el => el.attributes("data-testid"))
		expect(order).toEqual(["cards-stub", "starts-stub"])
		expect(pane.get('[data-testid="cards-stub"]').attributes("data-alert")).toBe("840")
	})

	it("off: no Automated actions sub-tab", async () => {
		getAvailability.mockResolvedValue({ data: { success: true, enabled: false } })
		const wrapper = render()
		await settle()
		expect(wrapper.find('[data-pane="automation"]').exists()).toBe(false)
		expect(wrapper.find('[data-testid="starts-stub"]').exists()).toBe(false)
		expect(wrapper.find('[data-testid="cards-stub"]').exists()).toBe(false)
	})

	it("a portal user never asks for availability and sees no such tab", async () => {
		signInAs(AuthUserRole.CustomerUser)
		getAvailability.mockResolvedValue({ data: { success: true, enabled: true } })
		const wrapper = render()
		await settle()
		expect(getAvailability).not.toHaveBeenCalled()
		expect(wrapper.find('[data-pane="automation"]').exists()).toBe(false)
	})
})
