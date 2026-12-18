import type { Alert } from "@/types/incidentManagement/alerts"
import { flushPromises, mount } from "@vue/test-utils"
import { NDialogProvider, NMessageProvider } from "naive-ui"
import { createPinia, setActivePinia } from "pinia"
import { beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import AlertItem from "../AlertItem.vue"

/**
 * The alert card (#1316 redesign): a top line, the priority pill and title, one grid of six labelled cells
 * (Status, Verdict, Assignee, Customer, Assets, Cases) and a footer. Long relations show their first items
 * and "+N"; the footer's counts open the modal on their tab.
 */

vi.mock("@/api", async () => {
	const { pendingApi } = await import("@/components/common/__tests__/modal-page-stubs")
	return { default: pendingApi() }
})
vi.mock("@/composables/useNavigation", () => ({
	useNavigation: () => ({
		routeCustomer: () => ({ navigate: vi.fn(), href: () => "/" }),
		routeIncidentManagementAlerts: () => ({ navigate: vi.fn(), href: () => "/", fullUrl: () => "http://x/" }),
		routeIncidentManagementAlertAsset: () => ({ navigate: vi.fn(), href: () => "/" }),
		routeIncidentManagementCases: () => ({ navigate: vi.fn(), href: () => "/" }),
		routeIncidentManagementSource: () => ({ navigate: vi.fn() }),
		routeUser: () => ({ navigate: vi.fn(), to: "/" })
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

const asset = (id: number) => ({ id, asset_name: `host-${id}`, alert_linked: 9 })
const linkedCase = (id: number) => ({ id, case_name: `Case ${id}`, case_status: "OPEN" })

const alert = {
	id: 9,
	alert_name: "Ransomware note dropped on globex-pos-01",
	alert_description: "",
	alert_creation_time: new Date("2026-12-16T07:27:00Z"),
	status: "IN_PROGRESS",
	source: "wazuh",
	customer_code: "globex",
	assigned_to: "analyst_all",
	severity: "High",
	priority: "P1",
	priority_change: "raised",
	priority_reason: "Raised from P2",
	verdict: null,
	verdict_reason: null,
	verdict_note: null,
	verdict_by: null,
	verdict_at: null,
	time_closed: null,
	comments: [{ id: 1 }],
	assets: Array.from({ length: 14 }, (_, i) => asset(i + 1)),
	tags: [{ tag: "malware" }, { tag: "ransomware" }],
	linked_cases: Array.from({ length: 30 }, (_, i) => linkedCase((i + 1) * 2)),
	iocs: []
} as unknown as Alert

function mountCard(alertData: Alert, props: Record<string, unknown> = {}) {
	return mount(
		defineComponent({
			setup: () => () =>
				h(NMessageProvider, null, {
					default: () =>
						h(NDialogProvider, null, { default: () => h(AlertItem as never, { alertData, ...props }) })
				})
		}),
		{
			global: {
				stubs: {
					CustomerQuestionBadge: true,
					AlertTimeline: true,
					ModalPageButton: true,
					AlertDetails: detailsStub,
					AlertStatusSwitch: slotOnly,
					AlertVerdictSwitch: slotOnly,
					AlertAssignUser: slotOnly
				}
			}
		}
	)
}

beforeEach(() => {
	setActivePinia(createPinia())
})

describe("alertItem card", () => {
	it("lays out the six fields in one grid, in order", async () => {
		const wrapper = mountCard(alert)
		await flushPromises()

		const fields = wrapper.findAll(".alert-card-grid .alert-card-field").map(f => f.attributes("data-field"))
		expect(fields).toEqual(["status", "verdict", "assignee", "customer", "assets", "cases"])
		expect(wrapper.get('[data-testid="alert-card-status"]').text()).toContain("In progress")
		expect(wrapper.get('[data-testid="alert-card-verdict"]').text()).toContain("Not triaged")
		expect(wrapper.get('[data-testid="alert-card-assignee"]').text()).toContain("analyst_all")
		expect(wrapper.get('[data-testid="alert-card-customer"]').text()).toContain("globex")
	})

	it("shows the first asset and +N, the first two cases and +N, with the totals", async () => {
		const wrapper = mountCard(alert)
		await flushPromises()

		const assets = wrapper.get('[data-testid="alert-card-assets"]').text()
		expect(assets).toContain("14")
		expect(assets).toContain("host-1")
		expect(assets).toContain("+13")

		const cases = wrapper.get('[data-testid="alert-card-cases"]').text()
		expect(cases).toContain("30")
		expect(cases).toContain("#2 #4")
		expect(cases).toContain("+28")
	})

	it("says None for an alert without assets or cases, and Unassigned", async () => {
		const wrapper = mountCard({ ...alert, assets: [], linked_cases: [], assigned_to: null })
		await flushPromises()

		const empty = wrapper.findAll(".alert-card-field:not(.interactive)").map(f => f.text())
		expect(empty).toEqual(["Assets0None", "Cases0None"])
		expect(wrapper.get('[data-testid="alert-card-assignee"]').text()).toContain("Unassigned")
	})

	it("opens the modal on Comments or IoCs from the footer's counts", async () => {
		const wrapper = mountCard(alert)
		await flushPromises()

		expect(wrapper.get('[data-testid="alert-card-comments"]').text()).toContain("1 comment")
		expect(wrapper.get('[data-testid="alert-card-iocs"]').text()).toContain("0 IoCs")

		// The modal is teleported to the body.
		const tab = () => document.querySelector('[data-testid="details-stub"]')?.getAttribute("data-tab")

		await wrapper.get('[data-testid="alert-card-comments"]').trigger("click")
		await flushPromises()
		expect(tab()).toBe("Comments")

		await wrapper.get('[data-testid="alert-card-iocs"]').trigger("click")
		await flushPromises()
		expect(tab()).toBe("IoCs")
		wrapper.unmount()
	})

	it("puts More before the View / open group in the footer", async () => {
		const wrapper = mountCard(alert)
		await flushPromises()

		const footer = wrapper.get(".alert-card-footer").html()
		expect(footer.indexOf('aria-label="More actions"')).toBeLessThan(footer.indexOf("View"))
	})

	it("shows the selection checkbox only when the list is selectable", async () => {
		expect(mountCard(alert).find(".alert-card-top .n-checkbox").exists()).toBe(false)
		const wrapper = mountCard(alert, { selectable: true })
		await flushPromises()
		expect(wrapper.find(".alert-card-top .n-checkbox").exists()).toBe(true)
	})
})
