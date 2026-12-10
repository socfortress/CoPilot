/**
 * SH4, the pure pieces: the customer's Shuffle runners as the Runner picker shows them (words, never colour alone),
 * a workflow's steps (an unknown risk reads as change), the runs-blocked warning, Shuffle's hints in words, the
 * approver's snapshot (an action's or a workflow's, from the run's record) and the Shuffle approval hint.
 */
import { describe, expect, it } from "vitest"
import { approvalCardView, approvalHint, driftRows, requeuedNote, rowsForTarget, SHUFFLE_BASELINE_LABEL } from "../approvalCard"
import {
	AUTOMATIC_RUNNER,
	hintWords,
	NOT_RECORDED,
	runnerOptionLabel,
	runnerOptions,
	runnerViews,
	runnerWarning,
	shuffleRunsBlocked,
	shuffleSnapshotView,
	stepsCountText,
	stepsRisk,
	stepsSummary,
	stepSubline,
	UNNAMED_STEP,
	workflowSteps
} from "../shuffle"
import { environmentsAnswer } from "./fixtures/shuffle"

describe("runnerViews", () => {
	it("reads every runner in words, skips junk and blank names, and keeps the first of a repeated name", () => {
		const views = runnerViews([...environmentsAnswer().environments, null, "x", { name: "  " }, { name: "Cloud", type: "onprem" }, { name: "odd", type: "moon" }])
		expect(views.map(v => v.name)).toEqual(["Cloud", "onprem-1", "edge", "odd"])
		expect(views[0]).toMatchObject({ kindWord: "Cloud", stateWord: "Online", isDefault: true, stateIcon: "carbon:checkmark-filled" })
		expect(views[1]).toMatchObject({ kindWord: "On-prem", stateWord: "Offline", online: false, stateIcon: "carbon:warning-alt-filled" })
		expect(views[2]).toMatchObject({ stateWord: "State unknown", online: null, stateIcon: "carbon:help" })
		expect(views[3].kindWord).toBe("Type not stated")
		expect(runnerViews(null)).toEqual([])
		expect(runnerViews({ environments: [] })).toEqual([])
	})

	it("labels a runner with its name, type and state as words", () => {
		const [cloud, onprem] = runnerViews(environmentsAnswer().environments)
		expect(runnerOptionLabel(cloud)).toBe("Cloud · Cloud · Online · default")
		expect(runnerOptionLabel(onprem)).toBe("onprem-1 · On-prem · Offline")
	})
})

describe("runnerOptions and runnerWarning", () => {
	const views = runnerViews(environmentsAnswer().environments)

	it("offers Automatic first (the empty value), then every runner", () => {
		const opts = runnerOptions(views, "")
		expect(opts[0]).toEqual({ label: AUTOMATIC_RUNNER, value: "" })
		expect(opts.map(o => o.value)).toEqual(["", "Cloud", "onprem-1", "edge"])
	})

	it("keeps a set runner the customer no longer lists as its own option", () => {
		const opts = runnerOptions(views, "gone")
		expect(opts.at(-1)).toEqual({ label: "gone · not among this customer's runners now", value: "gone" })
	})

	it("warns of an offline or unlisted runner; nothing for automatic, online or unknown state", () => {
		expect(runnerWarning(views, "onprem-1")).toBe("onprem-1 is offline: a run on it fails until it is back online")
		expect(runnerWarning(views, "gone")).toBe("gone isn't among this customer's Shuffle runners now")
		expect(runnerWarning(views, "gone", false)).toBe("")
		expect(runnerWarning(views, "")).toBe("")
		expect(runnerWarning(views, "Cloud")).toBe("")
		expect(runnerWarning(views, "edge")).toBe("")
	})
})

describe("workflowSteps", () => {
	it("keeps EVERY step (a blank one is a change the workflow runs); an unknown or missing risk reads as change", () => {
		const steps = workflowSteps([
			{ label: "Look up IP", app: "OpenCTI", action: "search", risk: "read" },
			{ label: "Tag", app: "TheHive 5", action: "tag", risk: "bogus" },
			{ app: "Fortinet", action: "block" },
			{ label: "", app: "", action: "", risk: "change" },
			{ label: "  ", app: null },
			7
		])
		expect(steps).toEqual([
			{ label: "Look up IP", app: "OpenCTI", action: "search", risk: "read" },
			{ label: "Tag", app: "TheHive 5", action: "tag", risk: "change" },
			{ label: "block", app: "Fortinet", action: "block", risk: "change" },
			{ label: UNNAMED_STEP, app: null, action: null, risk: "change" },
			{ label: UNNAMED_STEP, app: null, action: null, risk: "change" },
			{ label: UNNAMED_STEP, app: null, action: null, risk: "change" }
		])
		expect(workflowSteps("nope")).toEqual([])
	})

	it("says app · action, or the one that is set", () => {
		expect(stepSubline({ app: "OpenCTI", action: "search" })).toBe("OpenCTI · search")
		expect(stepSubline({ app: null, action: "search" })).toBe("search")
		expect(stepSubline({ app: null, action: null })).toBe("App and action not stated")
	})

	it("says a list the backend capped is the first N of the workflow's steps", () => {
		expect(stepsCountText(1)).toBe("1 step")
		expect(stepsCountText(3, 3)).toBe("3 steps")
		expect(stepsCountText(3, null)).toBe("3 steps")
		expect(stepsCountText(50, 80)).toBe("first 50 of 80 steps (Shuffle lists at most 50)")
	})

	it("sums up a workflow's steps in one line, and names its worst step", () => {
		const steps = workflowSteps([{ risk: "read" }, { risk: "write" }, { risk: "change" }, { risk: "change" }])
		expect(stepsSummary(steps)).toBe("4 steps · 2 changes (needs approval) · 1 write")
		expect(stepsSummary(steps.slice(0, 1), 60)).toBe("first 1 of 60 steps (Shuffle lists at most 1)")
		expect(stepsRisk(steps)).toBe("change")
		expect(stepsRisk(steps.slice(0, 2))).toBe("write")
		expect(stepsRisk([])).toBeNull()
	})
})

describe("shuffleRunsBlocked", () => {
	it("says the reason only when runs_blocked is true", () => {
		expect(shuffleRunsBlocked({ runs_blocked: true, runs_blocked_reason: "  the org's licence lapsed " })).toBe(
			"Shuffle is refusing runs: the org's licence lapsed"
		)
		expect(shuffleRunsBlocked({ runs_blocked: true, runs_blocked_reason: "   " })).toBe("Shuffle is refusing runs for this customer")
		expect(shuffleRunsBlocked({ runs_blocked: false, runs_blocked_reason: "x" })).toBeNull()
		expect(shuffleRunsBlocked({ runs_blocked: "true" })).toBeNull()
		expect(shuffleRunsBlocked(null)).toBeNull()
	})
})

describe("hintWords", () => {
	it("says Shuffle's hints in words", () => {
		expect(hintWords({ destructive: true, idempotent: false, open_world: true })).toEqual([
			"Destructive",
			"Not idempotent: running it again may act again",
			"Reaches outside Shuffle (open world)"
		])
		expect(hintWords({ read_only: true, idempotent: true })).toEqual(["Read-only"])
		expect(hintWords(null)).toEqual([])
		expect(hintWords([])).toEqual([])
	})
})

describe("shuffleSnapshotView", () => {
	// Exactly what backend domain/shuffle.py:action_snapshot / workflow_snapshot write (SH3): flat keys.
	const sh3Action = {
		kind: "shuffle_action",
		org_ref: "0123456789ab",
		app_id: "app-1",
		app_name: "TheHive 5",
		app_version: "1.2.0",
		action: "delete_case",
		action_title: "Delete case",
		risk: "change",
		hint_read_only: false,
		hint_destructive: true,
		hint_idempotent: false,
		hint_open_world: true,
		input_schema: "3fa1b2c3d4e5f607",
		credential_id: "cred-1",
		credential: "TheHive prod",
		environment: "onprem-1",
		environment_chosen: true,
		captured_at: "2026-11-24T10:00:00+00:00"
	}
	const sh3Workflow = {
		kind: "shuffle_workflow",
		org_ref: "0123456789ab",
		workflow_id: "wf-1",
		workflow_name: "Block on firewall",
		workflow_edited: 1732442400,
		risk: "change",
		workflow_definition: "9c0d1e2f3a4b5c6d",
		workflow_steps: [
			{ label: "Look up", app: "OpenCTI", action: "search", risk: "read" },
			{ label: "", app: "", action: "", risk: "change" },
			{ label: "Block", app: "Fortinet", action: "block_ip", risk: "change" }
		],
		step_count: 72,
		captured_at: "2026-11-24T10:00:00+00:00"
	}

	it("reads SH3's action snapshot: title, hints from the hint_* flags, the credential label and the runner", () => {
		expect(shuffleSnapshotView({ target_snapshot: sh3Action })).toEqual({
			kind: "action",
			app: "TheHive 5",
			version: "1.2.0",
			title: "Delete case",
			action: "delete_case",
			risk: "change",
			riskWord: "Changes (needs approval)",
			hints: ["Destructive", "Not idempotent: running it again may act again", "Reaches outside Shuffle (open world)"],
			credential: "TheHive prod",
			runner: "onprem-1"
		})
	})

	it("raises the risk from SH3's destructive flag, and says when the server chose the runner", () => {
		const v = shuffleSnapshotView({ target_snapshot: { ...sh3Action, risk: "write", environment: "Cloud", environment_chosen: false } })
		expect(v).toMatchObject({ risk: "change", runner: "Cloud (automatic: the server chose it)" })
	})

	it("says None only when the record says no credential; a credential without a label is still named", () => {
		expect(shuffleSnapshotView({ target_snapshot: { ...sh3Action, credential_id: null, credential: null } })).toMatchObject({ credential: "None" })
		expect(shuffleSnapshotView({ target_snapshot: { ...sh3Action, credential: null } })).toMatchObject({ credential: "Saved credential (no label)" })
	})

	it("reads SH3's workflow snapshot: its name, every step (the blank one too) and its whole step count", () => {
		expect(shuffleSnapshotView({ target_snapshot: sh3Workflow })).toEqual({
			kind: "workflow",
			name: "Block on firewall",
			steps: [
				{ label: "Look up", app: "OpenCTI", action: "search", risk: "read" },
				{ label: UNNAMED_STEP, app: null, action: null, risk: "change" },
				{ label: "Block", app: "Fortinet", action: "block_ip", risk: "change" }
			],
			total: 72,
			routes: null,
			routesMore: false,
			edited: { local: expect.any(String), utc: "2024-11-24T10:00:00.000Z" },
			editedRaw: ""
		})
	})

	it("still reads the older contract's names (title, hints, credential_label, name, steps)", () => {
		const action = {
			kind: "shuffle_action",
			app_name: "TheHive 5",
			action: "delete_case",
			title: "Delete case",
			risk: "change",
			hints: { destructive: true },
			credential_label: "TheHive prod",
			environment: ""
		}
		expect(shuffleSnapshotView({ target_snapshot: action })).toMatchObject({
			title: "Delete case",
			hints: ["Destructive"],
			credential: "TheHive prod",
			runner: AUTOMATIC_RUNNER
		})
		const wf = { kind: "shuffle_workflow", name: "Old", steps: [{ label: "Block", app: "Fortinet", action: "block_ip", risk: "change" }] }
		expect(shuffleSnapshotView({ target_snapshot: wf })).toMatchObject({ name: "Old", total: null })
	})

	it("reads a missing risk as change and a field the record doesn't carry as not recorded, never as a fact", () => {
		expect(shuffleSnapshotView({ target_snapshot: { kind: "shuffle_action" } })).toMatchObject({
			kind: "action",
			app: NOT_RECORDED,
			action: NOT_RECORDED,
			risk: "change",
			hints: [],
			credential: NOT_RECORDED,
			runner: NOT_RECORDED
		})
		expect(shuffleSnapshotView({ target_snapshot: { kind: "shuffle_workflow" } })).toEqual({
			kind: "workflow",
			name: NOT_RECORDED,
			steps: [],
			total: null,
			routes: null,
			routesMore: false,
			edited: null,
			editedRaw: ""
		})
	})

	it("reads only the node run's target_snapshot: never one inside data, never a host's", () => {
		expect(shuffleSnapshotView({ target_snapshot: { customer_code: "acme", os: "Windows" } })).toBeNull()
		const inData: { target_snapshot?: unknown; data?: unknown } = { data: { shuffle_snapshot: sh3Workflow } }
		expect(shuffleSnapshotView(inData)).toBeNull()
		expect(shuffleSnapshotView(null)).toBeNull()
	})
})

describe("approvalHint for Shuffle", () => {
	it("keeps the endpoint wording by default and names Shuffle for a Shuffle change", () => {
		const can = { approve: true, acknowledge: false }
		const cannot = { approve: false, acknowledge: false }
		expect(approvalHint(can, false)).toBe("This changes the endpoint. Approving runs it as you.")
		expect(approvalHint(cannot, false)).toBe("This changes the endpoint once approved.")
		expect(approvalHint(can, false, "shuffle")).toBe("This changes data in the customer's tools through Shuffle. Approving runs it as you.")
		expect(approvalHint(cannot, false, "shuffle")).toBe("This changes data in the customer's tools through Shuffle once approved.")
		expect(approvalHint(can, true, "shuffle")).toContain("Simulated run")
	})
})

describe("lock and requeue lines for a Shuffle change", () => {
	it("names the customer, not a host, when the caller can't decide", () => {
		const result = { status: "awaiting_approval", can_decide: false, can_withdraw: true, decided_by: null } as const
		expect(approvalCardView({ result, deadlineMs: null, nowMs: 0, notice: null }).lockText).toContain("customer and host")
		const sh = approvalCardView({ result, deadlineMs: null, nowMs: 0, notice: null, target: "shuffle" }).lockText
		expect(sh).toContain("access to this run's customer approves")
		expect(sh).not.toContain("host")
	})

	it("says an expired Shuffle approval acts in Shuffle as it is now", () => {
		const result = { status: "awaiting_approval", can_decide: true, can_withdraw: false, decided_by: null } as const
		const v = approvalCardView({ result, deadlineMs: 1000, nowMs: 2000, notice: null, target: "shuffle" })
		expect(v.lockText).toBe("This approval expired. Re-launch the playbook to act in Shuffle as it is now.")
	})

	it("asks the approver to check the customer's tools in Shuffle after an interrupted attempt", () => {
		const result = { status: "awaiting_approval" as const, data: { requeued: { previous_decided_by: "ana" } } }
		expect(requeuedNote(result)).toContain("Check the host before")
		expect(requeuedNote(result, "shuffle")).toContain("Check the customer's tools in Shuffle before")
	})
})

describe("driftRows for a Shuffle snapshot", () => {
	it("labels every key SH3's snapshot_diff emits; no raw key or digest reaches the approver", () => {
		const diff = {
			app_name: { queued: "TheHive 5", now: "TheHive 6" },
			app_version: { queued: "1.2.0", now: "1.3.0" },
			action_title: { queued: "Delete case", now: "Delete" },
			risk: { queued: "write", now: "change" },
			hint_read_only: { queued: true, now: false },
			hint_destructive: { queued: null, now: true },
			hint_idempotent: { queued: true, now: null },
			hint_open_world: { queued: false, now: true },
			input_schema: { queued: "3fa1b2c3d4e5f607", now: "9c0d1e2f3a4b5c6d" },
			credential_id: { queued: "cred-1", now: "cred-2" },
			credential: { queued: "TheHive prod", now: "TheHive old" },
			environment: { queued: "onprem-1", now: "Cloud" },
			workflow_name: { queued: "A", now: "B" },
			workflow_definition: { queued: "aaaaaaaaaaaaaaaa", now: "bbbbbbbbbbbbbbbb" },
			workflow_steps: { queued: "Block: Fortinet · block_ip (change)", now: "" },
			organization: { queued: "as queued", now: "changed" }
		}
		const rows = driftRows(diff)
		expect(rows).toHaveLength(16)
		for (const row of rows) {
			expect(row.label).not.toBe(row.field)
			expect(row.label).not.toMatch(/_/)
		}
		const text = rows.map(r => `${r.label}|${r.queued}|${r.now}`).join("\n")
		expect(text).not.toMatch(/[0-9a-f]{16}/)
		expect(rows.find(r => r.field === "input_schema")).toMatchObject({ label: "Action inputs", now: "The action's inputs changed in Shuffle" })
		expect(rows.find(r => r.field === "hint_destructive")).toMatchObject({ label: "Destructive hint", queued: "not set by Shuffle", now: "yes" })
		expect(rows.find(r => r.field === "organization")).toMatchObject({ label: "Shuffle organization", queued: "as queued", now: "changed" })
		expect(rows.find(r => r.field === "environment")).toMatchObject({ label: "Runner", queued: "onprem-1", now: "Cloud" })
	})

	it("keeps an unknown key's name, and names a missing record as Shuffle's on a Shuffle card", () => {
		const rows = driftRows({ odd_field: { queued: 1, now: 2 }, baseline: { queued: "none", now: "present" } })
		expect(rows[0]).toMatchObject({ label: "odd_field", queued: "1", now: "2" })
		expect(rowsForTarget(rows, "endpoint")[1].label).toBe("Record of the host when it was queued")
		expect(rowsForTarget(rows, "shuffle")[1].label).toBe(SHUFFLE_BASELINE_LABEL)
	})
})
