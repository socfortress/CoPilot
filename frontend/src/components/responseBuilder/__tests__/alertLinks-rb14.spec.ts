/**
 * RB-14 on the builder's surfaces: the alert id in the approvals queue item, the Run inputs' alert banner, the End
 * panel's Alert row and the top bar's alert chip is a real link to the alert's page (AlertLink). The chip keeps a
 * type=button that opens the run inputs beside the link (a link can't sit inside a button).
 */
import type { PlaybookApprovalItem } from "@/types/playbooks.d"
import { flushPromises, mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h, reactive, ref } from "vue"
import { createMemoryHistory, createRouter } from "vue-router"
import { BuilderKey, ENTITY_TYPES } from "@/views/responseBuilder/useBuilder"
import ApprovalsQueueItem from "../ApprovalsQueueItem.vue"
import BuildPane from "../BuildPane.vue"
import RunInputsPanel from "../RunInputsPanel.vue"
import TopBar from "../TopBar.vue"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: () => () => h("i", { class: "icon-stub" }) })
}))
vi.mock("../NodeCards.vue", () => ({ default: defineComponent({ name: "NodeCards", setup: () => () => h("div", { class: "cards-stub" }) }) }))
vi.mock("../AppsBrowser.vue", () => ({ default: defineComponent({ name: "AppsBrowser", setup: () => () => h("div") }) }))
vi.mock("../BlockConfig.vue", () => ({ default: defineComponent({ name: "BlockConfig", setup: () => () => h("div") }) }))
vi.mock("naive-ui", () => {
	const slot = (cls: string) => defineComponent({ setup: (_p, { slots }) => () => h("div", { class: cls }, [slots.trigger?.(), slots.default?.()]) })
	return {
		NButton: defineComponent({
			name: "NButton",
			props: { disabled: Boolean },
			emits: ["click"],
			setup: (p, { slots, emit }) => () => h("button", { class: "n-button-stub", disabled: p.disabled, onClick: () => emit("click") }, slots.default?.())
		}),
		NButtonGroup: slot("n-bgroup"),
		NDropdown: slot("n-dropdown-stub"),
		NPopover: slot("n-popover-stub"),
		NModal: defineComponent({ props: { show: Boolean }, setup: (p, { slots }) => () => (p.show ? h("div", slots.default?.()) : null) }),
		NInput: defineComponent({ props: { value: String }, setup: p => () => h("input", { class: "n-input-stub", value: p.value }) }),
		NSelect: defineComponent({ setup: () => () => h("div", { class: "n-select-stub" }) }),
		useMessage: () => ({ success() {}, error() {}, info() {}, warning() {} })
	}
})

const Blank = defineComponent({ setup: () => () => h("div") })

async function makeRouter() {
	const router = createRouter({
		history: createMemoryHistory(),
		routes: [
			{ path: "/", name: "Home", component: Blank },
			{ path: "/incident-management/alerts/:id", name: "IncidentManagement-Alert", component: Blank }
		]
	})
	await router.push("/")
	return router
}

async function hrefOf(id: number) {
	return (await makeRouter()).resolve({ name: "IncidentManagement-Alert", params: { id: String(id) } }).href
}

function item(): PlaybookApprovalItem {
	return {
		run_id: "r1",
		node_id: "q1",
		node_type: "velociraptor_quarantine",
		node_name: "quarantine_host",
		playbook_name: "Contain host",
		alert_id: 42,
		customer_code: "acme",
		requested_by: "ana",
		self_requested: false,
		simulated: false,
		awaiting_since: "2026-11-24T10:00:00Z",
		expires_in_seconds: 1500,
		approval_expires_at: null,
		pending_inputs: { hostname: "dc01" },
		untrusted_inputs: null,
		target_snapshot: { hostname: "dc01", customer_code: "acme", os: "Windows", critical_asset: false },
		can_decide: true,
		can_withdraw: false
	}
}

describe("alert ids link to the alert's page (RB-14)", () => {
	it("the approvals queue item's Alert", async () => {
		const router = await makeRouter()
		const c = { approvalsQueue: { deciderFor: () => ({}) }, typeLabels: ref({}), openRun: vi.fn(), runViewable: vi.fn() }
		const w = mount(ApprovalsQueueItem, {
			props: { item: item(), scope: "decidable", receivedAt: Date.now() },
			global: { plugins: [router], provide: { [BuilderKey]: c } }
		})
		await flushPromises()
		const a = w.find("a[data-test=alert-link]")
		expect(a.exists()).toBe(true)
		expect(a.text()).toBe("#42")
		expect(a.attributes("href")).toBe(await hrefOf(42))
		w.unmount()
	})

	it("the run inputs' alert banner (still .rb-alert-id '#12')", async () => {
		const router = await makeRouter()
		const c = {
			alertSummary: ref({ alert_id: 12, alert_name: "Suspicious logon", source: "wazuh", customer_code: "acme", status: "OPEN" }),
			customerCode: ref("acme"),
			customerLocked: ref(true),
			ENTITY_TYPES,
			entities: reactive(Object.fromEntries(ENTITY_TYPES.map(e => [e.key, ""]))),
			candidatesFor: () => [],
			clearAlert: vi.fn()
		}
		const w = mount(RunInputsPanel, { global: { plugins: [router], provide: { [BuilderKey]: c } } })
		await flushPromises()
		const a = w.find("a[data-test=alert-link]")
		expect(a.exists()).toBe(true)
		expect(a.classes()).toContain("rb-alert-id")
		expect(w.find(".rb-alert-id").text()).toBe("#12")
		expect(a.attributes("href")).toBe(await hrefOf(12))
		w.unmount()
	})

	it("the End panel's Alert row", async () => {
		const router = await makeRouter()
		const c = {
			leftView: ref("end"),
			selectedNode: ref(null),
			selectedId: ref(null),
			cat: {},
			addAfterLabel: ref(null),
			addEntry: vi.fn(),
			running: ref(false),
			runProgress: ref(null),
			runStatus: ref({ status: "completed", ok_count: 1, node_count: 1, created_by: "alice", alert_id: 7, created_at: null, completed_at: null, dry_run: false }),
			runId: ref("run_abc"),
			runAlertId: ref(7),
			summaryButton: ref("idle"),
			summaryButtonLabel: ref("Post summary"),
			summaryPostedHint: ref(""),
			postingSummary: ref(false),
			postSummary: vi.fn(),
			chips: ref([]),
			openDebugger: vi.fn()
		}
		const w = mount(BuildPane, { global: { plugins: [router], provide: { [BuilderKey]: c } } })
		await flushPromises()
		const row = w.findAll(".rb-end-row").find(r => r.find(".rb-end-k").text() === "Alert")
		expect(row).toBeDefined()
		const a = row?.find("a[data-test=alert-link]")
		expect(a?.exists()).toBe(true)
		expect(a?.text()).toBe("#7")
		expect(a?.attributes("href")).toBe(await hrefOf(7))
		w.unmount()
	})

	it("the top bar's chip: a link to the alert, and a type=button that still opens the run inputs", async () => {
		const router = await makeRouter()
		const c = {
			alertSummary: ref({ alert_id: 42, alert_name: "Suspicious logon", customer_code: "acme" }),
			chips: ref([]),
			appsView: ref(false),
			approvalsView: ref(false),
			editorCovered: ref(false),
			approvalsQueue: { badge: ref(0), badgeMore: ref(false) },
			apps: { showEditor: vi.fn(), enterApps: vi.fn(), enterApprovals: vi.fn() },
			showRunInputs: vi.fn(),
			openLibrary: vi.fn(),
			nodes: ref([{ id: "a" }]),
			running: ref(false),
			launch: vi.fn(),
			summaryButton: ref("hidden"),
			summaryButtonLabel: ref("Post summary"),
			summaryPostedHint: ref(""),
			postingSummary: ref(false),
			runAlertId: ref(null),
			postSummary: vi.fn(),
			clearAll: vi.fn(),
			banners: ref([]),
			loadedKind: ref("saved"),
			sourceLabelText: ref("Saved"),
			pbName: ref("My playbook"),
			pbScope: ref(null),
			isDirty: ref(false),
			issues: ref([]),
			issueCount: ref(0),
			selectIssueBlock: vi.fn(),
			settingsOpen: ref(false),
			saving: ref(false),
			saveOrSaveAs: vi.fn(),
			openSaveAs: vi.fn(),
			saveAsCopy: vi.fn(),
			exportJson: vi.fn(),
			saveAsOpen: ref(false),
			saveName: ref(""),
			launchGuarded: vi.fn(),
			customerCode: ref(""),
			isSavedPlaybook: ref(true),
			isAdmin: ref(true),
			canUpdateInPlace: ref(true),
			scopeOptions: ref([]),
			saveAsScope: ref(null),
			pbStoredScope: ref("acme"),
			pbCreatedBy: ref("alice"),
			issuesOpen: ref(false),
			validating: ref(false),
			validateNow: vi.fn(),
			issueCheckedClean: ref(false),
			issueCheckPartial: ref(false),
			runOrderIds: ref([])
		}
		const w = mount(TopBar, { global: { plugins: [router], provide: { [BuilderKey]: c } } })
		await flushPromises()
		const chip = w.find(".rb-alert-chip")
		const a = chip.find("a[data-test=alert-link]")
		expect(a.exists()).toBe(true)
		expect(a.text()).toBe("#42")
		expect(a.attributes("href")).toBe(await hrefOf(42))
		// the link is not inside a button
		expect(a.element.closest("button")).toBeNull()
		const open = chip.find("button.rb-alert-chip-open")
		expect(open.attributes("type")).toBe("button")
		await open.trigger("click")
		expect(c.showRunInputs).toHaveBeenCalledTimes(1)
		w.unmount()
	})
})
