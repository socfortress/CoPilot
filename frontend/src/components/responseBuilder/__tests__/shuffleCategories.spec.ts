/**
 * SH10: the "any tool" references (SH7b) as pure functions. They read `category:<Category>` and `label:<Label>`
 * exactly as backend/app/playbooks/domain/shuffle.py does (category_key, label_ref, norm_label), write them as the
 * starter templates do, read the catalogue's `categories` defensively, say what a label resolves to for the customer
 * in a fixed order, and leave a blank `arg._value` out of what Validate and launch send.
 */
import { readFileSync } from "node:fs"
import { join } from "node:path"
import { describe, expect, it } from "vitest"
import {
	ANY_TOOL_CATEGORIES,
	categoryActionText,
	categoryAppId,
	categoryKeyOf,
	categoryKeyOfApp,
	categoryRefBindings,
	categoryViews,
	isCategoryAppId,
	isCategoryBlock,
	labelResolution,
	missingCategories,
	normLabel,
	parseCategoryRef,
	parseLabelRef,
	stripBlankValueArg,
	toolNeededText,
	unresolvedWording
} from "../shuffleCategories"
import { categoriesAnswer } from "./fixtures/shuffle"

const SHUFFLE_PY = join(__dirname, "../../../../../backend/app/playbooks/domain/shuffle.py")

function viewOf(key: string) {
	const v = categoryViews(categoriesAnswer()).find(x => x.key === key)
	if (!v) throw new Error(`no view ${key}`)
	return v
}

function labelOf(key: string, label: string) {
	const l = viewOf(key).labels.find(x => x.label === label)
	if (!l) throw new Error(`no label ${label}`)
	return l
}

describe("the category mirror", () => {
	it("lists exactly the backend's categories, in the owner's order, with their display names", () => {
		expect(ANY_TOOL_CATEGORIES.map(c => c.key)).toEqual(["edr", "network", "iam", "communication", "intel", "siem", "cases", "assets", "email", "other"])
		// read from domain/shuffle.py CATEGORIES itself: `"<key>": ("<Display>", (`
		const src = readFileSync(SHUFFLE_PY, "utf8").replace(/\r\n/g, "\n")
		const block = src.substring(src.indexOf("CATEGORIES: Dict"), src.indexOf("CATEGORY_ALIASES: Dict")) // rb-allow-slice: test
		const pairs = [...block.matchAll(/^\s+"([a-z_]+)": \(\s*"([^"]+)",/gm)].map(m => [m[1], m[2]])
		const backend = new Map<string, string>(pairs.map(([k, d]) => [k, d]))
		expect(backend.size).toBe(10)
		expect(backend.has("ai")).toBe(false)
		expect(new Set(ANY_TOOL_CATEGORIES.map(c => c.key))).toEqual(new Set(backend.keys()))
		for (const c of ANY_TOOL_CATEGORIES) expect(c.display, c.key).toBe(backend.get(c.key))
	})

	it("names each category's app shuffle_any:<key>", () => {
		expect(categoryAppId("edr")).toBe("shuffle_any:edr")
		expect(categoryKeyOfApp("shuffle_any:edr")).toBe("edr")
		expect(categoryKeyOfApp("shuffle")).toBeNull()
		expect(categoryKeyOfApp("shuffle_any:")).toBeNull()
		expect(isCategoryAppId("shuffle_any:iam")).toBe(true)
		expect(isCategoryAppId(null)).toBe(false)
	})
})

describe("parseCategoryRef", () => {
	it("reads the key, the display name in any case and the alias", () => {
		expect(parseCategoryRef("category:edr")).toEqual({ key: "edr" })
		expect(parseCategoryRef("category:EDR")).toEqual({ key: "edr" })
		expect(parseCategoryRef(" category:Eradication ")).toEqual({ key: "edr" })
		expect(parseCategoryRef("category:iam")).toEqual({ key: "iam" })
		expect(parseCategoryRef("category: Communication ")).toEqual({ key: "communication" })
	})

	it("an unknown category or the prefix alone is a reference with no key; anything else is no reference", () => {
		expect(parseCategoryRef("category:bogus")).toEqual({ key: null })
		expect(parseCategoryRef("category:")).toEqual({ key: null })
		expect(parseCategoryRef("category:ai")).toEqual({ key: null })
		expect(parseCategoryRef("name:X")).toBeNull()
		expect(parseCategoryRef("app-cs")).toBeNull()
		expect(parseCategoryRef(42)).toBeNull()
		expect(parseCategoryRef(null)).toBeNull()
	})

	it("categoryKeyOf refuses text over 64 characters, as category_key does", () => {
		expect(categoryKeyOf(`${"x".repeat(62)}edr`)).toBeNull()
		expect(categoryKeyOf("e".repeat(65))).toBeNull()
		expect(categoryKeyOf("SIEM")).toBe("siem")
	})
})

describe("parseLabelRef and normLabel", () => {
	it("refuses a label the backend's CATEGORY_LABEL refuses", () => {
		for (const bad of ["label:", "label:-x", "label:a<b", "label:é", `label:${"a".repeat(65)}`, "Isolate host", null]) {
			expect(parseLabelRef(bad), String(bad)).toBeNull()
		}
		expect(parseLabelRef(`label:${"a".repeat(64)}`)?.label).toHaveLength(64)
	})

	it("normalises spaces, `_` and `-` alike, case folded", () => {
		const forms = ["label:create_ticket", "label:Create  ticket", "label:create-ticket", " label: Create ticket "]
		expect(forms.map(f => parseLabelRef(f)?.norm)).toEqual(["create ticket", "create ticket", "create ticket", "create ticket"])
		expect(parseLabelRef("label:Isolate host")).toEqual({ label: "Isolate host", norm: "isolate host" })
		expect(normLabel(42)).toBe("")
	})
})

describe("writing a category action", () => {
	it("writes the display form the starter templates use, never the server's display text", () => {
		expect(categoryRefBindings("edr", "Isolate host")).toEqual({ app_id: "category:EDR", action: "label:Isolate host" })
		expect(categoryRefBindings("siem", "Close Alert")).toEqual({ app_id: "category:SIEM", action: "label:Close Alert" })
		// a valid key this UI doesn't know keeps its key (Validate says whether the backend knows it)
		expect(categoryRefBindings("newcat", "Do it")).toEqual({ app_id: "category:newcat", action: "label:Do it" })
		expect(categoryRefBindings("edr", "a<b")).toBeNull()
		expect(categoryRefBindings("EDR!", "Isolate host")).toBeNull()
		expect(categoryActionText("EDR", "Isolate host")).toBe("Any EDR · Isolate host")
	})

	it("a category block is a Shuffle action whose app is a category reference", () => {
		expect(isCategoryBlock("shuffle_action_change", { app_id: "category:EDR" })).toBe(true)
		expect(isCategoryBlock("shuffle_action_read", { app_id: "category:bogus" })).toBe(true)
		expect(isCategoryBlock("shuffle_action_change", { app_id: "name:CrowdStrike" })).toBe(false)
		expect(isCategoryBlock("shuffle_workflow_read", { app_id: "category:EDR" })).toBe(false)
		expect(isCategoryBlock("copilot_action", { app_id: "category:EDR" })).toBe(false)
	})
})

describe("categoryViews", () => {
	it("reads nothing from malformed input", () => {
		for (const raw of [null, undefined, "x", 3, {}, { key: "edr" }]) expect(categoryViews(raw)).toEqual([])
		expect(categoryViews([null, 4, "edr", []])).toEqual([])
	})

	it("drops invalid keys, a key listed twice, and labels that can't be written as references", () => {
		const views = categoryViews([
			{ key: "EDR", category: "EDR", labels: [] },
			{ key: "edr", category: "Whatever", app_id: "a", app_name: "A", app_installed: true, labels: [{ label: "Isolate host" }, { label: "a<b" }, { label: 7 }, { label: "isolate_host" }] },
			{ key: "edr", category: "EDR", labels: [] },
			{ key: "newcat", category: "New category", labels: [] }
		])
		expect(views.map(v => v.key)).toEqual(["edr", "newcat"])
		expect(views[0].display).toBe("EDR")
		expect(views[0].name).toBe("Any EDR")
		expect(views[0].labels.map(l => l.label)).toEqual(["Isolate host"])
		expect(views[1].display).toBe("New category")
	})

	it("an ambiguous label never carries an action, and an unknown risk is null", () => {
		const [v] = categoryViews([{ key: "edr", category: "EDR", labels: [{ label: "X", action: "a", ambiguous: true, risk: "bogus" }] }])
		expect(v.labels[0]).toMatchObject({ action: null, ambiguous: true, risk: null })
	})
})

describe("labelResolution", () => {
	it("says each state in its fixed words", () => {
		expect(labelResolution(null, null)).toMatchObject({ state: "unknown", text: "Not listed for this customer" })
		expect(labelResolution(viewOf("network"), labelOf("network", "Block IP"))).toMatchObject({
			state: "unset",
			text: "No tool chosen in Shuffle for Network"
		})
		expect(labelResolution(viewOf("iam"), labelOf("iam", "Disable user"))).toMatchObject({
			state: "not_installed",
			text: "Chosen app not activated: Okta isn't activated in this customer's Shuffle"
		})
		expect(labelResolution(viewOf("intel"), labelOf("intel", "Get IOC"))).toMatchObject({
			state: "actions_unavailable",
			text: "MISP's actions could not be read just now"
		})
		expect(labelResolution(viewOf("edr"), labelOf("edr", "List Alerts"))).toMatchObject({
			state: "ambiguous",
			text: "Ambiguous: several actions of CrowdStrike carry this label"
		})
		expect(labelResolution(viewOf("edr"), labelOf("edr", "Isolate host"))).toEqual({
			state: "resolved",
			text: "Resolves now to CrowdStrike › contain_host",
			appName: "CrowdStrike",
			action: "contain_host",
			target: "CrowdStrike › contain_host"
		})
		expect(labelResolution(viewOf("edr"), labelOf("edr", "Unisolate host"))).toMatchObject({
			state: "no_action",
			text: "CrowdStrike has no action CoPilot can run for this label"
		})
	})

	it("checks the category before the label: unset beats an action, not activated beats ambiguous", () => {
		const resolved = labelOf("edr", "Isolate host")
		expect(labelResolution({ ...viewOf("edr"), appId: null }, resolved).state).toBe("unset")
		expect(labelResolution({ ...viewOf("edr"), appInstalled: false }, labelOf("edr", "List Alerts")).state).toBe("not_installed")
		expect(labelResolution({ ...viewOf("edr"), actionsUnavailable: true }, resolved).state).toBe("actions_unavailable")
		// a chosen app with no name reads by its id
		expect(labelResolution({ ...viewOf("edr"), appName: null }, resolved).text).toBe("Resolves now to app-cs › contain_host")
	})
})

describe("the library's words", () => {
	it("toolNeededText takes `an` before a vowel and names Other on its own", () => {
		expect(toolNeededText("EDR")).toBe("Needs an EDR tool chosen in Shuffle")
		expect(toolNeededText("IAM")).toBe("Needs an IAM tool chosen in Shuffle")
		expect(toolNeededText("SIEM")).toBe("Needs a SIEM tool chosen in Shuffle")
		expect(toolNeededText("Network")).toBe("Needs a Network tool chosen in Shuffle")
		expect(toolNeededText("Other")).toBe("Needs a tool chosen in Shuffle for Other")
	})

	it("missingCategories: unknown views make no claim; none chosen, not activated or not listed is missing", () => {
		const views = categoryViews(categoriesAnswer())
		expect(missingCategories(["EDR"], null)).toBeNull()
		expect(missingCategories(["EDR", "Network", "IAM", "Intel", "SIEM", "Eradication"], views)).toEqual(["Network", "IAM", "SIEM"])
	})
})

describe("stripBlankValueArg", () => {
	const base = { app_id: "category:EDR", action: "label:Isolate host", credential_id: "", arguments: "{}" }

	it("drops a blank value from a category block only", () => {
		for (const blank of ["", "  ", null]) {
			const out = stripBlankValueArg<unknown>("shuffle_action_change", { ...base, "arg._value": blank })
			expect(out).toEqual(base)
		}
		const vendor = { app_id: "app-cs", action: "contain_host", "arg._value": "" }
		expect(stripBlankValueArg("shuffle_action_change", vendor)).toBe(vendor)
	})

	it("keeps a set value, an entity binding, and a block without one exactly as they are", () => {
		const bound = { ...base, "arg._value": { entity: "host" } }
		expect(stripBlankValueArg<unknown>("shuffle_action_change", bound)).toBe(bound)
		const typed = { ...base, "arg._value": "web-01" }
		expect(stripBlankValueArg("shuffle_action_change", typed)).toBe(typed)
		expect(stripBlankValueArg("shuffle_action_change", base)).toBe(base)
	})
})

describe("unresolvedWording", () => {
	it("is null for a resolved action", () => {
		expect(unresolvedWording("resolved", "CrowdStrike", "EDR")).toBeNull()
	})

	it("says not set up only when no tool is chosen or activated", () => {
		for (const state of ["unset", "not_installed"] as const) {
			const w = unresolvedWording(state, "Okta", "IAM")
			expect(w?.badge).toBe("Not set up for this customer")
			expect(w?.riskLine).toBe("Risk unknown until a tool is chosen and activated: added as a block that needs approval")
			expect(w?.retry).toBe(false)
		}
		expect(unresolvedWording("unset", null, "IAM")?.nextStep).toContain("Choose an IAM tool in the customer's Shuffle")
		expect(unresolvedWording("not_installed", "Okta", "IAM")?.nextStep).toContain("Activate Okta in the customer's Shuffle")
	})

	it("an ambiguous label names the tool and the next step, never a missing tool", () => {
		const w = unresolvedWording("ambiguous", "CrowdStrike", "EDR")
		expect(w?.badge).toBe("Ambiguous for this customer")
		expect(w?.riskLine).not.toContain("tool is chosen")
		expect(w?.riskSentence).toContain("Several actions of CrowdStrike carry this label")
		expect(w?.nextStep).toBe("Several actions match: delete this block and add the specific CrowdStrike action from Apps & Actions.")
	})

	it("no matching action, and actions not read (which offers a retry)", () => {
		expect(unresolvedWording("no_action", "CrowdStrike", "EDR")).toMatchObject({ badge: "No matching action", retry: false })
		expect(unresolvedWording("no_action", "CrowdStrike", "EDR")?.riskSentence).toContain("CrowdStrike has no action CoPilot can run")
		const unread = unresolvedWording("actions_unavailable", "MISP", "Intel")
		expect(unread).toMatchObject({ badge: "Actions not read", retry: true })
		expect(unread?.riskLine).toBe("Risk unknown until MISP's actions can be read: added as a block that needs approval")
	})

	it("an unlisted one says so", () => {
		expect(unresolvedWording("unknown", null, "EDR")?.badge).toBe("Not listed for this customer")
	})
})
