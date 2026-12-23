/**
 * SBD-7: a library listed for the builder's customer (no alert) speaks of that customer's Shuffle and offers SB-8D's
 * re-check for it; after a customer change, until the new listing is in (or for good if it fails), the old customer's
 * claims are never shown under the new one: the row says what it uses and that this customer's Shuffle is being checked.
 */
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { computed, defineComponent, h, nextTick, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import LibraryPanel from "../LibraryPanel.vue"
import { openPreview, PreviewStub } from "./libraryPage"

vi.mock("../clipboard", () => ({ writeClipboard: async () => true }))
vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: p => () => h("i", { class: "icon-stub", "data-icon": p.name }) })
}))
vi.mock("../Breakable.vue", () => ({
	default: defineComponent({ name: "Breakable", props: { text: [String, Number], mono: Boolean }, setup: p => () => h("span", { class: "brk" }, String(p.text)) })
}))
vi.mock("naive-ui", () => {
	const passthrough = (name: string, cls: string) => defineComponent({ name, setup: (_p, { slots }) => () => h("div", { class: cls }, slots.default?.()) })
	return {
		NDrawer: passthrough("NDrawer", "n-drawer"),
		NDrawerContent: passthrough("NDrawerContent", "n-drawer-content"),
		NTabs: passthrough("NTabs", "n-tabs"),
		NTabPane: passthrough("NTabPane", "n-tabpane"),
		NTag: passthrough("NTag", "n-tag"),
		NInput: defineComponent({ name: "NInput", props: { value: String, size: String, placeholder: String, clearable: Boolean }, setup: () => () => h("input", { class: "n-input-stub" }) }),
		useMessage: () => ({ success() {}, error() {}, info() {}, warning() {} })
	}
})

const UNREADY = "This customer's Shuffle has no saved credential for: TheHive 5"
const MISSING = "This customer's Shuffle has no: IRIS_v2"

function summary(id: string, name: string, over: Record<string, unknown> = {}) {
	return { id, name, description: "", tags: [], customer_code: null, enabled: true, is_template: id.startsWith("template:"), node_count: 3, suggested: false, created_by: "soc", updated_at: null, ...over }
}

/** The catalogue as the panel reads it: listed for `listedFor`, with the builder now on `customer`. */
function catalog(customer: string | null, listedFor: number | string | null) {
	const cust = ref<string | null>(customer)
	const listed = ref<number | string | null>(listedFor)
	return {
		cust,
		listed,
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
			origin: null,
			customer: cust.value,
			unavailable: false
		})),
		credentialChecks: () => null,
		shuffleCustomer: computed(() => cust.value),
		libraryListedFor: computed(() => listed.value),
		// as useCatalog's: the listing in hand is what the builder asks for (no alert here: the customer)
		libraryCurrent: computed(() => listed.value === cust.value)
	}
}

function ctx(cat: ReturnType<typeof catalog>, templates: Record<string, unknown>[], loading = false) {
	return {
		alertSummary: ref(null),
		libraryOpen: ref(true),
		librarySearch: ref(""),
		templates: ref(templates),
		savedPlaybooks: ref([]),
		filteredTemplates: ref(templates),
		filteredSavedPlaybooks: ref([]),
		libraryLoading: ref(loading),
		history: ref([]),
		loadPlaybook: vi.fn(),
		deletePlaybook: vi.fn(),
		canDeletePlaybook: () => true,
		openRun: vi.fn(),
		runAge: () => "",
		cat,
		revalidate: vi.fn(async () => {})
	}
}

const ROW = summary("template:hive", "Open a TheHive case", {
	requires_shuffle_apps: ["TheHive 5", "IRIS_v2"],
	shuffle_available: true,
	shuffle_missing_apps: ["IRIS_v2"],
	shuffle_unready_apps: ["TheHive 5"]
})

describe("libraryPanel: a listing made for a customer with no alert (SBD-7)", () => {
	it("says that customer's lines and offers the re-check for it", async () => {
		const w = mount(LibraryPanel, { global: { provide: { [BuilderKey]: ctx(catalog("acme", "acme"), [ROW]) }, stubs: { LibraryPreview: PreviewStub } } })
		await openPreview(w)
		expect(w.find("[data-test='lib-shuffle-missing']").text()).toBe(MISSING)
		expect(w.find("[data-test='lib-shuffle-unready']").text()).toBe(UNREADY)
		expect(w.find("[data-test='sh-recheck-button']").exists()).toBe(true)
		expect(w.find("[data-test='lib-shuffle-checking']").exists()).toBe(false)
	})

	it("after a customer change, while the reload is pending, drops the old customer's lines and says it is checking", async () => {
		const cat = catalog("acme", "acme")
		const c = ctx(cat, [ROW])
		const w = mount(LibraryPanel, { global: { provide: { [BuilderKey]: c }, stubs: { LibraryPreview: PreviewStub } } })
		await openPreview(w)
		cat.cust.value = "globex"
		c.libraryLoading.value = true
		await nextTick()
		expect(w.find("[data-test='lib-shuffle-uses']").exists()).toBe(true)
		expect(w.find("[data-test='lib-shuffle-missing']").exists()).toBe(false)
		expect(w.find("[data-test='lib-shuffle-unready']").exists()).toBe(false)
		expect(w.find("[data-test='sh-recheck-button']").exists()).toBe(false)
		expect(w.text()).not.toContain(MISSING)
		expect(w.find("[data-test='lib-shuffle-checking']").text()).toBe("Checking this customer's Shuffle")
		// the new listing is in: the new customer's lines
		cat.listed.value = "globex"
		c.libraryLoading.value = false
		await nextTick()
		expect(w.find("[data-test='lib-shuffle-checking']").exists()).toBe(false)
		expect(w.find("[data-test='lib-shuffle-missing']").text()).toBe(MISSING)
		expect(w.find("[data-test='sh-recheck-button']").exists()).toBe(true)
	})

	it("after a failed reload keeps the old customer's lines out, and says so", async () => {
		const cat = catalog("acme", "acme")
		const w = mount(LibraryPanel, { global: { provide: { [BuilderKey]: ctx(cat, [ROW]) }, stubs: { LibraryPreview: PreviewStub } } })
		await openPreview(w)
		cat.cust.value = "globex"
		await nextTick()
		expect(w.find("[data-test='lib-shuffle-missing']").exists()).toBe(false)
		expect(w.find("[data-test='lib-shuffle-unready']").exists()).toBe(false)
		expect(w.find("[data-test='lib-shuffle-checking']").text()).toBe(
			"This customer's Shuffle hasn't been checked: reopen the library to try again"
		)
	})
})
