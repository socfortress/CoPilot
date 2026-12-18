import type { Case } from "@/types/incidentManagement/cases"
import { flushPromises, mount } from "@vue/test-utils"
import { NDialogProvider, NMessageProvider } from "naive-ui"
import { createPinia, setActivePinia } from "pinia"
import { beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import CaseItem from "../CaseItem.vue"

/**
 * The case card, redesigned as the alert card (#1316): a top line, the title, one grid of five labelled
 * cells (Status, Assignee, Severity, Customer, Alerts) and a footer whose buttons open the modal on a tab.
 */

vi.mock("@/api", async () => {
	const { pendingApi } = await import("@/components/common/__tests__/modal-page-stubs")
	return { default: pendingApi() }
})
vi.mock("@/composables/useNavigation", () => ({
	useNavigation: () => ({
		routeCustomer: () => ({ navigate: vi.fn(), href: () => "/" }),
		routeIncidentManagementAlerts: () => ({ navigate: vi.fn(), href: () => "/" }),
		routeIncidentManagementCases: () => ({ navigate: vi.fn(), href: () => "/", fullUrl: () => "http://x/" })
	})
}))

const slotOnly = defineComponent({
	setup:
		(_, { slots }) =>
		() =>
			h("div", slots.default?.({ loading: false, open: false }))
})

// Records the tab the card asks the modal for.
const detailsStub = defineComponent({
	props: { tab: { type: String, default: "" } },
	setup: props => () => h("div", { "data-testid": "details-stub", "data-tab": props.tab })
})

const alert = (id: number, severity = "Low") => ({ id, alert_name: `Alert ${id}`, status: "OPEN", severity })

const caseData = {
	id: 4,
	case_name: "Brute force SSH login on acme-web-01",
	case_description: "",
	case_creation_time: new Date("2026-12-17T11:27:00Z"),
	case_status: "IN_PROGRESS",
	assigned_to: "analyst_acme",
	customer_code: "acme",
	severity: null,
	notification_invoked_number: 2,
	comments: [{ id: 1 }, { id: 2 }],
	alerts: [alert(12), alert(15, "High"), ...Array.from({ length: 5 }, (_, i) => alert(20 + i))]
} as unknown as Case

function mountCard(data: Case) {
	return mount(
		defineComponent({
			setup: () => () =>
				h(NMessageProvider, null, {
					default: () => h(NDialogProvider, null, { default: () => h(CaseItem as never, { caseData: data }) })
				})
		}),
		{
			global: {
				stubs: {
					CustomerQuestionBadge: true,
					ModalPageButton: true,
					CaseReportButton: true,
					ManualSendDialog: true,
					CaseDetails: detailsStub,
					CaseStatusSwitch: slotOnly,
					CaseAssignUser: slotOnly,
					CaseSeveritySelect: slotOnly
				}
			}
		}
	)
}

beforeEach(() => {
	setActivePinia(createPinia())
})

describe("caseItem card", () => {
	it("lays out the five fields in one grid, in order", async () => {
		const wrapper = mountCard(caseData)
		await flushPromises()

		const fields = wrapper.findAll(".case-card-grid .alert-card-field").map(f => f.attributes("data-field"))
		expect(fields).toEqual(["status", "assignee", "severity", "customer", "alerts"])
		expect(wrapper.get('[data-testid="case-card-status"]').text()).toContain("In progress")
		expect(wrapper.get('[data-testid="case-card-assignee"]').text()).toContain("analyst_acme")
		expect(wrapper.get('[data-testid="alert-card-customer"]').text()).toContain("acme")
	})

	it("takes the most severe alert's severity when the case has none, and says so", async () => {
		const wrapper = mountCard(caseData)
		await flushPromises()
		const severity = wrapper.get('[data-testid="case-card-severity"]').text()
		expect(severity).toContain("High")
		expect(severity).toContain("auto")

		const own = mountCard({ ...caseData, severity: "Critical" })
		await flushPromises()
		const ownSeverity = own.get('[data-testid="case-card-severity"]').text()
		expect(ownSeverity).toContain("Critical")
		expect(ownSeverity).not.toContain("auto")
	})

	it("shows the first two alerts and +N, or None, and Unassigned", async () => {
		const wrapper = mountCard(caseData)
		await flushPromises()
		const alerts = wrapper.get('[data-testid="case-card-alerts"]').text()
		expect(alerts).toContain("7")
		expect(alerts).toContain("#12 #15")
		expect(alerts).toContain("+5")

		const empty = mountCard({ ...caseData, alerts: [], assigned_to: null })
		await flushPromises()
		expect(empty.findAll(".alert-card-field:not(.interactive)").map(f => f.text())).toEqual(["Alerts0None"])
		expect(empty.get('[data-testid="case-card-assignee"]').text()).toContain("Unassigned")
	})

	it("opens the modal on Comments, Tasks or Timeline from the footer", async () => {
		const wrapper = mountCard(caseData)
		await flushPromises()
		expect(wrapper.get('[data-testid="case-card-comments"]').text()).toContain("2 comments")

		// The modal is teleported to the body.
		const tab = () => document.querySelector('[data-testid="details-stub"]')?.getAttribute("data-tab")
		for (const [button, name] of [
			["comments", "Comments"],
			["tasks", "Tasks"],
			["timeline", "Timeline"]
		]) {
			await wrapper.get(`[data-testid="case-card-${button}"]`).trigger("click")
			await flushPromises()
			expect(tab()).toBe(name)
		}
		wrapper.unmount()
	})

	it("puts More before the View / open group in the footer", async () => {
		const wrapper = mountCard(caseData)
		await flushPromises()
		const footer = wrapper.get(".case-card-footer").html()
		expect(footer.indexOf('aria-label="More actions"')).toBeLessThan(footer.indexOf("View"))
	})
})
