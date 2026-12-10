/**
 * SB-5D: the documentation of the three Shuffle datastore blocks. Their risk is the datastore's (never the endpoint's
 * or CoPilot's), the key and category refuse fetched data, the output rows are the backend's datapaths (the read's
 * list with its item fields), and a "Using the Shuffle datastore" section says how they behave (no app run, for-each,
 * copilot categories only, an untrusted read) with three recipes, every line whole.
 */
import type { CatalogEntry, CatalogModel } from "../catalog"
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import { ENTITY_TYPES } from "@/views/responseBuilder/useBuilder"
import { buildActionDoc, DATASTORE_UNTRUSTED_TEXT, REFUSES_UNTRUSTED_DATASTORE, refusesUntrustedInput } from "../actionDoc"
import ActionDoc from "../ActionDoc.vue"
import { buildCatalog } from "../catalog"
import { DATASTORE_DOC_POINTS, DATASTORE_RECIPES, DATASTORE_UNTRUSTED_ID } from "../shuffleDatastore"
import { fixtureSources, loaded } from "./fixtures/catalogSources"
import { nodeTypesWithShuffle, shuffleState } from "./fixtures/shuffle"
import { datastoreDefs } from "./fixtures/shuffleDatastore"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: p => () => h("i", { class: "icon-stub", "data-icon": p.name }) })
}))

function model(): CatalogModel {
	const nt = nodeTypesWithShuffle()
	nt.node_types = [...nt.node_types, ...datastoreDefs()]
	return buildCatalog(fixtureSources({ nodeTypes: loaded(nt), shuffle: shuffleState() }))
}

function entry(m: CatalogModel, type: string): CatalogEntry {
	const e = m.entries.find(x => x.nodeType === type)
	if (!e) throw new Error(`no ${type}`)
	return e
}

function doc(type: string) {
	const m = model()
	const e = entry(m, type)
	return buildActionDoc(e, m.apps.find(a => a.id === e.appId) ?? null)
}

describe("the datastore blocks' documentation (SB-5D)", () => {
	it("says the datastore's risk, never the endpoint's or CoPilot's", () => {
		const read = doc("shuffle_datastore_read").risk
		const write = doc("shuffle_datastore_write").risk
		const del = doc("shuffle_datastore_delete").risk
		expect([read.word, write.word, del.word]).toEqual(["Read-only", "Writes via Shuffle", "Needs approval"])
		expect(read.sentence).toBe("Reads this customer's Shuffle datastore; changes nothing.")
		expect(write.sentence).toContain("Stores a value in this customer's Shuffle datastore as you")
		expect(write.sentence).toContain("limit of 25 writes")
		expect(del.sentence).toContain("Deletes one key from this customer's Shuffle datastore. It runs only after approval.")
		expect(del.sentence).toContain("approval is refused if it changed since")
		for (const r of [read, write, del]) {
			expect(r.sentence).not.toContain("endpoint")
			expect(r.sentence).not.toContain("to CoPilot")
		}
	})

	it("refuses fetched data in the key and category", () => {
		expect(REFUSES_UNTRUSTED_DATASTORE.shuffle_datastore_write).toEqual(["key", "category"])
		expect(refusesUntrustedInput("shuffle_datastore_read", "key")).toBe(true)
		expect(refusesUntrustedInput("shuffle_datastore_write", "value")).toBe(false)
		expect(refusesUntrustedInput("velociraptor_command", "command")).toBe(true)
		expect(DATASTORE_UNTRUSTED_TEXT).toBe(DATASTORE_UNTRUSTED_ID)
		for (const type of ["shuffle_datastore_read", "shuffle_datastore_write", "shuffle_datastore_delete"]) {
			const d = doc(type)
			expect(d.inputs.filter(i => i.refusesUntrusted).map(i => i.name).sort(), type).toEqual(["category", "key"])
			expect(d.safety.refusing.sort()).toEqual(["Category", "Key"])
		}
		expect(doc("shuffle_datastore_read").safety.text).toContain("Shuffle datastore holds")
		expect(doc("shuffle_datastore_read").safety.word).toBe("Untrusted output")
	})

	it("lists the backend's datapaths, the read's list with its item fields", () => {
		const keys = (type: string) => doc(type).outputs.rows.map(r => r.key)
		expect(keys("shuffle_datastore_read")).toEqual([
			"found",
			"category",
			"key",
			"value",
			"value_json",
			"value_truncated",
			"edited",
			"value_bytes",
			"value_redacted",
			"value_redacted_reason",
			"items",
			"items.<n>.key",
			"items.<n>.value",
			"items.<n>.category",
			"items.<n>.edited",
			"items.<n>.value_truncated",
			"items.<n>.value_bytes",
			"items.<n>.value_redacted",
			"items.<n>.value_redacted_reason",
			"count",
			"total",
			"more"
		])
		expect(keys("shuffle_datastore_write")).toEqual(["key", "category", "value_bytes", "replaced"])
		expect(keys("shuffle_datastore_delete")).toEqual(["key", "category", "deleted", "simulated"])
	})

	it("says how the blocks behave, with three recipes", () => {
		const ds = doc("shuffle_datastore_write").datastore
		if (!ds) throw new Error("no datastore section")
		const all = ds.points.join(" ")
		expect(all).toContain("Uses no Shuffle app run")
		expect(all).toContain("Read and Write work inside a for-each")
		expect(all).toContain("Delete needs approval, so it never runs in one")
		expect(all).toContain("only to the copilot category or one starting with copilot_")
		expect(all).toContain("its output is untrusted")
		expect(all).toContain(DATASTORE_UNTRUSTED_ID)
		expect(ds.recipes.map(r => r.title)).toEqual(["Skip indicators already handled", "Allowlist known-good indicators", "Already isolated"])
		expect(doc("velociraptor_command").datastore).toBeNull()
	})

	it("states the for-each rule as the engine applies it (the current item only from a list that isn't fetched data)", () => {
		const all = DATASTORE_DOC_POINTS.join(" ")
		expect(all).toContain("The key may read the current item only when the list itself isn't fetched data")
		expect(all).not.toContain("never the key")
		// SB-9: a loop whose block reads no item is refused, so no point says each item writes the same key
		expect(all).not.toContain("each item writes that same key")
		expect(all).toContain("must read the current item")
		// a write binding only its value still overwrites one key with every item
		expect(all).toContain("every item then overwrites the same key")
	})

	it("every recipe can be built: a run input it names is one of the alert's entity types, and nothing needs an alert id or a date", () => {
		const keys = new Set(ENTITY_TYPES.map(e => e.key))
		const labels = new Set(ENTITY_TYPES.map(e => e.label.toLowerCase()))
		for (const r of DATASTORE_RECIPES) {
			for (const step of r.steps) {
				expect(step, step).not.toMatch(/alert's id|today|date/i)
				if (!/run input/.test(step)) continue
				// "bound to the hash entity (a run input; the IP or domain entity works the same way)"
				const named = [...step.matchAll(/(?:the|or) (\w+) entity/gi)].map(m => m[1].toLowerCase())
				expect(named.length, step).toBeGreaterThan(0)
				for (const n of named) expect(keys.has(n) || labels.has(n), `${n} in: ${step}`).toBe(true)
			}
		}
	})
})

describe("actionDoc for a datastore block (SB-5D)", () => {
	it("renders 'Using the Shuffle datastore' with every point and recipe whole", () => {
		const m = model()
		const e = entry(m, "shuffle_datastore_delete")
		const w = mount(ActionDoc, { props: { entry: e, app: m.apps.find(a => a.id === e.appId) ?? null } })
		const section = w.find("[data-test='doc-datastore']")
		expect(section.find("h3").text()).toBe("Using the Shuffle datastore")
		const items = section.findAll(".rb-doc-ds-points li").map(li => li.text())
		expect(items).toEqual([...DATASTORE_DOC_POINTS])
		expect(section.findAll("h4").map(x => x.text())).toEqual(DATASTORE_RECIPES.map(r => r.title))
		const steps = section.findAll(".rb-doc-ds-recipe ol li").map(li => li.text())
		expect(steps).toEqual(DATASTORE_RECIPES.flatMap(r => r.steps))
	})
})
