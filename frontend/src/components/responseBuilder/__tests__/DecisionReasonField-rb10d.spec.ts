/**
 * RB-10D: the Deny / Withdraw confirm's body: the record lines as text, an optional reason whose count is in code points
 * (as the server counts), and the server's own refusal text as soon as a reason would be refused. No maxlength (it counts
 * UTF-16 units), nothing bound as HTML, nothing cut.
 */
import type { PlaybookApprovalItem, PlaybookNodeRun } from "@/types/playbooks.d"
import { mount } from "@vue/test-utils"
import { describe, expect, it } from "vitest"
import { defineComponent, h, ref } from "vue"
import { approveConfirm, confirmLines, DECISION_SKIPS_TEXT, decisionConfirm, runApprovalItem } from "../approvalsQueue"
import { REASON_HIDDEN_CHARS } from "../decisionReason"
import DecisionReasonField from "../DecisionReasonField.vue"

function host(lines: string, kind: "deny" | "withdraw" = "deny", initial = "") {
	const text = ref(initial)
	const Host = defineComponent({
		setup: () => () =>
			h(DecisionReasonField, {
				lines,
				max: 500,
				kind,
				modelValue: text.value,
				"onUpdate:modelValue": (v: string) => {
					text.value = v
				}
			})
	})
	return { w: mount(Host), text }
}

describe("decisionReasonField (RB-10D)", () => {
	it("shows the record lines as text, a hostile value inert", () => {
		const { w } = host('Action: Quarantine host "<img src=x onerror=alert(1)>"\nTarget: dc01\nCustomer: acme')
		const lines = w.find('[data-test="decision-reason-lines"]')
		expect(lines.text()).toContain('<img src=x onerror=alert(1)>')
		expect(lines.find("img").exists()).toBe(false)
		expect(w.find("label").text()).toBe("Reason (optional)")
		expect(w.text()).toContain("The launcher sees it as written")
		w.unmount()
	})

	it("counts code points live, has no maxlength, and shows the server's refusal for a hidden character", async () => {
		const { w } = host("Action: x", "withdraw")
		expect(w.text()).toContain("Kept with the run and in the audit log.")
		const area = w.find("textarea")
		expect(area.attributes("maxlength")).toBeUndefined()
		expect(area.attributes("id")).toBe(w.find("label").attributes("for"))
		await area.setValue("a\u{1F600}b")
		expect(w.find('[data-test="decision-reason-count"]').text()).toBe("3 / 500")
		expect(w.find('[data-test="decision-reason-error"]').exists()).toBe(false)
		await area.setValue(`fine${String.fromCharCode(0x202E)}evil`)
		const err = w.find('[data-test="decision-reason-error"]')
		expect(err.attributes("role")).toBe("alert")
		expect(err.text()).toBe(REASON_HIDDEN_CHARS)
		await area.setValue("x".repeat(501))
		expect(w.find('[data-test="decision-reason-count"]').text()).toBe("501 / 500")
		expect(w.find('[data-test="decision-reason-error"]').text()).toBe("A reason is at most 500 characters")
		w.unmount()
	})

	it("never truncates: no ellipsis or line clamp in its styles", () => {
		const { w } = host("x".repeat(3000))
		expect(w.find('[data-test="decision-reason-lines"]').text()).toHaveLength(3000)
		expect(w.html()).not.toContain("text-overflow")
		expect(w.html()).not.toContain("line-clamp")
		w.unmount()
	})
})

function item(over: Partial<PlaybookApprovalItem> = {}): PlaybookApprovalItem {
	return {
		run_id: "r1",
		node_id: "q1",
		node_type: "velociraptor_quarantine",
		node_name: "contain_host",
		playbook_name: "Contain",
		alert_id: 4,
		customer_code: "acme",
		requested_by: "ana",
		self_requested: false,
		simulated: false,
		awaiting_since: "2026-11-24T10:00:00Z",
		expires_in_seconds: 900,
		approval_expires_at: null,
		pending_inputs: { hostname: "dc01" },
		untrusted_inputs: null,
		target_snapshot: { hostname: "dc01", critical_asset: false },
		can_decide: true,
		can_withdraw: true,
		...over
	}
}

const LABELS = { velociraptor_quarantine: "Quarantine host", shuffle_action_change: "Shuffle action (change)" }

describe("decisionConfirm / confirmLines / runApprovalItem (RB-10D)", () => {
	it("keeps approveConfirm's record lines as they were", () => {
		const c = approveConfirm(item(), LABELS)
		expect(c.content.split("\n").slice(0, 3)).toEqual(confirmLines(item(), LABELS))
		expect(confirmLines(item(), LABELS)).toEqual(['Action: Quarantine host "contain_host"', "Target: dc01", "Customer: acme"])
	})

	it("names the action, target and customer for a deny and a withdraw (a host and a Shuffle item)", () => {
		const d = decisionConfirm("deny", item(), LABELS)
		expect(d).toMatchObject({ title: "Deny this change?", positiveText: "Deny", negativeText: "Cancel" })
		expect(d.content).toBe(['Action: Quarantine host "contain_host"', "Target: dc01", "Customer: acme", DECISION_SKIPS_TEXT].join("\n"))
		const shuffle = item({
			node_type: "shuffle_action_change",
			node_name: null,
			customer_code: null,
			pending_inputs: {},
			target_snapshot: { kind: "shuffle_action", app_name: "Jira", action: "create_issue" }
		})
		const wd = decisionConfirm("withdraw", shuffle, LABELS)
		expect(wd).toMatchObject({ title: "Withdraw your change?", positiveText: "Withdraw", negativeText: "Keep it" })
		expect(wd.content).toContain("Target: Shuffle Jira · create_issue")
		expect(wd.content).toContain("Customer: not recorded")
	})

	it("maps a run's awaiting row to an item: self_requested only for the run's own launcher", () => {
		const row: PlaybookNodeRun = {
			node_id: "q1",
			node_type: "velociraptor_quarantine",
			status: "awaiting_approval",
			summary: "",
			name: "contain_host",
			can_decide: true,
			can_withdraw: false,
			target_snapshot: { hostname: "dc01", critical_asset: true },
			data: { pending_inputs: { hostname: "dc01" } }
		}
		const run = { customer_code: "acme", simulated: true, created_by: "ana" }
		const a = runApprovalItem(row, run, "r1", "ana")
		expect(a).toMatchObject({
			run_id: "r1",
			node_id: "q1",
			node_name: "contain_host",
			customer_code: "acme",
			self_requested: true,
			simulated: true,
			pending_inputs: { hostname: "dc01" },
			target_snapshot: { hostname: "dc01", critical_asset: true },
			can_decide: true,
			can_withdraw: false
		})
		expect(runApprovalItem(row, run, "r1", "bob").self_requested).toBe(false)
		expect(runApprovalItem(row, { customer_code: "acme", simulated: false }, "r1", "ana").self_requested).toBe(false)
		expect(runApprovalItem(row, null, "r1", null)).toMatchObject({ customer_code: null, self_requested: false, simulated: false })
		expect(runApprovalItem({ ...row, data: "x" }, run, "r1", "ana").pending_inputs).toBeNull()
	})
})
