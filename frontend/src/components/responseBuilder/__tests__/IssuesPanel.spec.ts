/**
 * IssuesPanel (D22): the one issues list in the Issues chip's popover. Groups by block (the graph first), every
 * string as text (never markup, nothing cut), a block row and its group head select the block, a graph-level
 * row selects nothing, groups collapse, Validate and Close emit, and an empty list says why.
 */
import type { BuilderIssue } from "@/types/playbooks.d"
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h, nextTick } from "vue"
import IssuesPanel from "../IssuesPanel.vue"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({
		name: "Icon",
		props: { name: String, size: Number },
		setup: props => () => h("i", { class: "icon-stub", "data-icon": props.name })
	})
}))

const SELECT: BuilderIssue = {
	key: "s1",
	nodeId: "act",
	name: "copilot_action_1",
	kind: "server",
	detail: "This choice input must be a fixed value, not another block's output.",
	severity: "error",
	code: "select_must_be_literal",
	input: "action_name",
	inputLabel: "CoPilot Action",
	count: 1
}
const WARN: BuilderIssue = {
	key: "s2",
	nodeId: "loop",
	name: "comment_1",
	kind: "server",
	detail: "A write block inside a for-each may act once per item.",
	severity: "warning",
	code: "write_in_foreach",
	count: 1
}
const GRAPH: BuilderIssue = {
	key: "s3",
	nodeId: null,
	name: "Playbook",
	kind: "server",
	detail: "An edge points at a block that is not in the graph.",
	severity: "error",
	code: "dangling_edge",
	unplaced: "ghost",
	count: 2
}

function panel(props: Record<string, unknown>) {
	return mount(IssuesPanel, { props: { issues: [], ...props } })
}

describe("issuesPanel (D22): grouping and text", () => {
	it("one group head per block, the graph's first, one row per issue", () => {
		const w = panel({ issues: [SELECT, WARN, GRAPH], order: ["loop", "act"] })
		const heads = w.findAll(".rb-issue-group-head")
		expect(heads.map(h => h.text())).toEqual([expect.stringContaining("Playbook"), expect.stringContaining("comment_1"), expect.stringContaining("copilot_action_1")])
		expect(w.findAll(".rb-issue-row")).toHaveLength(3)
	})

	it("shows the code, the message, the input and the severity word", () => {
		const w = panel({ issues: [SELECT, WARN] })
		expect(w.find("code.rb-issue-code").text()).toBe("select_must_be_literal")
		expect(w.text()).toContain(SELECT.detail)
		expect(w.text()).toContain("Input: CoPilot Action (action_name)")
		expect(w.text()).toContain("Error")
		expect(w.text()).toContain("Warning")
		expect(w.text()).toContain("1 error ·")
		expect(w.text()).toContain("1 warning")
	})

	it("names an unplaced block and the count of identical issues", () => {
		const w = panel({ issues: [GRAPH] })
		expect(w.text()).toContain("Block ghost (not on the canvas)")
		expect(w.text()).toContain("×2")
	})
})

describe("issuesPanel (D22): untrusted text", () => {
	it("renders markup as text", () => {
		const w = panel({ issues: [{ ...SELECT, detail: "<img src=x onerror=alert(1)>" }] })
		expect(w.find("img").exists()).toBe(false)
		expect(w.text()).toContain("<img src=x onerror=alert(1)>")
	})

	it("shows a bidi override in a name or code as a visible marker", () => {
		const w = panel({ issues: [{ ...SELECT, name: "a‮b", code: "c‮d" }] })
		expect(w.text()).toContain("⟨U+202E⟩")
		expect(w.html()).not.toContain("‮")
	})

	it("keeps a long message whole", () => {
		const long = "word ".repeat(400).trim()
		const w = panel({ issues: [{ ...SELECT, detail: long }] })
		expect(w.text()).toContain(long)
	})
})

describe("issuesPanel (D22): interaction and the empty state", () => {
	it("a row and a group head select their block; a graph-level row does nothing", async () => {
		const w = panel({ issues: [SELECT, GRAPH] })
		const rows = w.findAll(".rb-issue-row")
		const blockRow = rows.find(r => r.text().includes("select_must_be_literal"))
		const graphRow = rows.find(r => r.text().includes("dangling_edge"))
		expect(blockRow?.element.tagName).toBe("BUTTON")
		expect(graphRow?.element.tagName).toBe("DIV")
		await blockRow?.trigger("click")
		await graphRow?.trigger("click")
		await w.find("button.rb-issue-group-head").trigger("click")
		expect(w.emitted("select")).toEqual([["act"], ["act"]])
	})

	it("the chevron collapses a group", async () => {
		const w = panel({ issues: [SELECT] })
		const toggle = w.find(".rb-issue-group-toggle")
		expect(toggle.attributes("aria-expanded")).toBe("true")
		const rows = w.find(`#${toggle.attributes("aria-controls")}`)
		expect(rows.exists()).toBe(true)
		await toggle.trigger("click")
		expect(toggle.attributes("aria-expanded")).toBe("false")
		expect((rows.element as HTMLElement).style.display).toBe("none")
	})

	it("validate emits, and is disabled while validating or with nothing to check; the live line shows meanwhile", async () => {
		const w = panel({ issues: [SELECT] })
		await w.find(".rb-issues-validate").trigger("click")
		expect(w.emitted("validate")).toHaveLength(1)
		const busy = panel({ issues: [SELECT], validating: true })
		await nextTick()
		expect(busy.find(".rb-issues-validate").attributes("disabled")).toBeDefined()
		expect(busy.find("[role=status]").text()).toContain("Checking the playbook with the server")
		expect(panel({ issues: [], canValidate: false }).find(".rb-issues-validate").attributes("disabled")).toBeDefined()
	})

	it("the live region is always in the DOM, empty when idle, and its text changes to the answer", async () => {
		const w = panel({ issues: [] })
		const region = w.find("[role=status]")
		expect(region.exists()).toBe(true)
		expect(region.attributes("aria-live")).toBe("polite")
		expect(region.text()).toBe("")
		await w.setProps({ validating: true })
		expect(w.find("[role=status]").element).toBe(region.element)
		expect(region.text()).toBe("Checking the playbook with the server")
		await w.setProps({ validating: false, issues: [], checkedClean: true })
		expect(region.text()).toBe("No issues found")
		await w.setProps({ validating: true })
		await w.setProps({ validating: false, issues: [SELECT, WARN], checkedClean: false })
		expect(region.text()).toBe("1 error · 1 warning")
	})

	it("a clean Validate with a sub-playbook says the sub-playbooks are checked at launch, never 'No issues found'", () => {
		const t = panel({ issues: [], checkedPartial: true }).text()
		expect(t).toContain("No issues in this graph; sub-playbooks are checked at launch.")
		expect(t).not.toContain("No issues found")
		expect(panel({ issues: [] }).find(".rb-issues-tally").classes()).toContain("sev-neutral")
		expect(panel({ issues: [], checkedClean: true }).find(".rb-issues-tally").classes()).toContain("sev-clean")
	})

	it("close emits", async () => {
		const w = panel({ issues: [SELECT] })
		await w.find(".rb-issues-close").trigger("click")
		expect(w.emitted("close")).toHaveLength(1)
	})

	it("an empty list reads 'No issues found' after a clean check, else asks for another check", () => {
		expect(panel({ issues: [], checkedClean: true }).text()).toContain("No issues found")
		const stale = panel({ issues: [] }).text()
		expect(stale).not.toContain("No issues found")
		expect(stale).toContain("Validate again to confirm.")
	})
})
