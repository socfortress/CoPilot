/**
 * SH11 (d): an unresolved "any tool" row in the Apps list shows only its status line and its risk; what it no longer
 * shows there (needs or uses a saved credential, untrusted output, sends data to ...) must still be in the action's
 * documentation, each fact written out as a badge, as text.
 */
import type { CatalogModel } from "../catalog"
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import ActionDoc from "../ActionDoc.vue"
import { buildCatalog, entryBadges, rowBadges } from "../catalog"
import { categorySources, CUSTOMER } from "./fixtures/shuffle"

vi.mock("../clipboard", () => ({ writeClipboard: async () => true }))
vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({
		name: "Icon",
		props: { name: String, size: Number },
		setup: props => () => h("i", { class: "icon-stub", "data-icon": props.name })
	})
}))

function render(key: string, m: CatalogModel) {
	const entry = m.byKey.get(key)
	if (!entry) throw new Error(`no entry ${key}`)
	const app = m.apps.find(a => a.id === entry.appId)
	if (!app) throw new Error(`no app ${entry.appId}`)
	return { entry, w: mount(ActionDoc, { props: { entry, app } }) }
}

function docWords(w: ReturnType<typeof mount>): string[] {
	return w.findAll(".rb-doc-badges .rb-doc-badge").map(b => b.text())
}

describe("actionDoc: an unresolved any-tool action keeps every fact the row leaves out (SH11)", () => {
	const UNRESOLVED = [
		`shuffle-any:${CUSTOMER}:edr:unisolate host`,
		`shuffle-any:${CUSTOMER}:network:block ip`,
		`shuffle-any:${CUSTOMER}:iam:disable user`,
		`shuffle-any:${CUSTOMER}:intel:get ioc`
	]

	it.each(UNRESOLVED)("%s: the documentation lists every badge, the row only its risk", key => {
		const m = buildCatalog(categorySources())
		const { entry, w } = render(key, m)
		const words = docWords(w)
		// every badge of the entry (the documentation adds its own, the OS, after them)
		expect(words.slice(0, entryBadges(entry).length)).toEqual(entryBadges(entry).map(b => b.word))
		const left = entryBadges(entry).filter(b => !rowBadges(entry).some(r => r.key === b.key))
		for (const b of left) expect(words).toContain(b.word)
		expect(words).toContain("Untrusted output")
		expect(words.some(x => x.startsWith("Sends data to "))).toBe(true)
	})

	it("the credential fact of an unresolved action is in its documentation", () => {
		const m = buildCatalog(categorySources())
		const { entry, w } = render(`shuffle-any:${CUSTOMER}:edr:unisolate host`, m)
		expect(entryBadges(entry).map(b => b.key)).toContain("credential")
		expect(rowBadges(entry).map(b => b.key)).not.toContain("credential")
		expect(docWords(w)).toContain("Uses a saved credential")
		expect(docWords(w)).toContain("Sends data to this customer's EDR tool via Shuffle")
	})
})
