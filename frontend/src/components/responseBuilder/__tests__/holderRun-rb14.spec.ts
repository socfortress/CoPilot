/**
 * RB-14: a host_locked refusal names the run holding the host's lock (`holder_run_id`). It is read only as a path-safe
 * id and carried on host_locked's wait notice only; the approval card offers "Open that run" once the server says the
 * caller may view it (the decider's runViewable), and opens it through the decider's openRun (the builder's run view).
 * No button for a run the caller can't view, without openRun, on another wait refusal, or for a stale answer. In the
 * approvals queue the item's card gets the builder's openRun and runViewable.
 */
import type { ApprovalNotice } from "../approvalCard"
import type { PlaybookApprovalItem, PlaybookNodeRun } from "@/types/playbooks.d"
import { flushPromises, mount } from "@vue/test-utils"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h, nextTick, provide, ref } from "vue"
import { classifyApproveRefusal, readApproveRefusal } from "@/views/responseBuilder/approvals"
import { useApprovalsQueue } from "@/views/responseBuilder/useApprovalsQueue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import ApprovalCard from "../ApprovalCard.vue"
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

const ATTEMPT = { runId: "r1", nodeId: "q1", selfApprove: false }
const HOLDER = "0f3c9a2b7d4e4f61a8b2c3d4e5f60718"

function refusal(data: Record<string, unknown>, status = 409) {
	return Object.assign(new Error(String(status)), { response: { status, data: { success: false, message: "Locked", ...data }, headers: {} } })
}

describe("reading a host lock's holder (RB-14)", () => {
	it("reads holder_run_id when it is a path-safe id; anything else is null", () => {
		expect(readApproveRefusal(refusal({ code: "host_locked", holder_run_id: HOLDER })).holderRunId).toBe(HOLDER)
		expect(readApproveRefusal(refusal({ code: "host_locked", holder_run_id: "run_ab-1" })).holderRunId).toBe("run_ab-1")
		for (const bad of ["../x", "a/b", "", "a b", "x".repeat(65), 42, null, { id: 1 }]) {
			expect(readApproveRefusal(refusal({ code: "host_locked", holder_run_id: bad })).holderRunId).toBeNull()
		}
		expect(readApproveRefusal(refusal({ code: "host_locked" })).holderRunId).toBeNull()
	})

	it("carries it on host_locked's wait notice only", () => {
		const locked = classifyApproveRefusal(readApproveRefusal(refusal({ code: "host_locked", holder_run_id: HOLDER })), ATTEMPT, 0)
		expect(locked).toMatchObject({ kind: "notice", notice: { kind: "wait", code: "host_locked", holderRunId: HOLDER } })
		const capped = classifyApproveRefusal(readApproveRefusal(refusal({ code: "rate_limited", holder_run_id: HOLDER }, 429)), ATTEMPT, 0)
		expect(capped.kind).toBe("notice")
		expect(capped.kind === "notice" && "holderRunId" in capped.notice).toBe(false)
		const bare = classifyApproveRefusal(readApproveRefusal(refusal({ code: "host_locked" })), ATTEMPT, 0)
		expect(bare.kind === "notice" && "holderRunId" in bare.notice).toBe(false)
	})
})

function awaiting(): PlaybookNodeRun {
	return { node_id: "q1", node_type: "velociraptor_quarantine", status: "awaiting_approval", summary: "", approval_expires_in_seconds: 600, can_decide: true }
}

function lockNotice(holder: string | null, code: "host_locked" | "rate_limited" = "host_locked"): ApprovalNotice {
	return { kind: "wait", code, message: "The host is locked by another run.", retryAfterSeconds: 30, untilMs: Date.now() + 60_000, holderRunId: holder }
}

function ctx(notice: { value: ApprovalNotice | null }, over: Record<string, unknown> = {}) {
	return {
		approveNode: vi.fn(),
		denyNode: vi.fn(),
		withdrawNode: vi.fn(),
		acknowledgeDrift: vi.fn(),
		approvalNotice: (): ApprovalNotice | null => notice.value,
		onApprovalExpired: vi.fn(),
		deciding: ref(null),
		lastPollAt: ref(Date.now()),
		runStatus: ref(null),
		openRun: vi.fn(),
		runViewable: vi.fn(async () => true),
		...over
	}
}

function render(c: Record<string, unknown>) {
	return mount(ApprovalCard, { props: { nodeId: "q1", result: awaiting(), risk: "change", untrusted: [] }, global: { provide: { [BuilderKey]: c } } })
}

function deferred() {
	let resolve: (v: boolean) => void = () => {}
	const promise = new Promise<boolean>(r => {
		resolve = r
	})
	return { promise, resolve }
}

describe("approvalCard 'Open that run' (RB-14)", () => {
	it("shows once the holder is viewable, and opens it through the decider's openRun", async () => {
		const c = ctx(ref(lockNotice(HOLDER)))
		const w = render(c)
		await flushPromises()
		expect(c.runViewable).toHaveBeenCalledWith(HOLDER)
		const b = w.find("[data-test=open-holder-run]")
		expect(b.exists()).toBe(true)
		expect(b.text()).toContain("Open that run")
		// the server's message is shown as it came
		expect(w.text()).toContain("The host is locked by another run.")
		await b.trigger("click")
		expect(c.openRun).toHaveBeenCalledWith(HOLDER)
		w.unmount()
	})

	it("no button when the caller may not view the holder", async () => {
		const c = ctx(ref(lockNotice(HOLDER)), { runViewable: vi.fn(async () => false) })
		const w = render(c)
		await flushPromises()
		expect(w.find("[data-test=open-holder-run]").exists()).toBe(false)
		w.unmount()
	})

	it("no button (and no probe) when the decider has no openRun", async () => {
		const c = ctx(ref(lockNotice(HOLDER)), { openRun: undefined })
		const w = render(c)
		await flushPromises()
		expect(c.runViewable).not.toHaveBeenCalled()
		expect(w.find("[data-test=open-holder-run]").exists()).toBe(false)
		w.unmount()
	})

	it("no button on another wait refusal, or a host lock naming no run", async () => {
		for (const n of [lockNotice(HOLDER, "rate_limited"), lockNotice(null)]) {
			const c = ctx(ref(n))
			const w = render(c)
			await flushPromises()
			expect(c.runViewable).not.toHaveBeenCalled()
			expect(w.find("[data-test=open-holder-run]").exists()).toBe(false)
			w.unmount()
		}
	})

	it("a stale answer (the notice moved on to another holder) shows nothing; the new holder's answer decides", async () => {
		const answers: Record<string, ReturnType<typeof deferred>> = { aaa: deferred(), bbb: deferred() }
		const notice = ref<ApprovalNotice | null>(lockNotice("aaa"))
		const c = ctx(notice, { runViewable: vi.fn((id: string) => answers[id].promise) })
		const w = render(c)
		await flushPromises()
		notice.value = lockNotice("bbb")
		await nextTick()
		answers.aaa.resolve(true)
		await flushPromises()
		expect(w.find("[data-test=open-holder-run]").exists()).toBe(false)
		answers.bbb.resolve(true)
		await flushPromises()
		await w.find("[data-test=open-holder-run]").trigger("click")
		expect(c.openRun).toHaveBeenCalledWith("bbb")
		expect(c.openRun).not.toHaveBeenCalledWith("aaa")
		w.unmount()
	})
})

function hostItem(): PlaybookApprovalItem {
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

interface WarnOpts { title: string; onPositiveClick: () => void }

beforeEach(() => {
	for (const f of Object.values(api)) f.mockReset()
	api.listApprovals.mockImplementation((scope: string) =>
		Promise.resolve({ data: { success: true, message: "", approvals: scope === "mine" ? [] : [hostItem()], empty_reason: null } })
	)
})
afterEach(() => {
	document.body.innerHTML = ""
})

describe("approvals queue item: the holder opens through the builder (RB-14)", () => {
	it("a host_locked refusal on a queued item offers 'Open that run', using the builder's runViewable and openRun", async () => {
		const dialog = { warning: vi.fn<(opts: WarnOpts) => void>() }
		const openRun = vi.fn()
		const runViewable = vi.fn(async () => true)
		const Host = defineComponent({
			setup() {
				const approvalsQueue = useApprovalsQueue({
					message: { success: vi.fn(), info: vi.fn(), error: vi.fn() },
					dialog,
					typeLabels: ref({ velociraptor_quarantine: "Quarantine host" }),
					viewShown: ref(true),
					openRunId: ref(null),
					refreshOpenRun: vi.fn(),
					askCritical: vi.fn()
				})
				provide(BuilderKey as symbol, {
					approvalsQueue,
					typeLabels: ref({ velociraptor_quarantine: "Quarantine host" }),
					openRun,
					runViewable,
					deciding: ref(null),
					respondPrompt: vi.fn()
				})
				return () => h(ApprovalsQueue)
			}
		})
		const w = mount(Host, { attachTo: document.body })
		await flushPromises()
		api.approveNode.mockRejectedValue(refusal({ code: "host_locked", holder_run_id: HOLDER, retry_after_seconds: 30 }))
		const item = () => w.find('[data-test="queue-item-q1"]')
		await item().findAll("button").find(b => b.text().trim() === "Approve & run")?.trigger("click")
		dialog.warning.mock.calls[0][0].onPositiveClick()
		await flushPromises()
		expect(api.approveNode).toHaveBeenCalledTimes(1)
		expect(runViewable).toHaveBeenCalledWith(HOLDER)
		const b = item().find("[data-test=open-holder-run]")
		expect(b.exists()).toBe(true)
		await b.trigger("click")
		expect(openRun).toHaveBeenCalledWith(HOLDER)
		w.unmount()
	})
})

// RB-14 (review): two change blocks of one run can wait on the same host, so the holder can be the card's own run. That
// run is already the one shown (the canvas) or the item's own (the queue's "Open run"): never offered as "that run".
describe("the holder is the card's own run (RB-14)", () => {
	it("on the canvas: no button and no probe when the holder is the builder's open run", async () => {
		const c = ctx(ref(lockNotice(HOLDER)), { runId: ref(HOLDER) })
		const w = render(c)
		await flushPromises()
		expect(c.runViewable).not.toHaveBeenCalled()
		expect(w.find("[data-test=open-holder-run]").exists()).toBe(false)
		w.unmount()
	})

	it("on the canvas: another open run still gets the button", async () => {
		const c = ctx(ref(lockNotice(HOLDER)), { runId: ref("some-other-run") })
		const w = render(c)
		await flushPromises()
		expect(w.find("[data-test=open-holder-run]").exists()).toBe(true)
		w.unmount()
	})

	it("in the queue: a holder that is the item's own run offers nothing", async () => {
		const dialog = { warning: vi.fn<(opts: WarnOpts) => void>() }
		const openRun = vi.fn()
		const runViewable = vi.fn(async () => true)
		const Host = defineComponent({
			setup() {
				const approvalsQueue = useApprovalsQueue({
					message: { success: vi.fn(), info: vi.fn(), error: vi.fn() },
					dialog,
					typeLabels: ref({ velociraptor_quarantine: "Quarantine host" }),
					viewShown: ref(true),
					openRunId: ref(null),
					refreshOpenRun: vi.fn(),
					askCritical: vi.fn()
				})
				provide(BuilderKey as symbol, {
					approvalsQueue,
					typeLabels: ref({ velociraptor_quarantine: "Quarantine host" }),
					openRun,
					runViewable,
					deciding: ref(null),
					respondPrompt: vi.fn()
				})
				return () => h(ApprovalsQueue)
			}
		})
		const w = mount(Host, { attachTo: document.body })
		await flushPromises()
		// the item's run is "r1"
		api.approveNode.mockRejectedValue(refusal({ code: "host_locked", holder_run_id: "r1", retry_after_seconds: 30 }))
		const item = () => w.find('[data-test="queue-item-q1"]')
		await item().findAll("button").find(b => b.text().trim() === "Approve & run")?.trigger("click")
		dialog.warning.mock.calls[0][0].onPositiveClick()
		await flushPromises()
		expect(api.approveNode).toHaveBeenCalledTimes(1)
		expect(runViewable).not.toHaveBeenCalled()
		expect(item().find("[data-test=open-holder-run]").exists()).toBe(false)
		w.unmount()
	})
})
