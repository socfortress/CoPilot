/**
 * The approvals queue view (D38) mounted over the real queue composable and a mocked API: both tabs list their
 * items; a host item shows its recorded target and the inputs as launched, a Shuffle item SH4's target, each through
 * the run page's own cards (an untrusted value escaped, the server's countdown); Approve confirms then uses the
 * existing route and re-reads; Deny re-reads; the empty texts; "requested by you"; Open run; Refresh.
 */
import type { PlaybookApprovalItem } from "@/types/playbooks.d"
import { flushPromises, mount } from "@vue/test-utils"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h, provide, ref } from "vue"
import { useApprovalsQueue } from "@/views/responseBuilder/useApprovalsQueue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import { SHUFFLE_CHECK_FAILED_TITLE, SHUFFLE_ORG_SHARED_TITLE, SHUFFLE_RUNS_BLOCKED_TITLE, shuffleKeptText } from "../approvalCard"
import ApprovalsQueue from "../ApprovalsQueue.vue"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: p => () => h("i", { class: "icon-stub", "data-icon": p.name }) })
}))

const api = vi.hoisted(() => ({
	listApprovals: vi.fn(),
	approveNode: vi.fn(),
	denyNode: vi.fn(),
	withdrawNode: vi.fn()
}))
vi.mock("@/api", () => ({ default: { playbooks: api } }))

function hostItem(over: Partial<PlaybookApprovalItem> = {}): PlaybookApprovalItem {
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
		pending_inputs: { hostname: "dc01", reason: "beacon‮exe.txt" },
		untrusted_inputs: { reason: { block_id: "b1", block_name: "virustotal_reputation_1", block_type: "virustotal" } },
		target_snapshot: { hostname: "dc01", customer_code: "acme", os: "Windows", critical_asset: true },
		can_decide: true,
		can_withdraw: false,
		...over
	}
}

function shuffleItem(over: Partial<PlaybookApprovalItem> = {}): PlaybookApprovalItem {
	return hostItem({
		run_id: "r2",
		node_id: "s1",
		node_type: "shuffle_action_change",
		node_name: null,
		pending_inputs: { summary: "Block IP" },
		untrusted_inputs: null,
		target_snapshot: { kind: "shuffle_action", app_name: "Jira", app_version: "1.0", action: "create_issue", risk: "change" },
		...over
	})
}

function answer(items: PlaybookApprovalItem[], empty: string | null = null) {
	return { data: { success: true, message: "", approvals: items, empty_reason: empty } }
}

interface WarnOpts { title: string; content: unknown; positiveText: string; negativeText: string; onPositiveClick: () => void }

function render(o: { viewShown?: boolean } = {}) {
	const dialog = { warning: vi.fn<(opts: WarnOpts) => void>() }
	const message = { success: vi.fn(), info: vi.fn(), error: vi.fn() }
	const openRun = vi.fn()
	const askCritical = vi.fn<(attempt: unknown, host: string, resend: (typed: string) => void) => void>()
	const Host = defineComponent({
		setup() {
			const viewShown = ref(o.viewShown ?? true)
			const approvalsQueue = useApprovalsQueue({
				message,
				dialog,
				typeLabels: ref({ velociraptor_quarantine: "Quarantine host", shuffle_action_change: "Shuffle action (change)" }),
				viewShown,
				openRunId: ref(null),
				refreshOpenRun: vi.fn(),
				askCritical
			})
			provide(BuilderKey as symbol, {
				approvalsQueue,
				typeLabels: ref({ velociraptor_quarantine: "Quarantine host", shuffle_action_change: "Shuffle action (change)" }),
				openRun,
				deciding: ref(null),
				respondPrompt: vi.fn()
			})
			return () => h(ApprovalsQueue)
		}
	})
	const w = mount(Host, { attachTo: document.body })
	return { w, dialog, message, openRun, askCritical }
}

function button(w: ReturnType<typeof render>["w"], text: string) {
	return w.findAll("button").find(b => b.text().trim() === text)
}

beforeEach(() => {
	for (const f of Object.values(api)) f.mockReset()
	api.listApprovals.mockImplementation((scope: string) =>
		Promise.resolve(scope === "mine" ? answer([hostItem({ node_id: "q9", self_requested: true, can_decide: false, can_withdraw: true })]) : answer([hostItem(), shuffleItem()]))
	)
	api.approveNode.mockResolvedValue({ data: {} })
	api.denyNode.mockResolvedValue({ data: {} })
	api.withdrawNode.mockResolvedValue({ data: {} })
})
afterEach(() => {
	document.body.innerHTML = ""
})

describe("approvalsQueue view (D38)", () => {
	it("lists the decidable items with their record, and the badge counts them", async () => {
		const { w } = render()
		await flushPromises()
		expect(api.listApprovals).toHaveBeenCalledWith("decidable", expect.anything())
		const host = w.find('[data-test="queue-item-q1"]')
		expect(host.text()).toContain("Quarantine host")
		expect(host.text()).toContain("Contain host")
		expect(host.text()).toContain("#42")
		expect(host.text()).toContain("acme")
		expect(host.text()).toContain("ana")
		expect(w.find('[data-test="queue-badge"]').text()).toBe("2")
		// the recorded host target, with its critical flag
		expect(host.find('[data-test="queue-host"]').text()).toContain("dc01")
		expect(host.find('[data-test="queue-host"]').text()).toContain("Critical asset")
		// the exact inputs as launched, the untrusted value escaped, and where it came from
		expect(host.text()).toContain("Inputs as launched")
		expect(host.text()).not.toContain("‮")
		expect(host.text()).toContain("beacon")
		expect(host.text()).toContain("virustotal_reputation_1")
		// the server's countdown
		expect(host.text()).toContain("expires in 25 min")
		// a Shuffle item shows SH4's target, never the host block
		const sh = w.find('[data-test="queue-item-s1"]')
		expect(sh.find('[data-test="shuffle-approval-target"]').exists()).toBe(true)
		expect(sh.find('[data-test="queue-host"]').exists()).toBe(false)
		expect(sh.text()).toContain("Jira")
		w.unmount()
	})

	it("'I requested' reads mine and marks a self-request; the launcher can withdraw", async () => {
		const { w, dialog } = render()
		await flushPromises()
		await w.find('[data-test="queue-tab-mine"]').trigger("click")
		await flushPromises()
		expect(api.listApprovals).toHaveBeenCalledWith("mine", expect.anything())
		const mine = w.find('[data-test="queue-item-q9"]')
		expect(mine.find('[data-test="queue-self"]').text()).toBe("requested by you")
		expect(button(w, "Approve & run")).toBeUndefined()
		await button(w, "Withdraw")?.trigger("click")
		expect(api.withdrawNode).not.toHaveBeenCalled()
		dialog.warning.mock.calls.at(-1)?.[0].onPositiveClick() // RB-10D: Deny and Withdraw confirm first
		await flushPromises()
		expect(api.withdrawNode).toHaveBeenCalledWith("r1", "q9")
		w.unmount()
	})

	it("approve confirms from the record, asks a critical host's name, then POSTs the existing route and reads the list again", async () => {
		const { w, dialog, askCritical } = render()
		await flushPromises()
		const host = w.find('[data-test="queue-item-q1"]')
		await host.findAll("button").find(b => b.text().trim() === "Approve & run")?.trigger("click")
		expect(api.approveNode).not.toHaveBeenCalled()
		const opts = dialog.warning.mock.calls[0][0]
		expect(opts.title).toBe("Approve and run this change?")
		api.listApprovals.mockClear()
		opts.onPositiveClick()
		await flushPromises()
		// the record says critical: the hostname is asked before anything is sent
		expect(api.approveNode).not.toHaveBeenCalled()
		expect(askCritical.mock.calls[0][1]).toBe("dc01")
		askCritical.mock.calls[0][2]("dc01")
		await flushPromises()
		expect(api.approveNode).toHaveBeenCalledWith("r1", "q1", expect.objectContaining({ selfApprove: false, confirmHostname: "dc01" }))
		expect(api.listApprovals).toHaveBeenCalledWith("decidable", expect.anything())
		w.unmount()
	})

	it("deny POSTs the existing route and reads the list again", async () => {
		const { w, dialog } = render()
		await flushPromises()
		api.listApprovals.mockClear()
		await w.find('[data-test="queue-item-s1"]').findAll("button").find(b => b.text().trim() === "Deny")?.trigger("click")
		expect(api.denyNode).not.toHaveBeenCalled()
		dialog.warning.mock.calls.at(-1)?.[0].onPositiveClick() // RB-10D: Deny and Withdraw confirm first
		await flushPromises()
		expect(api.denyNode).toHaveBeenCalledWith("r2", "s1")
		expect(api.listApprovals).toHaveBeenCalled()
		w.unmount()
	})

	it("shows the server's empty reason as text, else the default", async () => {
		api.listApprovals.mockResolvedValue(answer([], "Only admins and responders decide changes."))
		const a = render()
		await flushPromises()
		expect(a.w.find('[data-test="queue-empty"]').text()).toBe("Only admins and responders decide changes.")
		a.w.unmount()
		api.listApprovals.mockResolvedValue(answer([]))
		const b = render()
		await flushPromises()
		expect(b.w.find('[data-test="queue-empty"]').text()).toBe("Nothing is waiting for your decision.")
		expect(b.w.find('[data-test="queue-badge"]').exists()).toBe(false)
		b.w.unmount()
	})

	it("open run reopens that run in the editor; Refresh reads the list again", async () => {
		const { w, openRun } = render()
		await flushPromises()
		await w.find('[data-test="queue-item-s1"]').findAll("button").find(b => b.text().trim() === "Open run")?.trigger("click")
		expect(openRun).toHaveBeenCalledWith("r2")
		api.listApprovals.mockClear()
		await w.find('[data-test="queue-refresh"]').trigger("click")
		await flushPromises()
		expect(api.listApprovals).toHaveBeenCalledWith("decidable", expect.anything())
		w.unmount()
	})

	it("a backend without the route says so in fixed words", async () => {
		api.listApprovals.mockRejectedValue(Object.assign(new Error("nf"), { response: { status: 404, data: { success: false, message: "Not Found" } } }))
		const { w } = render()
		await flushPromises()
		expect(w.find('[data-test="queue-error"]').text()).toContain("The approvals queue isn't available on this CoPilot backend yet.")
		w.unmount()
	})

	it("is a WAI-ARIA tablist: only the selected tab is tabbable and names the one panel; arrows, Home and End move", async () => {
		const { w } = render()
		await flushPromises()
		const dec = w.find('[data-test="queue-tab-decidable"]')
		const mine = w.find('[data-test="queue-tab-mine"]')
		expect(dec.attributes("tabindex")).toBe("0")
		expect(mine.attributes("tabindex")).toBe("-1")
		expect(dec.attributes("aria-controls")).toBe("rb-queue-panel")
		expect(mine.attributes("aria-controls")).toBeUndefined()
		expect(w.find("#rb-queue-panel").exists()).toBe(true)
		;(dec.element as HTMLElement).focus()
		await dec.trigger("keydown", { key: "ArrowRight" })
		await flushPromises()
		expect(mine.attributes("aria-selected")).toBe("true")
		expect(mine.attributes("tabindex")).toBe("0")
		expect(mine.attributes("aria-controls")).toBe("rb-queue-panel")
		expect(document.activeElement).toBe(mine.element)
		await mine.trigger("keydown", { key: "Home" })
		await flushPromises()
		expect(dec.attributes("aria-selected")).toBe("true")
		expect(document.activeElement).toBe(dec.element)
		await dec.trigger("keydown", { key: "End" })
		await flushPromises()
		expect(document.activeElement).toBe(mine.element)
		await mine.trigger("keydown", { key: "ArrowLeft" })
		await flushPromises()
		expect(document.activeElement).toBe(dec.element)
		w.unmount()
	})

	it("moves focus to the item now in the decided one's place, else the empty line, when the decision removes it", async () => {
		const { w, dialog } = render()
		await flushPromises()
		api.listApprovals.mockImplementation(() => Promise.resolve(answer([hostItem()])))
		const deny = w.find('[data-test="queue-item-s1"]').findAll("button").find(b => b.text().trim() === "Deny")
		;(deny?.element as HTMLElement).focus()
		await deny?.trigger("click")
		dialog.warning.mock.calls.at(-1)?.[0].onPositiveClick() // RB-10D: Deny and Withdraw confirm first
		await flushPromises()
		expect(w.find('[data-test="queue-item-s1"]').exists()).toBe(false)
		expect(document.activeElement).toBe(w.find('[data-test="queue-item-q1"]').element)
		api.listApprovals.mockImplementation(() => Promise.resolve(answer([])))
		const deny2 = w.find('[data-test="queue-item-q1"]').findAll("button").find(b => b.text().trim() === "Deny")
		;(deny2?.element as HTMLElement).focus()
		await deny2?.trigger("click")
		dialog.warning.mock.calls.at(-1)?.[0].onPositiveClick() // RB-10D: Deny and Withdraw confirm first
		await flushPromises()
		expect(document.activeElement).toBe(w.find('[data-test="queue-empty"]').element)
		w.unmount()
	})

	it("leaves focus alone when it is somewhere else on the page", async () => {
		const { w, dialog } = render()
		await flushPromises()
		api.listApprovals.mockImplementation(() => Promise.resolve(answer([hostItem()])))
		const refreshBtn = w.find('[data-test="queue-refresh"]').element as HTMLElement
		refreshBtn.focus()
		await w.find('[data-test="queue-item-s1"]').findAll("button").find(b => b.text().trim() === "Deny")?.trigger("click")
		dialog.warning.mock.calls.at(-1)?.[0].onPositiveClick() // RB-10D: Deny and Withdraw confirm first
		await flushPromises()
		expect(api.denyNode).toHaveBeenCalled()
		expect(document.activeElement).toBe(refreshBtn)
		w.unmount()
	})
})

// SBD-1: a Shuffle refusal on a queued item keeps it waiting: its card shows the notice, Approve goes, Deny stays.
describe("approvalsQueue Shuffle wait refusals (SBD-1)", () => {
	const TITLES = {
		shuffle_check_failed: SHUFFLE_CHECK_FAILED_TITLE,
		shuffle_org_shared: SHUFFLE_ORG_SHARED_TITLE,
		shuffle_runs_blocked: SHUFFLE_RUNS_BLOCKED_TITLE
	} as const

	for (const code of ["shuffle_check_failed", "shuffle_org_shared", "shuffle_runs_blocked"] as const) {
		it(`${code}: the item stays listed with its title, the server's message and the kept line; Deny stays`, async () => {
			const { w, dialog, message } = render()
			await flushPromises()
			api.approveNode.mockRejectedValue(
				Object.assign(new Error("409"), { response: { status: 409, data: { success: false, message: "Shuffle srv text", detail: "not this", code }, headers: {} } })
			)
			await w.find('[data-test="queue-item-s1"]').findAll("button").find(b => b.text().trim() === "Approve & run")?.trigger("click")
			dialog.warning.mock.calls[0][0].onPositiveClick()
			await flushPromises()
			expect(api.approveNode).toHaveBeenCalledTimes(1)
			expect(message.error).not.toHaveBeenCalled()
			const item = w.find('[data-test="queue-item-s1"]')
			expect(item.exists()).toBe(true)
			expect(item.find(".rb-approval-notice-title").text()).toBe(TITLES[code])
			expect(item.text()).toContain("Shuffle srv text")
			expect(item.text()).not.toContain("not this")
			expect(item.text()).toContain(shuffleKeptText(code))
			expect(item.findAll("button").find(b => b.text().trim() === "Approve & run")).toBeUndefined()
			const deny = item.findAll("button").find(b => b.text().trim() === "Deny")
			expect(deny?.attributes("disabled")).toBeUndefined()
			await deny?.trigger("click")
			dialog.warning.mock.calls.at(-1)?.[0].onPositiveClick() // RB-10D: Deny and Withdraw confirm first
			await flushPromises()
			expect(api.denyNode).toHaveBeenCalledWith("r2", "s1")
			w.unmount()
		})
	}
})
