/**
 * SB-26D: "Read a Shuffle file" in Apps & Actions. It is one entry of the Shuffle app in a Files group of its own (after
 * the datastore), with carbon:download, a read badge, an untrusted output and no egress, its file id preset empty;
 * never an "Other" block; refused for a shared organization (usable or not) with the datastore's wording, and for an
 * unavailable Shuffle with its reason; and the Shuffle app stays hidden when the registry offers no Shuffle block.
 */
import type { CatalogModel } from "../catalog"
import { describe, expect, it } from "vitest"
import { buildCatalog, entryBadges, searchCatalog } from "../catalog"
import { fixtureSources, loaded, nodeTypesData } from "./fixtures/catalogSources"
import { CUSTOMER, nodeTypesWithShuffle, SHARED, SHARED_ALLOWED, sharedStatus, shuffleData, shuffleState, statusAnswer } from "./fixtures/shuffle"
import { datastoreDefs } from "./fixtures/shuffleDatastore"
import { fileReadDef } from "./fixtures/shuffleFiles"

const SHARED_ORG_TEXT = "This customer's Shuffle organization is shared with other customers, so CoPilot won't use it for this customer"

function sources(state: Parameters<typeof shuffleState>[0] = {}, opts: { shuffle?: boolean; file?: boolean; datastore?: boolean } = {}) {
	const nt = opts.shuffle === false ? nodeTypesData() : nodeTypesWithShuffle()
	nt.node_types = [...nt.node_types, ...(opts.datastore === false ? [] : datastoreDefs()), ...(opts.file === false ? [] : [fileReadDef()])]
	return fixtureSources({ nodeTypes: loaded(nt), shuffle: shuffleState(state) })
}

function fileEntries(model: CatalogModel) {
	return model.entries.filter(e => e.nodeType === "shuffle_file_read")
}

describe("the Read a Shuffle file entry (SB-26D)", () => {
	it("is one entry of the Shuffle app, in its own Files group after the datastore", () => {
		const model = buildCatalog(sources())
		const entries = fileEntries(model)
		expect(entries).toHaveLength(1)
		const [e] = entries
		expect(e.appId).toBe("shuffle")
		expect(e.groupPath).toEqual(["Files"])
		expect(e.key).toBe("node:shuffle_file_read")
		expect(e.meta.kind).toBe("block")
		const app = model.apps.find(a => a.id === "shuffle")
		const labels = app?.breakdown.map(b => b.label) ?? []
		expect(labels.indexOf("Files")).toBe(labels.indexOf("Datastore") + 1)
		expect(model.apps.some(a => a.id === "other" && a.entries.some(x => x.nodeType === "shuffle_file_read"))).toBe(false)
	})

	it("reads Read-only, with an untrusted output, no egress and carbon:download; its file id preset empty", () => {
		const [e] = fileEntries(buildCatalog(sources()))
		expect(e.risk).toBe("read")
		expect(e.untrusted).toBe(true)
		expect(e.egress).toBeNull()
		expect(e.icon).toBe("carbon:download")
		expect(entryBadges(e)[0].word).toBe("Read-only")
		expect(e.preset.bindings).toEqual({ file_id: "" })
	})

	it("is found by file, report and export", () => {
		const model = buildCatalog(sources())
		for (const q of ["file", "report", "export"]) {
			expect([q, searchCatalog(model.entries, q).some(h => h.entry.nodeType === "shuffle_file_read")]).toEqual([q, true])
		}
	})

	it("is refused for a shared organization, usable or not, with the datastore's wording", () => {
		for (const [usable, text] of [
			[false, SHARED],
			[true, SHARED_ORG_TEXT]
		] as const) {
			const model = buildCatalog(sources({ data: shuffleData(CUSTOMER, { status: sharedStatus(usable, usable ? SHARED_ALLOWED : SHARED) }) }))
			const [e] = fileEntries(model)
			expect([usable, e.available, e.unavailableReason]).toEqual([usable, false, text])
		}
	})

	it("is refused for an unavailable Shuffle with its reason; available while nothing says otherwise", () => {
		const model = buildCatalog(sources({ data: shuffleData(CUSTOMER, { status: { ...statusAnswer(), available: false, reason: "No Shuffle for this customer" } }) }))
		expect(fileEntries(model)[0].unavailableReason).toBe("No Shuffle for this customer")
		expect(fileEntries(buildCatalog(sources({ customer: null, data: null })))[0].available).toBe(true)
	})

	it("keeps the Shuffle app listed when the registry offers only this block; no Shuffle block hides it", () => {
		const only = buildCatalog(sources({}, { shuffle: false, datastore: false }))
		expect(only.apps.some(a => a.id === "shuffle")).toBe(true)
		expect(fileEntries(only)).toHaveLength(1)
		const none = buildCatalog(sources({}, { shuffle: false, datastore: false, file: false }))
		expect(none.apps.some(a => a.id === "shuffle")).toBe(false)
	})
})
