/**
 * SH10: where an "any tool" block (SH7b) reads as one, outside Apps & Actions: the card names it "Any EDR · Isolate
 * host" and its value "Value", never the raw references; the bindings read as the category's chosen tool and the
 * label, matched at launch; and a library row says which categories this customer's Shuffle has no tool for.
 */
import type { NodeDefLike } from "../blockView"
import { describe, expect, it } from "vitest"
import { actionIdentifier, inputRows } from "../blockView"
import { savedGraphOf } from "../playbookIdentity"
import { libraryShuffleView } from "../shuffle"
import { shuffleValueLabel } from "../shuffleLabels"
import { categoriesAnswer, shuffleDefs } from "./fixtures/shuffle"

function def(type = "shuffle_action_change"): NodeDefLike {
	const d = shuffleDefs().find(x => x.type === type)
	if (!d) throw new Error(`no def ${type}`)
	return d
}

describe("a category block's card (SH10)", () => {
	it("names the action Any EDR · Isolate host", () => {
		const view = actionIdentifier({ def: def(), bindings: { app_id: "category:EDR", action: "label:Isolate host" } })
		expect(view).toMatchObject({ input: "action", kind: "literal", text: "Any EDR · Isolate host" })
		expect(actionIdentifier({ def: def("shuffle_action_read"), bindings: { app_id: "category:eradication", action: "label:Search Hosts" } })?.text).toBe(
			"Any EDR · Search Hosts"
		)
	})

	it("an unknown category reads its label alone; an unreadable label, or a vendor block, keeps its raw text", () => {
		expect(actionIdentifier({ def: def(), bindings: { app_id: "category:bogus", action: "label:Isolate host" } })?.text).toBe(
			"Isolate host (the chosen tool's action with this label, matched at launch)"
		)
		expect(actionIdentifier({ def: def(), bindings: { app_id: "category:EDR", action: "label:a<b" } })?.text).toBe("label:a<b")
		expect(actionIdentifier({ def: def(), bindings: { app_id: "app-cs", action: "contain_host" } })?.text).toBe("contain_host")
	})

	it("reads the app as the category's chosen tool, and the value as Value", () => {
		const { rows } = inputRows(def(), { app_id: "category:EDR", action: "label:Isolate host", credential_id: "", arguments: "{}", "arg._value": { entity: "host" } }, {}, {
			host: "web-01"
		})
		const app = rows.find(r => r.name === "app_id")
		expect(app?.text).toBe("Any EDR (this customer's chosen tool, matched at launch)")
		const value = rows.find(r => r.name === "arg._value")
		expect(value?.label).toBe("Value")
	})

	it("shuffleValueLabel reads the two references, and nothing else", () => {
		expect(shuffleValueLabel("app_id", "category:EDR")).toBe("Any EDR (this customer's chosen tool, matched at launch)")
		expect(shuffleValueLabel("app_id", "category:bogus")).toBeNull()
		expect(shuffleValueLabel("action", "label:Isolate host")).toBe("Isolate host (the chosen tool's action with this label, matched at launch)")
		expect(shuffleValueLabel("action", "contain_host")).toBeNull()
		expect(shuffleValueLabel("credential_id", "label:x")).toBeNull()
	})
})

describe("libraryShuffleView: any-tool categories (SH10)", () => {
	it("lists the categories used and the server's missing ones as chips", () => {
		const v = libraryShuffleView({ requires_shuffle_categories: ["EDR", "Network"], shuffle_missing_categories: ["EDR"] })
		expect(v?.uses).toBe("Uses Shuffle: any EDR tool, any Network tool")
		expect(v?.missing).toBeNull()
		expect(v?.missingTools).toEqual(["Needs an EDR tool chosen in Shuffle"])
	})

	it("makes no claim when the server's answer is unknown and nothing was read", () => {
		expect(libraryShuffleView({ requires_shuffle_categories: ["EDR"], shuffle_missing_categories: null })?.missingTools).toEqual([])
		expect(libraryShuffleView({ requires_shuffle_categories: ["EDR"] })?.missingTools).toEqual([])
	})

	it("falls back to the customer's catalogue already read: no tool chosen, or not activated, is missing", () => {
		const live = categoriesAnswer()
		expect(libraryShuffleView({ requires_shuffle_categories: ["EDR", "Network", "IAM"] }, live)?.missingTools).toEqual([
			"Needs a Network tool chosen in Shuffle",
			"Needs an IAM tool chosen in Shuffle"
		])
		// the server's list wins over what was read
		expect(libraryShuffleView({ requires_shuffle_categories: ["Network"], shuffle_missing_categories: [] }, live)?.missingTools).toEqual([])
	})

	it("never mixes in the live fallback when the server answered for a customer", () => {
		const live = categoriesAnswer()
		// listed for a customer (its app lines describe that customer): no chips from another customer's catalogue
		expect(libraryShuffleView({ requires_shuffle_categories: ["Network"], shuffle_missing_apps: [] }, live)?.missingTools).toEqual([])
		expect(libraryShuffleView({ requires_shuffle_categories: ["Network"], shuffle_available: true }, live)?.missingTools).toEqual([])
		expect(libraryShuffleView({ requires_shuffle_categories: ["Network"], shuffle_available: false }, live)?.missingTools).toEqual([])
		// no claim at all: the fallback applies
		expect(libraryShuffleView({ requires_shuffle_categories: ["Network"], shuffle_missing_apps: null, shuffle_available: null }, live)?.missingTools).toEqual([
			"Needs a Network tool chosen in Shuffle"
		])
	})

	it("apps only reads exactly as before; apps and categories together", () => {
		expect(libraryShuffleView({ requires_shuffle_apps: ["IRIS_v2"], shuffle_missing_apps: ["IRIS_v2"] })).toEqual({
			uses: "Uses Shuffle: IRIS_v2",
			missing: "This customer's Shuffle has no: IRIS_v2",
			missingTools: []
		})
		expect(libraryShuffleView({ requires_shuffle_apps: ["IRIS_v2"], requires_shuffle_categories: ["edr"] })?.uses).toBe("Uses Shuffle: IRIS_v2, any EDR tool")
		expect(libraryShuffleView({ requires_shuffle_categories: [] })).toBeNull()
	})
})

describe("savedGraphOf: a category block's blank value (SH10)", () => {
	const refs = { app_id: "category:Communication", action: "label:Send Message", credential_id: "", arguments: "{}" }
	function graphWith(type: string, bindings: Record<string, unknown>) {
		return savedGraphOf([{ id: "s1", position: { x: 0, y: 0 }, data: { def: { type, inputs: [] }, bindings, foreach: null, name: "s1" } }], [], "TB")
	}

	it("leaves a blank value out of Save, Save as, Export and the sub-playbook copy, as Validate does", () => {
		for (const blank of ["", "   ", null]) {
			expect(graphWith("shuffle_action_write", { ...refs, "arg._value": blank }).nodes[0].inputs).toEqual(refs)
		}
	})

	it("keeps a set value, an entity binding, and a vendor block's inputs exactly as they are", () => {
		expect(graphWith("shuffle_action_write", { ...refs, "arg._value": "hi" }).nodes[0].inputs).toEqual({ ...refs, "arg._value": "hi" })
		expect(graphWith("shuffle_action_write", { ...refs, "arg._value": { entity: "host" } }).nodes[0].inputs["arg._value"]).toEqual({ entity: "host" })
		const vendor = { app_id: "app-teams", action: "send_message", "arg._value": "" }
		expect(graphWith("shuffle_action_write", vendor).nodes[0].inputs).toEqual(vendor)
	})
})
