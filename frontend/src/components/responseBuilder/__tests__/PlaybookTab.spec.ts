/**
 * PlaybookTab: the right pane's Playbook tab in Build. The playbook's settings, its issues (listed in place, with
 * Validate, never closable), what a run touches, and the commands on the whole playbook: Save as copy, Export JSON
 * and Clear. None of them is offered anywhere else.
 */
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import PlaybookTab from "../PlaybookTab.vue"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: () => () => h("i", { class: "icon-stub" }) })
}))
vi.mock("naive-ui", () => ({
	NButton: defineComponent({
		name: "NButton",
		props: { disabled: Boolean },
		emits: ["click"],
		setup: (p, { slots, emit, attrs }) => () => h("button", { ...attrs, disabled: p.disabled, onClick: () => emit("click") }, slots.default?.())
	})
}))
vi.mock("../PlaybookSettings.vue", () => ({
	default: defineComponent({ name: "PlaybookSettings", setup: () => () => h("div", { class: "settings-stub" }) })
}))
vi.mock("../IssuesPanel.vue", () => ({
	default: defineComponent({
		name: "IssuesPanel",
		props: { issues: Array, order: Array, validating: Boolean, checkedClean: Boolean, checkedPartial: Boolean, checkedElsewhere: String, canValidate: Boolean, closable: Boolean },
		emits: ["select", "validate", "close"],
		setup: (p, { emit }) => () =>
			h("div", { "class": "issues-stub", "data-closable": String(p.closable), "data-can-validate": String(p.canValidate), "data-count": String((p.issues ?? []).length) }, [
				h("button", { class: "issues-validate", onClick: () => emit("validate") }),
				h("button", { class: "issues-select", onClick: () => emit("select", "b") })
			])
	})
}))

function ctx(over: Record<string, unknown> = {}) {
	return {
		nodes: ref([{ id: "a" }, { id: "b" }]),
		chips: ref([
			{ key: "blocks", icon: "carbon:flow", text: "2 blocks", tone: "muted" },
			{ key: "approval", icon: "carbon:locked", text: "1 change needs approval", tone: "warning" }
		]),
		issues: ref([{ id: "i1", nodeId: "b", severity: "warning", message: "needs setup" }]),
		runOrderIds: ref(["a", "b"]),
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

function render(c: Record<string, unknown>) {
	return mount(PlaybookTab, { global: { provide: { [BuilderKey]: c } } })
}

describe("playbookTab", () => {
	it("holds the settings and the issues in place: the issues list is never closable here", () => {
		const w = render(ctx())
		expect(w.find(".settings-stub").exists()).toBe(true)
		const issues = w.find(".issues-stub")
		expect(issues.attributes("data-closable")).toBe("false")
		expect(issues.attributes("data-count")).toBe("1")
		expect(issues.attributes("data-can-validate")).toBe("true")
	})

	it("validate and a click on an issue go to the builder", async () => {
		const c = ctx()
		const w = render(c)
		await w.find(".issues-validate").trigger("click")
		expect(c.validateNow).toHaveBeenCalledTimes(1)
		await w.find(".issues-select").trigger("click")
		expect(c.selectIssueBlock).toHaveBeenCalledWith("b")
	})

	it("says what a run touches, each chip with its tone", () => {
		const w = render(ctx())
		const chips = w.findAll(".rb-pbtab-chip")
		expect(chips.map(x => x.text())).toEqual(["2 blocks", "1 change needs approval"])
		expect(chips[1].classes()).toContain("tone-warning")
	})

	it("an empty playbook says so, validates nothing and offers no command", () => {
		const w = render(ctx({ nodes: ref([]), chips: ref([]), issues: ref([]) }))
		expect(w.text()).toContain("Add some blocks to see what this playbook will do.")
		expect(w.find(".issues-stub").attributes("data-can-validate")).toBe("false")
		for (const t of ["pb-save-as", "pb-export", "pb-clear"]) expect(w.find(`[data-test="${t}"]`).attributes("disabled")).toBeDefined()
	})

	it("save as copy, Export JSON and Clear playbook each call their own builder command", async () => {
		const c = ctx()
		const w = render(c)
		await w.find('[data-test="pb-save-as"]').trigger("click")
		expect(c.openSaveAs).toHaveBeenCalledTimes(1)
		await w.find('[data-test="pb-export"]').trigger("click")
		expect(c.exportJson).toHaveBeenCalledTimes(1)
		await w.find('[data-test="pb-clear"]').trigger("click")
		expect(c.clearAll).toHaveBeenCalledTimes(1)
		expect(c.openSaveAs).toHaveBeenCalledTimes(1)
	})
})
