/**
 * PB-1: the library's Templates tab with the scenario pack. Past a dozen templates it shows Suggested first and open
 * (the best fits; a suggested template is also in its scenario group), then one header per scenario (a button with
 * aria-expanded, its count, and aria-controls naming a region that always exists) whose rows show only once opened; a
 * search opens every group with a match and counts "n of m", and a click there flips the group at once without
 * changing the groups left open or closed while browsing. Names show in full as text; the new styles cut nothing.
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

function render() {
	const templates = ref(pack())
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

function headers(w: ReturnType<typeof render>["w"]) {
	return w.findAll('[data-test="lib-group"]').map(b => ({
		label: b.find(".rb-lib-group-label").text(),
		count: b.find('[data-test="lib-group-count"]').text(),
		expanded: b.attributes("aria-expanded"),
		controls: b.attributes("aria-controls"),
		tag: b.element.tagName
	}))
}

function groupButton(w: ReturnType<typeof render>["w"], label: string) {
	const found = w.findAll('[data-test="lib-group"]').find(b => b.text().includes(label))
	if (!found) throw new Error(`no ${label} group`)
	return found
}

function rowTitles(w: ReturnType<typeof render>["w"]) {
	return w.findAll(".rb-lib-title").map(t => t.text())
}

describe("libraryPanel scenario groups (PB-1)", () => {
	it("shows Suggested first and open, every scenario as a closed header button with its count", () => {
		const { w } = render()
		expect(headers(w)).toEqual([
			{ label: "Suggested", count: "1", expanded: "true", controls: "rb-lib-group-suggested", tag: "BUTTON" },
			{ label: "General", count: "4", expanded: "false", controls: "rb-lib-group-general", tag: "BUTTON" },
			{ label: "Windows", count: "2", expanded: "false", controls: "rb-lib-group-windows", tag: "BUTTON" },
			{ label: "Linux", count: "2", expanded: "false", controls: "rb-lib-group-linux", tag: "BUTTON" },
			{ label: "EDR vendors", count: "4", expanded: "false", controls: "rb-lib-group-edr", tag: "BUTTON" },
			{ label: "Email & identity", count: "3", expanded: "false", controls: "rb-lib-group-email-identity", tag: "BUTTON" },
			{ label: "Network", count: "3", expanded: "false", controls: "rb-lib-group-network", tag: "BUTTON" },
			{ label: "Other", count: "2", expanded: "false", controls: "rb-lib-group-other", tag: "BUTTON" }
		])
		// only the open group's rows render; every header's region exists (a closed one hidden and empty)
		expect(rowTitles(w)).toEqual(["ioc triage"])
		for (const h of headers(w)) expect(w.find(`#${h.controls}`).exists()).toBe(true)
		expect(w.find("#rb-lib-group-suggested").attributes("hidden")).toBeUndefined()
		expect(w.find("#rb-lib-group-edr").attributes("hidden")).toBeDefined()
		expect(w.find("#rb-lib-group-edr").findAll(".rb-lib-item")).toHaveLength(0)
	})

	it("closes and reopens Suggested on its header's click; a suggested template is in its scenario group too", async () => {
		const { w } = render()
		const suggested = () => groupButton(w, "Suggested")
		await suggested().trigger("click")
		expect(suggested().attributes("aria-expanded")).toBe("false")
		expect(rowTitles(w)).toEqual([])
		await groupButton(w, "General").trigger("click")
		expect(rowTitles(w)).toEqual(["ioc triage", "hash triage", "domain url triage", "host deep dive"])
		await suggested().trigger("click")
		expect(suggested().attributes("aria-expanded")).toBe("true")
		expect(rowTitles(w)).toEqual(["ioc triage", "ioc triage", "hash triage", "domain url triage", "host deep dive"])
	})

	it("a click while searching flips that group at once, and clearing the search brings back the browsing state", async () => {
		const { w, librarySearch } = render()
		await groupButton(w, "Linux").trigger("click") // opened while browsing
		librarySearch.value = "triage"
		await nextTick()
		const edrOpen = () => groupButton(w, "EDR vendors").attributes("aria-expanded")
		expect(edrOpen()).toBe("true")
		await groupButton(w, "EDR vendors").trigger("click")
		expect(edrOpen()).toBe("false")
		expect(rowTitles(w)).not.toContain("sentinelone threat triage")
		librarySearch.value = ""
		await nextTick()
		expect(headers(w).filter(h => h.expanded === "true").map(h => h.label)).toEqual(["Suggested", "Linux"])
		// a new search starts with every matching group open again
		librarySearch.value = "triage"
		await nextTick()
		expect(edrOpen()).toBe("true")
	})

	it("opens a group on its header's click, and closes it again", async () => {
		const { w } = render()
		const edr = () => groupButton(w, "EDR vendors")
		await edr().trigger("click")
		expect(edr().attributes("aria-expanded")).toBe("true")
		expect(w.find("#rb-lib-group-edr").exists()).toBe(true)
		expect(rowTitles(w)).toEqual(["ioc triage", LONG_NAME, "crowdstrike critical containment", "defender block file hash", "sentinelone threat triage"])
		await edr().trigger("click")
		expect(edr().attributes("aria-expanded")).toBe("false")
		expect(rowTitles(w)).toEqual(["ioc triage"])
	})

	it("a search opens every group with a match, counted n of m", async () => {
		const { w, librarySearch } = render()
		librarySearch.value = "crowdstrike isolate"
		await nextTick()
		expect(headers(w).map(h => [h.label, h.count, h.expanded])).toEqual([["EDR vendors", "1 of 4", "true"]])
		expect(rowTitles(w)).toEqual([LONG_NAME])
		librarySearch.value = "email"
		await nextTick()
		expect(headers(w).map(h => [h.label, h.count])).toEqual([["Email & identity", "3 of 3"]])
	})

	it("shows names in full, tags by their readable names, as text", async () => {
		const { w } = render()
		await groupButton(w, "EDR vendors").trigger("click")
		const row = w.findAll(".rb-lib-item").find(r => r.text().includes(LONG_NAME))
		expect(row?.find(".rb-lib-title").text()).toBe(LONG_NAME)
		expect(row?.findAll(".rb-lib-tag").map(t => t.text())).toEqual(["response", "EDR vendors", "CrowdStrike"])
	})

	it("adds no cut-off styles and no markup binding", () => {
		const src = readFileSync(join(__dirname, "..", "LibraryPanel.vue"), "utf-8")
		const style = src.slice(src.indexOf("<style"))
		const groupCss = style.slice(style.indexOf(".rb-lib-group {"), style.indexOf(".rb-lib-group-rows"))
		expect(groupCss).not.toMatch(/ellipsis|line-clamp|nowrap|text-overflow/)
		expect(src).not.toContain("v-html")
	})
})
