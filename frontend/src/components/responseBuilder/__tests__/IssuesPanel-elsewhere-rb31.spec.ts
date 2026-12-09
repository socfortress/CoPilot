/**
 * RB-31 in the issues panel: when the last check was for another customer or alert than a launch sends, the panel says
 * so (as text) in place of "Nothing left from the last check", beside any issue still listed, and announces it once
 * the check answers; without it the panel reads as before.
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

const NOTE = "Checked for customer acme (no alert), but a launch sends no alert or customer. <b>x</b>"
const ISSUE: BuilderIssue = {
	key: "c1",
	nodeId: "sh",
	name: "shuffle_1",
	kind: "missing-input",
	detail: "Action",
	severity: "error",
	code: "missing_required_input",
	input: "action",
	inputLabel: "Action"
}

describe("issuesPanel when the last check was for another context (RB-31)", () => {
	it("says so instead of 'Nothing left from the last check', as text", () => {
		const w = mount(IssuesPanel, { props: { issues: [], checkedElsewhere: NOTE } })
		const note = w.find("[data-test=\"issues-elsewhere\"]")
		expect(note.text()).toBe(NOTE)
		expect(note.find("b").exists()).toBe(false)
		expect(note.attributes("role")).toBe("note")
		expect(w.text()).not.toContain("Nothing left from the last check")
		expect(w.find(".rb-issues-empty").exists()).toBe(false)
	})

	it("sits beside the issues still listed", () => {
		const w = mount(IssuesPanel, { props: { issues: [ISSUE], checkedElsewhere: NOTE } })
		expect(w.find("[data-test=\"issues-elsewhere\"]").exists()).toBe(true)
		expect(w.find(".rb-issues-list").exists()).toBe(true)
	})

	it("announces it when the check answers", async () => {
		const w = mount(IssuesPanel, { props: { issues: [], validating: true, checkedElsewhere: null } })
		await nextTick()
		await w.setProps({ validating: false, checkedElsewhere: NOTE })
		await nextTick()
		expect(w.find(".rb-issues-status").text()).toBe(NOTE)
	})

	it("reads as before without it", () => {
		const w = mount(IssuesPanel, { props: { issues: [] } })
		expect(w.find("[data-test=\"issues-elsewhere\"]").exists()).toBe(false)
		expect(w.text()).toContain("Nothing left from the last check")
	})
})
