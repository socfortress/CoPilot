/**
 * The Console look of an Apps & Actions row (boards A2 and A7). An app is one row: its name, its count and its state
 * in a word, with the status in full under it once it is open (or whenever it carries a button). Favourites and
 * Recently used are headings that fold. An action is one compact line: in the catalogue "approval" when the block
 * waits for one; on the Apps page what it does (Read, Change · approval) and a chevron. Its identifier and every
 * badge stay in the row (shown while it is chosen or focused), so nothing the row said before is gone.
 */
import type { BrowserRow, CatalogApp, CatalogEntry } from "../catalog"
import { readFileSync } from "node:fs"
import { join } from "node:path"
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import { buildCatalog } from "../catalog"
import CatalogRow from "../CatalogRow.vue"
import { fixtureSources } from "./fixtures/catalogSources"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({
		name: "Icon",
		props: { name: String, size: Number },
		setup: props => () => h("i", { class: "icon-stub", "data-icon": props.name })
	})
}))

const model = buildCatalog(fixtureSources())

function entryRow(entry: CatalogEntry, pinned = false): BrowserRow {
	return { kind: "entry", key: entry.key, entry, appId: entry.appId, pinned }
}
function appRow(app: CatalogApp, open: boolean): BrowserRow {
	return { kind: "app", key: `app:${app.id}`, app, shown: app.entries.length, total: app.entries.length, open }
}
function entryWith(risk: CatalogEntry["risk"]): CatalogEntry {
	const e = model.entries.find(x => x.risk === risk && !x.meta.shuffle)
	if (!e) throw new Error(`no ${risk} entry in the fixture`)
	return e
}
function appOf(id: string): CatalogApp {
	const a = model.apps.find(x => x.id === id)
	if (!a) throw new Error(`no app ${id}`)
	return a
}

describe("catalogRow: an action's line (boards A2, A7)", () => {
	it("in the catalogue: 'approval' on a block that waits for one, nothing on a read; the badges stay in the row", () => {
		const change = mount(CatalogRow, { props: { row: entryRow(entryWith("change")) } })
		expect(change.findAll(".rb-cat-tag").map(t => t.text())).toEqual(["approval"])
		// the whole of it is the tag's title and the row's badges
		expect(change.find(".rb-cat-tag").attributes("title")).toContain("Needs approval")
		expect(change.find(".rb-cat-badges").text()).toContain("Needs approval")
		expect(change.find(".rb-cat-ident").text()).toBe(entryWith("change").identifier)
		// the tile carries the block's category
		expect(change.find(".rb-cat-ico").classes()).toContain("rbc-cat-change")
		const read = mount(CatalogRow, { props: { row: entryRow(entryWith("read")) } })
		expect(read.findAll(".rb-cat-tag")).toHaveLength(0)
		expect(read.find(".rb-cat-badges").text()).toContain("Read-only")
		expect(read.find(".rb-cat-go").exists()).toBe(false)
	})

	it("on the Apps page: what the action does (Read, Change · approval, its risk's word) and a chevron", () => {
		const tag = (risk: CatalogEntry["risk"]) => mount(CatalogRow, { props: { row: entryRow(entryWith(risk)), density: "page" } })
		expect(tag("read").find(".rb-cat-tag").text()).toBe("Read")
		expect(tag("change").find(".rb-cat-tag").text()).toBe("Change · approval")
		expect(tag("write").find(".rb-cat-tag").text()).toBe("Writes to CoPilot")
		const row = tag("read")
		expect(row.find(".rb-cat-row").classes()).toContain("page")
		expect(row.find(".rb-cat-go").exists()).toBe(true)
		// "+" and the star are still the row's own buttons
		expect(row.find(".rb-cat-add").exists()).toBe(true)
		expect(row.find(".rb-cat-star").exists()).toBe(true)
	})

	it("a pinned copy says where it lives only once chosen or focused; a searched or flat list always does", () => {
		const e = entryWith("read")
		const pinned = mount(CatalogRow, { props: { row: entryRow(e, true), showApp: true, appLabel: "CoPilot" } })
		expect(pinned.find(".rb-cat-path").classes()).toContain("rb-cat-extra")
		const flat = mount(CatalogRow, { props: { row: entryRow(e), showApp: true, appLabel: "CoPilot" } })
		expect(flat.find(".rb-cat-path").classes()).not.toContain("rb-cat-extra")
		const searched = mount(CatalogRow, { props: { row: entryRow(e, true), showApp: true, appLabel: "CoPilot", filtering: true, tokens: ["x"] } })
		expect(searched.find(".rb-cat-path").classes()).not.toContain("rb-cat-extra")
		expect(searched.find(".rb-cat-row").classes()).toContain("searching")
	})

	it("what is shown only with the row chosen or focused is hidden by one rule, which a search lifts for the identifier", () => {
		const style = readFileSync(join(__dirname, "..", "CatalogRow.vue"), "utf8")
		expect(style).toMatch(/\.rb-cat-row:not\(\.selected\):not\(:focus\):not\(:focus-within\) \.rb-cat-extra,\s*\.rb-cat-row\.page \.rb-cat-extra \{\s*display: none;/)
		expect(style).toMatch(/\.rb-cat-row\.searching \.rb-cat-ident\.rb-cat-extra \{\s*display: block;/)
	})
})

describe("catalogRow: the star and \"+\" keep out of the line's way (boards A2, A7)", () => {
	const style = readFileSync(join(__dirname, "..", "CatalogRow.vue"), "utf8")

	it("in the catalogue the star has the room before the tile, so the tag ends beside \"+\"", () => {
		expect(style).toMatch(/\.rb-cat-row:not\(\.page\) \.rb-cat-star \{\s*position: absolute;/)
	})

	it("on the Apps page both take their room only with the pointer or the keyboard on the row; a starred one stays", () => {
		const at = style.indexOf(".rb-cat-row.page:not(:hover):not(:focus-visible):not(:has(:focus-visible)) .rb-cat-btn:not(.on)")
		expect(at).toBeGreaterThan(0)
		// hidden by size and opacity, never `display: none`: the keyboard still reaches them; a touch screen always shows them
		expect(style.slice(at, style.indexOf("}", at))).not.toContain("display")
		expect(style.slice(style.lastIndexOf("@media", at), at)).toContain("(hover: hover)")
	})
})

describe("catalogRow: an app's row and a pinned group's heading (board A2)", () => {
	it("folded: name, count and state; open: the status in full (what the app holds is on its Apps page)", async () => {
		const velo = appOf("velociraptor")
		const w = mount(CatalogRow, { props: { row: appRow(velo, false) } })
		expect(w.find(".rb-cat-app-name").text()).toBe("Velociraptor")
		expect(w.find(".rb-cat-app-count").text()).toBe(velo.entries.length.toLocaleString())
		expect(w.find("[data-test=cat-app-state]").text()).toBe("Needs setup")
		expect(w.find("[data-test=cat-app-state]").attributes("title")).toBe(velo.statusText)
		expect(w.find(".rb-cat-app-more").exists()).toBe(false)
		await w.setProps({ row: appRow(velo, true) })
		expect(w.find(".rb-cat-app-status-text").text()).toBe(velo.statusText)
		expect(w.find(".rb-cat-app-breakdown").exists()).toBe(false)
		await w.find(".rb-cat-app-toggle").trigger("click")
		expect(w.emitted("toggle-app")?.[0]).toEqual(["velociraptor"])
	})

	it("a folded app that offers Retry still shows it, with why", async () => {
		const failed: CatalogApp = { ...appOf("copilot_actions"), status: "error", statusText: "Couldn't load: down", retry: "actions", entries: [] }
		const w = mount(CatalogRow, { props: { row: appRow(failed, false) } })
		expect(w.find("[data-test=cat-app-state]").text()).toBe("Needs setup")
		expect(w.find(".rb-cat-app-status-text").text()).toBe("Couldn't load: down")
		await w.find(".rb-cat-retry").trigger("click")
		expect(w.emitted("retry")?.[0]).toEqual(["actions"])
	})

	it("a ready app says Ready once: no status line repeating the tag", () => {
		const ready: CatalogApp = { ...appOf("copilot_actions"), status: "ready", statusText: "Ready", notes: [], retry: null }
		const w = mount(CatalogRow, { props: { row: appRow(ready, true) } })
		expect(w.find("[data-test=cat-app-state]").text()).toBe("Ready")
		expect(w.find(".rb-cat-app-status").exists()).toBe(false)
	})

	it("a pinned group's heading folds: its count in a badge, its state said, a press asks the list to toggle it", async () => {
		const row: BrowserRow = { kind: "pin", key: "pin:fav", label: "Favourites", icon: "carbon:star-filled", count: 4 }
		const w = mount(CatalogRow, { props: { row, pinOpen: false } })
		const toggle = w.find(".rb-cat-pin-toggle")
		expect(w.find(".rb-cat-pin-name").text()).toBe("Favourites")
		expect(w.find(".rbc-cnt").text()).toBe("4")
		expect(toggle.attributes("aria-expanded")).toBe("false")
		expect(toggle.attributes("aria-label")).toBe("Favourites: 4, expand")
		await toggle.trigger("click")
		expect(w.emitted("toggle-pin")?.[0]).toEqual(["pin:fav"])
		await w.setProps({ pinOpen: true })
		expect(toggle.attributes("aria-expanded")).toBe("true")
	})
})
