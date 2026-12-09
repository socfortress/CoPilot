/**
 * SH8: a Shuffle action block whose app needs a credential the customer's Shuffle org has none of says so under the
 * credential picker, with a link to Shuffle's own page (http(s) only, in a new tab); never a credential form. None once
 * a credential is saved.
 */
import type { ShuffleCatalogueResponse } from "@/types/playbooks.d"
import { mount } from "@vue/test-utils"
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest"
import { computed, defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import BlockConfig from "../BlockConfig.vue"
import { buildCatalog } from "../catalog"
import { catalogueAnswer, CUSTOMER, shuffleData, shuffleDefs, shuffleSources, shuffleState } from "./fixtures/shuffle"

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
		setup: () => () => h("div", { class: "appsbrowser-stub" })
	})
}))
vi.mock("../BindingField.vue", () => ({
	default: defineComponent({
		name: "BindingField",
		props: { input: { type: Object, required: true }, node: Object, pickers: Object },
		setup: () => () => h("div", { class: "bf-stub" })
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

function node() {
	const def = shuffleDefs().find(x => x.type === "shuffle_action_read")
	if (!def) throw new Error("no def")
	return {
		id: "s1",
		data: { def, bindings: { app_id: "app-thehive", action: "get_case", credential_id: "", arguments: "{\"case_id\":\"7\"}" }, params: {}, result: null, name: "", foreach: null }
	}
}

function catalogue(credentials: { id: string; label: string }[], url: string | null): ShuffleCatalogueResponse {
	const cat = catalogueAnswer()
	cat.apps[0] = { ...cat.apps[0], credentials, credential_setup_url: url }
	return cat
}

function render(cat: ShuffleCatalogueResponse) {
	const sources = shuffleSources(shuffleState({ data: shuffleData(CUSTOMER, { catalogue: cat }) }))
	const selected = ref(node())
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
		cat: { model: ref(buildCatalog(sources)), sources: ref(sources), shuffleCustomer: ref(CUSTOMER), load: vi.fn() },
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
	return mount(BlockConfig, { global: { provide: { [BuilderKey]: ctx } }, attachTo: document.body })
}

describe("blockConfig: adding a Shuffle credential (SH8)", () => {
	it("links Shuffle's credential page under the picker when none is saved", () => {
		const w = render(catalogue([], "https://shuffle.example/admin?tab=app_auth"))
		const field = w.find("[data-test='shuffle-credential']")
		const link = field.find("a[data-test='sh-cred-link']")
		expect(link.attributes("href")).toBe("https://shuffle.example/admin?tab=app_auth")
		expect(link.attributes("target")).toBe("_blank")
		expect(link.attributes("rel")).toBe("noopener noreferrer")
		expect(w.find("input[type=password]").exists()).toBe(false)
		w.unmount()
	})

	it("says it in words when the URL isn't http(s)", () => {
		const w = render(catalogue([], "data:text/html,x"))
		const field = w.find("[data-test='shuffle-credential']")
		expect(field.find("[data-test='shuffle-credential-setup']").exists()).toBe(true)
		expect(field.find("a").exists()).toBe(false)
		expect(field.find("[data-test='sh-cred-text']").exists()).toBe(true)
		w.unmount()
	})

	it("says nothing once a credential is saved", () => {
		const w = render(catalogue([{ id: "cred-1", label: "TheHive prod" }], "https://shuffle.example/admin?tab=app_auth"))
		expect(w.find("[data-test='shuffle-credential']").exists()).toBe(true)
		expect(w.find("[data-test='shuffle-credential-setup']").exists()).toBe(false)
		w.unmount()
	})
})
