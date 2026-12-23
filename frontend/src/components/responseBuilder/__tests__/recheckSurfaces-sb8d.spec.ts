/**
 * SB-8D: where "Re-check credentials" shows besides the Shuffle app's own pages. The issues panel offers it once, above
 * the groups, only for the three credential codes; a library row whose `shuffle_unready_apps` names apps says so and
 * offers it, and clicking it never loads the playbook.
 */
import type { BuilderIssue } from "@/types/playbooks.d"
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { computed, defineComponent, h, nextTick, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import IssuesPanel from "../IssuesPanel.vue"
import LibraryPanel from "../LibraryPanel.vue"
import { libraryShuffleView } from "../shuffle"
import { ENTRY, openEntry, openPreview, PreviewStub } from "./libraryPage"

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

/** The part of the catalogue the control reads: a customer with Shuffle available and nothing re-checked yet. */
function stubCatalog() {
	return {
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
			customer: "acme",
			unavailable: false
		})),
		credentialChecks: () => null,
		shuffleCustomer: computed(() => "acme")
	}
}

function issue(code: string, key = code): BuilderIssue {
	return { key, nodeId: "sh", name: "open_case", kind: "server", detail: `issue ${code}`, severity: "error", code, count: 1 }
}

function renderIssues(issues: BuilderIssue[]) {
	const cat = stubCatalog()
	const revalidate = vi.fn(async () => {})
	const w = mount(IssuesPanel, { props: { issues }, global: { provide: { [BuilderKey]: { cat, revalidate } } } })
	return { w, cat, revalidate }
}

describe("issuesPanel: the credential re-check (SB-8D)", () => {
	it.each(["shuffle_credential_needed", "shuffle_credential_none", "shuffle_credential_required"])("offers it once for %s", async code => {
		const { w, cat, revalidate } = renderIssues([issue(code), issue(code, `${code}-2`)])
		expect(w.findAll("[data-test='shuffle-credential-recheck']")).toHaveLength(1)
		// outside every issue row (rows are buttons: no button inside a button)
		expect(w.find(".rb-issue-row [data-test='sh-recheck-button']").exists()).toBe(false)
		await w.find("[data-test='sh-recheck-button']").trigger("click")
		await Promise.resolve()
		await Promise.resolve()
		expect(cat.recheckCredentials).toHaveBeenCalledTimes(1)
		expect(revalidate).toHaveBeenCalledTimes(1)
	})

	it("is not offered for any other code, shuffle_credential_invalid alone included", () => {
		for (const code of ["shuffle_credential_invalid", "shuffle_app_missing", "select_must_be_literal"]) {
			expect(renderIssues([issue(code)]).w.find("[data-test='shuffle-credential-recheck']").exists()).toBe(false)
		}
		expect(renderIssues([]).w.find("[data-test='shuffle-credential-recheck']").exists()).toBe(false)
	})

	it("stays, with its answer and the focused button, once the re-validation clears the credential issue", async () => {
		const { w } = renderIssues([issue("shuffle_credential_none")])
		const btn = w.find("[data-test='sh-recheck-button']")
		await btn.trigger("click")
		await Promise.resolve()
		await w.setProps({ issues: [] })
		expect(w.find("[data-test='shuffle-credential-recheck']").exists()).toBe(true)
		expect(w.find("[data-test='sh-recheck-button']").element).toBe(btn.element)
	})

	it("renders nothing outside the builder", () => {
		const w = mount(IssuesPanel, { props: { issues: [issue("shuffle_credential_none")] } })
		expect(w.find("[data-test='shuffle-credential-recheck']").exists()).toBe(false)
	})
})

describe("libraryShuffleView: apps with no saved credential (SB-8D)", () => {
	it("says which apps this customer's Shuffle has no credential for", () => {
		const v = libraryShuffleView({ requires_shuffle_apps: ["TheHive 5", "IRIS_v2"], shuffle_missing_apps: [], shuffle_unready_apps: ["TheHive 5"] })
		expect(v?.unready).toBe("This customer's Shuffle has no saved credential for: TheHive 5")
	})

	it("makes no claim when none is listed, or it is unknown", () => {
		for (const unready of [[], null, undefined, "TheHive 5", [3]]) {
			const v = libraryShuffleView({ requires_shuffle_apps: ["TheHive 5"], shuffle_unready_apps: unready })
			expect(v?.unready).toBeUndefined()
		}
	})
})

function summary(id: string, name: string, over: Record<string, unknown> = {}) {
	return { id, name, description: "", tags: [], customer_code: null, enabled: true, is_template: id.startsWith("template:"), node_count: 3, suggested: false, created_by: "soc", updated_at: null, ...over }
}

function libCtx(templates: Record<string, unknown>[], saved: Record<string, unknown>[] = [], alertCustomer: string | null = "acme") {
	return {
		alertSummary: ref(alertCustomer ? { alert_id: 1, alert_name: "x", customer_code: alertCustomer } : null),
		libraryOpen: ref(true),
		librarySearch: ref(""),
		templates: ref(templates),
		savedPlaybooks: ref(saved),
		filteredTemplates: ref(templates),
		filteredSavedPlaybooks: ref(saved),
		libraryLoading: ref(false),
		history: ref([]),
		loadPlaybook: vi.fn(),
		deletePlaybook: vi.fn(),
		canDeletePlaybook: () => true,
		openRun: vi.fn(),
		runAge: () => "",
		cat: stubCatalog(),
		revalidate: vi.fn(async () => {})
	}
}

describe("libraryPanel: an unready row (SB-8D)", () => {
	it("says the apps with no saved credential and offers the re-check; clicking it never loads the row", async () => {
		const t = summary("template:hive", "Open a TheHive case", { requires_shuffle_apps: ["TheHive 5"], shuffle_missing_apps: [], shuffle_unready_apps: ["TheHive 5"] })
		const p = summary("7", "Mine", { requires_shuffle_apps: ["TheHive 5"], shuffle_unready_apps: ["TheHive 5"] })
		const c = libCtx([t], [p])
		const w = mount(LibraryPanel, { global: { provide: { [BuilderKey]: c }, stubs: { LibraryPreview: PreviewStub } } })
		// the saved row, then the template's in its scenario (it names none: Other): each says it and offers the re-check
		for (const entry of [ENTRY.saved, ENTRY.other]) {
			await openEntry(w, entry)
			await openPreview(w)
			const lines = w.findAll("[data-test='lib-shuffle-unready']")
			expect(lines, entry).toHaveLength(1)
			expect(lines[0].text()).toBe("This customer's Shuffle has no saved credential for: TheHive 5")
			expect(w.findAll("[data-test='sh-recheck-button']"), entry).toHaveLength(1)
		}
		await w.find("[data-test='sh-recheck-button']").trigger("click")
		await Promise.resolve()
		expect(c.cat.recheckCredentials).toHaveBeenCalledTimes(1)
		expect(c.loadPlaybook).not.toHaveBeenCalled()
		// the row itself still loads
		await w.find(".rb-lib-main").trigger("click")
		expect(c.loadPlaybook).toHaveBeenCalledWith("template:hive")
	})

	it("the line and the control sit in the row's preview, never inside its Load button", async () => {
		const t = summary("template:hive", "Open a TheHive case", { requires_shuffle_apps: ["TheHive 5"], shuffle_unready_apps: ["TheHive 5"] })
		const w = mount(LibraryPanel, { global: { provide: { [BuilderKey]: libCtx([t]) }, stubs: { LibraryPreview: PreviewStub } } })
		await openEntry(w, ENTRY.other)
		await openPreview(w)
		const main = w.find(".rb-lib-main[role='button']")
		expect(main.find("[data-test='lib-shuffle-unready']").exists()).toBe(false)
		expect(main.find("[data-test='shuffle-credential-recheck']").exists()).toBe(false)
		// the row says it in a word; the line and the control are in its preview
		const item = w.find(".rb-lib-item")
		expect(item.find("[data-test='lib-shuffle-setup-tag']").text()).toBe("Shuffle needs setup")
		expect(item.find(".rb-lib-recheck").exists()).toBe(false)
		const pane = w.find("[data-test='lib-preview-pane']")
		expect(pane.find(".rb-lib-recheck [data-test='lib-shuffle-unready']").exists()).toBe(true)
		expect(pane.find(".rb-lib-recheck [data-test='sh-recheck-button']").exists()).toBe(true)
	})

	it("offers no re-check when the catalogue lists another customer's Shuffle than the library's (the alert's)", async () => {
		const t = summary("template:hive", "Open a TheHive case", { requires_shuffle_apps: ["TheHive 5"], shuffle_unready_apps: ["TheHive 5"] })
		const w = mount(LibraryPanel, { global: { provide: { [BuilderKey]: libCtx([t], [], "globex") }, stubs: { LibraryPreview: PreviewStub } } })
		await openEntry(w, ENTRY.other)
		await openPreview(w)
		// the line still says what the server found for the alert's customer
		expect(w.find("[data-test='lib-shuffle-unready']").exists()).toBe(true)
		expect(w.find("[data-test='sh-recheck-button']").exists()).toBe(false)
		const none = mount(LibraryPanel, { global: { provide: { [BuilderKey]: libCtx([t], [], null) }, stubs: { LibraryPreview: PreviewStub } } })
		await openEntry(none, ENTRY.other)
		await openPreview(none)
		expect(none.find("[data-test='lib-shuffle-unready']").exists()).toBe(true)
		expect(none.find("[data-test='sh-recheck-button']").exists()).toBe(false)
	})

	it("keeps the control (and its answer) in the preview once used, after the reloaded row no longer says unready", async () => {
		const t = summary("template:hive", "Open a TheHive case", { requires_shuffle_apps: ["TheHive 5"], shuffle_unready_apps: ["TheHive 5"] })
		const c = libCtx([t])
		const w = mount(LibraryPanel, { global: { provide: { [BuilderKey]: c }, stubs: { LibraryPreview: PreviewStub } } })
		await openEntry(w, ENTRY.other)
		await openPreview(w)
		await w.find("[data-test='sh-recheck-button']").trigger("click")
		await Promise.resolve()
		c.filteredTemplates.value = [{ ...t, shuffle_unready_apps: [] }]
		await nextTick()
		expect(w.find("[data-test='lib-shuffle-unready']").exists()).toBe(false)
		expect(w.find("[data-test='sh-recheck-button']").exists()).toBe(true)
	})

	it("a ready row shows neither the line nor the control", async () => {
		const t = summary("template:hive", "Open a TheHive case", { requires_shuffle_apps: ["TheHive 5"], shuffle_unready_apps: [] })
		const w = mount(LibraryPanel, { global: { provide: { [BuilderKey]: libCtx([t]) }, stubs: { LibraryPreview: PreviewStub } } })
		await openEntry(w, ENTRY.other)
		await openPreview(w)
		expect(w.findAll(".rb-lib-item")).toHaveLength(1)
		expect(w.find("[data-test='lib-shuffle-unready']").exists()).toBe(false)
		expect(w.find("[data-test='shuffle-credential-recheck']").exists()).toBe(false)
	})
})
