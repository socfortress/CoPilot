/**
 * ApprovalCard (D27-D29) mounted over a stub builder context: Approve / Deny by the server's `can_decide`,
 * Withdraw by `can_withdraw`, the running state of an approved action, the expiry countdown and the refusal
 * notices (the drift diff as text with its acknowledgement, a closed target, the approver cap).
 */
import type { ApprovalNotice } from "../approvalCard"
import type { PlaybookNodeRun } from "@/types/playbooks.d"
import { mount } from "@vue/test-utils"
import { afterEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h, nextTick, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import {
	SHUFFLE_CHECK_FAILED_TITLE,
	SHUFFLE_ORG_SHARED_KEPT_TEXT,
	SHUFFLE_ORG_SHARED_TITLE,
	SHUFFLE_RUNS_BLOCKED_TITLE,
	SHUFFLE_WAIT_KEPT_TEXT
} from "../approvalCard"
import ApprovalCard from "../ApprovalCard.vue"
import { ORG_FAMILY_UNKNOWN } from "../shuffle"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: p => () => h("i", { class: "icon-stub", "data-icon": p.name }) })
}))

const MIN = 60_000

function awaiting(over: Partial<PlaybookNodeRun> = {}): PlaybookNodeRun {
	return { node_id: "q1", node_type: "velociraptor_quarantine", status: "awaiting_approval", summary: "", approval_expires_in_seconds: 600, ...over }
}

function ctx(over: Record<string, unknown> = {}) {
	return {
		approveNode: vi.fn(),
		denyNode: vi.fn(),
		withdrawNode: vi.fn(),
		acknowledgeDrift: vi.fn(),
		approvalNotice: (): ApprovalNotice | null => null,
		onApprovalExpired: vi.fn(),
		deciding: ref(null),
		lastPollAt: ref(Date.now()),
		runStatus: ref(null),
		pollLost: ref(false),
		refreshRun: vi.fn(),
		...over
	}
}

function render(c: Record<string, unknown>, result: PlaybookNodeRun, risk = "change") {
	return mount(ApprovalCard, { props: { nodeId: "q1", result, risk, untrusted: [] }, global: { provide: { [BuilderKey]: c } } })
}

function button(w: ReturnType<typeof render>, text: string) {
	return w.findAll("button").find(b => b.text().trim() === text)
}

afterEach(() => {
	vi.useRealTimers()
})

describe("approvalCard decisions (D28)", () => {
	it("shows Approve, Deny and Withdraw by capability; each calls the builder with the node id only", async () => {
		const c = ctx()
		const w = render(c, awaiting({ can_decide: true, can_withdraw: true }))
		expect(w.text()).toContain("Awaiting approval")
		await button(w, "Approve & run")?.trigger("click")
		expect(c.approveNode).toHaveBeenCalledWith("q1")
		await button(w, "Deny")?.trigger("click")
		expect(c.denyNode).toHaveBeenCalledWith("q1")
		await button(w, "Withdraw")?.trigger("click")
		expect(c.withdrawNode).toHaveBeenCalledWith("q1")
	})

	it("shows no decision for a caller who can neither decide nor withdraw, and says who decides", () => {
		const w = render(ctx(), awaiting({ can_decide: false, can_withdraw: false }))
		for (const t of ["Approve & run", "Deny", "Withdraw"]) expect(button(w, t)).toBeUndefined()
		expect(w.text()).toContain("An admin or responder with access to this run's customer and host decides this action.")
	})

	it("the launcher who can't decide sees Withdraw only", () => {
		const w = render(ctx(), awaiting({ can_decide: false, can_withdraw: true }))
		expect(button(w, "Approve & run")).toBeUndefined()
		expect(button(w, "Withdraw")).toBeDefined()
	})
})

describe("approvalCard running state (D27)", () => {
	it("an approved change running says so with its approver; without a decider it renders nothing", () => {
		const running: PlaybookNodeRun = { node_id: "q1", node_type: "velociraptor_quarantine", status: "running", summary: "", decided_by: "ana" }
		const w = render(ctx(), running)
		expect(w.text()).toContain("Running approved action…")
		expect(w.text()).toContain("Approved by ana")
		expect(render(ctx(), { ...running, decided_by: null }).text()).toBe("")
	})
})

describe("approvalCard notices (D29)", () => {
	it("renders a drift diff as text, and only 'Acknowledge and approve' approves", async () => {
		const notice: ApprovalNotice = {
			kind: "drift",
			message: "Host changed <b>x</b>",
			rows: [{ field: "os", label: "OS", queued: "<b>x</b>", now: "evil‮txt" }],
			fingerprint: "0123456789abcdef",
			attempt: { runId: "r1", nodeId: "q1", selfApprove: false }
		}
		const c = ctx({ approvalNotice: () => notice })
		const w = render(c, awaiting({ can_decide: true }))
		expect(w.find("b").exists()).toBe(false)
		expect(w.text()).toContain("<b>x</b>")
		expect(w.text()).toContain("When queued")
		expect(w.text()).not.toContain("‮")
		expect(button(w, "Approve & run")).toBeUndefined()
		await button(w, "Acknowledge and approve")?.trigger("click")
		expect(c.acknowledgeDrift).toHaveBeenCalledWith("q1")
		expect(c.approveNode).not.toHaveBeenCalled()
	})

	it("a target that changed takes Approve away and keeps Deny", () => {
		const notice: ApprovalNotice = { kind: "closed", code: "target_changed", message: "The host moved customer. Deny it to close this action.", rows: [] }
		const w = render(ctx({ approvalNotice: () => notice }), awaiting({ can_decide: true }))
		expect(w.text()).toContain("The host moved customer.")
		expect(button(w, "Approve & run")).toBeUndefined()
		expect(button(w, "Deny")).toBeDefined()
	})

	it("the approver cap shows its message, holds Approve until Retry-After and never retries by itself", async () => {
		vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "Date"] })
		vi.setSystemTime(Date.parse("2026-11-23T12:00:00Z"))
		const notice: ApprovalNotice = {
			kind: "wait",
			code: "rate_limited",
			message: "You approved 20 actions in the last hour; try again in 10 minutes.",
			retryAfterSeconds: 120,
			untilMs: Date.now() + 120_000
		}
		const c = ctx({ approvalNotice: () => notice, lastPollAt: ref(Date.now()) })
		const w = render(c, awaiting({ can_decide: true, approval_expires_in_seconds: 1800 }))
		expect(w.text()).toContain("try again in 10 minutes")
		expect(w.text()).toContain("You can try again at")
		expect(button(w, "Approve & run")).toBeUndefined()
		expect(button(w, "Deny")).toBeDefined()
		vi.advanceTimersByTime(121_000)
		await nextTick()
		expect(button(w, "Approve & run")).toBeDefined()
		expect(w.text()).not.toContain("try again in 10 minutes")
		expect(c.approveNode).not.toHaveBeenCalled()
	})

	it("renders the drift diff as a real table (header cells, one row per field) and focuses the notice", async () => {
		const notice = ref<ApprovalNotice | null>(null)
		const c = ctx({ approvalNotice: () => notice.value })
		const w = mount(ApprovalCard, {
			props: { nodeId: "q1", result: awaiting({ can_decide: true }), risk: "change", untrusted: [] },
			global: { provide: { [BuilderKey]: c } },
			attachTo: document.body
		})
		notice.value = {
			kind: "drift",
			message: "Host changed",
			rows: [
				{ field: "os", label: "OS", queued: "windows", now: "linux" },
				{ field: "quarantined", label: "Quarantine state", queued: "no", now: "yes" }
			],
			fingerprint: "0123456789abcdef",
			attempt: { runId: "r1", nodeId: "q1", selfApprove: false }
		}
		await nextTick()
		await nextTick()
		const table = w.find("table.rb-approval-diff")
		expect(table.exists()).toBe(true)
		expect(table.findAll("thead th[scope=col]").map(t => t.text())).toEqual(["Field", "When queued", "Now"])
		const rows = table.findAll("tbody tr")
		expect(rows.map(r => r.findAll("th, td").map(x => x.text()))).toEqual([
			["OS", "windows", "linux"],
			["Quarantine state", "no", "yes"]
		])
		expect(document.activeElement).toBe(w.find(".rb-approval-notice").element)
		w.unmount()
	})

	it("a simulated run says approving should fake the change, never that it changes the endpoint", () => {
		const w = render(ctx({ runStatus: ref({ status: "awaiting_approval", simulated: true }) }), awaiting({ can_decide: true }))
		expect(w.text()).toContain("Simulated run")
		expect(w.text()).not.toContain("This changes the endpoint")
		const live = render(ctx(), awaiting({ can_decide: false }))
		expect(live.text()).not.toContain("runs it as you")
	})

	it("an approved action whose run the poller lost says so and offers a Refresh", async () => {
		const c = ctx({ pollLost: ref(true) })
		const w = render(c, { node_id: "q1", node_type: "velociraptor_quarantine", status: "running", summary: "", decided_by: "ana" })
		expect(w.text()).toContain("Lost contact with the run")
		expect(w.text()).not.toContain("Running approved action…")
		await button(w, "Refresh")?.trigger("click")
		expect(c.refreshRun).toHaveBeenCalledTimes(1)
	})
})

describe("approvalCard expiry (D29)", () => {
	it("a block awaiting for 61 minutes reads expired, offers no Approve and asks for a refresh once", () => {
		const c = ctx()
		const w = render(c, awaiting({ can_decide: true, approval_expires_in_seconds: null, awaiting_since: new Date(Date.now() - 61 * MIN).toISOString() }))
		expect(w.find(".rb-approval-expiry").text()).toBe("expired")
		expect(button(w, "Approve & run")).toBeUndefined()
		expect(c.onApprovalExpired).toHaveBeenCalledTimes(1)
	})

	it("counts down minute by minute", async () => {
		vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "Date"] })
		vi.setSystemTime(Date.parse("2026-11-23T12:00:00Z"))
		const c = ctx({ lastPollAt: ref(Date.now()) })
		const w = render(c, awaiting({ can_decide: true, approval_expires_in_seconds: 600 }))
		expect(w.find(".rb-approval-expiry").text()).toBe("expires in 10 min")
		const w2 = render(ctx({ lastPollAt: ref(Date.now()) }), awaiting({ can_decide: true, approval_expires_in_seconds: 90 }))
		expect(w2.find(".rb-approval-expiry").text()).toBe("expires in 2 min")
		await vi.advanceTimersByTimeAsync(31_000)
		await nextTick()
		expect(w2.find(".rb-approval-expiry").text()).toBe("expires in 1 min")
		await vi.advanceTimersByTimeAsync(60_000)
		await nextTick()
		expect(w2.find(".rb-approval-expiry").text()).toBe("expired")
	})
})

// D34: a change re-queued after an interruption (R18 data.requeued) comes back awaiting approval; the rendered card
// says an earlier attempt may have run and names that attempt's approver, as text.
describe("approvalCard re-queued change (D34)", () => {
	it("shows the 'Fresh approval needed' line with the earlier approver, beside the usual decisions", () => {
		const w = render(
			ctx(),
			awaiting({ can_decide: true, data: { requeued: { previous_decided_by: "bo<b>", previous_decided_at: "2026-11-23T10:00:00Z" } } })
		)
		expect(w.text()).toContain("Fresh approval needed: an earlier attempt was interrupted and may have run (approved by bo<b> at ")
		expect(w.text()).toContain("Check the host before approving it again.")
		expect(w.html()).not.toContain("<b>")
		expect(button(w, "Approve & run")).toBeDefined()
	})

	it("says nothing of a re-queue for an ordinary awaiting change", () => {
		expect(render(ctx(), awaiting({ can_decide: true })).text()).not.toContain("Fresh approval needed")
	})
})

describe("approvalCard endpoint mode changed (R47)", () => {
	const TEXT = "This run was launched simulated; endpoint actions run live now. <b>Nothing ran.</b>"

	it("the run's mode_changed is said up front, as text, and Approve is hidden; Deny and Withdraw stay", () => {
		const c = ctx({ runStatus: ref({ status: "awaiting_approval", mode_changed: TEXT }) })
		const w = render(c, awaiting({ can_decide: true, can_withdraw: true }))
		const box = w.find(".rb-approval-mode")
		expect(box.exists()).toBe(true)
		expect(box.text()).toContain("Endpoint mode changed since launch")
		expect(box.text()).toContain(TEXT)
		expect(box.find("b").exists()).toBe(false)
		expect(button(w, "Approve & run")).toBeUndefined()
		expect(button(w, "Deny")).toBeDefined()
		expect(button(w, "Withdraw")).toBeDefined()
	})

	it("no mode_changed (an older backend, or null) changes nothing", () => {
		for (const rs of [{ status: "awaiting_approval" }, { status: "awaiting_approval", mode_changed: null }]) {
			const w = render(ctx({ runStatus: ref(rs) }), awaiting({ can_decide: true }))
			expect(w.find(".rb-approval-mode").exists()).toBe(false)
			expect(button(w, "Approve & run")).toBeDefined()
		}
	})

	it("a coded 409 mode_changed refusal reads as that notice, said once, and hides Approve", () => {
		const notice: ApprovalNotice = { kind: "closed", code: "mode_changed", message: TEXT, rows: [] }
		const c = ctx({ approvalNotice: () => notice, runStatus: ref({ status: "awaiting_approval", mode_changed: TEXT }) })
		const w = render(c, awaiting({ can_decide: true, can_withdraw: true }))
		expect(w.find(".rb-approval-mode").exists()).toBe(false)
		expect(w.find(".rb-approval-notice.k-closed").text()).toContain("Endpoint mode changed since launch")
		expect(w.find(".rb-approval-notice.k-closed").text()).toContain(TEXT)
		expect(button(w, "Approve & run")).toBeUndefined()
		expect(button(w, "Deny")).toBeDefined()
	})
})

// SBD-1: a Shuffle change refused by SH3 / SB-1 / SB-4 keeps waiting: a titled notice, Deny and Withdraw, Approve later.
describe("approvalCard Shuffle wait refusals (SBD-1)", () => {
	const TITLES = {
		shuffle_check_failed: SHUFFLE_CHECK_FAILED_TITLE,
		shuffle_org_shared: SHUFFLE_ORG_SHARED_TITLE,
		shuffle_runs_blocked: SHUFFLE_RUNS_BLOCKED_TITLE
	} as const

	const KEPT = {
		shuffle_check_failed: SHUFFLE_WAIT_KEPT_TEXT,
		shuffle_org_shared: SHUFFLE_ORG_SHARED_KEPT_TEXT,
		shuffle_runs_blocked: SHUFFLE_WAIT_KEPT_TEXT
	} as const
	// as classifyApproveRefusal holds Approve with no Retry-After: a shared organization 5 min, the others 30 s
	const HELD = { shuffle_check_failed: 30_000, shuffle_org_shared: 300_000, shuffle_runs_blocked: 30_000 } as const

	for (const code of ["shuffle_check_failed", "shuffle_org_shared", "shuffle_runs_blocked"] as const) {
		it(`${code}: shows its title, the server's message and that it is still waiting; Deny stays; Approve comes back`, async () => {
			vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "Date"] })
			vi.setSystemTime(Date.parse("2026-11-27T12:00:00Z"))
			const notice: ApprovalNotice = { kind: "wait", code, message: "Shuffle said <b>no</b> for now", retryAfterSeconds: null, untilMs: Date.now() + HELD[code] }
			const c = ctx({ approvalNotice: () => notice, lastPollAt: ref(Date.now()) })
			const w = render(c, awaiting({ node_type: "shuffle_action_change", can_decide: true, can_withdraw: true, approval_expires_in_seconds: 1800 }))
			expect(w.find(".rb-approval-notice-title").text()).toBe(TITLES[code])
			expect(w.text()).toContain("Shuffle said <b>no</b> for now")
			expect(w.find("b").exists()).toBe(false)
			expect(w.text()).toContain(KEPT[code])
			// a shared organization names no retry time (an admin has to change it); the others say when
			if (code === "shuffle_org_shared") expect(w.text()).not.toContain("try again")
			else expect(w.text()).toContain("You can try again at")
			expect(button(w, "Approve & run")).toBeUndefined()
			const deny = button(w, "Deny")
			const withdraw = button(w, "Withdraw")
			expect(deny?.attributes("disabled")).toBeUndefined()
			expect(withdraw?.attributes("disabled")).toBeUndefined()
			await deny?.trigger("click")
			expect(c.denyNode).toHaveBeenCalledWith("q1")
			vi.advanceTimersByTime(HELD[code] - 1_000)
			await nextTick()
			expect(button(w, "Approve & run")).toBeUndefined()
			vi.advanceTimersByTime(2_000)
			await nextTick()
			expect(button(w, "Approve & run")).toBeDefined()
			expect(w.text()).not.toContain(KEPT[code])
			expect(c.approveNode).not.toHaveBeenCalled()
		})
	}

	it("shuffle_runs_blocked with retry_after_seconds 90 keeps Approve away until then", async () => {
		vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "Date"] })
		vi.setSystemTime(Date.parse("2026-11-27T12:00:00Z"))
		const notice: ApprovalNotice = { kind: "wait", code: "shuffle_runs_blocked", message: "m", retryAfterSeconds: 90, untilMs: Date.now() + 90_000 }
		const c = ctx({ approvalNotice: () => notice, lastPollAt: ref(Date.now()) })
		const w = render(c, awaiting({ node_type: "shuffle_action_change", can_decide: true, can_withdraw: true, approval_expires_in_seconds: 1800 }))
		expect(w.text()).toContain("You can try again at")
		vi.advanceTimersByTime(31_000)
		await nextTick()
		expect(button(w, "Approve & run")).toBeUndefined()
		expect(button(w, "Deny")?.attributes("disabled")).toBeUndefined()
		vi.advanceTimersByTime(60_000)
		await nextTick()
		expect(button(w, "Approve & run")).toBeDefined()
		expect(c.approveNode).not.toHaveBeenCalled()
	})

	it("the real shared-organization refusal (with the deny hint) never also invites a quick retry", () => {
		const message =
			"This customer's Shuffle organization is shared with other customers, so CoPilot won't use it for this customer. Deny it to close this action (the launcher can withdraw it)."
		const notice: ApprovalNotice = { kind: "wait", code: "shuffle_org_shared", message, retryAfterSeconds: null, untilMs: Date.now() + 300_000 }
		const w = render(ctx({ approvalNotice: () => notice }), awaiting({ node_type: "shuffle_action_change", can_decide: true, can_withdraw: true }))
		const box = w.find(".rb-approval-notice.k-wait")
		expect(box.text()).toContain(message)
		expect(box.text()).toContain(SHUFFLE_ORG_SHARED_KEPT_TEXT)
		expect(box.text()).not.toContain("try again")
		expect(box.text()).not.toContain("Approve it again later")
		expect(button(w, "Approve & run")).toBeUndefined()
		expect(button(w, "Deny")?.attributes("disabled")).toBeUndefined()
	})

	it("a host lock notice looks as before: no title, no kept-waiting line", () => {
		const notice: ApprovalNotice = { kind: "wait", code: "host_locked", message: "Another run holds dc01", retryAfterSeconds: null, untilMs: Date.now() + 30_000 }
		const w = render(ctx({ approvalNotice: () => notice }), awaiting({ can_decide: true }))
		expect(w.text()).toContain("Another run holds dc01")
		expect(w.find(".rb-approval-notice-title").exists()).toBe(false)
		expect(w.text()).not.toContain(SHUFFLE_WAIT_KEPT_TEXT)
		expect(w.text()).toContain("You can try again at")
	})
})

describe("approvalCard: Shuffle couldn't confirm the org's sub-organizations (SB-14D)", () => {
	it("a shuffle_check_failed notice carrying ORG_FAMILY_UNKNOWN: the check-failed title, the text, a retry time, Deny, no Approve", () => {
		const message = ORG_FAMILY_UNKNOWN
		const notice: ApprovalNotice = { kind: "wait", code: "shuffle_check_failed", message, retryAfterSeconds: null, untilMs: Date.now() + 30_000 }
		const w = render(ctx({ approvalNotice: () => notice }), awaiting({ node_type: "shuffle_action_change", can_decide: true, can_withdraw: true }))
		const box = w.find(".rb-approval-notice.k-wait")
		expect(box.find(".rb-approval-notice-title").text()).toBe(SHUFFLE_CHECK_FAILED_TITLE)
		expect(box.text()).toContain(message)
		expect(box.text()).toContain(SHUFFLE_WAIT_KEPT_TEXT)
		expect(w.text()).toContain("You can try again at")
		expect(w.text()).not.toContain("isn't set up")
		expect(button(w, "Approve & run")).toBeUndefined()
		expect(button(w, "Deny")?.attributes("disabled")).toBeUndefined()
	})

	it("a shared-org notice for a parent with sub-organizations reads neutrally: an admin, not 'its own organization'", () => {
		const notice: ApprovalNotice = { kind: "wait", code: "shuffle_org_shared", message: "m", retryAfterSeconds: null, untilMs: Date.now() + 300_000 }
		const w = render(ctx({ approvalNotice: () => notice }), awaiting({ node_type: "shuffle_action_change", can_decide: true }))
		expect(w.text()).toContain("approve it once an admin fixes this customer's Shuffle organization")
		expect(w.text()).not.toContain("its own Shuffle organization")
	})
})
