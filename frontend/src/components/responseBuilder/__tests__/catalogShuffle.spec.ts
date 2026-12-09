/**
 * SH2: the customer's Shuffle in the Apps & Actions model. Each action is an entry placing the block type of its
 * risk, with its badge and its egress via Shuffle; the workflows are entries of their own; the Shuffle app is
 * shown only when the registry offers Shuffle blocks, and its state reads clearly (no customer, not asked yet,
 * unavailable with the server's reason, failed). Search finds the actions, placement presets them.
 */
import type { CatalogEntry, CatalogModel } from "../catalog"
import type { BuilderNode } from "../useBlockPlacement"
import type { PlaybookNodeType } from "@/types/playbooks.d"
import { describe, expect, it, vi } from "vitest"
import { ref } from "vue"
import { buildActionDoc } from "../actionDoc"
import { appCountKnown, appOpen, autoNameSlug, browserRows, buildCatalog, entryBadges, NO_SHUFFLE_CUSTOMER, searchCatalog, SHUFFLE_APP } from "../catalog"
import { useBlockPlacement } from "../useBlockPlacement"
import { fixtureSources, loaded } from "./fixtures/catalogSources"
import {
	CHANGE_KEY,
	CUSTOMER,
	nodeTypesWithShuffle,
	READ_KEY,
	shuffleData,
	shuffleDefs,
	shuffleSources,
	shuffleState,
	statusAnswer,
	WF_CHANGE_KEY,
	WF_READ_KEY,
	WRITE_KEY
} from "./fixtures/shuffle"

function entryOf(model: CatalogModel, key: string): CatalogEntry {
	const e = model.byKey.get(key)
	if (!e) throw new Error(`no entry ${key}`)
	return e
}

function shuffleApp(model: CatalogModel) {
	const app = model.apps.find(a => a.id === "shuffle")
	if (!app) throw new Error("no Shuffle app")
	return app
}

describe("the Shuffle app's entries", () => {
	it("lists every action and workflow under one Shuffle app, workflows first", () => {
		const model = buildCatalog(shuffleSources())
		const app = shuffleApp(model)
		expect(app.label).toBe(SHUFFLE_APP.label)
		expect(app.status).toBe("ready")
		expect(app.statusText).toBe("Ready")
		expect(app.notes).toContain(`Customer: ${CUSTOMER}`)
		expect(app.entries.map(e => e.displayName)).toEqual(["Block on firewall", "Enrich IP", "Create case", "Delete case", "Get case", "List agents"])
		expect(app.breakdown.map(b => [b.label, b.count])).toEqual([
			["Workflows", 2],
			["TheHive 5", 3],
			["Wazuh", 1]
		])
		// no plain "node:shuffle_*" rows
		expect(model.entries.some(e => e.key.startsWith("node:shuffle"))).toBe(false)
	})

	it("places each action as the block type of its risk, with its badge word", () => {
		const model = buildCatalog(shuffleSources())
		const read = entryOf(model, READ_KEY)
		const write = entryOf(model, WRITE_KEY)
		const change = entryOf(model, CHANGE_KEY)
		expect([read.nodeType, write.nodeType, change.nodeType]).toEqual(["shuffle_action_read", "shuffle_action_write", "shuffle_action_change"])
		expect([read.risk, write.risk, change.risk]).toEqual(["read", "write", "change"])
		expect(entryBadges(read)[0].word).toBe("Read")
		expect(entryBadges(write)[0].word).toBe("Writes")
		expect(entryBadges(change)[0].word).toBe("Changes (needs approval)")
		expect(entryBadges(change)[0].tone).toBe("error")
	})

	it("says the data goes to the app via Shuffle, and that the output is untrusted", () => {
		const model = buildCatalog(shuffleSources())
		const read = entryOf(model, READ_KEY)
		const words = entryBadges(read).map(b => b.word)
		expect(words).toContain("Sends data to TheHive 5 via Shuffle")
		expect(words).toContain("Untrusted output")
		expect(words).toContain("Uses a saved credential")
		expect(read.untrusted).toBe(true)
		expect(read.taint).toBe("untrusted")
		expect(read.description).toBe("Reads one case by its id, with its tasks and observables.")
	})

	it("warns when an app needs a credential and the org has none", () => {
		const data = shuffleData()
		const app = data.catalogue?.apps[0]
		if (!app) throw new Error("no app")
		app.credentials = []
		const model = buildCatalog(shuffleSources({ data }))
		expect(entryBadges(entryOf(model, READ_KEY)).map(b => b.word)).toContain("Needs a saved credential")
	})

	it("fails closed: an action with no risk is a change; a write type missing falls back to change", () => {
		const data = shuffleData()
		const thehive = data.catalogue?.apps[0]
		if (!thehive?.actions) throw new Error("no actions")
		thehive.actions[0].risk = null
		thehive.actions[0].hints = null
		expect(entryOf(buildCatalog(shuffleSources({ data })), READ_KEY).nodeType).toBe("shuffle_action_change")

		const noWrite = buildCatalog(shuffleSources({}, { only: ["shuffle_action_read", "shuffle_action_change", "shuffle_workflow_change"] }))
		const write = entryOf(noWrite, WRITE_KEY)
		expect(write.nodeType).toBe("shuffle_action_change")
		expect(entryBadges(write)[0].word).toBe("Changes (needs approval)")
	})

	it("lists an action as nothing when no type can hold it", () => {
		const model = buildCatalog(shuffleSources({}, { only: ["shuffle_action_read"] }))
		expect(model.byKey.has(READ_KEY)).toBe(true)
		expect(model.byKey.has(WRITE_KEY)).toBe(false)
		expect(model.byKey.has(WF_READ_KEY)).toBe(false)
	})

	it("gives a workflow its steps, apps and triggers, and its own block", () => {
		const model = buildCatalog(shuffleSources())
		const wf = entryOf(model, WF_READ_KEY)
		expect(wf.nodeType).toBe("shuffle_workflow_read")
		expect(wf.meta.kind).toBe("shuffle_workflow")
		expect(wf.meta.shuffle?.steps).toBe(3)
		expect(wf.meta.shuffle?.apps).toEqual(["OpenCTI", "TheHive 5"])
		expect(entryBadges(wf).map(b => b.word)).toContain("3 steps")
		expect(wf.preset.bindings.workflow_id).toBe("wf-1")
		// named after its workflow, so two workflow blocks say which each runs
		expect(autoNameSlug(wf)).toBe("workflow_enrich_ip")
		expect(autoNameSlug(entryOf(model, WF_CHANGE_KEY))).toBe("workflow_block_on_firewall")
		expect(autoNameSlug(entryOf(model, WRITE_KEY))).toBe("create_case")
	})

	it("places workflows as SH1's per-risk workflow types, preferring the type the server names", () => {
		const data = shuffleData()
		const wf = data.workflows?.workflows[0]
		if (!wf) throw new Error("no workflow")
		wf.block_type = "shuffle_workflow_write"
		const model = buildCatalog(shuffleSources({ data }))
		expect(entryOf(model, WF_READ_KEY).nodeType).toBe("shuffle_workflow_write")
		expect(entryBadges(entryOf(model, WF_READ_KEY))[0].word).toBe("Writes")
		expect(entryOf(model, WF_CHANGE_KEY).nodeType).toBe("shuffle_workflow_change")
	})

	it("places every workflow as the generic workflow block on a backend that doesn't split them", () => {
		const model = buildCatalog(shuffleSources({}, { generic: true }))
		expect(entryOf(model, WF_READ_KEY).nodeType).toBe("shuffle_workflow")
		expect(entryOf(model, WF_READ_KEY).risk).toBe("read")
		expect(entryOf(model, WF_CHANGE_KEY).risk).toBe("change")
	})

	it("says a workflow naming no app sends its data to Shuffle itself", () => {
		const data = shuffleData()
		const wf = data.workflows?.workflows[1]
		if (!wf) throw new Error("no workflow")
		wf.apps = []
		const words = entryBadges(entryOf(buildCatalog(shuffleSources({ data })), WF_CHANGE_KEY)).map(b => b.word)
		expect(words).toContain("Sends data to: Shuffle")
		expect(words.some(w => w.includes("via Shuffle"))).toBe(false)
	})

	it("says what the catalogue left out of an app", () => {
		const data = shuffleData()
		const thehive = data.catalogue?.apps[0]
		const wazuh = data.catalogue?.apps[1]
		if (!thehive || !wazuh) throw new Error("no apps")
		thehive.excluded_actions = 4
		wazuh.actions = []
		wazuh.actions_error = true
		const app = shuffleApp(buildCatalog(shuffleSources({ data })))
		expect(app.notes).toContain("TheHive 5: 4 actions not offered (they run code or need a secret input)")
		expect(app.notes).toContain("Wazuh: its actions couldn't be read just now")
	})

	it("documents a Shuffle action's risk and its arguments", () => {
		const model = buildCatalog(shuffleSources())
		const write = entryOf(model, WRITE_KEY)
		const doc = buildActionDoc(write, shuffleApp(model))
		expect(doc.identifierLabel).toBe("Shuffle action")
		expect(doc.risk.sentence).toBe("Writes to TheHive 5 through Shuffle; runs as you.")
		expect(doc.params?.rows.map(r => r.label)).toEqual(["title", "severity", "tlp", "flag", "ratio", "tags", "custom"])
		expect(doc.facts.find(f => f.label === "Shuffle app")?.value).toBe("TheHive 5 1.2.0")
		const change = buildActionDoc(entryOf(model, CHANGE_KEY), shuffleApp(model))
		expect(change.risk.sentence).toContain("Changes data in TheHive 5 through Shuffle. It runs only after approval.")
	})
})

describe("the Shuffle app's state", () => {
	it("isn't shown when the registry offers no Shuffle block, even if apps[] lists it", () => {
		const src = fixtureSources({ shuffle: shuffleState() })
		src.nodeTypes.data?.apps?.push({ ...SHUFFLE_APP })
		const model = buildCatalog(src)
		expect(model.apps.some(a => a.id === "shuffle")).toBe(false)
		expect(model.entries.some(e => e.appId === "shuffle")).toBe(false)
	})

	it("asks for a customer when none is known", () => {
		const model = buildCatalog(fixtureSources({ nodeTypes: loaded(nodeTypesWithShuffle()) }))
		const app = shuffleApp(model)
		expect(app.status).toBe("not_configured")
		expect(app.statusText).toBe(NO_SHUFFLE_CUSTOMER)
		expect(app.entries).toHaveLength(0)
		expect(shuffleApp(buildCatalog(shuffleSources({ customer: null }))).statusText).toBe(NO_SHUFFLE_CUSTOMER)
	})

	it("reads idle and stays closed until it is asked for", () => {
		const app = shuffleApp(buildCatalog(shuffleSources({ data: null, requested: false })))
		expect(app.status).toBe("idle")
		expect(app.statusText).toBe(`Open to load ${CUSTOMER}'s Shuffle apps`)
		expect(appOpen(app, 0, {}, false)).toBe(false)
		expect(appCountKnown(app)).toBe(false)
		// a search still shows its header, so it can be opened
		const rows = browserRows([app], [], {
			mode: "app",
			filtering: true,
			isOpen: () => false,
			favourites: [],
			recents: [],
			byKey: new Map()
		})
		expect(rows.map(r => r.kind)).toEqual(["app"])
	})

	it("shows the server's reason when Shuffle can't be used", () => {
		const data = shuffleData(CUSTOMER, { status: statusAnswer(false, "No Shuffle org is mapped to this customer"), catalogue: null, workflows: null })
		const app = shuffleApp(buildCatalog(shuffleSources({ data })))
		expect(app.status).toBe("not_configured")
		expect(app.statusText).toBe("Not available: No Shuffle org is mapped to this customer")
		expect(app.entries).toHaveLength(0)
		// often passing (unreachable, timed out, an org mapped since): it can always be asked again
		expect(app.retry).toBe("shuffle")
	})

	it("says when the customer listed isn't the one a launch sends", () => {
		const note = "Listing acme's Shuffle from the customer filter: a launch uses it only once acme is the run's customer in Run inputs"
		expect(shuffleApp(buildCatalog(shuffleSources({ note }))).notes[0]).toBe(note)
		expect(shuffleApp(buildCatalog(shuffleSources({ note, data: null, requested: false }))).notes).toEqual([note])
		expect(shuffleApp(buildCatalog(shuffleSources({ note: null }))).notes).not.toContain(note)
	})

	it("says loading, a failure with its Retry, and a partial answer", () => {
		expect(shuffleApp(buildCatalog(shuffleSources({ data: null, loading: true }))).status).toBe("loading")
		const failed = shuffleApp(buildCatalog(shuffleSources({ data: null, error: "Timed out after 60 s" })))
		expect(failed.status).toBe("error")
		expect(failed.statusText).toBe("Couldn't load: Timed out after 60 s")
		expect(failed.retry).toBe("shuffle")
		const partial = shuffleApp(buildCatalog(shuffleSources({ data: shuffleData(CUSTOMER, { workflows: null, workflowsError: "Shuffle answered 500" }) })))
		expect(partial.status).toBe("degraded")
		expect(partial.statusText).toBe("Degraded: the workflows couldn't be read: Shuffle answered 500")
		expect(partial.entries.some(e => e.key === READ_KEY)).toBe(true)
	})

	it("never lists another customer's answer", () => {
		const model = buildCatalog(shuffleSources({ customer: "other", data: shuffleData(CUSTOMER) }))
		expect(shuffleApp(model).entries).toHaveLength(0)
	})
})

describe("search and placement", () => {
	it("finds Shuffle actions by app name, title and argument", () => {
		const model = buildCatalog(shuffleSources())
		expect(searchCatalog(model.entries, "thehive case").map(h => h.entry.key)).toEqual(expect.arrayContaining([READ_KEY, WRITE_KEY, CHANGE_KEY]))
		expect(searchCatalog(model.entries, "thehive create case")[0].entry.key).toBe(WRITE_KEY)
		expect(searchCatalog(model.entries, "tlp").map(h => h.entry.key)).toContain(WRITE_KEY)
		expect(searchCatalog(model.entries, "enrich").map(h => h.entry.key)).toContain(WF_READ_KEY)
	})

	function placement(model: CatalogModel) {
		const defs = Object.fromEntries(nodeTypesWithShuffle().node_types.map(t => [t.type, t])) as Record<string, PlaybookNodeType>
		const nodes = ref<BuilderNode[]>([])
		let n = 0
		const p = useBlockPlacement({
			nodes,
			selectedId: ref<string | null>(null),
			defByType: () => defs,
			byKey: () => model.byKey,
			connect: () => {},
			toFlow: () => null,
			warn: vi.fn(),
			newId: () => `b${++n}`
		})
		return { nodes, p }
	}

	it("adds a read action as shuffle_action_read with its app, action, credential and defaults preset", () => {
		const model = buildCatalog(shuffleSources())
		const { nodes, p } = placement(model)
		p.addEntry(entryOf(model, READ_KEY))
		const node = nodes.value[0]
		expect(node.data.def.type).toBe("shuffle_action_read")
		expect(node.data.bindings.app_id).toBe("app-thehive")
		expect(node.data.bindings.action).toBe("get_case")
		expect(node.data.bindings.credential_id).toBe("cred-1")
		expect(node.data.bindings.arguments).toBe("")
	})

	it("adds a change action as shuffle_action_change with its typed defaults", () => {
		const model = buildCatalog(shuffleSources())
		const { nodes, p } = placement(model)
		p.addEntry(entryOf(model, WRITE_KEY))
		p.addEntry(entryOf(model, CHANGE_KEY))
		expect(nodes.value.map(n => n.data.def.type)).toEqual(["shuffle_action_write", "shuffle_action_change"])
		expect(JSON.parse(String(nodes.value[0].data.bindings.arguments))).toEqual({ severity: 2 })
		expect(nodes.value[0].data.params).toEqual({ severity: "2" })
	})

	it("adds a workflow as the workflow block with its id", () => {
		const model = buildCatalog(shuffleSources())
		const { nodes, p } = placement(model)
		p.addEntry(entryOf(model, WF_READ_KEY))
		expect(nodes.value[0].data.def.type).toBe("shuffle_workflow_read")
		expect(nodes.value[0].data.bindings.workflow_id).toBe("wf-1")
		expect(nodes.value[0].data.bindings.execution_argument).toBe("")
	})

	it("presets only the inputs the block type declares", () => {
		const defs = shuffleDefs()
		for (const d of defs) d.inputs = d.inputs.filter(i => i.name !== "credential_id")
		const nt = nodeTypesWithShuffle()
		nt.node_types = [...nt.node_types.filter(t => !t.type.startsWith("shuffle")), ...defs]
		const model = buildCatalog(fixtureSources({ nodeTypes: loaded(nt), shuffle: shuffleState() }))
		expect(Object.hasOwn(entryOf(model, READ_KEY).preset.bindings, "credential_id")).toBe(false)
	})
})
