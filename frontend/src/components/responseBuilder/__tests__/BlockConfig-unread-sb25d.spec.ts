/**
 * SB-25D: a Shuffle action block on an app CoPilot lists but whose actions it didn't read (`actions_unread`) says the
 * server's `shuffle_actions_unread` text as given in Configure, never "<action> isn't in <customer>'s Shuffle
 * catalogue": by its literal app id, and by a `name:<App>` ref whose every match is unread. Its argument and
 * credential help say why they can't be listed. An action really missing from a read app keeps "isn't in".
 */
import type { ShuffleData, ShuffleSourceState } from "../catalog"
import type { ShuffleApp } from "@/types/playbooks.d"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest"
import { computed, defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import BlockConfig from "../BlockConfig.vue"
import { buildCatalog } from "../catalog"
import { SHUFFLE_ACTIONS_UNREAD_ISSUE } from "../shuffle"
import { catalogueAnswer, CUSTOMER, shuffleData, shuffleDefs, shuffleSources } from "./fixtures/shuffle"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({
		name: "Icon",
		props: { name: String, size: Number },
		setup: props => () => h("i", { class: "icon-stub", "data-icon": props.name })
	})
}))
vi.mock("../AppsBrowser.vue", () => ({
	default: defineComponent({
		name: "AppsBrowser",
		props: { catalog: { type: Object, default: null }, density: String, pick: Boolean, scopeAppId: { type: String, default: null } },
		emits: ["pick", "add"],
		setup: props => () => h("div", { class: "appsbrowser-stub", "data-scope": props.scopeAppId })
	})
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

function defOf(type: string) {
	const d = shuffleDefs().find(x => x.type === type)
	if (!d) throw new Error(`no def ${type}`)
	return d
}

function shuffleNode(type: string, bindings: Record<string, unknown>) {
	return { id: "s1", data: { def: defOf(type), bindings, params: {}, result: null, name: "", foreach: null } }
}

/** The catalogue as the builder holds it: the model and the Shuffle source (absent `sources`: not exposed). */
function catOf(state: Partial<ShuffleSourceState> = {}, opts: { sources?: boolean; customer?: string | null } = {}) {
	const sources = shuffleSources(state)
	return {
		model: ref(buildCatalog(sources)),
		...(opts.sources === false ? {} : { sources: ref(sources) }),
		shuffleCustomer: ref<string | null>(opts.customer === undefined ? CUSTOMER : opts.customer),
		load: vi.fn()
	}
}

function withData(over: Partial<ShuffleData>): Partial<ShuffleSourceState> {
	return { data: shuffleData(CUSTOMER, over) }
}

function stub(node: ReturnType<typeof shuffleNode>, cat: ReturnType<typeof catOf>) {
	const selected = ref(node)
	const setLiteral = vi.fn((n: { data: { bindings: Record<string, unknown> } }, name: string, value: string) => {
		n.data.bindings[name] = value
	})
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
		customerCode: ref(CUSTOMER),
		runStatus: ref(null),
		cat,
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

/** An app listed with no actions read (SB-25's `actions_unread`). */
function unreadApp(appId: string, name: string, version = "1.0"): ShuffleApp {
	return { app_id: appId, name, version, categories: [], credential_required: true, credentials: [], actions: [], actions_unread: true }
}

/** The catalogue with TheHive 5 and Wazuh read, and Big App listed unread. */
function unreadCat() {
	const c = catalogueAnswer()
	return catOf(withData({ catalogue: { ...c, apps: [...c.apps, unreadApp("app-big", "Big App")], actions_unread_apps: 1 } }))
}

describe("blockConfig: a Shuffle action on an app whose actions weren't read (SB-25D)", () => {
	it("a literal app id: the server's shuffle_actions_unread text, never 'isn't in'", async () => {
		const node = shuffleNode("shuffle_action_write", { app_id: "app-big", action: "create_thing", credential_id: "", arguments: "" })
		const { ctx } = stub(node, unreadCat())
		const w = render(ctx)
		await flushPromises()
		expect(w.find("[data-test='shuffle-unavailable']").text()).toBe(SHUFFLE_ACTIONS_UNREAD_ISSUE)
		expect(w.text()).not.toContain("isn't in")
		expect(w.find("[data-test='shuffle-credential-raw']").text()).toContain(
			"CoPilot didn't load this app's actions, so its saved credentials can't be listed."
		)
		w.unmount()
	})

	it("a name:<App> ref whose every match is unread: the same text", async () => {
		const node = shuffleNode("shuffle_action_write", { app_id: "name:Big App", action: "create_thing", credential_id: "", arguments: "" })
		const { ctx } = stub(node, unreadCat())
		const w = render(ctx)
		await flushPromises()
		expect(w.find("[data-test='shuffle-unavailable']").text()).toBe(SHUFFLE_ACTIONS_UNREAD_ISSUE)
		expect(w.text()).not.toContain("isn't in")
		expect(w.text()).not.toContain("has no Big App")
		w.unmount()
	})

	it("an action missing from an app whose actions were read still says 'isn't in'", async () => {
		const node = shuffleNode("shuffle_action_write", { app_id: "app-thehive", action: "no_such", credential_id: "", arguments: "" })
		const { ctx } = stub(node, unreadCat())
		const w = render(ctx)
		await flushPromises()
		expect(w.find("[data-test='shuffle-unavailable']").text()).toBe("no_such isn't in acme's Shuffle catalogue")
		w.unmount()
	})

	// review: the backend resolves `name:<App>` to the newest version only (resolve_app_ref), so the pane judges it so too
	function twinCat(newer: "unread" | "read") {
		const c = catalogueAnswer()
		const twin = unreadApp("app-thehive-2", "TheHive 5", newer === "unread" ? "1.10.0" : "1.0.0")
		return catOf(withData({ catalogue: { ...c, apps: [...c.apps, twin], actions_unread_apps: 1 } }))
	}

	it("a name:<App> ref whose newest version is unread says so, though an older version read offers the action", async () => {
		const node = shuffleNode("shuffle_action_write", { app_id: "name:TheHive 5", action: "create_case", credential_id: "", arguments: "" })
		const { ctx } = stub(node, twinCat("unread"))
		const w = render(ctx)
		await flushPromises()
		expect(w.find("[data-test='shuffle-unavailable']").text()).toBe(SHUFFLE_ACTIONS_UNREAD_ISSUE)
		expect(w.text()).not.toContain("isn't in")
		w.unmount()
	})

	it("a name:<App> ref whose newest version was read is not flagged, though an older version is unread", async () => {
		const node = shuffleNode("shuffle_action_write", { app_id: "name:TheHive 5", action: "create_case", credential_id: "", arguments: "" })
		const { ctx } = stub(node, twinCat("read"))
		const w = render(ctx)
		await flushPromises()
		expect(w.text()).not.toContain(SHUFFLE_ACTIONS_UNREAD_ISSUE)
		expect(w.text()).not.toContain("isn't in")
		w.unmount()
	})
})
