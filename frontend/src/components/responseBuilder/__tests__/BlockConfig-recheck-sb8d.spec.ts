/**
 * SB-8D: the block's credential picker offers "Re-check credentials" while a credential is missing (none saved) or must
 * be picked (several saved, none chosen), beside the setup notice; never when the block's credential is fine, and never
 * from a builder whose catalogue can't re-check.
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

const recheckStub = {
	recheckCredentials: vi.fn(async () => true),
	credentialRecheck: computed(() => ({
		loading: false,
		hidden: false,
		tone: "info",
		message: "",
		checkedAt: "",
		untilMs: 0,
		apps: null,
		forGen: -1,
		customer: CUSTOMER,
		unavailable: false
	})),
	credentialChecks: () => null
}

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

function render(cat: ShuffleCatalogueResponse, recheck = true) {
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
		cat: {
			model: ref(buildCatalog(sources)),
			sources: ref(sources),
			shuffleCustomer: ref(CUSTOMER),
			load: vi.fn(),
			...(recheck ? recheckStub : {})
		},
		revalidate: vi.fn(async () => {}),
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

describe("blockConfig: re-check credentials (SB-8D)", () => {
	it("offers it under the picker when none is saved, beside the setup notice", async () => {
		const w = render(catalogue([], "https://shuffle.example/admin?tab=app_auth"))
		const field = w.find("[data-test='shuffle-credential']")
		expect(field.find("[data-test='shuffle-credential-setup']").exists()).toBe(true)
		const btn = field.find("[data-test='sh-recheck-button']")
		expect(btn.text()).toBe("Re-check credentials")
		await btn.trigger("click")
		expect(recheckStub.recheckCredentials).toHaveBeenCalled()
		w.unmount()
	})

	it("offers it when several are saved and none is picked (one must be picked)", () => {
		const w = render(
			catalogue(
				[
					{ id: "cred-1", label: "Prod" },
					{ id: "cred-2", label: "Test" }
				],
				null
			)
		)
		expect(w.find("[data-test='shuffle-credential'] [data-test='sh-recheck-button']").exists()).toBe(true)
		w.unmount()
	})

	it("is not offered when the one saved credential serves the block", () => {
		const w = render(catalogue([{ id: "cred-1", label: "TheHive prod" }], null))
		expect(w.find("[data-test='shuffle-credential']").exists()).toBe(true)
		expect(w.find("[data-test='shuffle-credential-recheck']").exists()).toBe(false)
		w.unmount()
	})

	it("is not offered from a catalogue that can't re-check", () => {
		const w = render(catalogue([], "https://shuffle.example/admin?tab=app_auth"), false)
		expect(w.find("[data-test='shuffle-credential-setup']").exists()).toBe(true)
		expect(w.find("[data-test='shuffle-credential-recheck']").exists()).toBe(false)
		w.unmount()
	})
})
