/**
 * The approvals queue's pure model (D38): R22's list read without trusting its shape, each item as the run result
 * the approval card stack reads, the untrusted inputs in both origin shapes, the badge, the empty and error texts,
 * and the Approve confirmation built from the server's record (action, target, customer), always as text.
 * (Named *Model so it never collides with ApprovalsQueue.spec.ts on a case-insensitive filesystem.)
 */
import type { PlaybookApprovalItem } from "@/types/playbooks.d"
import { describe, expect, it } from "vitest"
import {
	actionLabel,
	approveConfirm,
	badgeCount,
	badgeLabel,
	badgeText,
	criticalHost,
	DECIDABLE_EMPTY,
	emptyText,
	hostTarget,
	itemKey,
	MINE_EMPTY,
	QUEUE_TRUNCATED_EMPTY,
	QUEUE_UNAVAILABLE,
	queueErrorText,
	readApprovals,
	SELF_APPROVAL_NOTE,
	targetText,
	toNodeRun,
	untrustedRows
} from "../approvalsQueue"

function item(over: Partial<PlaybookApprovalItem> = {}): PlaybookApprovalItem {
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
		approval_expires_at: "2026-11-24T11:00:00Z",
		pending_inputs: { hostname: "dc01" },
		untrusted_inputs: null,
		target_snapshot: { hostname: "dc01", customer_code: "acme", os: "Windows", critical_asset: true },
		can_decide: true,
		can_withdraw: false,
		...over
	}
}

const LABELS = { velociraptor_quarantine: "Quarantine host", shuffle_action: "Shuffle action", shuffle_workflow: "Run Shuffle workflow" }

describe("readApprovals", () => {
	it("keeps well-formed items in order, each once, and drops what names no run, node or type", () => {
		const read = readApprovals({
			success: true,
			message: "",
			approvals: [
				item(),
				{ ...item(), node_id: "" },
				{ ...item(), run_id: 7 },
				{ node_type: "x" },
				"nope",
				item(),
				item({ node_id: "q2" })
			],
			empty_reason: null
		})
		expect(read.items.map(itemKey)).toEqual(["r1|q1", "r1|q2"])
		expect(read.emptyReason).toBeNull()
	})

	it("coerces bad fields: booleans only when true, numbers only when finite, objects only when plain", () => {
		const [i] = readApprovals({
			approvals: [
				{
					run_id: "r1",
					node_id: "q1",
					node_type: "t",
					can_decide: "yes",
					can_withdraw: 1,
					self_requested: "true",
					simulated: null,
					alert_id: 1.5,
					expires_in_seconds: Number.NaN,
					pending_inputs: ["a"],
					target_snapshot: "dc01",
					untrusted_inputs: 5,
					customer_code: "   ",
					requested_by: 3
				}
			]
		}).items
		expect(i).toMatchObject({
			can_decide: false,
			can_withdraw: false,
			self_requested: false,
			simulated: false,
			alert_id: null,
			expires_in_seconds: null,
			pending_inputs: null,
			target_snapshot: null,
			untrusted_inputs: null,
			customer_code: null,
			requested_by: ""
		})
	})

	it("reads anything that isn't a list as empty, and the server's empty reason", () => {
		expect(readApprovals(null)).toEqual({ items: [], emptyReason: null, truncated: false })
		expect(readApprovals({ approvals: "x", empty_reason: "  Analysts don't approve changes.  " })).toEqual({
			items: [],
			emptyReason: "Analysts don't approve changes.",
			truncated: false
		})
	})
})

describe("toNodeRun and untrustedRows", () => {
	it("maps the item to what ApprovalCard reads: awaiting approval, the server's seconds left and the recorded inputs", () => {
		const run = toNodeRun(item({ can_withdraw: true }), 1234)
		expect(run).toMatchObject({
			node_id: "q1",
			node_type: "velociraptor_quarantine",
			status: "awaiting_approval",
			name: "quarantine_host",
			can_decide: true,
			can_withdraw: true,
			awaiting_since: "2026-11-24T10:00:00Z",
			approval_expires_at: "2026-11-24T11:00:00Z",
			approval_expires_in_seconds: 1500,
			received_at: 1234,
			target_snapshot: { hostname: "dc01", customer_code: "acme", os: "Windows", critical_asset: true }
		})
		expect(run.data).toEqual({ pending_inputs: { hostname: "dc01" } })
	})

	it("origin objects become rows naming the source block; plain ids name the id", () => {
		const origins = item({
			untrusted_inputs: { command: { block_id: "b1", block_name: "virustotal_reputation_1", block_type: "virustotal" } }
		})
		expect(untrustedRows(origins)).toEqual([{ input: "command", source: "virustotal_reputation_1", blockType: "virustotal" }])
		expect(toNodeRun(origins, 0).data).toMatchObject({ untrusted_inputs: { command: "b1" } })
		expect(untrustedRows(item({ untrusted_inputs: { parameters: "b7" } }))).toEqual([{ input: "parameters", source: "b7" }])
		expect(untrustedRows(item())).toEqual([])
	})
})

describe("hostTarget and criticalHost", () => {
	it("reads the host record, with the item's customer when the record has none", () => {
		expect(hostTarget(item())).toMatchObject({ hostname: "dc01", customer: "acme", os: "Windows", critical: true })
		expect(hostTarget(item({ target_snapshot: null }))).toMatchObject({ hostname: "dc01", customer: "acme", os: "not recorded", critical: false })
		expect(hostTarget(item({ target_snapshot: null, pending_inputs: null }))).toBeNull()
	})

	it("is null for a Shuffle change (SH4's own target shows it)", () => {
		expect(hostTarget(item({ target_snapshot: { kind: "shuffle_action", app_name: "Jira", action: "create_issue" } }))).toBeNull()
		expect(hostTarget(item({ target_snapshot: { kind: "shuffle_workflow", workflow_name: "Enrich" } }))).toBeNull()
	})

	it("the critical-asset prompt asks for the recorded hostname", () => {
		expect(criticalHost(item())).toBe("dc01")
		expect(criticalHost(item({ pending_inputs: null }))).toBe("")
	})
})

describe("badge, empty and error texts", () => {
	it("the badge counts only what this caller may decide", () => {
		expect(badgeCount([item(), item({ can_decide: false }), item({ node_id: "q3" })])).toBe(2)
		expect(badgeCount([])).toBe(0)
	})

	it("an empty list says the server's reason, else its tab's default", () => {
		expect(emptyText("Only admins and responders decide changes.", "decidable")).toBe("Only admins and responders decide changes.")
		expect(emptyText(null, "decidable")).toBe(DECIDABLE_EMPTY)
		expect(DECIDABLE_EMPTY).toBe("Nothing is waiting for your decision.")
		expect(emptyText("   ", "mine")).toBe(MINE_EMPTY)
		expect(emptyText("a‮b", "decidable")).not.toContain("‮")
	})

	it("sBD-10: an empty truncated list never says nothing is waiting, and the badge says N+ when truncated", () => {
		expect(emptyText("Only admins decide.", "decidable", true)).toBe(QUEUE_TRUNCATED_EMPTY)
		expect(emptyText(null, "mine", true)).toBe(QUEUE_TRUNCATED_EMPTY)
		expect(QUEUE_TRUNCATED_EMPTY).not.toContain("Nothing is waiting")
		expect(emptyText(null, "decidable", false)).toBe(DECIDABLE_EMPTY)
		expect(badgeText(0, true)).toBe("")
		expect(badgeText(7, false)).toBe("7")
		expect(badgeText(200, true)).toBe("200+")
		expect(badgeLabel(200, true)).toBe("Approvals, more than 200 waiting for your decision")
		expect(badgeLabel(1, false)).toBe("Approvals, 1 waiting for your decision")
		expect(badgeLabel(0, true)).toBe("Approvals, 0 waiting for your decision")
	})

	it("reads the message first, says a missing route in fixed words, and falls back", () => {
		expect(queueErrorText({ response: { status: 403, data: { success: false, message: "Not allowed", detail: "x" } } })).toBe("Not allowed")
		expect(queueErrorText({ response: { status: 404, data: { message: "Not Found" } } })).toBe(QUEUE_UNAVAILABLE)
		expect(queueErrorText({ response: { status: 500, data: { detail: "boom" } } })).toBe("boom")
		expect(queueErrorText(new Error("network"))).toBe("Couldn't read the approvals queue")
	})
})

describe("approveConfirm", () => {
	it("names the action, the host (critical) and the customer from the record", () => {
		const c = approveConfirm(item(), LABELS)
		expect(c.title).toBe("Approve and run this change?")
		expect(c.positiveText).toBe("Approve & run")
		expect(c.content).toContain('Action: Quarantine host "quarantine_host"')
		expect(c.content).toContain("Target: dc01 (critical asset)")
		expect(c.content).toContain("Customer: acme")
		expect(c.content).not.toContain("You requested")
	})

	it("says a simulated run and a self-request, and 'not recorded' for a missing customer", () => {
		const c = approveConfirm(item({ simulated: true, self_requested: true, customer_code: null }), LABELS)
		expect(c.content).toContain("Simulated run")
		expect(c.content).toContain("You requested this change.")
		expect(c.content).toContain("Customer: not recorded")
	})

	it("names a Shuffle action by app and action, and a workflow by its name", () => {
		const action = item({ node_type: "shuffle_action", target_snapshot: { kind: "shuffle_action", app_name: "Jira", action: "create_issue" } })
		expect(targetText(action)).toBe("Shuffle Jira · create_issue")
		expect(approveConfirm(action, LABELS).content).toContain("Action: Shuffle action")
		const wf = item({ node_type: "shuffle_workflow", target_snapshot: { kind: "shuffle_workflow", workflow_name: "Enrich IOC" } })
		expect(targetText(wf)).toBe("Shuffle workflow Enrich IOC")
		expect(targetText(item({ target_snapshot: null, pending_inputs: null }))).toBe("the recorded target")
	})

	it("shows a bidi override in a hostname as an escape marker, never the character", () => {
		const c = approveConfirm(item({ target_snapshot: { hostname: "dc‮10", critical_asset: false } }), LABELS)
		expect(c.content).not.toContain("‮")
		expect(c.content).toMatch(/Target: dc.+10/)
	})

	it("falls back to the block type when no label is known", () => {
		expect(approveConfirm(item({ node_type: "mystery_change", node_name: null }), LABELS).content).toContain("Action: mystery_change\n")
	})
})

describe("approveConfirm names the action from the record", () => {
	const ALL = { ...LABELS, copilot_action: "CoPilot Action (remediation)", velociraptor_command: "Run command on host" }

	it("a quarantine block recorded as remove_quarantine reads 'Release host', never 'Quarantine host'", () => {
		const release = item({ pending_inputs: { hostname: "dc01", action: "remove_quarantine" } })
		const c = approveConfirm(release, ALL)
		expect(c.content).toContain("Action: Release host")
		expect(c.content).not.toContain("Quarantine host")
		expect(actionLabel(release, ALL)).toBe("Release host")
		expect(actionLabel(item({ pending_inputs: { hostname: "dc01", action: "quarantine" } }), ALL)).toBe("Quarantine host")
	})

	it("a CoPilot Action names its vetted action, a command its shell", () => {
		const action = item({ node_type: "copilot_action", pending_inputs: { action_name: "block_ip_address" }, target_snapshot: null })
		const label = actionLabel(action, ALL)
		expect(label).not.toBe("CoPilot Action (remediation)")
		expect(label.toLowerCase()).toContain("block")
		expect(approveConfirm(action, ALL).content).toContain(`Action: ${label}`)
		const cmd = item({ node_type: "velociraptor_command", pending_inputs: { hostname: "ws1", shell: "Windows.System.PowerShell", command: "Get-Process" } })
		expect(approveConfirm(cmd, ALL).content).toContain("Action: Run PowerShell")
		expect(actionLabel(item({ node_type: "velociraptor_command", pending_inputs: { shell: "Linux.Sys.BashShell" } }), ALL)).toBe("Run Bash")
	})

	it("falls back to the block label when the record names nothing it knows, and escapes what it shows", () => {
		expect(actionLabel(item({ pending_inputs: null }), ALL)).toBe("Quarantine host")
		expect(actionLabel(item({ node_type: "velociraptor_command", pending_inputs: { shell: "Unknown.Shell" } }), ALL)).toBe("Run command on host")
		expect(actionLabel(item({ node_type: "copilot_action", pending_inputs: { action_name: "x\u202Ey" } }), ALL)).not.toContain("\u202E")
	})

	it("a self-requested item asks once, as a self-approval", () => {
		const c = approveConfirm(item({ self_requested: true }), ALL)
		expect(c.title).toBe("Approve your own change?")
		expect(c.positiveText).toBe("Self-approve & run")
		expect(c.content).toContain(SELF_APPROVAL_NOTE)
	})
})
