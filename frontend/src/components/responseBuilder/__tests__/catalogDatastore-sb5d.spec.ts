/**
 * SB-5D: the three Shuffle datastore blocks in Apps & Actions. They are entries of the Shuffle app in a Datastore
 * group of their own (read, write, delete; after the workflows, before the apps' actions), with their icons and badges
 * (Read-only / Writes via Shuffle / Needs approval), found by "cache"; never part of the Shuffle action / workflow
 * builder; refused for a shared organization or an unavailable Shuffle, available while nothing says otherwise. The
 * blast radius counts a datastore write as a write via Shuffle and a delete as needing approval.
 */
import type { CatalogEntry, CatalogModel } from "../catalog"
import type { BlastNode } from "../workspace"
import { describe, expect, it } from "vitest"
import { buildCatalog, categoryApps, entryBadges, searchCatalog, shuffleEntries } from "../catalog"
import { optionSelectOptions } from "../labels"
import { blastChips } from "../workspace"
import { fixtureSources, loaded, nodeTypesData } from "./fixtures/catalogSources"
import { CUSTOMER, nodeTypesWithShuffle, SHARED, SHARED_ALLOWED, sharedStatus, shuffleData, shuffleDefs, shuffleState, statusAnswer } from "./fixtures/shuffle"
import { datastoreDefs, datastoreDeleteDef, datastoreReadDef, datastoreWriteDef } from "./fixtures/shuffleDatastore"

const SHARED_ORG_TEXT = "This customer's Shuffle organization is shared with other customers, so CoPilot won't use it for this customer"

function sources(state: Parameters<typeof shuffleState>[0] = {}, withShuffle = true) {
	const nt = withShuffle ? nodeTypesWithShuffle() : nodeTypesData()
	nt.node_types = [...nt.node_types, ...datastoreDefs()]
	return fixtureSources({ nodeTypes: loaded(nt), shuffle: shuffleState(state) })
}

function shuffleApp(model: CatalogModel) {
	const app = model.apps.find(a => a.id === "shuffle")
	if (!app) throw new Error("no Shuffle app")
	return app
}

function datastore(model: CatalogModel): CatalogEntry[] {
	return shuffleApp(model).entries.filter(e => e.groupPath[0] === "Datastore")
}

describe("the datastore entries (SB-5D)", () => {
	it("are the Shuffle app's Datastore group: read, write, delete, after the workflows and before the apps", () => {
		const model = buildCatalog(sources())
		const app = shuffleApp(model)
		const ds = datastore(model)
		expect(ds.map(e => e.nodeType)).toEqual(["shuffle_datastore_read", "shuffle_datastore_write", "shuffle_datastore_delete"])
		expect(ds.map(e => e.groupPath)).toEqual([["Datastore"], ["Datastore"], ["Datastore"]])
		expect(app.breakdown.map(b => b.label)).toEqual(["Workflows", "Datastore", "TheHive 5", "Wazuh"])
		expect(app.breakdown.find(b => b.label === "Datastore")?.count).toBe(3)
		expect(ds.map(e => e.icon)).toEqual(["carbon:search", "carbon:save", "carbon:trash-can"])
		expect(ds.every(e => e.appId === "shuffle")).toBe(true)
		// never a Shuffle action or workflow entry
		expect(ds.some(e => e.meta.shuffle)).toBe(false)
		expect(ds.every(e => e.meta.kind === "block")).toBe(true)
	})

	it("read reads Read-only, write Writes via Shuffle, delete a word starting Needs approval", () => {
		const ds = datastore(buildCatalog(sources()))
		const word = (e: CatalogEntry) => entryBadges(e)[0].word
		expect(word(ds[0])).toBe("Read-only")
		expect(word(ds[1])).toBe("Writes via Shuffle")
		expect(word(ds[2]).startsWith("Needs approval")).toBe(true)
		// a CoPilot write still reads Writes to CoPilot
		const comment = buildCatalog(sources()).entries.find(e => e.nodeType === "alert_comment")
		if (!comment) throw new Error("no comment entry")
		expect(entryBadges(comment)[0].word).toBe("Writes to CoPilot")
	})

	it("stay out of the action / workflow builder and the any-tool apps", () => {
		const defs = [...shuffleDefs(), ...datastoreDefs()]
		const state = shuffleState()
		expect(shuffleEntries(defs, state).some(e => e.nodeType.startsWith("shuffle_datastore"))).toBe(false)
		expect(categoryApps(defs, state).flatMap(a => a.entries).some(e => e.nodeType.startsWith("shuffle_datastore"))).toBe(false)
		expect(categoryApps(defs, state).map(a => a.id)).toEqual(categoryApps(shuffleDefs(), state).map(a => a.id))
		// never a plain block of another app
		const model = buildCatalog(sources())
		expect(model.entries.filter(e => e.nodeType.startsWith("shuffle_datastore")).every(e => e.appId === "shuffle")).toBe(true)
	})

	it("keep the Shuffle app listed when the registry offers only the datastore blocks", () => {
		const model = buildCatalog(sources({}, false))
		expect(datastore(model).map(e => e.nodeType)).toEqual(["shuffle_datastore_read", "shuffle_datastore_write", "shuffle_datastore_delete"])
	})

	it("are found by datastore, cache and key value", () => {
		const model = buildCatalog(sources())
		for (const q of ["cache", "datastore", "key value"]) {
			const hits = searchCatalog(model.entries, q).map(h => h.entry.nodeType)
			expect(hits, q).toContain("shuffle_datastore_read")
			expect(hits, q).toContain("shuffle_datastore_delete")
		}
	})

	it("are refused for a shared organization, usable or not, with SB-1's text", () => {
		for (const [usable, text] of [
			[false, SHARED],
			[true, SHARED_ORG_TEXT]
		] as const) {
			const model = buildCatalog(sources({ data: shuffleData(CUSTOMER, { status: sharedStatus(usable, usable ? SHARED_ALLOWED : SHARED) }) }))
			for (const e of datastore(model)) {
				expect(e.available).toBe(false)
				expect(e.unavailableReason).toBe(text)
			}
		}
	})

	it("are refused with the server's reason when Shuffle isn't available for the customer", () => {
		const model = buildCatalog(sources({ data: shuffleData(CUSTOMER, { status: statusAnswer(false, "No Shuffle organization is mapped to this customer") }) }))
		for (const e of datastore(model)) {
			expect(e.available).toBe(false)
			expect(e.unavailableReason).toBe("No Shuffle organization is mapped to this customer")
		}
	})

	it("stay available with no customer, while loading, or for another customer's answer", () => {
		const cases = [
			buildCatalog(sources({ customer: null, data: null })),
			buildCatalog(sources({ loading: true, data: null })),
			buildCatalog(sources({ customer: "other", data: shuffleData(CUSTOMER, { status: statusAnswer(false, "nope") }) }))
		]
		for (const model of cases) {
			expect(datastore(model)).toHaveLength(3)
			expect(datastore(model).every(e => e.available)).toBe(true)
		}
	})
})

describe("the blast radius of datastore blocks (SB-5D)", () => {
	function node(def: { type: string; risk?: string; egress?: string | null; egress_to?: string[] }, foreach = false): BlastNode {
		return { data: { def, bindings: {}, foreach: foreach ? { node: "list", path: "items" } : null } }
	}

	it("counts a write as a write via Shuffle, a for-each write by its times, a delete as needing approval", () => {
		const write = datastoreWriteDef()
		const chips = blastChips([node(write)])
		expect(chips.find(c => c.key === "write-shuffle")?.text).toBe("1 writes via Shuffle")
		expect(chips.some(c => c.key === "write")).toBe(false)
		const each = blastChips([node(write, true)], { listLength: () => 4 })
		expect(each.find(c => c.key === "write-times")?.text).toBe("Writes up to 4 times")
		const del = blastChips([node(datastoreDeleteDef())])
		expect(del.find(c => c.key === "change")?.text).toBe("1 needs approval")
		const read = blastChips([node(datastoreReadDef())])
		expect(read.some(c => c.key === "write-shuffle" || c.key === "write")).toBe(false)
	})
})

describe("the read's mode labels (SB-5D)", () => {
	it("read One key / Every key of the category, from the fallback when the backend sends no labels", () => {
		expect(optionSelectOptions(["key", "list"], null)).toEqual([
			{ label: "One key", value: "key" },
			{ label: "Every key of the category", value: "list" }
		])
	})
})
