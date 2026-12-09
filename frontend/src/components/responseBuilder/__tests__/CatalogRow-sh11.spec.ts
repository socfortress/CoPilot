/**
 * SH11 (a, b, c, d) in one Apps & Actions row. A description that fits its lines exactly is capped but never faded and
 * offers no More; one that overflows is faded and offers More; changing how many lines it shows measures again. An
 * "any tool" action that doesn't resolve for this customer is calm: one status line (its icon inline with the text,
 * no chip background) and its risk as the one badge; the credential, untrusted-output and sends-data facts stay in
 * its documentation. A Shuffle status naming no customer offers "Open Start · run inputs" when the editor can.
 */
import type { BrowserRow, CatalogApp, CatalogEntry } from "../catalog"
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h, nextTick } from "vue"
import { buildCatalog, entryBadges, NO_SHUFFLE_CUSTOMER } from "../catalog"
import CatalogRow from "../CatalogRow.vue"
import { fixtureSources } from "./fixtures/catalogSources"
import { categorySources, CUSTOMER, ISOLATE_KEY, shuffleSources } from "./fixtures/shuffle"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({
		name: "Icon",
		props: { name: String, size: Number },
		setup: props => () => h("i", { class: "icon-stub", "data-icon": props.name })
	})
}))

function entryRow(entry: CatalogEntry): BrowserRow {
	return { kind: "entry", key: entry.key, entry, appId: entry.appId, pinned: false }
}

function described(): CatalogEntry {
	const e = buildCatalog(fixtureSources()).entries.find(x => !!x.description && x.description.length > 20)
	if (!e) throw new Error("no entry with a description in the fixture")
	return e
}

function heights(el: Element, scroll: number, client: number) {
	Object.defineProperty(el, "scrollHeight", { value: scroll, configurable: true })
	Object.defineProperty(el, "clientHeight", { value: client, configurable: true })
}

function categoryEntry(key: string): CatalogEntry {
	const e = buildCatalog(categorySources()).byKey.get(key)
	if (!e) throw new Error(`no entry ${key}`)
	return e
}

const BLOCK_IP = `shuffle-any:${CUSTOMER}:network:block ip`

describe("catalogRow: description show-more (SH11)", () => {
	it("a description that fits exactly is capped but not faded, and offers no More", async () => {
		const w = mount(CatalogRow, { props: { row: entryRow(described()), descLines: 2 } })
		heights(w.find(".rb-cat-desc").element, 34, 34)
		await w.setProps({ descLines: 3 })
		await nextTick()
		await nextTick()
		const desc = w.find(".rb-cat-desc")
		expect(desc.classes()).toContain("clamped")
		expect(desc.classes()).not.toContain("faded")
		expect(w.find(".rb-cat-more").exists()).toBe(false)
	})

	it("one that overflows is faded and offers More (measured again when its line count changes)", async () => {
		const w = mount(CatalogRow, { props: { row: entryRow(described()), descLines: 2 } })
		await nextTick()
		expect(w.find(".rb-cat-more").exists()).toBe(false)
		heights(w.find(".rb-cat-desc").element, 67, 50)
		await w.setProps({ descLines: 3 })
		await nextTick()
		await nextTick()
		const desc = w.find(".rb-cat-desc")
		expect(desc.classes()).toEqual(expect.arrayContaining(["clamped", "faded", "lines-3"]))
		expect(w.find(".rb-cat-more").text()).toBe("More")
		// opened: neither capped nor faded
		await w.setProps({ descOpen: true })
		expect(w.find(".rb-cat-desc").classes()).not.toContain("clamped")
		expect(w.find(".rb-cat-desc").classes()).not.toContain("faded")
		expect(w.find(".rb-cat-more").text()).toBe("Less")
	})

	it("in full mode there is no cap and no fade", async () => {
		const w = mount(CatalogRow, { props: { row: entryRow(described()), descMode: "full" } })
		heights(w.find(".rb-cat-desc").element, 67, 50)
		await w.setProps({ descLines: 3 })
		await nextTick()
		await nextTick()
		expect(w.find(".rb-cat-desc").classes()).not.toContain("clamped")
		expect(w.find(".rb-cat-desc").classes()).not.toContain("faded")
		expect(w.find(".rb-cat-more").exists()).toBe(false)
	})
})

describe("catalogRow: a calm unresolved any-tool row (SH11)", () => {
	it("shows one status line and only its risk badge; the rest stays in the documentation", () => {
		const e = categoryEntry(BLOCK_IP)
		// what the documentation still says about it
		expect(entryBadges(e).map(b => b.key)).toEqual(expect.arrayContaining(["egress", "unresolved"]))
		const w = mount(CatalogRow, { props: { row: entryRow(e) } })
		const lines = w.findAll("[data-test='cat-any-tool']")
		expect(lines).toHaveLength(1)
		expect(lines[0].text()).toBe("Not set up for this customer: no Network tool chosen in Shuffle")
		expect(w.find("[data-test='cat-any-tool-risk']").exists()).toBe(false)
		expect(w.findAll(".rb-cat-badge").map(b => b.text())).toEqual(["Risk unknown · needs approval"])
		expect(w.find(".rb-cat-badge").classes()).toContain("tone-error")
		// the icon sits inline beside its text, in the same line, and the line has no chip background
		const line = lines[0]
		expect(line.classes()).toContain("rb-cat-anytool")
		expect(line.classes()).toContain("is-warning")
		expect(line.classes().some(c => c.startsWith("tone-"))).toBe(false)
		const kids = line.element.children
		expect(kids).toHaveLength(2)
		expect(kids[0].classList.contains("icon-stub")).toBe(true)
		expect(kids[1].classList.contains("rb-cat-anytool-text")).toBe(true)
	})

	it("announces the status line on focus: it is the first thing the row's description names", () => {
		const e = categoryEntry(BLOCK_IP)
		const w = mount(CatalogRow, { props: { row: entryRow(e) } })
		const ids = (w.find(".rb-cat-row").attributes("aria-describedby") ?? "").split(" ")
		const status = w.find("[data-test='cat-any-tool-status']")
		expect(status.attributes("id")).toBeTruthy()
		expect(ids[0]).toBe(status.attributes("id"))
		expect(document.getElementById(ids[0]) ?? status.element).toBe(status.element)
		// the reason itself, without the Retry button's word
		expect(status.text()).toBe("Not set up for this customer: no Network tool chosen in Shuffle")
		expect(ids).toContain(w.find(".rb-cat-badges").attributes("id"))
		// a row that isn't an any-tool action names no status line
		const plain = mount(CatalogRow, { props: { row: entryRow(described()) } })
		const plainIds = (plain.find(".rb-cat-row").attributes("aria-describedby") ?? "").split(" ")
		expect(plainIds.some(id => id.endsWith("-anytool"))).toBe(false)
		expect(plainIds).toContain(plain.find(".rb-cat-badges").attributes("id"))
	})

	it("keeps the hidden-characters warning beside the risk badge", () => {
		const e = { ...categoryEntry(BLOCK_IP), hiddenChars: true }
		const w = mount(CatalogRow, { props: { row: entryRow(e) } })
		expect(w.findAll(".rb-cat-badge").map(b => b.text())).toEqual(["Risk unknown · needs approval", "Hidden characters"])
	})

	it("actions not read: an inline Retry reads Shuffle again without selecting the row", async () => {
		const e = categoryEntry(`shuffle-any:${CUSTOMER}:intel:get ioc`)
		const w = mount(CatalogRow, { props: { row: entryRow(e) } })
		expect(w.find("[data-test='cat-any-tool']").text()).toContain("Actions not read: MISP's actions couldn't be read just now")
		const retry = w.find(".rb-cat-anytool-text [data-test='cat-any-tool-retry']")
		await retry.trigger("click")
		expect(w.emitted("retry")).toEqual([["shuffle"]])
		expect(w.emitted("select")).toBeUndefined()
	})

	it("a resolved row still says what it resolves to, with every badge", () => {
		const e = categoryEntry(ISOLATE_KEY)
		const w = mount(CatalogRow, { props: { row: entryRow(e) } })
		expect(w.find("[data-test='cat-any-tool']").text()).toBe("Resolves to CrowdStrike › contain_host")
		expect(w.find("[data-test='cat-any-tool']").classes()).toContain("is-success")
		expect(w.findAll(".rb-cat-badge").map(b => b.text())).toEqual(entryBadges(e).map(b => b.word))
	})
})

describe("catalogRow: no customer offers Start · run inputs (SH11)", () => {
	function shuffleApp(): CatalogApp {
		const a = buildCatalog(shuffleSources({ customer: null })).apps.find(x => x.id === "shuffle")
		if (!a) throw new Error("no Shuffle app")
		return a
	}

	it("the app header and its status row carry the button only when the editor gives one", async () => {
		const app = shuffleApp()
		expect(app.statusText).toBe(NO_SHUFFLE_CUSTOMER)
		expect(app.needsCustomer).toBe(true)
		const open = vi.fn()
		const header = mount(CatalogRow, { props: { row: { kind: "app", key: "a", app, shown: 0, total: 0, open: true }, openRunInputs: open } })
		const btn = header.find("[data-test='cat-open-run-inputs']")
		expect(btn.text()).toBe("Open Start · run inputs")
		await btn.trigger("click")
		expect(open).toHaveBeenCalledTimes(1)
		const status = mount(CatalogRow, { props: { row: { kind: "status", key: "s", app }, openRunInputs: open } })
		await status.find("[data-test='cat-open-run-inputs']").trigger("click")
		expect(open).toHaveBeenCalledTimes(2)
		const none = mount(CatalogRow, { props: { row: { kind: "app", key: "a", app, shown: 0, total: 0, open: true } } })
		expect(none.find("[data-test='cat-open-run-inputs']").exists()).toBe(false)
	})

	it("an app with a customer offers no such button", () => {
		const a = buildCatalog(shuffleSources()).apps.find(x => x.id === "shuffle")
		if (!a) throw new Error("no Shuffle app")
		expect(a.needsCustomer).toBeUndefined()
		const w = mount(CatalogRow, { props: { row: { kind: "app", key: "a", app: a, shown: 0, total: 0, open: true }, openRunInputs: vi.fn() } })
		expect(w.find("[data-test='cat-open-run-inputs']").exists()).toBe(false)
	})
})
