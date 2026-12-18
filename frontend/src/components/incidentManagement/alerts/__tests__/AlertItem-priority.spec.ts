import type { Alert } from "@/types/incidentManagement/alerts"
import { flushPromises, mount } from "@vue/test-utils"
import { NDialogProvider, NMessageProvider } from "naive-ui"
import { createPinia, setActivePinia } from "pinia"
import { beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import AlertItem from "../AlertItem.vue"

/**
 * An alert's card shows its priority before its severity (#1412), with the reason on hover: one split pill
 * on the card, two badges in a compact row. An older server that sends no priority shows none.
 */

vi.mock("@/api", async () => {
	const { pendingApi } = await import("@/components/common/__tests__/modal-page-stubs")
	return { default: pendingApi() }
})
vi.mock("@/composables/useNavigation", () => ({
	useNavigation: () => ({
		routeCustomer: () => ({ navigate: vi.fn() }),
		routeIncidentManagementAlerts: () => ({ navigate: vi.fn(), to: "/" }),
		routeIncidentManagementSource: () => ({ navigate: vi.fn() }),
		routeUser: () => ({ navigate: vi.fn(), to: "/" })
	})
}))

// The overview's lazily loaded parts: replaced, so none finishes loading after the test.
vi.mock("../AlertCreateCaseButton.vue", () => ({ __esModule: true, default: { render: () => null } }))
vi.mock("../AlertSendToChannelButton.vue", () => ({ __esModule: true, default: { render: () => null } }))
vi.mock("../AlertMergeCaseButton.vue", () => ({ __esModule: true, default: { render: () => null } }))
vi.mock("../AlertExclusionRules.vue", () => ({ __esModule: true, default: { render: () => null } }))
vi.mock("../AlertLinkedCases.vue", () => ({ __esModule: true, default: { render: () => null } }))
vi.mock("../AlertUbaLink.vue", () => ({ __esModule: true, default: { render: () => null } }))
vi.mock("../AlertAsset.vue", () => ({ __esModule: true, default: { render: () => null } }))

// The pickers wrap their trigger: render the slot, nothing else.
const slotOnly = defineComponent({
	setup:
		(_, { slots }) =>
		() =>
			h("div", slots.default?.({ loading: false }))
})

const alert = {
	id: 7,
	alert_name: "Malware detected by EDR",
	alert_description: "",
	alert_creation_time: new Date("2026-11-02T12:30:00Z"),
	status: "OPEN",
	source: "crowdstrike",
	customer_code: "ACME",
	assigned_to: null,
	severity: "Critical",
	verdict: null,
	verdict_reason: null,
	verdict_note: null,
	verdict_by: null,
	verdict_at: null,
	time_closed: null,
	comments: [],
	assets: [],
	tags: [],
	linked_cases: [],
	iocs: []
} as unknown as Alert

const stubs = {
	CustomerQuestionBadge: true,
	CustomerQuestionsPanel: true,
	ItemSlaPanel: true,
	AlertDetails: true,
	AlertTimeline: true,
	AlertTags: true,
	EntityDetailsButton: true,
	AlertStatusSwitch: slotOnly,
	AlertVerdictSwitch: slotOnly,
	AlertAssignUser: slotOnly
}

function mountIn(component: unknown, props: Record<string, unknown>) {
	return mount(
		defineComponent({
			setup: () => () =>
				h(NMessageProvider, null, {
					default: () => h(NDialogProvider, null, { default: () => h(component as never, props) })
				})
		}),
		{ global: { stubs } }
	)
}

function mountCard(alertData: Alert, compact = false) {
	return mountIn(AlertItem, { alertData, compact })
}

beforeEach(() => {
	setActivePinia(createPinia())
})

describe("alertItem priority badge", () => {
	const raised = {
		...alert,
		severity: "High",
		priority: "P1",
		priority_change: "raised",
		asset_criticality: "Critical",
		priority_reason: "Raised from P2 (High severity): dc01 is a Critical asset."
	} as Alert

	it("shows the priority before the severity in one pill on the card", async () => {
		const wrapper = mountCard(raised)
		await flushPromises()

		const pill = wrapper.get('[data-testid="alert-priority-badge"]')
		expect(pill.get('[data-testid="priority-tag"]').attributes("data-priority")).toBe("P1")
		expect(pill.get('[data-testid="priority-change"]').attributes("aria-label")).toBe(
			"Raised one step by an asset's criticality"
		)
		expect(pill.get('[data-testid="alert-severity"]').text()).toBe("High")
		expect(pill.text().indexOf("P1")).toBeLessThan(pill.text().indexOf("High"))
	})

	it("shows the priority before the severity in a compact row", async () => {
		const wrapper = mountCard(raised, true)
		await flushPromises()

		const badge = wrapper.get('[data-testid="alert-priority-badge"]')
		expect(badge.text()).toContain("Priority")
		expect(badge.get('[data-testid="priority-tag"]').attributes("data-priority")).toBe("P1")
		const text = wrapper.text()
		expect(text.indexOf("Priority")).toBeLessThan(text.indexOf("Severity"))
	})

	it("shows no priority when an older server sends none, the severity still", async () => {
		const wrapper = mountCard(alert)
		await flushPromises()

		expect(wrapper.find('[data-testid="alert-priority-badge"]').exists()).toBe(false)
		expect(wrapper.get('[data-testid="alert-severity"]').text()).toBe("Critical")
	})
})
