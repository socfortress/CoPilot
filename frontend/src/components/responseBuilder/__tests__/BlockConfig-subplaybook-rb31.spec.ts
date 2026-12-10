/**
 * RB-31 under the sub-playbook picker: a library read that failed says so with Retry (cat.reload("library")), never
 * "No saved playbooks or templates found."; that line stays for a successful empty answer; the picker renders every
 * option (and the chosen value) through bdiLabel: the name as marked text inside its own <bdi>, never cut.
 */
import type { PlaybookNodeType } from "@/types/playbooks.d"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest"
import { computed, defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import BlockConfig from "../BlockConfig.vue"
import { buildCatalog } from "../catalog"
import { LIBRARY_LOAD_FAILED, LIBRARY_REFRESH_FAILED, LIBRARY_STALE_NOTE } from "../libraryLoad"
import { bdiLabel } from "../selectMenu"
import { categorySources } from "./fixtures/shuffle"

const api = vi.hoisted(() => ({ pickers: vi.fn() }))
vi.mock("@/api", () => ({ default: { playbooks: api } }))
vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({
		name: "Icon",
		props: { name: String, size: Number },
		setup: props => () => h("i", { class: "icon-stub", "data-icon": props.name })
	})
}))
vi.mock("../AppsBrowser.vue", () => ({
	default: defineComponent({ name: "AppsBrowser", props: { catalog: { type: Object, default: null } }, setup: () => () => h("div") })
}))
vi.mock("../BindingField.vue", () => ({
	default: defineComponent({
		name: "BindingField",
		props: { input: { type: Object, required: true }, node: Object, pickers: Object },
		setup: props => () => h("div", { class: "bf-stub", "data-input": (props.input as { name: string }).name })
	})
}))

class NoResize {
	observe() {}
	unobserve() {}
	disconnect() {}
}
beforeAll(() => {
	vi.stubGlobal("ResizeObserver", NoResize)
	vi.stubGlobal("matchMedia", (q: string) => ({ matches: false, media: q, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} }))
})
afterAll(() => vi.unstubAllGlobals())

const SUB: PlaybookNodeType = {
	type: "subplaybook",
	label: "Run sub-playbook",
	category: "logic",
	description: "Run a saved playbook as one block",
	inputs: [{ name: "playbook", label: "Playbook", kind: "literal", required: true }],
	required_scopes: [],
	output_kind: "result",
	risk: "read"
}

function stub(state: { held: boolean; loading: boolean; error: string | null }, options: unknown[] = [], picked = "") {
	const sources = categorySources()
	const selected = ref({ id: "s1", data: { def: SUB, bindings: { playbook: picked }, params: {}, result: null, name: "sub_1", foreach: null } })
	const reload = vi.fn(async () => {})
	const ctx: Record<string, unknown> = {
		selectedNode: selected,
		selectedId: ref<string | null>("s1"),
		duplicateNode: vi.fn(),
		removeNode: vi.fn(),
		untrustedInputs: () => [],
		promptQuestion: () => "",
		promptOptions: () => [],
		blockNameError: () => "",
		setBlockName: vi.fn(),
		useAutoName: vi.fn(),
		setBlockNotes: vi.fn(),
		BLOCK_NOTES_MAX: 500,
		nodes: computed(() => [selected.value]),
		edges: ref([]),
		customerCode: ref(""),
		runStatus: ref(null),
		cat: { model: ref(buildCatalog(sources)), sources: ref(sources), shuffleCustomer: ref<string | null>(null), load: vi.fn(), libraryLoad: ref(state), reload },
		blockRef: (id: string) => id,
		currentArtifact: () => "",
		currentAction: () => "",
		selectedActionDesc: () => "",
		selectedActionParams: () => [],
		selectedArtifactParams: () => [],
		onSelectArtifact: vi.fn(),
		onSelectAction: vi.fn(),
		paramValue: () => "",
		setParam: vi.fn(),
		setActionParam: vi.fn(),
		setLiteral: vi.fn(),
		actionsUnavailableText: ref(""),
		actionCatalog: ref([]),
		actionCatalogLoading: ref(false),
		isSubplaybookInput: (_n: unknown, inp: { name: string }) => inp.name === "playbook",
		playbookOptionsLoading: ref(false),
		currentSubplaybook: () => picked,
		subplaybookOptions: ref(options),
		onSelectSubplaybook: vi.fn(),
		subplaybookLabel: () => picked,
		setForeachNode: vi.fn(),
		foreachText: () => "",
		outgoingEdges: () => [],
		setEdgeBranch: vi.fn(),
		EDGE_BRANCH_OPTIONS: [],
		removeEdgeById: vi.fn()
	}
	return { ctx, reload }
}

function render(ctx: Record<string, unknown>) {
	return mount(BlockConfig, { global: { provide: { [BuilderKey]: ctx } }, attachTo: document.body })
}

const NONE = "No saved playbooks or templates found."

describe("blockConfig sub-playbook picker (RB-31)", () => {
	it("a failed library read says so with Retry, never 'none found'", async () => {
		const { ctx, reload } = stub({ held: false, loading: false, error: "Database unavailable" })
		const w = render(ctx)
		await flushPromises()
		expect(w.find("[data-test=\"library-error\"]").text()).toContain(`${LIBRARY_LOAD_FAILED}: Database unavailable`)
		expect(w.text()).not.toContain(NONE)
		await w.find("[data-test=\"library-retry\"]").trigger("click")
		expect(reload).toHaveBeenCalledWith("library")
		w.unmount()
	})

	it("a failure still shows under a playbook already picked", async () => {
		const { ctx } = stub({ held: false, loading: false, error: "Database unavailable" }, [], "7")
		const w = render(ctx)
		await flushPromises()
		expect(w.text()).toContain("runs:")
		expect(w.find("[data-test=\"library-error\"]").exists()).toBe(true)
		w.unmount()
	})

	it("a successful empty answer says none were found, without an error", async () => {
		const { ctx } = stub({ held: true, loading: false, error: null })
		const w = render(ctx)
		await flushPromises()
		expect(w.text()).toContain(NONE)
		expect(w.find("[data-test=\"library-error\"]").exists()).toBe(false)
		w.unmount()
	})

	it("a stale list says it couldn't refresh under the picker, with Retry, never the error nor 'none found'", async () => {
		const options = [{ type: "group", label: "Saved playbooks", key: "__saved", children: [{ label: "Contain host", value: "7" }] }]
		const { ctx, reload } = stub({ held: true, loading: false, error: "Timed out after 60 s" }, options)
		const w = render(ctx)
		await flushPromises()
		const stale = w.find("[data-test=\"library-stale\"]")
		expect(stale.text()).toContain(`${LIBRARY_REFRESH_FAILED}: Timed out after 60 s. ${LIBRARY_STALE_NOTE}`)
		expect(w.find("[data-test=\"library-error\"]").exists()).toBe(false)
		expect(w.text()).not.toContain(NONE)
		await stale.find("[data-test=\"library-stale-retry\"]").trigger("click")
		expect(reload).toHaveBeenCalledWith("library")
		w.unmount()
	})

	it("renders every option label (and the chosen one) through bdiLabel, in a <bdi>", async () => {
		const options = [{ type: "group", label: "Saved playbooks", key: "__saved", children: [{ label: "Contain ⟨U+202E⟩host", value: "7" }] }]
		const { ctx } = stub({ held: true, loading: false, error: null }, options, "7")
		const w = render(ctx)
		await flushPromises()
		const select = w.findAllComponents({ name: "Select" }).find(c => c.props("renderLabel") === bdiLabel)
		expect(select).toBeTruthy()
		expect(select?.props("options")).toEqual(options)
		// the chosen value in the trigger is the same marked name, whole, inside its own <bdi>
		expect(select?.find("bdi").text()).toBe("Contain ⟨U+202E⟩host")
		w.unmount()
	})
})

describe("bdiLabel (RB-31)", () => {
	it("wraps the label in a <bdi>, hidden characters marked, whole", () => {
		const long = `${"a".repeat(300)}‮exe.txt`
		const node = bdiLabel({ label: long })
		expect(node.type).toBe("bdi")
		expect(node.children).toBe(`${"a".repeat(300)}⟨U+202E⟩exe.txt`)
		expect(bdiLabel({ label: "zero​width" }).children).toBe("zero⟨U+200B⟩width")
	})

	it("renders nothing for a label that isn't text", () => {
		expect(bdiLabel({}).children).toBe("")
		expect(bdiLabel({ label: 7 }).children).toBe("")
	})
})
