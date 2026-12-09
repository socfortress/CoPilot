/**
 * SH10: the "any tool" apps in the Apps & Actions model. With Shuffle's action types registered, the Shuffle app is
 * followed by ten apps, "Any EDR" to "Any Other", each listing its category's labels as actions once the customer's
 * Shuffle has answered: what each resolves to now, its risk, the block type it places and the references it presets
 * (`category:EDR` + `label:Isolate host`, never a vendor's ids, no value, no credential). A label that resolves to
 * nothing still places (fail closed: a block that needs approval) and says so; Shuffle's choices unreadable is said.
 */
import type { BuilderNode } from "../useBlockPlacement"
import type { PlaybookNodeType } from "@/types/playbooks.d"
import { describe, expect, it } from "vitest"
import { ref } from "vue"
import { buildActionDoc } from "../actionDoc"
import {
	autoNameSlug,
	buildCatalog,
	cardRiskCounts,
	CATEGORIES_UNREAD,
	categoryAppState,
	categoryEntryFor,
	entryBadges,
	riskWordFor,
	searchCatalog
} from "../catalog"
import { unresolvedWording } from "../shuffleCategories"
import { useBlockPlacement } from "../useBlockPlacement"
import {
	catalogueAnswer,
	catalogueWithCategories,
	categorySources,
	CUSTOMER,
	ISOLATE_KEY,
	SEARCH_HOSTS_KEY,
	shuffleData,
	shuffleDefs,
	shuffleSources
} from "./fixtures/shuffle"

const ANY_TOOL_IDS = [
	"shuffle_any:edr",
	"shuffle_any:network",
	"shuffle_any:iam",
	"shuffle_any:communication",
	"shuffle_any:intel",
	"shuffle_any:siem",
	"shuffle_any:cases",
	"shuffle_any:assets",
	"shuffle_any:email",
	"shuffle_any:other"
]

function appOf(model: ReturnType<typeof buildCatalog>, id: string) {
	const a = model.apps.find(x => x.id === id)
	if (!a) throw new Error(`no app ${id}`)
	return a
}

function entry(model: ReturnType<typeof buildCatalog>, key: string) {
	const e = model.byKey.get(key)
	if (!e) throw new Error(`no entry ${key}`)
	return e
}

describe("catalog: the any-tool apps (SH10)", () => {
	it("lists the Shuffle app followed by the ten category apps, in the owner's order", () => {
		const model = buildCatalog(categorySources())
		const ids = model.apps.map(a => a.id)
		const at = ids.indexOf("shuffle")
		expect(ids.slice(at + 1, at + 11)).toEqual(ANY_TOOL_IDS) // rb-allow-slice: test
		expect(appOf(model, "shuffle_any:edr").label).toBe("Any EDR")
		expect(appOf(model, "shuffle_any:other").label).toBe("Any Other")
		expect(appOf(model, "shuffle_any:edr").description).toBe("Runs on the tool this customer's Shuffle chose for EDR: CrowdStrike")
		expect(appOf(model, "shuffle_any:network").description).toBe("Runs on the tool this customer's Shuffle chose for Network")
	})

	it("offers none without Shuffle's action types", () => {
		const sources = categorySources()
		const nt = sources.nodeTypes.data
		if (!nt) throw new Error("no node types")
		nt.node_types = nt.node_types.filter(d => !d.type.startsWith("shuffle_"))
		expect(buildCatalog(sources).apps.some(a => a.id.startsWith("shuffle_any:"))).toBe(false)
	})

	it("each app's status says whether this customer's Shuffle has a usable tool for it", () => {
		const model = buildCatalog(categorySources())
		expect(appOf(model, "shuffle_any:edr")).toMatchObject({ status: "ready", statusText: "Ready" })
		expect(appOf(model, "shuffle_any:edr").notes).toContain(`Customer: ${CUSTOMER}`)
		expect(appOf(model, "shuffle_any:network")).toMatchObject({ status: "not_configured", statusText: "No tool chosen in Shuffle for Network" })
		expect(appOf(model, "shuffle_any:iam")).toMatchObject({
			status: "not_configured",
			statusText: "Chosen app not activated: Okta isn't activated in this customer's Shuffle"
		})
		expect(appOf(model, "shuffle_any:intel")).toMatchObject({ status: "degraded", statusText: "Degraded: MISP's actions could not be read just now", retry: "shuffle" })
		// a category the answer doesn't list (the fixture lists five): said, never read as Shuffle failing
		expect(appOf(model, "shuffle_any:siem")).toMatchObject({ status: "unknown", statusText: "Status unknown: this customer's Shuffle doesn't list this category", retry: null })
		expect(appOf(model, "shuffle_any:siem").entries).toEqual([])
	})

	it("shuffle's choices unreadable: unknown, a Retry, the note, and no entries", () => {
		const model = buildCatalog(categorySources({ categories: [], categories_unavailable: true }))
		for (const id of ANY_TOOL_IDS) {
			const a = appOf(model, id)
			expect(a).toMatchObject({ status: "unknown", statusText: `Status unknown: ${CATEGORIES_UNREAD}`, retry: "shuffle" })
			expect(a.entries).toEqual([])
		}
	})

	it("an older backend (no categories): the apps with no entries, and the Shuffle app as before", () => {
		const model = buildCatalog(shuffleSources())
		for (const id of ANY_TOOL_IDS) expect(appOf(model, id).entries).toEqual([])
		expect(appOf(model, "shuffle").entries.length).toBe(6)
		expect(appOf(model, "shuffle").status).toBe("ready")
	})

	it("before the customer's Shuffle is read, the apps share the Shuffle app's state", () => {
		const idle = { data: null, loading: false, error: null, customer: CUSTOMER, requested: false }
		expect(categoryAppState(idle, "edr")).toMatchObject({ status: "idle", statusText: `Open to load ${CUSTOMER}'s Shuffle apps` })
		expect(categoryAppState({ ...idle, customer: null }, "edr").status).toBe("not_configured")
		expect(categoryAppState({ ...idle, loading: true, requested: true }, "edr").status).toBe("loading")
	})
})

describe("catalog: an any-tool action (SH10)", () => {
	it("is keyed per customer and label, named Any EDR · Isolate host, identified by its label reference", () => {
		const e = entry(buildCatalog(categorySources()), ISOLATE_KEY)
		expect(e.appId).toBe("shuffle_any:edr")
		expect(e.displayName).toBe("Any EDR · Isolate host")
		expect(e.identifier).toBe("label:Isolate host")
		expect(e.groupPath).toEqual(["Shuffle labels"])
		expect(e.meta.kind).toBe("shuffle_category")
		expect(e.meta.shuffleCategory).toMatchObject({
			key: "edr",
			state: "resolved",
			resolution: "Resolves now to CrowdStrike › contain_host",
			target: "CrowdStrike › contain_host"
		})
		// the resolution has a line of its own on the row: the description doesn't repeat it
		expect(e.description).toBe("")
	})

	it("presets exactly the two references, an empty credential and empty arguments: no value, no category_ref", () => {
		const e = entry(buildCatalog(categorySources()), ISOLATE_KEY)
		expect(e.preset.bindings).toEqual({ app_id: "category:EDR", action: "label:Isolate host", credential_id: "", arguments: "{}" })
		expect(e.preset.params).toEqual({})
		expect(e.params).toEqual([])
	})

	it("places the block type the server names, and its risk", () => {
		const model = buildCatalog(categorySources())
		expect(entry(model, ISOLATE_KEY)).toMatchObject({ nodeType: "shuffle_action_change", risk: "change" })
		expect(entry(model, SEARCH_HOSTS_KEY)).toMatchObject({ nodeType: "shuffle_action_read", risk: "read" })
		expect(entryBadges(entry(model, SEARCH_HOSTS_KEY))[0].word).toBe("Read")
		expect(entryBadges(entry(model, ISOLATE_KEY))[0].word).toBe("Changes (needs approval)")
		expect(entryBadges(entry(model, ISOLATE_KEY)).some(b => b.key === "unresolved")).toBe(false)
	})

	it("a label that resolves to nothing places a block that needs approval, and says so", () => {
		const model = buildCatalog(categorySources())
		const blockIp = entry(model, `shuffle-any:${CUSTOMER}:network:block ip`)
		expect(blockIp).toMatchObject({ nodeType: "shuffle_action_change", risk: "change", available: true })
		expect(blockIp.meta.shuffleCategory?.resolution).toBe("No tool chosen in Shuffle for Network")
		expect(blockIp.description).toBe("")
		expect(entryBadges(blockIp).find(b => b.key === "unresolved")).toMatchObject({ word: "Not set up for this customer", tone: "warning" })
		// its data still goes on through Shuffle to the customer's tool, whichever it turns out to be
		expect(blockIp.egress).toEqual({ what: "data", to: ["this customer's Network tool"], via: "Shuffle" })
		// an ambiguous label (an action of unknown risk) too, with its own badge
		const ambiguous = entry(model, `shuffle-any:${CUSTOMER}:edr:list alerts`)
		expect(ambiguous.nodeType).toBe("shuffle_action_change")
		expect(ambiguous.meta.shuffleCategory?.state).toBe("ambiguous")
		expect(entryBadges(ambiguous).find(b => b.key === "unresolved")?.word).toBe("Ambiguous for this customer")
		expect(entryBadges(entry(model, `shuffle-any:${CUSTOMER}:edr:unisolate host`)).find(b => b.key === "unresolved")?.word).toBe(
			"No matching action"
		)
		expect(entryBadges(entry(model, `shuffle-any:${CUSTOMER}:intel:get ioc`)).find(b => b.key === "unresolved")?.word).toBe("Actions not read")
		// a resolved label whose risk the server didn't state is placed as a change
		const noRisk = buildCatalog(
			categorySources({
				categories: [{ category: "EDR", key: "edr", app_id: "app-cs", app_name: "CrowdStrike", app_installed: true, labels: [{ label: "Isolate host", action: "contain_host" }] }]
			})
		)
		expect(entry(noRisk, ISOLATE_KEY).nodeType).toBe("shuffle_action_change")
	})

	it("a weaker block type the server names is never placed for a stronger risk", () => {
		const model = buildCatalog(
			categorySources({
				categories: [
					{
						category: "EDR",
						key: "edr",
						app_id: "app-cs",
						app_name: "CrowdStrike",
						app_installed: true,
						labels: [{ label: "Isolate host", action: "contain_host", risk: "change", block_type: "shuffle_action_read" }]
					}
				]
			})
		)
		expect(entry(model, ISOLATE_KEY).nodeType).toBe("shuffle_action_change")
	})

	it("groups the chosen app's own labels apart, and says another customer's tool may not carry them", () => {
		const e = entry(buildCatalog(categorySources()), `shuffle-any:${CUSTOMER}:edr:get process tree`)
		expect(e.groupPath).toEqual(["CrowdStrike's own labels"])
		expect(e.description).toContain("Only this tool carries this label")
	})

	it("an app name with a hidden character marks the entry", () => {
		const cats = catalogueWithCategories().categories ?? []
		cats[0] = { ...cats[0], app_name: "Crowd‮Strike" }
		expect(entry(buildCatalog(categorySources({ categories: cats })), ISOLATE_KEY).hiddenChars).toBe(true)
		expect(entry(buildCatalog(categorySources()), ISOLATE_KEY).hiddenChars).toBe(false)
	})

	it("carries the resolved app's saved credentials (never the vendor's id in a binding)", () => {
		const e = entry(buildCatalog(categorySources()), ISOLATE_KEY)
		expect(e.meta.shuffle).toMatchObject({ credentialRequired: true, credentials: [{ id: "cred-cs", label: "CS prod" }], appName: "CrowdStrike" })
		expect(JSON.stringify(e.preset)).not.toContain("app-cs")
		expect(JSON.stringify(e.preset)).not.toContain("cred-cs")
	})

	it("is never another customer's", () => {
		const other = shuffleSources({ customer: "globex", data: shuffleData("globex", { catalogue: catalogueWithCategories() }) })
		const model = buildCatalog(other)
		expect(model.byKey.has(ISOLATE_KEY)).toBe(false)
		expect(model.byKey.has("shuffle-any:globex:edr:isolate host")).toBe(true)
		expect(categoryEntryFor(model, CUSTOMER, "category:EDR", "label:Isolate host")).toBeNull()
	})

	it("categoryEntryFor finds the entry from the block's references, in any of their written forms", () => {
		const model = buildCatalog(categorySources())
		for (const [app, action] of [
			["category:EDR", "label:Isolate host"],
			["category:edr", "label:isolate_host"],
			["category:Eradication", "label:ISOLATE-HOST"]
		]) {
			expect(categoryEntryFor(model, CUSTOMER, app, action)?.key, `${app} ${action}`).toBe(ISOLATE_KEY)
		}
		expect(categoryEntryFor(model, CUSTOMER, "category:EDR", "label:Nope")).toBeNull()
		expect(categoryEntryFor(model, CUSTOMER, "category:bogus", "label:Isolate host")).toBeNull()
		expect(categoryEntryFor(model, null, "category:EDR", "label:Isolate host")).toBeNull()
	})

	it("words: Writes via Shuffle, the auto name after the label, and a search finds it", () => {
		const model = buildCatalog(categorySources())
		expect(riskWordFor("write", "shuffle_any:edr")).toBe("Writes via Shuffle")
		expect(autoNameSlug(entry(model, ISOLATE_KEY))).toBe("isolate_host")
		expect(searchCatalog(model.entries, "isolate").map(h => h.entry.key)).toContain(ISOLATE_KEY)
		expect(searchCatalog(model.entries, "crowdstrike").map(h => h.entry.key)).toContain(ISOLATE_KEY)
	})

	it("an app card counts unresolved actions as risk unknown", () => {
		const model = buildCatalog(categorySources())
		expect(cardRiskCounts(appOf(model, "shuffle_any:network").entries)).toEqual([{ risk: "unknown", count: 1 }])
		expect(cardRiskCounts(appOf(model, "shuffle_any:edr").entries)).toEqual([
			{ risk: "read", count: 2 },
			{ risk: "change", count: 1 },
			{ risk: "unknown", count: 2 }
		])
	})

	it("adds the block with exactly its preset (an unresolved one too)", () => {
		const model = buildCatalog(categorySources())
		const defs: Record<string, PlaybookNodeType> = Object.fromEntries(shuffleDefs().map(d => [d.type, d]))
		const nodes = ref<BuilderNode[]>([])
		let n = 0
		const placement = useBlockPlacement({
			nodes,
			selectedId: ref<string | null>(null),
			defByType: () => defs,
			byKey: () => model.byKey,
			connect: () => {},
			toFlow: p => p,
			warn: () => {},
			newId: () => `b${++n}`
		})
		expect(placement.addEntry(entry(model, ISOLATE_KEY))).toBe("b1")
		expect(nodes.value[0].data.def.type).toBe("shuffle_action_change")
		expect(nodes.value[0].data.bindings).toEqual({ app_id: "category:EDR", action: "label:Isolate host", credential_id: "", arguments: "{}" })
		expect(placement.addEntry(entry(model, `shuffle-any:${CUSTOMER}:network:block ip`))).toBe("b2")
		expect(nodes.value[1].data.def.type).toBe("shuffle_action_change")
		expect(nodes.value[1].data.bindings).toMatchObject({ app_id: "category:Network", action: "label:Block IP" })
	})
})

describe("actionDoc: an any-tool action (SH10)", () => {
	it("names the label reference, the tool and when it is resolved", () => {
		const model = buildCatalog(categorySources())
		const e = entry(model, ISOLATE_KEY)
		const doc = buildActionDoc(e, appOf(model, "shuffle_any:edr"))
		expect(doc.identifierLabel).toBe("Label reference")
		expect(doc.identifier).toBe("label:Isolate host")
		const facts = Object.fromEntries(doc.facts.map(f => [f.label, f.value]))
		expect(facts["Any tool"]).toBe("Any EDR · Isolate host")
		// the bare target after the label, never "Resolves to: Resolves now to …"
		expect(facts["Resolves to"]).toBe("CrowdStrike › contain_host")
		expect(facts.Resolved).toBe("for the run's customer at Validate and launch; the block type is checked again then")
		expect(facts["Shuffle app"]).toBeUndefined()
		expect(facts.Credential).toContain("CrowdStrike")
		expect(doc.risk.sentence).toContain("Changes data in CrowdStrike through Shuffle")
		expect(doc.risk.sentence).not.toContain("isn't known")
		expect(doc.params).toBeNull()
	})

	it("an unresolved one says its risk is unknown, and names the customer's tool in general", () => {
		const model = buildCatalog(categorySources())
		const e = entry(model, `shuffle-any:${CUSTOMER}:network:block ip`)
		const doc = buildActionDoc(e, appOf(model, "shuffle_any:network"))
		expect(doc.risk.sentence).toContain(unresolvedWording("unset", null, "Network")?.riskSentence)
		expect(doc.risk.sentence).toContain("this customer's Network tool")
		expect(doc.facts.find(f => f.label === "Resolves to")?.value).toBe("No tool chosen in Shuffle for Network")
	})

	it("an ambiguous one says why its risk is unknown, not that no tool is chosen", () => {
		const model = buildCatalog(categorySources())
		const doc = buildActionDoc(entry(model, `shuffle-any:${CUSTOMER}:edr:list alerts`), appOf(model, "shuffle_any:edr"))
		expect(doc.risk.sentence).toContain("Several actions of CrowdStrike carry this label")
		expect(doc.risk.sentence).not.toContain("tool chosen")
		expect(doc.facts.find(f => f.label === "Resolves to")?.value).toBe("Ambiguous: several actions of CrowdStrike carry this label")
	})

	it("an own label says where it comes from", () => {
		const model = buildCatalog(categorySources())
		const doc = buildActionDoc(entry(model, `shuffle-any:${CUSTOMER}:edr:get process tree`), null)
		expect(doc.facts.find(f => f.label === "Label from")?.value).toBe("CrowdStrike's own actions")
	})

	it("the plain catalogue answer (no CrowdStrike) leaves the vendor apps untouched", () => {
		expect(catalogueAnswer().apps.map(a => a.app_id)).toEqual(["app-thehive", "app-wazuh"])
	})
})
