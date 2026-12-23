/**
 * RB-14 on the builder's surfaces: the alert id in the approvals queue item, the run outcome's Alert row (RunOutcome,
 * the End block's view) and the Run pane's "Runs on" card (which took the place of the top bar's alert chip, and of
 * the Run inputs' alert banner) is a real link to the alert's page (AlertLink). The card keeps a type=button that
 * opens the run inputs beside the link (a link can't sit inside a button).
 */
import type { PlaybookApprovalItem } from "@/types/playbooks.d"
import { flushPromises, mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h, reactive, ref } from "vue"
import { createMemoryHistory, createRouter } from "vue-router"
import { BuilderKey, ENTITY_TYPES } from "@/views/responseBuilder/useBuilder"
import ApprovalsQueueItem from "../ApprovalsQueueItem.vue"
import RunInputsPanel from "../RunInputsPanel.vue"
import RunOutcome from "../RunOutcome.vue"
import RunPane from "../RunPane.vue"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: () => () => h("i", { class: "icon-stub" }) })
}))
// the card stack is stubbed, but it still hands its `head` slot (the approvals queue's item draws its header and record in it)
vi.mock("../NodeCards.vue", () => ({
	default: defineComponent({
		name: "NodeCards",
		setup: (_p, { slots }) => () => h("div", { class: "cards-stub" }, slots.head?.({ expiry: null, ended: false }))
	})
}))
// the run's controls: a stand-in that renders the Run pane's `runs-on` and `inputs` slots, as the `run` variant does
vi.mock("../DebuggerPanel.vue", () => ({
	default: defineComponent({
		name: "DebuggerPanel",
		setup: (_p, { slots }) => () => h("div", { class: "dbg-stub" }, [slots["runs-on"]?.(), slots.inputs?.()])
	})
}))
vi.mock("../RunHistory.vue", () => ({ default: defineComponent({ name: "RunHistory", setup: () => () => h("button", { class: "history-stub" }) }) }))
vi.mock("naive-ui", () => ({
	NButton: defineComponent({
		name: "NButton",
		props: { disabled: Boolean },
		emits: ["click"],
		setup: (p, { slots, emit }) => () => h("button", { class: "n-button-stub", disabled: p.disabled, onClick: () => emit("click") }, slots.default?.())
	}),
	NInput: defineComponent({ props: { value: String }, setup: p => () => h("input", { class: "n-input-stub", value: p.value }) }),
	NSelect: defineComponent({ setup: () => () => h("div", { class: "n-select-stub" }) }),
	useMessage: () => ({ success() {}, error() {}, info() {}, warning() {} })
}))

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

	it("the run inputs editor names the alert no more: the 'Runs on' card above it carries the link", async () => {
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
		expect(w.find("a[data-test=alert-link]").exists()).toBe(false)
		expect(w.find(".rb-alert-id").exists()).toBe(false)
		expect(w.text()).not.toContain("#12")
		w.unmount()
	})

	it("the run outcome's Alert row", async () => {
		const router = await makeRouter()
		const c = {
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
			chips: ref([])
		}
		const w = mount(RunOutcome, { global: { plugins: [router], provide: { [BuilderKey]: c } } })
		await flushPromises()
		const row = w.findAll(".rb-end-row").find(r => r.find(".rb-end-k").text() === "Alert")
		expect(row).toBeDefined()
		const a = row?.find("a[data-test=alert-link]")
		expect(a?.exists()).toBe(true)
		expect(a?.text()).toBe("#7")
		expect(a?.attributes("href")).toBe(await hrefOf(7))
		w.unmount()
	})

	it("the Run pane's 'Runs on' card: a link to the alert, and a type=button that opens the run inputs", async () => {
		const router = await makeRouter()
		const runInputsOpen = ref<boolean | null>(null)
		const c = {
			// what the run acts on, and the run inputs folded under it
			alertSummary: ref({ alert_id: 42, alert_name: "Suspicious logon", source: "wazuh", customer_code: "acme", status: "OPEN" }),
			customerCode: ref("acme"),
			customerLocked: ref(true),
			ENTITY_TYPES,
			entities: reactive(Object.fromEntries(ENTITY_TYPES.map(e => [e.key, ""]))),
			candidatesFor: () => [],
			clearAlert: vi.fn(),
			runInputsOpen,
			// the run and its outcome
			nodes: ref([]),
			runNodes: ref([]),
			runId: ref(null),
			runStatus: ref(null),
			running: ref(false),
			runProgress: ref(null),
			runAlertId: ref(null),
			summaryButton: ref("hidden"),
			summaryButtonLabel: ref("Post summary"),
			summaryPostedHint: ref(""),
			postingSummary: ref(false),
			postSummary: vi.fn(),
			chips: ref([])
		}
		const w = mount(RunPane, { global: { plugins: [router], provide: { [BuilderKey]: c } } })
		await flushPromises()
		const line = w.find("[data-test=run-inputs-line]")
		const a = line.find("a[data-test=alert-link]")
		expect(a.exists()).toBe(true)
		expect(a.text()).toBe("Alert #42")
		expect(a.attributes("href")).toBe(await hrefOf(42))
		// the link is not inside a button
		expect(a.element.closest("button")).toBeNull()
		const open = w.find("button[data-test=run-inputs-toggle]")
		expect(open.attributes("type")).toBe("button")
		expect(open.text()).toBe("Change")
		await open.trigger("click")
		expect(runInputsOpen.value).toBe(true)
		w.unmount()
	})
})
