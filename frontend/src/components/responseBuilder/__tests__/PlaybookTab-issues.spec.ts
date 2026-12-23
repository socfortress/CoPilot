/**
 * The right pane's Playbook tab (Build) with its real issues list: what the top bar's Issues popover used to show.
 * The issues are listed in place with Validate (the bar's chip only counts them and opens this tab), a row selects its
 * block, and the empty list says what vouches for it (a clean Validate, a partial one, a check made elsewhere, or
 * nothing). What a run touches reads as chips in their tone (D23, D31: a close red, egress amber, in full). The tab's
 * own commands (Save as copy, Export JSON, Clear) are in PlaybookTab.spec.ts.
 */
import type { BuilderIssue } from "@/types/playbooks.d"
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import PlaybookTab from "../PlaybookTab.vue"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({
		name: "Icon",
		props: { name: String, size: Number },
		setup: props => () => h("i", { class: "icon-stub", "data-icon": props.name })
	})
}))
vi.mock("naive-ui", async importOriginal => ({
	...(await importOriginal<typeof import("naive-ui")>()),
	NButton: defineComponent({
		name: "NButton",
		props: { disabled: Boolean, loading: Boolean, type: String, size: String, tertiary: Boolean },
		emits: ["click"],
		setup: (p, { slots, emit }) => () => h("button", { class: "n-button-stub", disabled: p.disabled, onClick: () => emit("click") }, slots.default?.())
	})
}))

const SettingsStub = defineComponent({ name: "PlaybookSettings", setup: () => () => h("section", { class: "rb-set", "data-test": "settings-stub" }) })

function ctx(over: Record<string, unknown> = {}) {
	return {
		nodes: ref([{ id: "a" }]),
		chips: ref<{ key: string; tone: string; text: string; icon: string }[]>([]),
		issues: ref<BuilderIssue[]>([]),
		runOrderIds: ref<string[]>([]),
		validating: ref(false),
		validateNow: vi.fn(),
		selectIssueBlock: vi.fn(),
		issueCheckedClean: ref(false),
		issueCheckPartial: ref(false),
		issueCheckedElsewhere: ref<string | null>(null),
		openSaveAs: vi.fn(),
		exportJson: vi.fn(),
		clearAll: vi.fn(),
		...over
	}
}

function render(c: ReturnType<typeof ctx>) {
	return mount(PlaybookTab, { global: { provide: { [BuilderKey]: c }, stubs: { PlaybookSettings: SettingsStub } } })
}

const MISSING: BuilderIssue = { key: "m", nodeId: "n1", name: "block-one", kind: "missing-input", detail: "Action", severity: "error", count: 1 }
const BRANCH: BuilderIssue = { key: "b", nodeId: "n2", name: "dec", kind: "no-branch", detail: "No True / False branch", severity: "error", count: 1 }
const SERVER: BuilderIssue = {
	key: "s",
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

describe("playbookTab: the playbook's settings", () => {
	it("shows the settings inline, first, with no button to open them", () => {
		const w = render(ctx())
		const body = w.find(".rb-pbtab-body")
		expect(body.element.firstElementChild?.getAttribute("data-test")).toBe("settings-stub")
		expect(w.findAll("button").some(b => b.text().includes("Settings"))).toBe(false)
	})
})

describe("playbookTab: issues (D18, D22)", () => {
	it("lists the issues and selecting one calls selectIssueBlock", async () => {
		const c = ctx({ issues: ref([MISSING, BRANCH]) })
		const w = render(c)
		const rows = w.findAll(".rb-issue-row")
		expect(rows.length).toBe(2)
		expect(w.text()).toContain("block-one")
		await rows[1].trigger("click")
		expect(c.selectIssueBlock).toHaveBeenCalledWith("n2")
	})

	it("lists a server issue with its code, and selecting it calls selectIssueBlock", async () => {
		const c = ctx({ issues: ref([SERVER]) })
		const w = render(c)
		expect(w.text()).toContain("select_must_be_literal")
		expect(w.text()).toContain("Input: CoPilot Action (action_name)")
		await w.find(".rb-issue-row").trigger("click")
		expect(c.selectIssueBlock).toHaveBeenCalledWith("act")
	})

	it("validate calls validateNow, and is off without a block or while a check runs", async () => {
		const c = ctx()
		const w = render(c)
		const validate = w.find(".rb-issues-validate")
		expect(validate.text()).toBe("Validate again")
		expect(validate.attributes("disabled")).toBeUndefined()
		await validate.trigger("click")
		expect(c.validateNow).toHaveBeenCalledTimes(1)
		expect(render(ctx({ nodes: ref([]) })).find(".rb-issues-validate").attributes("disabled")).toBeDefined()
		expect(render(ctx({ validating: ref(true) })).find(".rb-issues-validate").attributes("disabled")).toBeDefined()
	})

	it("the list is part of the tab: always shown, with nothing to close", () => {
		const w = render(ctx())
		expect(w.find(".rb-issues-panel").exists()).toBe(true)
		expect(w.find(".rb-issues-close").exists()).toBe(false)
	})

	it("says 'No issues found' only after a clean Validate; with nothing vouching for it, to validate again", () => {
		const clean = render(ctx({ issueCheckedClean: ref(true) }))
		expect(clean.find(".rb-issues-tally").classes()).toContain("sev-clean")
		expect(clean.find(".rb-issues-empty").text()).toBe("No issues found")
		const unchecked = render(ctx())
		expect(unchecked.find(".rb-issues-tally").classes()).toContain("sev-neutral")
		expect(unchecked.find(".rb-issues-tally").classes()).not.toContain("sev-clean")
		expect(unchecked.find(".rb-issues-empty").text()).toContain("Validate again to confirm")
		const partial = render(ctx({ issueCheckPartial: ref(true) }))
		expect(partial.find(".rb-issues-empty").text()).toBe("No issues in this graph; sub-playbooks are checked at launch.")
	})

	// RB-31: the last check was for another customer or alert than a launch sends
	it("says a check made elsewhere, in place of 'Nothing left'", () => {
		const sentence = "Checked for customer acme (no alert), but a launch sends no alert or customer."
		const w = render(ctx({ issueCheckedElsewhere: ref(sentence) }))
		expect(w.find("[data-test=\"issues-elsewhere\"]").text()).toContain("Checked for customer acme (no alert)")
		expect(w.find(".rb-issues-empty").exists()).toBe(false)
	})
})

// D23 + D31: the blast-radius chips render in their tone (a close red, egress amber), in full.
describe("playbookTab: what a run touches (D23, D31)", () => {
	it("renders a close in red and egress in amber", () => {
		const chips = ref([
			{ key: "closes-alert", tone: "error", text: "Closes the alert", icon: "carbon:close-outline" },
			{ key: "egress-indicators", tone: "warning", text: "Sends indicators to: VirusTotal, OpenCTI", icon: "carbon:data-share" }
		])
		const w = render(ctx({ chips }))
		const all = w.findAll(".rb-pbtab-chip")
		expect(all.map(c => c.text())).toEqual(["Closes the alert", "Sends indicators to: VirusTotal, OpenCTI"])
		expect(all[0].classes()).toContain("tone-error")
		expect(all[1].classes()).toContain("tone-warning")
	})

	it("without a chip, says to add some blocks", () => {
		const w = render(ctx())
		expect(w.find(".rb-pbtab-chip").exists()).toBe(false)
		expect(w.find(".rb-pbtab-none").text()).toBe("Add some blocks to see what this playbook will do.")
	})
})

describe("playbookTab: commands on the whole playbook", () => {
	it("holds no Save: the one Save is the top bar's", () => {
		const buttons = render(ctx()).findAll("button")
		const labels = buttons.map(b => b.text().trim())
		expect(labels).toEqual(expect.arrayContaining(["Save as copy", "Export JSON", "Clear"]))
		// Clear reads "Clear playbook" to a screen reader and as its tooltip
		expect(buttons.find(b => b.text().trim() === "Clear")?.attributes("aria-label")).toBe("Clear playbook")
		expect(labels).not.toContain("Save")
	})
})
