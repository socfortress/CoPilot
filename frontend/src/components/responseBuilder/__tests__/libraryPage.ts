// Helpers for the specs that mount the library page (LibraryPanel.vue): the page shows one navigation entry at a
// time, so a spec opens the entry that lists what it checks.
import type { VueWrapper } from "@vue/test-utils"
import { defineComponent, h } from "vue"

/** The navigation's entry keys (libraryNav.ts); a scenario's is `scenario:<key>`. */
export const ENTRY = { alert: "alert", saved: "saved", runs: "runs", usecases: "usecases", other: "scenario:other" } as const

/** Opens a navigation entry by its key, as a click on it does. */
export async function openEntry(w: VueWrapper, key: string): Promise<void> {
	const entry = w.find(`[data-test="lib-nav"][data-key="${key}"]`)
	if (!entry.exists()) throw new Error(`no library entry ${key}`)
	await entry.trigger("click")
}

/** The navigation as shown: each entry's label, count and whether it is the open one. */
export function navEntries(w: VueWrapper): { key: string; label: string; count: string; current: boolean; tag: string }[] {
	return w.findAll('[data-test="lib-nav"]').map(b => ({
		key: b.attributes("data-key") ?? "",
		label: b.find(".rb-lib-nav-name").text(),
		count: b.find('[data-test="lib-nav-count"]').exists() ? b.find('[data-test="lib-nav-count"]').text() : "",
		current: b.attributes("aria-current") === "true",
		tag: b.element.tagName
	}))
}

/** The heads of the sections the main column lists ("Windows · 16"). */
export function sectionHeads(w: VueWrapper): string[] {
	return w.findAll('[data-test="lib-section"]').map(s => s.text())
}

/** The preview's flow (it reads the API) stubbed to what the page hands it: the row's tags and the notes behind them. */
export const PreviewStub = defineComponent({
	name: "LibraryPreview",
	props: { id: String, name: String },
	setup: (p, { slots }) => () => h("div", { "class": "preview-stub", "data-id": p.id }, [slots.tags?.(), slots.notes?.()])
})

/** Opens the preview of the row with this id (the first row by default), as a click on its Preview button does. */
export async function openPreview(w: VueWrapper, id?: string): Promise<void> {
	const button = w.find(id ? `[data-test="lib-preview"][data-row="${id}"]` : '[data-test="lib-preview"]')
	if (!button.exists()) throw new Error(`no row to preview: ${id ?? "first"}`)
	if (button.attributes("aria-expanded") !== "true") await button.trigger("click")
}
