/**
 * PB-1: the library's starter templates with the scenario pack. The navigation lists "For this alert" first and open
 * (the best fits; a suggested template is also in its scenario), then one entry per scenario (a button with its count,
 * the open one marked aria-current) whose rows show once it is opened; a search lists every match at once, section by
 * section, counted "n of m" in the sections and in the navigation, and an entry picked meanwhile narrows the matches
 * to it without losing the search. Names show in full as text; the navigation's styles cut nothing.
 */
import type { PlaybookSummary } from "@/types/playbooks.d"
import { readFileSync } from "node:fs"
import { join } from "node:path"
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { computed, defineComponent, h, nextTick, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import LibraryPanel from "../LibraryPanel.vue"
import { templateMatches } from "../templateGroups"
import { navEntries, openEntry, sectionHeads } from "./libraryPage"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: () => () => h("i", { class: "icon-stub" }) })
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
		NInput: defineComponent({ name: "NInput", props: { value: String }, setup: () => () => h("input", { class: "n-input-stub" }) }),
		useMessage: () => ({ success() {}, error() {}, info() {}, warning() {} })
	}
})

const LONG_NAME = "CrowdStrike detection triage with a deliberately long name that must show in full on its row"

function tpl(slug: string, tags: string[], over: Partial<PlaybookSummary> = {}): PlaybookSummary {
	return {
		id: `template:${slug}`,
		name: slug.replace(/-/g, " "),
		description: `When to use ${slug}.`,
		tags,
		customer_code: null,
		enabled: true,
		is_template: true,
		node_count: 4,
		suggested: false,
		...over
	}
}

function pack(): PlaybookSummary[] {
	return [
		tpl("ioc-triage", ["enrichment", "scenario:general"], { suggested: true }),
		tpl("hash-triage", ["enrichment", "scenario:general"]),
		tpl("domain-url-triage", ["enrichment", "scenario:general"]),
		tpl("host-deep-dive", ["endpoint", "scenario:general"]),
		tpl("windows-suspicious-powershell", ["endpoint", "scenario:windows"]),
		tpl("windows-lateral-movement", ["endpoint", "scenario:windows"]),
		tpl("linux-host-triage", ["endpoint", "scenario:linux"]),
		tpl("linux-reverse-shell", ["response", "scenario:linux"]),
		tpl("crowdstrike-detection-triage", ["response", "scenario:edr", "vendor:crowdstrike"], { name: LONG_NAME, description: "Isolate the host." }),
		tpl("crowdstrike-critical-containment", ["response", "scenario:edr", "vendor:crowdstrike"]),
		tpl("defender-block-file-hash", ["response", "scenario:edr", "vendor:defender"]),
		tpl("sentinelone-threat-triage", ["triage", "scenario:edr", "vendor:sentinelone"]),
		tpl("o365-suspicious-sign-in", ["identity", "scenario:email-identity", "vendor:office365"]),
		tpl("duo-mfa-fatigue", ["identity", "scenario:email-identity", "vendor:duo"]),
		tpl("mimecast-phishing-with-case", ["phishing", "scenario:email-identity", "vendor:mimecast"]),
		tpl("firewall-c2-block", ["response", "scenario:network", "vendor:sonicwall"]),
		tpl("suricata-ids-triage", ["triage", "scenario:network", "vendor:suricata"]),
		tpl("waf-attack-block", ["response", "scenario:network", "vendor:waf"]),
		tpl("branch-and-rejoin", ["logic", "scenario:other"]),
		tpl("merge-alert-entities", ["logic", "scenario:other"])
	]
}

function render(list = pack()) {
	const templates = ref(list)
	const librarySearch = ref("")
	const filteredTemplates = computed(() => templates.value.filter(t => templateMatches(t, librarySearch.value)))
	const c = {
		libraryOpen: ref(true),
		librarySearch,
		templates,
		savedPlaybooks: ref([]),
		filteredTemplates,
		filteredSavedPlaybooks: ref([]),
		libraryLoading: ref(false),
		history: ref([]),
		loadPlaybook: vi.fn(),
		deletePlaybook: vi.fn(),
		canDeletePlaybook: () => true,
		openRun: vi.fn(),
		runAge: () => ""
	}
	const w = mount(LibraryPanel, { global: { provide: { [BuilderKey]: c } } })
	return { w, librarySearch }
}

function rowTitles(w: ReturnType<typeof render>["w"]) {
	return w.findAll(".rb-lib-title").map(t => t.text())
}
const current = (w: ReturnType<typeof render>["w"]) => navEntries(w).filter(e => e.current).map(e => e.key)

describe("libraryPanel scenario entries (PB-1)", () => {
	it("lists For this alert first and open, every scenario as an entry (a button) with its count", () => {
		const { w } = render()
		expect(navEntries(w).map(e => [e.label, e.count, e.key, e.tag])).toEqual([
			["For this alert", "1", "alert", "BUTTON"],
			["Saved playbooks", "0", "saved", "BUTTON"],
			["Recent runs", "0", "runs", "BUTTON"],
			["General", "4", "scenario:general", "BUTTON"],
			["Windows", "2", "scenario:windows", "BUTTON"],
			["Linux", "2", "scenario:linux", "BUTTON"],
			["EDR vendors", "4", "scenario:edr", "BUTTON"],
			["Email & identity", "3", "scenario:email-identity", "BUTTON"],
			["Network", "3", "scenario:network", "BUTTON"],
			["Other", "2", "scenario:other", "BUTTON"],
			["Shuffle use-cases", "", "usecases", "BUTTON"]
		])
		expect(w.find('[data-test="lib-nav-templates"]').text()).toBe("Templates · 20")
		// only the open entry's rows render
		expect(current(w)).toEqual(["alert"])
		expect(sectionHeads(w)).toEqual(["Suggested for this alert · 1"])
		expect(rowTitles(w)).toEqual(["ioc triage"])
	})

	it("the tag says why it fits: the source, the host's OS, or the alert's own values, in words", async () => {
		const fits = [
			tpl("a", ["scenario:general"], { suggested: true, suggest_score: 9, suggest_reason: "source" }),
			tpl("b", ["scenario:general"], { suggested: true, suggest_score: 8, suggest_reason: "os" }),
			tpl("c", ["scenario:general"], { suggested: true, suggest_score: 7, suggest_reason: "entities", suggest_entities: ["host"] }),
			tpl("d", ["scenario:general"], { suggested: true, suggest_score: 6, suggest_reason: "entities", suggest_entities: ["user", "ip"] }),
			tpl("e", ["scenario:general"], { suggested: true, suggest_score: 5, suggest_reason: "entities", suggest_entities: ["host", "user", "ip"] })
		]
		const { w } = render(fits)
		await openEntry(w, "alert")
		const tags = w.findAll('[data-test="lib-suggested-tag"]')
		expect(tags.map(t => t.text())).toEqual(["Fits the source", "Fits the host's OS", "Fits the host", "Fits the IP and user", "Fits 3 of its inputs"])
		expect(tags[4].attributes("title")).toBe("Its blocks use the alert's IP, host and user")
	})

	it("a suggested template is in its scenario too, marked Suggested; another entry takes the place of the open one", async () => {
		const { w } = render()
		await openEntry(w, "scenario:general")
		expect(current(w)).toEqual(["scenario:general"])
		expect(w.find('[data-test="lib-title"]').text()).toBe("Templates · General")
		expect(sectionHeads(w)).toEqual(["General · 4"])
		expect(rowTitles(w)).toEqual(["ioc triage", "hash triage", "domain url triage", "host deep dive"])
		const rows = w.findAll(".rb-lib-item")
		expect(rows[0].find('[data-test="lib-suggested-tag"]').text()).toBe("Suggested")
		expect(rows[1].find('[data-test="lib-suggested-tag"]').exists()).toBe(false)
		await openEntry(w, "scenario:edr")
		expect(current(w)).toEqual(["scenario:edr"])
		expect(rowTitles(w)).toEqual([LONG_NAME, "crowdstrike critical containment", "defender block file hash", "sentinelone threat triage"])
		await openEntry(w, "alert")
		expect(rowTitles(w)).toEqual(["ioc triage"])
	})

	it("a search lists every match section by section, counted n of m, in the navigation too", async () => {
		const { w, librarySearch } = render()
		librarySearch.value = "crowdstrike isolate"
		await nextTick()
		expect(w.find('[data-test="lib-title"]').text()).toBe("Search results")
		expect(current(w)).toEqual([])
		expect(sectionHeads(w)).toEqual(["EDR vendors · 1 of 4"])
		expect(rowTitles(w)).toEqual([LONG_NAME])
		expect(navEntries(w).find(e => e.key === "scenario:edr")?.count).toBe("1 of 4")
		expect(navEntries(w).find(e => e.key === "scenario:linux")?.count).toBe("0 of 2")
		librarySearch.value = "email"
		await nextTick()
		expect(sectionHeads(w)).toEqual(["Email & identity · 3 of 3"])
		librarySearch.value = "triage"
		await nextTick()
		expect(sectionHeads(w)).toEqual(["General · 3 of 4", "Linux · 1 of 2", "EDR vendors · 2 of 4", "Network · 1 of 3"])
	})

	it("an entry picked while searching narrows the matches to it; a new search lists every match again; clearing it stays on the entry", async () => {
		const { w, librarySearch } = render()
		await openEntry(w, "scenario:linux") // opened while browsing
		librarySearch.value = "triage"
		await nextTick()
		expect(current(w)).toEqual([])
		await openEntry(w, "scenario:edr")
		expect(current(w)).toEqual(["scenario:edr"])
		expect(sectionHeads(w)).toEqual(["EDR vendors · 2 of 4"])
		expect(rowTitles(w)).toEqual([LONG_NAME, "sentinelone threat triage"])
		// it says the list is narrowed, and offers every match again
		expect(w.find('[data-test="lib-search-scope"]').text()).toContain("Matches in this section only.")
		await w.find('[data-test="lib-search-all"]').trigger("click")
		expect(current(w)).toEqual([])
		expect(sectionHeads(w)).toHaveLength(4)
		// a changed search starts from every match
		await openEntry(w, "scenario:edr")
		librarySearch.value = "triage "
		await nextTick()
		librarySearch.value = "tria"
		await nextTick()
		expect(current(w)).toEqual([])
		// the search cleared: the entry last picked, whole
		librarySearch.value = ""
		await nextTick()
		expect(current(w)).toEqual(["scenario:edr"])
		expect(sectionHeads(w)).toEqual(["EDR vendors · 4"])
		expect(w.find('[data-test="lib-search-scope"]').exists()).toBe(false)
	})

	it("an entry with no match says so, under its head", async () => {
		const { w, librarySearch } = render()
		librarySearch.value = "crowdstrike"
		await nextTick()
		await openEntry(w, "scenario:linux")
		expect(sectionHeads(w)).toEqual(["Linux · 0 of 2"])
		expect(w.findAll(".rb-lib-empty").map(e => e.text())).toEqual(["No template matches the search."])
	})

	it("shows names in full, tags by their readable names, as text", async () => {
		const { w } = render()
		await openEntry(w, "scenario:edr")
		const row = w.findAll(".rb-lib-item").find(r => r.text().includes(LONG_NAME))
		expect(row?.find(".rb-lib-title").text()).toBe(LONG_NAME)
		// the tags are in the row's preview
		await row?.find('[data-test="lib-preview"]').trigger("click")
		expect(w.findAll('[data-test="lib-preview-tags"] .rb-lib-tag').map(t => t.text())).toEqual(["response", "EDR vendors", "CrowdStrike"])
	})

	it("past the best fits, Suggested says how many more fit and where they are", () => {
		const many = Array.from({ length: 11 }, (_, i) => tpl(`fit-${i}`, ["scenario:windows"], { suggested: true, suggest_score: 100 - i }))
		const templates = ref(many)
		const c = {
			libraryOpen: ref(true),
			librarySearch: ref(""),
			templates,
			savedPlaybooks: ref([]),
			filteredTemplates: templates,
			filteredSavedPlaybooks: ref([]),
			libraryLoading: ref(false),
			history: ref([]),
			loadPlaybook: vi.fn(),
			deletePlaybook: vi.fn(),
			canDeletePlaybook: () => true,
			openRun: vi.fn(),
			runAge: () => ""
		}
		const w = mount(LibraryPanel, { global: { provide: { [BuilderKey]: c } } })
		expect(sectionHeads(w)).toEqual(["Suggested for this alert · 8 of 11"])
		expect(rowTitles(w)).toHaveLength(8)
		expect(w.find('[data-test="lib-suggested-note"]').text()).toBe("The 8 best fits for this alert. All 11 that fit are tagged with the reason in their scenario.")
		expect(navEntries(w).find(e => e.key === "alert")?.count).toBe("8")
	})

	it("adds no cut-off styles and no markup binding", () => {
		const src = readFileSync(join(__dirname, "..", "LibraryPanel.vue"), "utf-8")
		const style = src.slice(src.indexOf("<style"))
		const navCss = style.slice(style.indexOf(".rb-lib-nav {"), style.indexOf(".rb-lib-main-col"))
		expect(navCss.length).toBeGreaterThan(40)
		expect(navCss).not.toMatch(/ellipsis|line-clamp|nowrap|text-overflow/)
		expect(src).not.toContain("v-html")
	})
})
