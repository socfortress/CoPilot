/**
 * PB-7: a suggested starter template that the alert's own detection (its name) points to carries a "Matches this alert's
 * detection" tag beside "Suggested". Only that row, its text in full; never on a template without `detection_match`.
 *
 * Changed 2026-12-09 (PB-11): a template whose Shuffle step can't run for this customer is no longer suggested (a launch
 * refuses the whole playbook), but keeps `detection_match`: its card shows the tag and says it needs Shuffle to launch
 * here (`lib-detection-needs-shuffle`), above the lines naming what is missing. "For this alert" (the entry the page
 * opens on) lists it in its own section right after Suggested, so it is seen without a click.
 */
import type { PlaybookSummary } from "@/types/playbooks.d"
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { computed, defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import LibraryPanel from "../LibraryPanel.vue"
import { DETECTION_NEEDS_SHUFFLE } from "../shuffleLibrary"
import { DETECTION_LABEL, GROUPING_MIN_TEMPLATES, templateMatches } from "../templateGroups"
import { navEntries, openEntry, PreviewStub, sectionHeads } from "./libraryPage"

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

const TAG_TEXT = "Matches this alert's detection"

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

function render(list: PlaybookSummary[]) {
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
	return mount(LibraryPanel, { global: { provide: { [BuilderKey]: c }, stubs: { LibraryPreview: PreviewStub } } })
}

function rowOf(w: ReturnType<typeof render>, title: string) {
	const row = w.findAll(".rb-lib-item").find(r => r.find(".rb-lib-title").text() === title)
	if (!row) throw new Error(`no row ${title}`)
	return row
}

describe("libraryPanel detection tag (PB-7)", () => {
	it("tags only the suggested template the alert's detection points to, with its full text", () => {
		const w = render([
			tpl("lolbin-execution-triage", ["endpoint", "scenario:windows"], { suggested: true, suggest_score: 251, detection_match: true }),
			tpl("windows-lateral-movement", ["endpoint", "scenario:windows"], { suggested: true, suggest_score: 52, detection_match: false }),
			tpl("ioc-triage", ["enrichment", "scenario:general"], { suggested: true, suggest_score: 2 })
		])
		const tags = w.findAll('[data-test="lib-detection-tag"]')
		expect(sectionHeads(w)).toEqual(["Suggested for this alert · 3"])
		expect(tags).toHaveLength(1)
		expect(tags[0].text()).toBe(TAG_TEXT)
		// It says why on hover: the alert's title, not a verdict that this is the playbook.
		expect(tags[0].attributes("title")).toBe("The alert's title names what this template investigates")
		expect(rowOf(w, "lolbin execution triage").find('[data-test="lib-detection-tag"]').exists()).toBe(true)
		expect(rowOf(w, "windows lateral movement").find('[data-test="lib-detection-tag"]').exists()).toBe(false)
		expect(rowOf(w, "ioc triage").find('[data-test="lib-detection-tag"]').exists()).toBe(false)
		// Nothing cut: no ellipsis class on the tag or its row's name.
		expect(tags[0].classes().some(c => /ellipsis|truncate|clamp/.test(c))).toBe(false)
		expect(tags[0].element.innerHTML).not.toContain("…")
	})

	it("shows no tag when detection_match is false or absent", async () => {
		const w = render([
			tpl("lolbin-execution-triage", ["endpoint", "scenario:windows"], { suggested: true, suggest_score: 51, detection_match: false }),
			tpl("windows-lateral-movement", ["endpoint", "scenario:windows"], { suggested: true, suggest_score: 52 }),
			tpl("linux-ssh-brute-force", ["endpoint", "scenario:linux"], { suggested: false })
		])
		// the two that fit, then each scenario's rows
		for (const entry of ["alert", "scenario:windows", "scenario:linux"]) {
			await openEntry(w, entry)
			expect(w.findAll(".rb-lib-item").length, entry).toBeGreaterThan(0)
			expect(w.findAll('[data-test="lib-detection-tag"]')).toHaveLength(0)
			expect(w.text()).not.toContain(TAG_TEXT)
			expect(w.find('[data-test="lib-detection-needs-shuffle"]').exists()).toBe(false)
		}
	})

	it("a matching template its Shuffle step keeps from launching shows the tag and says it needs Shuffle, in full (PB-11)", async () => {
		const shuffleGap = { requires_shuffle: true, requires_shuffle_categories: ["EDR"], shuffle_available: false, shuffle_missing_categories: ["EDR"] }
		const w = render([
			tpl("lolbin-execution-triage", ["endpoint", "scenario:windows"], { suggested: false, suggest_score: null, detection_match: true, ...shuffleGap }),
			tpl("linux-ssh-brute-force", ["endpoint", "scenario:linux"], { suggested: true, suggest_score: 251, detection_match: true, ...shuffleGap }),
			tpl("windows-logon-brute-force", ["endpoint", "scenario:windows"], { suggested: false, detection_match: false, ...shuffleGap })
		])
		const lolbin = rowOf(w, "lolbin execution triage")
		expect(lolbin.find('[data-test="lib-detection-tag"]').text()).toBe(TAG_TEXT)
		const note = lolbin.find('[data-test="lib-detection-needs-shuffle"]')
		expect(note.exists()).toBe(true)
		expect(note.text()).toBe(DETECTION_NEEDS_SHUFFLE)
		expect(note.classes().some(c => /ellipsis|truncate|clamp/.test(c))).toBe(false)
		// The row says Shuffle needs setup; the missing tool is named in its preview.
		expect(lolbin.find('[data-test="lib-shuffle-setup-tag"]').exists()).toBe(true)
		await lolbin.find('[data-test="lib-preview"]').trigger("click")
		expect(w.find('[data-test="lib-preview-pane"] [data-test="lib-shuffle-missing-tool"]').exists()).toBe(true)
		// Suggested (it can launch): the tag, no note.
		const ssh = rowOf(w, "linux ssh brute force")
		expect(ssh.find('[data-test="lib-detection-tag"]').exists()).toBe(true)
		expect(ssh.find('[data-test="lib-detection-needs-shuffle"]').exists()).toBe(false)
		// No detection match: neither (it fits nothing: listed in its scenario only).
		await openEntry(w, "scenario:windows")
		const logon = rowOf(w, "windows logon brute force")
		expect(logon.find('[data-test="lib-detection-tag"]').exists()).toBe(false)
		expect(logon.find('[data-test="lib-detection-needs-shuffle"]').exists()).toBe(false)
	})
	it("the demoted detection template is in its own section after Suggested, its note shown without a click (PB-11)", () => {
		const shuffleGap = { requires_shuffle: true, requires_shuffle_categories: ["EDR"], shuffle_available: false, shuffle_missing_categories: ["EDR"] }
		const filler = Array.from({ length: GROUPING_MIN_TEMPLATES + 2 }, (_, i) => tpl(`network-triage-${i}`, ["scenario:network"]))
		const w = render([
			tpl("ioc-triage", ["enrichment", "scenario:general"], { suggested: true, suggest_score: 20 }),
			...filler,
			tpl("lolbin-execution-triage", ["endpoint", "scenario:windows"], { suggested: false, suggest_score: null, detection_match: true, ...shuffleGap })
		])
		expect(navEntries(w).find(e => e.current)?.key).toBe("alert")
		expect(sectionHeads(w)).toEqual(["Suggested for this alert · 1", `${DETECTION_LABEL} · 1`])
		// counted with the rows that fit
		expect(navEntries(w).find(e => e.key === "alert")?.count).toBe("2")
		// the row and its note are rendered without opening any entry (Windows is not the open one)
		const lolbin = w.findAll(".rb-lib-item").filter(r => r.find(".rb-lib-title").text() === "lolbin execution triage")
		expect(lolbin).toHaveLength(1)
		expect(lolbin[0].find('[data-test="lib-detection-tag"]').text()).toBe(TAG_TEXT)
		expect(lolbin[0].find('[data-test="lib-detection-needs-shuffle"]').text()).toBe(DETECTION_NEEDS_SHUFFLE)
		expect(navEntries(w).find(e => e.key === "scenario:windows")?.current).toBe(false)
	})
})
