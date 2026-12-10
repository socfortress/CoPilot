/**
 * SH6: Shuffle starter templates, the pure pieces. A template's Shuffle block names its app (or workflow) by name,
 * `name:<App>`, which the backend resolves per customer (SH5): it reads as the name "matched in the customer's Shuffle
 * at launch", never the raw ref; a library summary's `requires_shuffle_apps` / `shuffle_missing_apps` become a "Uses
 * Shuffle" line and a missing-apps warning (null = unknown, no claim); the catalogue tells whether an app of that
 * exact name exists (never "missing" before it is read); a block type holds a workflow only at or above its risk.
 */
import { afterEach, describe, expect, it } from "vitest"
import { actionIdentifier, inputRows } from "../blockView"
import { buildCatalog, shuffleAppsNamed, shuffleWorkflowEntries, shuffleWorkflowsListing } from "../catalog"
import { libraryShuffleView, shuffleTypeHolds } from "../shuffle"
import { clearShuffleLabels, matchedAtLaunchText, shuffleAppMissingText, shuffleNameRef, shuffleValueLabel } from "../shuffleLabels"
import { CUSTOMER, shuffleData, shuffleDefs, shuffleSources, shuffleState, statusAnswer } from "./fixtures/shuffle"

afterEach(() => clearShuffleLabels())

function defOf(type: string) {
	const d = shuffleDefs().find(x => x.type === type)
	if (!d) throw new Error(`no def ${type}`)
	return d
}

describe("shuffleNameRef (SH6)", () => {
	it("reads the name after the name: prefix", () => {
		expect(shuffleNameRef("name:IRIS_v2")).toBe("IRIS_v2")
		expect(shuffleNameRef("name:TheHive 5")).toBe("TheHive 5")
	})

	it("is null for a blank name, a real id or a non-string", () => {
		expect(shuffleNameRef("name:")).toBeNull()
		expect(shuffleNameRef("name:   ")).toBeNull()
		expect(shuffleNameRef("app-thehive")).toBeNull()
		expect(shuffleNameRef("Name:IRIS_v2")).toBeNull()
		expect(shuffleNameRef(null)).toBeNull()
		expect(shuffleNameRef({ node: "a" })).toBeNull()
		expect(shuffleNameRef(7)).toBeNull()
	})

	it("keeps a long name whole", () => {
		const long = "App ".repeat(120).trim()
		expect(shuffleNameRef(`name:${long}`)).toBe(long)
	})
})

describe("shuffleValueLabel name refs (SH6)", () => {
	it("an app_id or workflow_id name ref reads as matched at launch", () => {
		expect(shuffleValueLabel("app_id", "name:IRIS_v2")).toBe("IRIS_v2 (matched in the customer's Shuffle at launch)")
		expect(shuffleValueLabel("workflow_id", "name:Enrich IP")).toBe("Enrich IP (matched in the customer's Shuffle at launch)")
		expect(matchedAtLaunchText("X")).toBe("X (matched in the customer's Shuffle at launch)")
	})

	it("a real workflow id and another input's name: value stay unlabelled", () => {
		expect(shuffleValueLabel("workflow_id", "wf-1")).toBeNull()
		expect(shuffleValueLabel("credential_id", "name:x")).toBeNull()
		expect(shuffleValueLabel("action", "name:x")).toBeNull()
	})

	it("the missing text is SH5's shuffle_app_missing message", () => {
		expect(shuffleAppMissingText("IRIS_v2")).toBe("This customer's Shuffle has no IRIS_v2 app")
	})
})

describe("the block card reads a name ref (SH6)", () => {
	it("the app_id row shows the app name, matched at launch, never name:", () => {
		const { rows } = inputRows(defOf("shuffle_action_write"), { app_id: "name:IRIS_v2", action: "create_case", credential_id: "", arguments: "" }, {}, {})
		const app = rows.find(r => r.name === "app_id")
		expect(app?.text).toBe("IRIS_v2 (matched in the customer's Shuffle at launch)")
		expect(rows.some(r => r.text.includes("name:"))).toBe(false)
	})

	it("a workflow block's identifier reads the workflow name; an empty one prompts", () => {
		const def = defOf("shuffle_workflow_read")
		const named = actionIdentifier({ def, bindings: { workflow_id: "name:Enrich IP" } })
		expect(named?.kind).toBe("literal")
		expect(named?.text).toBe("Enrich IP (matched in the customer's Shuffle at launch)")
		const real = actionIdentifier({ def, bindings: { workflow_id: "wf-1" } })
		expect(real?.text).toBe("wf-1")
		const empty = actionIdentifier({ def, bindings: { workflow_id: "" } })
		expect(empty?.kind).toBe("empty")
		expect(empty?.prompt).toBe("Choose a Shuffle workflow")
	})

	it("a non-Shuffle block's literal is never relabelled", () => {
		const view = actionIdentifier({ def: { type: "copilot_action" }, bindings: { action_name: "name:x" } })
		expect(view?.text).toBe("name:x")
	})
})

describe("libraryShuffleView (SH6)", () => {
	it("is null when the playbook uses no Shuffle app", () => {
		expect(libraryShuffleView({})).toBeNull()
		expect(libraryShuffleView({ requires_shuffle_apps: [] })).toBeNull()
		expect(libraryShuffleView({ requires_shuffle_apps: ["", "  "] })).toBeNull()
		expect(libraryShuffleView({ requires_shuffle_apps: "IRIS_v2" })).toBeNull()
	})

	it("lists the apps used, each once and whole", () => {
		const v = libraryShuffleView({ requires_shuffle_apps: ["IRIS_v2", "TheHive 5", "IRIS_v2"] })
		expect(v?.uses).toBe("Uses Shuffle: IRIS_v2, TheHive 5")
		expect(v?.missing).toBeNull()
	})

	it("says what this customer's Shuffle lacks; null or [] makes no claim", () => {
		const apps = ["IRIS_v2", "TheHive 5"]
		expect(libraryShuffleView({ requires_shuffle_apps: apps, shuffle_missing_apps: ["IRIS_v2"] })?.missing).toBe(
			"This customer's Shuffle has no: IRIS_v2"
		)
		expect(libraryShuffleView({ requires_shuffle_apps: apps, shuffle_missing_apps: null })?.missing).toBeNull()
		expect(libraryShuffleView({ requires_shuffle_apps: apps, shuffle_missing_apps: [] })?.missing).toBeNull()
		expect(libraryShuffleView({ requires_shuffle_apps: apps })?.missing).toBeNull()
	})

	it("keeps a hidden character inside a name (the view marks it)", () => {
		const v = libraryShuffleView({ requires_shuffle_apps: ["a‮b"], shuffle_missing_apps: ["a‮b"] })
		expect(v?.uses).toBe("Uses Shuffle: a‮b")
		expect(v?.missing).toBe("This customer's Shuffle has no: a‮b")
	})
})

describe("shuffleTypeHolds (SH6)", () => {
	it("a block holds its own risk and weaker, never stronger", () => {
		expect(shuffleTypeHolds("shuffle_workflow_change", "read")).toBe(true)
		expect(shuffleTypeHolds("shuffle_workflow_change", "change")).toBe(true)
		expect(shuffleTypeHolds("shuffle_workflow_write", "read")).toBe(true)
		expect(shuffleTypeHolds("shuffle_workflow_read", "change")).toBe(false)
		expect(shuffleTypeHolds("shuffle_workflow_read", "write")).toBe(false)
		expect(shuffleTypeHolds("shuffle_action_write", "change")).toBe(false)
	})

	it("the generic workflow type takes the workflow's risk; a non-Shuffle type holds nothing", () => {
		expect(shuffleTypeHolds("shuffle_workflow", "change")).toBe(true)
		expect(shuffleTypeHolds("shuffle_workflow", "read")).toBe(true)
		expect(shuffleTypeHolds("copilot_action", "read")).toBe(false)
	})
})

describe("shuffleAppsNamed (SH6)", () => {
	it("finds an app by its exact display name in the customer's catalogue", () => {
		expect(shuffleAppsNamed(shuffleState(), "TheHive 5")).toEqual({ loaded: true, appIds: ["app-thehive"] })
		expect(shuffleAppsNamed(shuffleState(), "thehive 5")).toEqual({ loaded: true, appIds: [] })
	})

	it("a name the catalogue lacks is loaded and missing", () => {
		expect(shuffleAppsNamed(shuffleState(), "IRIS_v2")).toEqual({ loaded: true, appIds: [] })
	})

	it("never reads as missing before the catalogue is read, for another customer or when Shuffle is unavailable", () => {
		expect(shuffleAppsNamed(undefined, "IRIS_v2").loaded).toBe(false)
		expect(shuffleAppsNamed(shuffleState({ data: shuffleData(CUSTOMER, { catalogue: null }) }), "IRIS_v2").loaded).toBe(false)
		expect(shuffleAppsNamed(shuffleState({ data: shuffleData("other") }), "TheHive 5").loaded).toBe(false)
		expect(shuffleAppsNamed(shuffleState({ data: null }), "TheHive 5").loaded).toBe(false)
		const unavailable = shuffleData(CUSTOMER)
		unavailable.status = { ...unavailable.status, available: false }
		expect(shuffleAppsNamed(shuffleState({ data: unavailable }), "TheHive 5").loaded).toBe(false)
	})

	it("an app with no name is matched by its id, and two apps of one name are both listed", () => {
		const data = shuffleData()
		const apps = data.catalogue?.apps ?? []
		data.catalogue = { success: true, message: "ok", apps: [...apps, { ...apps[0], app_id: "app-thehive-2" }, { ...apps[1], app_id: "bare", name: "" }] }
		const st = shuffleState({ data })
		expect(shuffleAppsNamed(st, "TheHive 5").appIds).toEqual(["app-thehive", "app-thehive-2"])
		expect(shuffleAppsNamed(st, "bare").appIds).toEqual(["bare"])
	})
})

describe("shuffleWorkflowEntries (SH6)", () => {
	it("lists the customer's workflows; [] for no or another customer", () => {
		const model = buildCatalog(shuffleSources())
		expect(shuffleWorkflowEntries(model, CUSTOMER).map(e => e.identifier)).toEqual(expect.arrayContaining(["wf-1", "wf-2"]))
		expect(shuffleWorkflowEntries(model, CUSTOMER)).toHaveLength(2)
		expect(shuffleWorkflowEntries(model, "other")).toEqual([])
		expect(shuffleWorkflowEntries(model, null)).toEqual([])
	})
})

describe("shuffleWorkflowsListing (SH6)", () => {
	it("is loaded only when the current customer's workflows were read", () => {
		expect(shuffleWorkflowsListing(shuffleState())).toEqual({ loaded: true, error: null })
		const empty = shuffleData(CUSTOMER, { workflows: { success: true, message: "ok", workflows: [] } })
		expect(shuffleWorkflowsListing(shuffleState({ data: empty }))).toEqual({ loaded: true, error: null })
	})

	it("a failed read is never an empty list", () => {
		const failed = shuffleData(CUSTOMER, { workflows: null, workflowsError: "timeout" })
		expect(shuffleWorkflowsListing(shuffleState({ data: failed }))).toEqual({ loaded: false, error: "timeout" })
	})

	it("unread, another customer's or an unavailable Shuffle is neither loaded nor an error", () => {
		const none = { loaded: false, error: null }
		expect(shuffleWorkflowsListing(undefined)).toEqual(none)
		expect(shuffleWorkflowsListing(shuffleState({ data: null }))).toEqual(none)
		expect(shuffleWorkflowsListing(shuffleState({ customer: null }))).toEqual(none)
		expect(shuffleWorkflowsListing(shuffleState({ data: shuffleData("other") }))).toEqual(none)
		expect(shuffleWorkflowsListing(shuffleState({ data: shuffleData(CUSTOMER, { status: statusAnswer(false, "down") }) }))).toEqual(none)
		expect(shuffleWorkflowsListing(shuffleState({ data: shuffleData(CUSTOMER, { workflows: null }) }))).toEqual(none)
	})
})
