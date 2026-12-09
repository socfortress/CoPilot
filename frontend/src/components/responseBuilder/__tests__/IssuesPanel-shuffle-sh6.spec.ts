/**
 * SH6: SH5's two Shuffle validation codes, `shuffle_app_missing` and `shuffle_credential_needed`, render like D22's
 * other block-scoped issues: anchored to their block (ring + count), grouped under it with the input's label, the
 * server's fixed message and code as text, and a click selects the block.
 */
import type { IdentityNode } from "../playbookIdentity"
import type { PlaybookValidationIssue } from "@/types/playbooks.d"
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import IssuesPanel from "../IssuesPanel.vue"
import { ORG_FAMILY_UNKNOWN } from "../shuffle"
import { shuffleAppMissingText } from "../shuffleLabels"
import { groupIssues, issueBasis, liveServerIssues, mergeIssues, nodeIssueMarks } from "../validationIssues"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({
		name: "Icon",
		props: { name: String, size: Number },
		setup: props => () => h("i", { class: "icon-stub", "data-icon": props.name })
	})
}))

const SHUFFLE_DEF = {
	type: "shuffle_action_write",
	inputs: [
		{ name: "app_id", label: "Shuffle app", required: true },
		{ name: "action", label: "Action", required: true },
		{ name: "credential_id", label: "Credential", required: false },
		{ name: "arguments", label: "Arguments (JSON)", required: false }
	]
}

function block(id: string): IdentityNode {
	return { id, position: { x: 0, y: 0 }, data: { def: SHUFFLE_DEF, bindings: { app_id: "name:IRIS_v2", action: "create_case" }, name: "open_iris_case" } }
}

const MISSING: PlaybookValidationIssue = {
	code: "shuffle_app_missing",
	message: "This customer's Shuffle has no IRIS_v2 app",
	severity: "error",
	node_id: "s1",
	input: "app_id"
}
const CRED: PlaybookValidationIssue = {
	code: "shuffle_credential_needed",
	message: "IRIS_v2 has several saved credentials: pick one",
	severity: "error",
	node_id: "s1",
	input: "credential_id"
}

function merged() {
	const nodes = [block("s1"), block("s2")]
	const basis = issueBasis(nodes, [])
	const live = liveServerIssues({ source: "validate", issues: [MISSING, CRED], basis }, basis)
	return { nodes, live, rows: mergeIssues([], live, nodes) }
}

describe("sH5's Shuffle issue codes (SH6)", () => {
	it("the missing-app message is the one Configure shows", () => {
		expect(MISSING.message).toBe(shuffleAppMissingText("IRIS_v2"))
	})

	it("anchor to their block with the input's label, grouped under it", () => {
		const { rows } = merged()
		expect(rows.map(r => [r.nodeId, r.code, r.inputLabel, r.detail])).toEqual([
			["s1", "shuffle_app_missing", "Shuffle app", MISSING.message],
			["s1", "shuffle_credential_needed", "Credential", CRED.message]
		])
		const groups = groupIssues(rows, ["s1", "s2"])
		expect(groups).toHaveLength(1)
		expect(groups[0].nodeId).toBe("s1")
		expect(groups[0].name).toBe("open_iris_case")
		expect(groups[0].issues).toHaveLength(2)
	})

	it("ring their block with a count of two", () => {
		const { live, nodes } = merged()
		const marks = nodeIssueMarks(live, nodes)
		expect(marks.get("s1")?.severity).toBe("error")
		expect(marks.get("s1")?.items.map(i => [i.code, i.inputLabel])).toEqual([
			["shuffle_app_missing", "Shuffle app"],
			["shuffle_credential_needed", "Credential"]
		])
		expect(marks.has("s2")).toBe(false)
	})

	it("stop being live once the block is edited (block-scoped, not cross-block)", () => {
		const nodes = [block("s1")]
		const basis = issueBasis(nodes, [])
		const edited = [{ ...nodes[0], data: { ...nodes[0].data, bindings: { app_id: "app-iris", action: "create_case" } } }]
		expect(liveServerIssues({ source: "validate", issues: [MISSING, CRED], basis }, issueBasis(edited, []))).toEqual([])
	})

	it("the panel shows both fixed messages and codes as text, and a click selects the block", async () => {
		const { rows } = merged()
		const w = mount(IssuesPanel, { props: { issues: rows, order: ["s1"] } })
		const codes = w.findAll("code.rb-issue-code").map(c => c.text())
		expect(codes).toEqual(["shuffle_app_missing", "shuffle_credential_needed"])
		expect(w.text()).toContain("This customer's Shuffle has no IRIS_v2 app")
		expect(w.text()).toContain(CRED.message)
		expect(w.text()).toContain("Input: Shuffle app (app_id)")
		expect(w.text()).toContain("Input: Credential (credential_id)")
		await w.findAll(".rb-issue-row")[0].trigger("click")
		expect(w.emitted("select")).toEqual([["s1"]])
	})
})

describe("sB-14's shuffle_org_unconfirmed issue (SB-14D)", () => {
	const UNCONFIRMED: PlaybookValidationIssue = { code: "shuffle_org_unconfirmed", message: `${ORG_FAMILY_UNKNOWN}.`, severity: "error", node_id: "s1" }

	it("renders the server's message as sent (retryable), never a no-Shuffle wording", () => {
		const nodes = [block("s1")]
		const basis = issueBasis(nodes, [])
		const live = liveServerIssues({ source: "validate", issues: [UNCONFIRMED], basis }, basis)
		const w = mount(IssuesPanel, { props: { issues: mergeIssues([], live, nodes), order: ["s1"] } })
		expect(w.findAll("code.rb-issue-code").map(c => c.text())).toEqual(["shuffle_org_unconfirmed"])
		expect(w.text()).toContain(UNCONFIRMED.message)
		expect(w.text()).toContain("try again shortly")
		expect(w.text()).not.toContain("isn't set up")
		expect(w.text()).not.toContain("Shuffle is not available")
		expect(w.text()).not.toContain("Not available")
	})
})
