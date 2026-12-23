/**
 * SB-26D: "Read a Shuffle file" in Configure. The files browser sits under its file id only (one per block), with the
 * typed id marked selected, and is gone while the id is bound to anything but a typed value; a file picked types its id
 * into the block; a typed id the server would refuse says so in the server's words; an id bound to fetched data shows
 * the file refusal (FILE_UNTRUSTED_ID); the Advanced tab refuses a for-each with the server's text. The browser itself is
 * its own spec's (ShuffleFilesBrowser-sb26d): here it is a stub that shows what it was given.
 */
import type { BuilderNode } from "../useBlockPlacement"
import type { PlaybookBinding, PlaybookNodeType } from "@/types/playbooks.d"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest"
import { computed, defineComponent, h, nextTick, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import BlockConfig from "../BlockConfig.vue"
import { buildCatalog } from "../catalog"
import { FILE_ID_INVALID, FILE_IN_FOREACH_TEXT, FILE_SHUFFLE_SOURCE_FED, FILE_SHUFFLE_SOURCE_LOOPED, FILE_UNTRUSTED_ID } from "../shuffleFiles"
import { CUSTOMER, shuffleSources } from "./fixtures/shuffle"
import { datastoreReadDef } from "./fixtures/shuffleDatastore"
import { FILE_A, FILE_B, fileReadDef } from "./fixtures/shuffleFiles"

/** Advanced is a disclosure at the end of the block's settings: open it (it starts open on a loop the run refuses). */
async function openAdvanced(w: { find: (s: string) => { attributes: (n: string) => string | undefined; trigger: (e: string) => Promise<unknown> } }) {
	const head = w.find("[data-test=cfg-disc-advanced]")
	if (head.attributes("aria-expanded") !== "true") await head.trigger("click")
}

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
		props: { input: { type: Object, required: true }, node: Object, pickers: Object, describedBy: { type: String, default: null } },
		setup: props => () => h("div", { class: "bf-stub", "data-input": (props.input as { name: string }).name, "data-described-by": props.describedBy ?? "" })
	})
}))
vi.mock("../ShuffleDatastoreBrowser.vue", () => ({
	default: defineComponent({ name: "ShuffleDatastoreBrowser", props: { catalog: Object }, setup: () => () => h("div", { class: "dsb-stub" }) })
}))
vi.mock("../ShuffleFilesBrowser.vue", () => ({
	default: defineComponent({
		name: "ShuffleFilesBrowser",
		props: { catalog: Object, selected: { type: String, default: null } },
		emits: ["use"],
		setup: (props, { emit }) => () =>
			h("div", { class: "sfb-stub", "data-selected": props.selected ?? "" }, [h("button", { class: "sfb-use", onClick: () => emit("use", FILE_B) })])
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

const VT_DEF: PlaybookNodeType = {
	type: "virustotal_ioc",
	label: "VirusTotal reputation",
	category: "enrichment",
	description: "",
	inputs: [],
	required_scopes: ["admin", "analyst"],
	output_kind: "generic",
	risk: "read",
	taint: "untrusted",
	app: "virustotal"
}

function builderNode(id: string, def: PlaybookNodeType, bindings: Record<string, PlaybookBinding>): BuilderNode {
	return { id, type: "playbook", position: { x: 0, y: 0 }, data: { def, bindings, result: null, params: {}, foreach: null } }
}

function stub(node: BuilderNode, others: BuilderNode[] = []) {
	const selected = ref(node)
	const sources = shuffleSources()
	const cat = { model: ref(buildCatalog(sources)), sources: ref(sources), shuffleCustomer: ref<string | null>(CUSTOMER), load: vi.fn() }
	const setLiteral = vi.fn((n: BuilderNode, name: string, value: string) => {
		n.data.bindings[name] = value
	})
	const ctx: Record<string, unknown> = {
		selectedNode: selected,
		selectedId: ref<string | null>(node.id),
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
		nodes: computed(() => [selected.value, ...others]),
		edges: ref([]),
		customerCode: ref(CUSTOMER),
		runStatus: ref(null),
		cat,
		blockRef: (id: string) => (id === "vt" ? "virustotal_reputation_1" : id),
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
		setLiteral,
		actionsUnavailableText: ref(""),
		actionCatalog: ref([]),
		actionCatalogLoading: ref(false),
		isSubplaybookInput: () => false,
		playbookOptionsLoading: ref(false),
		currentSubplaybook: () => "",
		subplaybookOptions: ref([]),
		onSelectSubplaybook: vi.fn(),
		subplaybookLabel: () => "",
		setForeachNode: vi.fn(),
		foreachText: () => "",
		outgoingEdges: () => [],
		setEdgeBranch: vi.fn(),
		EDGE_BRANCH_OPTIONS: [],
		removeEdgeById: vi.fn()
	}
	return { ctx, selected, setLiteral }
}

function render(ctx: Record<string, unknown>) {
	return mount(BlockConfig, { global: { provide: { [BuilderKey]: ctx } }, attachTo: document.body })
}

/** Which input the browser follows: the BindingField stub just before it. */
function inputBefore(w: ReturnType<typeof render>): string | undefined {
	let prev = w.find(".sfb-stub").element.previousElementSibling
	while (prev && !prev.classList.contains("bf-stub")) prev = prev.previousElementSibling
	return prev?.getAttribute("data-input") ?? undefined
}

describe("blockConfig: the files browser (SB-26D)", () => {
	it("sits under the file id of a Read a Shuffle file block, with the typed id marked", async () => {
		const { ctx } = stub(builderNode("f", fileReadDef(), { file_id: FILE_A }))
		const w = render(ctx)
		await flushPromises()
		expect(w.findAll(".sfb-stub")).toHaveLength(1)
		expect(inputBefore(w)).toBe("file_id")
		expect(w.find(".sfb-stub").attributes("data-selected")).toBe(FILE_A)
		w.unmount()
	})

	it("a file picked types its id into the block", async () => {
		const { ctx, selected, setLiteral } = stub(builderNode("f", fileReadDef(), { file_id: "" }))
		const w = render(ctx)
		await flushPromises()
		await w.find(".sfb-use").trigger("click")
		expect(setLiteral).toHaveBeenCalledWith(selected.value, "file_id", FILE_B)
		w.unmount()
	})

	it("is not offered for another block", async () => {
		const { ctx } = stub(builderNode("rd", datastoreReadDef(), { mode: "key", key: "k", category: "" }))
		const w = render(ctx)
		await flushPromises()
		expect(w.find(".sfb-stub").exists()).toBe(false)
		expect(w.find("[data-test='file-id-invalid']").exists()).toBe(false)
		w.unmount()
	})
})

describe("blockConfig: the file id (SB-26D)", () => {
	it("a typed id the server would refuse says so in its words; a valid one says nothing", async () => {
		const { ctx, selected } = stub(builderNode("f", fileReadDef(), { file_id: "nope" }))
		const w = render(ctx)
		await flushPromises()
		expect(w.find("[data-test='file-id-invalid']").text()).toBe(FILE_ID_INVALID)
		// the note sits in a live region and is read with the id's box
		expect(w.find("[data-test='file-id-status']").attributes("role")).toBe("status")
		const errId = w.find("[data-test='file-id-invalid']").attributes("id")
		expect(errId).toBeTruthy()
		expect(w.find(".bf-stub[data-input='file_id']").attributes("data-described-by")).toBe(errId)
		selected.value.data.bindings.file_id = FILE_A
		await nextTick()
		expect(w.find("[data-test='file-id-invalid']").exists()).toBe(false)
		expect(w.find("[data-test='file-id-status']").exists()).toBe(true)
		expect(w.find(".bf-stub[data-input='file_id']").attributes("data-described-by")).toBe("")
		selected.value.data.bindings.file_id = ""
		await nextTick()
		expect(w.find("[data-test='file-id-invalid']").exists()).toBe(false)
		w.unmount()
	})

	it("bound to fetched data: the file refusal, and no browser", async () => {
		const vt = builderNode("vt", VT_DEF, {})
		const { ctx } = stub(builderNode("f", fileReadDef(), { file_id: { node: "vt", path: "data.id" } }), [vt])
		const w = render(ctx)
		await flushPromises()
		const warn = w.find("[data-test='file-taint-warn']")
		expect(warn.text()).toContain("Fetched data can't choose the Shuffle file.")
		expect(warn.text()).toContain(FILE_UNTRUSTED_ID)
		expect(warn.text()).toContain("file_id ← from virustotal_reputation_1")
		expect(w.find(".sfb-stub").exists()).toBe(false)
		expect(w.find("[data-test='ds-taint-warn']").exists()).toBe(false)
		w.unmount()
	})

	it("sB-26B: bound straight to a Shuffle block's output: no refusal; fed through a Format block: refused", async () => {
		const wfDef: PlaybookNodeType = { ...VT_DEF, type: "shuffle_workflow_read", label: "Run a Shuffle workflow", app: "shuffle" }
		const wf = builderNode("wf", wfDef, { workflow_id: "wf-1" })
		const { ctx } = stub(builderNode("f", fileReadDef(), { file_id: { node: "wf", path: "result.file_id" } }), [wf])
		const w = render(ctx)
		await flushPromises()
		expect(w.find("[data-test='file-taint-warn']").exists()).toBe(false)
		w.unmount()
		const fmt = builderNode("m", { ...VT_DEF, type: "format", label: "Format text", taint: "propagate" }, { value1: { node: "wf", path: "result" } })
		const fed = stub(builderNode("f", fileReadDef(), { file_id: { node: "m", path: "text" } }), [wf, fmt])
		const w2 = render(fed.ctx)
		await flushPromises()
		const warn = w2.find("[data-test='file-taint-warn']")
		expect(warn.text()).toContain(FILE_UNTRUSTED_ID)
		expect(warn.text()).toContain("until it reads a typed file id or a Shuffle block's own output")
		w2.unmount()
	})

	it("sB-26B review: a Shuffle block fed fetched data, or looping, says why; a Sub-playbook block is left to the server", async () => {
		const actDef: PlaybookNodeType = { ...VT_DEF, type: "shuffle_action_read", label: "Shuffle action", app: "shuffle" }
		const vt = builderNode("vt", VT_DEF, {})
		const fedWf = builderNode("wf", actDef, { "arg.text": { node: "vt", path: "id" } })
		const fed = stub(builderNode("f", fileReadDef(), { file_id: { node: "wf", path: "result.file_id" } }), [fedWf, vt])
		const w = render(fed.ctx)
		await flushPromises()
		expect(w.find("[data-test='file-taint-warn']").exists()).toBe(false)
		const row = w.find("[data-test='file-shuffle-refused-row']")
		expect(row.text()).toContain(FILE_SHUFFLE_SOURCE_FED)
		expect(row.text()).toContain("fetched data from virustotal_reputation_1")
		expect(row.text()).not.toContain(FILE_UNTRUSTED_ID)
		w.unmount()
		const wfDef: PlaybookNodeType = { ...VT_DEF, type: "shuffle_workflow_read", label: "Run a Shuffle workflow", app: "shuffle" }
		const loopWf = builderNode("wf", wfDef, { workflow_id: "wf-1" })
		loopWf.data.foreach = { node: "l", path: "items" }
		const looped = stub(builderNode("f", fileReadDef(), { file_id: { node: "wf", path: "items.0.result.file_id" } }), [loopWf])
		const w2 = render(looped.ctx)
		await flushPromises()
		const row2 = w2.find("[data-test='file-shuffle-refused-row']")
		expect(row2.text()).toContain(FILE_SHUFFLE_SOURCE_LOOPED)
		expect(row2.text()).not.toContain("fetched data from")
		w2.unmount()
		const sp = builderNode("sp", { ...VT_DEF, type: "subplaybook", label: "Sub-playbook", taint: "untrusted" }, { playbook: "p1" })
		const sub = stub(builderNode("f", fileReadDef(), { file_id: { node: "sp", path: "result.file_id" } }), [sp])
		const w3 = render(sub.ctx)
		await flushPromises()
		expect(w3.find("[data-test='file-taint-warn']").exists()).toBe(false)
		expect(w3.find("[data-test='file-shuffle-refused']").exists()).toBe(false)
		w3.unmount()
	})

	it("typed: no refusal", async () => {
		const vt = builderNode("vt", VT_DEF, {})
		const { ctx } = stub(builderNode("f", fileReadDef(), { file_id: FILE_A }), [vt])
		const w = render(ctx)
		await flushPromises()
		expect(w.find("[data-test='file-taint-warn']").exists()).toBe(false)
		w.unmount()
	})

	it("the Advanced tab refuses a for-each with the server's text", async () => {
		const { ctx } = stub(builderNode("f", fileReadDef(), { file_id: FILE_A }))
		const w = render(ctx)
		await flushPromises()
		await openAdvanced(w)
		await nextTick()
		expect(w.text()).toContain(FILE_IN_FOREACH_TEXT)
		expect(w.findAll("button").filter(b => b.text().includes("Choose a list to loop over"))).toHaveLength(0)
		w.unmount()
	})
})
