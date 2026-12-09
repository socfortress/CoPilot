/**
 * SB-25D: SB-25's catalogue fields shown. An app listed with `actions_unread` reads "Actions not loaded: this
 * organization has more apps than CoPilot reads actions for" in the Shuffle app's list (never an empty or failed
 * action list); the Shuffle app's head counts `apps_left_out` and `actions_unread_apps` when non-zero; a block on an
 * unread app says the server's `shuffle_actions_unread` text as given; an "any tool" category whose chosen app is
 * unread has its own state, with no Retry; the installed-app library preview and the library rows say it too.
 */
import type { BrowserRow, CatalogApp } from "../catalog"
import type { ShuffleApp, ShuffleCatalogueResponse } from "@/types/playbooks.d"
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import {
	appOpen,
	browserRows,
	buildCatalog,
	categoryAppState,
	compareShuffleVersions,
	queryTokens,
	searchCatalog,
	shuffleCategoryViews,
	shuffleNewestNamed,
	shuffleUnreadApps,
	shuffleVersionKey,
	unreadMatches
} from "../catalog"
import CatalogRow from "../CatalogRow.vue"
import { libraryShuffleView, SHUFFLE_ACTIONS_UNREAD_ISSUE } from "../shuffle"
import { ACTIONS_NOT_LOADED, labelResolution, unresolvedWording } from "../shuffleCategories"
import { shuffleValueLabel } from "../shuffleLabels"
import { INSTALLED_RISK_TEXT } from "../shuffleLibrary"
import ShuffleLibraryPreview from "../ShuffleLibraryPreview.vue"
import { parseServerIssues } from "../validationIssues"
import { VALIDATE_PY } from "./fixtures/backendTexts"
import { catalogueAnswer, catalogueWithCategories, CUSTOMER, shuffleData, shuffleSources, shuffleState } from "./fixtures/shuffle"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({
		name: "Icon",
		props: { name: String, size: Number },
		setup: props => () => h("i", { class: "icon-stub", "data-icon": props.name })
	})
}))

/** An app listed with no actions read (SB-25's `actions_unread`). */
function unreadApp(appId: string, name: string, version = "1.0"): ShuffleApp {
	return { app_id: appId, name, version, categories: [], credential_required: false, credentials: [], actions: [], actions_unread: true }
}

function catalogue(over: Partial<ShuffleCatalogueResponse> = {}, extra: ShuffleApp[] = []): ShuffleCatalogueResponse {
	const c = catalogueAnswer()
	return { ...c, apps: [...c.apps, ...extra], ...over }
}

function sourcesWith(cat: ShuffleCatalogueResponse) {
	return shuffleSources({ data: shuffleData(CUSTOMER, { catalogue: cat }) })
}

function shuffleAppOf(cat: ShuffleCatalogueResponse): CatalogApp {
	const app = buildCatalog(sourcesWith(cat)).apps.find(a => a.id === "shuffle")
	if (!app) throw new Error("no Shuffle app")
	return app
}

function pyString(text: string): string {
	return [...text.matchAll(/"((?:[^"\\]|\\.)*)"/g)].map(m => m[1].replace(/\\(.)/g, "$1")).join("")
}

describe("the server's shuffle_actions_unread text (SB-25D)", () => {
	it("the Configure pane's copy equals validate.py FIXED_MESSAGES['shuffle_actions_unread'] word for word", () => {
		const key = "\"shuffle_actions_unread\": ("
		const start = VALIDATE_PY.indexOf(key)
		expect(start).toBeGreaterThan(-1)
		const body = VALIDATE_PY.slice(start + key.length, VALIDATE_PY.indexOf("\n    ),", start))
		expect(body).toContain("CoPilot didn't read this app's actions")
		expect(SHUFFLE_ACTIONS_UNREAD_ISSUE).toBe(pyString(body))
	})

	it("an issue the server sends is kept as given (the card and Issues panel show it unchanged)", () => {
		const issues = parseServerIssues([{ code: "shuffle_actions_unread", message: SHUFFLE_ACTIONS_UNREAD_ISSUE, severity: "error", node_id: "s1" }])
		expect(issues).toEqual([{ code: "shuffle_actions_unread", message: SHUFFLE_ACTIONS_UNREAD_ISSUE, severity: "error", node_id: "s1", input: null }])
	})
})

describe("the Shuffle app's head counts what wasn't read or listed (SB-25D)", () => {
	it("counts apps left out and apps whose actions weren't read, and stays Ready", () => {
		const app = shuffleAppOf(catalogue({ truncated: true, apps_left_out: 50, actions_unread_apps: 100 }, [unreadApp("app-x", "Extra")]))
		expect(app.status).toBe("ready")
		expect(app.notes).toContain("Actions not loaded for 100 apps: this organization has more apps than CoPilot reads actions for")
		expect(app.notes).toContain("50 more apps not listed: this organization has more apps than CoPilot lists")
		// never a per-app note for an unread app (its own list says it)
		expect(app.notes.some(n => n.startsWith("Extra:"))).toBe(false)
	})

	it("says one app in the singular, and counts the flagged apps when the server sends no count", () => {
		const app = shuffleAppOf(catalogue({ apps_left_out: 1 }, [unreadApp("app-x", "Extra")]))
		expect(app.notes).toContain("Actions not loaded for 1 app: this organization has more apps than CoPilot reads actions for")
		expect(app.notes).toContain("1 more app not listed: this organization has more apps than CoPilot lists")
	})

	it("says nothing for zero or absent counts (an older backend)", () => {
		for (const over of [{}, { apps_left_out: 0, actions_unread_apps: 0, truncated: false }, { apps_left_out: null, actions_unread_apps: null }]) {
			const app = shuffleAppOf(catalogue(over))
			expect(app.notes.join("\n")).not.toContain("Actions not loaded")
			expect(app.notes.join("\n")).not.toContain("not listed")
			expect(app.status).toBe("ready")
		}
	})

	it("a truncated list with no count still says some apps aren't listed", () => {
		const app = shuffleAppOf(catalogue({ truncated: true }))
		expect(app.notes).toContain("Some of this organization's apps aren't listed: it has more than CoPilot lists")
	})
})

describe("shuffleUnreadApps (SB-25D)", () => {
	it("lists only unread apps, once each, sorted, a version beside a name only when two apps share it", () => {
		const cat = catalogue({}, [unreadApp("app-z", "Zeta"), unreadApp("app-b2", "Beta", "2.0"), unreadApp("app-b1", "Beta", "1.0"), unreadApp("app-z", "Zeta")])
		expect(shuffleUnreadApps(shuffleState({ data: shuffleData(CUSTOMER, { catalogue: cat }) }))).toEqual([
			{ appId: "app-b1", label: "Beta 1.0" },
			{ appId: "app-b2", label: "Beta 2.0" },
			{ appId: "app-z", label: "Zeta" }
		])
	})

	it("is empty for another customer's answer, an unavailable Shuffle or nothing unread", () => {
		const cat = catalogue({}, [unreadApp("app-x", "Extra")])
		expect(shuffleUnreadApps(shuffleState({ data: shuffleData("other", { catalogue: cat }) }))).toEqual([])
		expect(shuffleUnreadApps(undefined)).toEqual([])
		expect(shuffleUnreadApps(shuffleState())).toEqual([])
	})

	it("remembers an unread app's name, so a block placed on it shows the name, not its id", () => {
		buildCatalog(sourcesWith(catalogue({}, [unreadApp("app-unread-name", "Big App")])))
		expect(shuffleValueLabel("app_id", "app-unread-name")).toBe("Big App")
	})
})

describe("the Shuffle app's list says each unread app (SB-25D)", () => {
	const cat = catalogue({ actions_unread_apps: 2 }, [unreadApp("app-x", "Extra"), unreadApp("app-y", "Yonder")])
	const model = buildCatalog(sourcesWith(cat))
	const app = model.apps.find(a => a.id === "shuffle") as CatalogApp
	const opts = { filtering: false, isOpen: () => true, favourites: [], recents: [], byKey: model.byKey }
	const unreadRows = (rows: BrowserRow[]) => rows.filter(r => r.kind === "section" && r.note)

	it("one section row per unread app after the app's entries, in the scoped (Apps page) list", () => {
		const rows = browserRows([app], searchCatalog(app.entries, ""), { ...opts, mode: "app", scoped: true })
		const unread = unreadRows(rows)
		expect(unread.map(r => (r.kind === "section" ? [r.label, r.note] : []))).toEqual([
			["Extra", ACTIONS_NOT_LOADED],
			["Yonder", ACTIONS_NOT_LOADED]
		])
		const lastEntry = rows.map(r => r.kind).lastIndexOf("entry")
		expect(rows.indexOf(unread[0])).toBeGreaterThan(lastEntry)
	})

	it("and in the pane's By app list, under the Shuffle app only", () => {
		const rows = browserRows(model.apps, searchCatalog(model.entries, ""), { ...opts, mode: "app" })
		const unread = unreadRows(rows)
		expect(unread).toHaveLength(2)
		expect(unread.every(r => r.kind === "section" && r.appId === "shuffle")).toBe(true)
	})

	it("not while a search that doesn't name it or a chip alone narrows the list, nor By action unsearched", () => {
		expect(unreadRows(browserRows([app], searchCatalog(app.entries, "case"), { ...opts, mode: "app", scoped: true, filtering: true, query: ["case"] }))).toEqual([])
		// a chip alone (no search tokens): an unread app has no risk or platform to match
		expect(unreadRows(browserRows([app], searchCatalog(app.entries, ""), { ...opts, mode: "app", scoped: true, filtering: true, query: [] }))).toEqual([])
		expect(unreadRows(browserRows(model.apps, searchCatalog(model.entries, ""), { ...opts, mode: "action" }))).toEqual([])
	})

	it("a search naming an unread app still lists it, with its note (never reading as 'not installed')", () => {
		const labels = (rows: BrowserRow[]) => unreadRows(rows).map(r => (r.kind === "section" ? [r.label, r.note] : []))
		const scoped = browserRows([app], searchCatalog(app.entries, "yonder"), { ...opts, mode: "app", scoped: true, filtering: true, query: queryTokens("yonder") })
		expect(labels(scoped)).toEqual([["Yonder", ACTIONS_NOT_LOADED]])
		// By app: the Shuffle app's header is kept (no action matched, but its unread app did) and opens to show it
		const isOpen = (a: CatalogApp, shown: number) => appOpen(a, shown, {}, true)
		const pane = browserRows(model.apps, searchCatalog(model.entries, "yond"), { ...opts, isOpen, mode: "app", filtering: true, query: queryTokens("yond") })
		expect(pane.some(r => r.kind === "app" && r.app.id === "shuffle" && r.open)).toBe(true)
		expect(labels(pane)).toEqual([["Yonder", ACTIONS_NOT_LOADED]])
		// By action: said among the matches too
		const byAction = browserRows(model.apps, searchCatalog(model.entries, "Extra"), { ...opts, mode: "action", filtering: true, query: queryTokens("Extra") })
		expect(labels(byAction)).toEqual([["Extra", ACTIONS_NOT_LOADED]])
		// every token must match its name
		expect(unreadMatches(app, true, queryTokens("extra yonder"))).toEqual([])
		expect(unreadMatches(app, false, undefined).map(u => u.label)).toEqual(["Extra", "Yonder"])
	})

	it("the row reads '<App> · Actions not loaded: …' in place of a count", () => {
		const row: BrowserRow = { kind: "section", key: "unread:shuffle:app-x", appId: "shuffle", label: "Extra", count: 0, note: ACTIONS_NOT_LOADED }
		const w = mount(CatalogRow, { props: { row } })
		expect(w.text()).toBe(`Extra · ${ACTIONS_NOT_LOADED}`)
		expect(w.find("[data-test=cat-actions-unread]").text()).toBe("Actions not loaded: this organization has more apps than CoPilot reads actions for")
		w.unmount()
	})

	it("an app whose actions weren't read has no action entries (and no failed status)", () => {
		expect(app.entries.some(e => e.meta.shuffle?.appId === "app-x")).toBe(false)
		expect(app.notes.join("\n")).not.toContain("couldn't be read")
	})
})

describe("an \"any tool\" category whose chosen app is unread (SB-25D)", () => {
	// Intel's chosen app (MISP) is listed with actions_unavailable; here its actions weren't read for the org's size
	const misp = unreadApp("app-misp", "MISP")
	const state = shuffleState({ data: shuffleData(CUSTOMER, { catalogue: catalogueWithCategories({ apps: [...catalogueWithCategories().apps, misp] }) }) })

	it("resolves to actions_unread, with the fixed line and no Retry", () => {
		const view = shuffleCategoryViews(state)?.find(v => v.key === "intel")
		expect(view?.actionsUnread).toBe(true)
		const res = labelResolution(view ?? null, null)
		expect(res.state).toBe("actions_unread")
		expect(res.text).toBe(`MISP: ${ACTIONS_NOT_LOADED}`)
		const s = categoryAppState(state, "intel")
		expect(s.status).toBe("not_configured")
		expect(s.statusText).toBe(`MISP: ${ACTIONS_NOT_LOADED}`)
		expect(s.retry).toBeNull()
	})

	it("its wording says the actions weren't loaded, never 'couldn't be read just now'", () => {
		const w = unresolvedWording("actions_unread", "MISP", "Intel")
		expect(w?.badge).toBe("Actions not loaded")
		expect(w?.retry).toBe(false)
		expect(w?.statusLine).not.toContain("just now")
	})

	it("an app whose actions failed to read keeps the Retry", () => {
		const failed = shuffleState({ data: shuffleData(CUSTOMER, { catalogue: catalogueWithCategories() }) })
		const view = shuffleCategoryViews(failed)?.find(v => v.key === "intel")
		expect(view?.actionsUnread).toBe(false)
		expect(labelResolution(view ?? null, null).state).toBe("actions_unavailable")
		expect(categoryAppState(failed, "intel").retry).toBe("shuffle")
	})
})

describe("the library says it too (SB-25D)", () => {
	const preview = { libraryId: "lib-1", name: "Big App", installed: true, actions: [], actionsTruncated: false, riskNote: "Risk from the library", categories: [], credentialRequired: null }

	it("an installed app whose actions weren't read: the preview says so, never 'its actions … are in the catalogue'", () => {
		const w = mount(ShuffleLibraryPreview, { props: { state: { loading: false, error: null, preview }, installed: true, actionsUnread: true } })
		expect(w.text()).toContain(ACTIONS_NOT_LOADED)
		expect(w.text()).not.toContain(INSTALLED_RISK_TEXT)
		w.unmount()
		const read = mount(ShuffleLibraryPreview, { props: { state: { loading: false, error: null, preview }, installed: true } })
		expect(read.text()).toContain(INSTALLED_RISK_TEXT)
		read.unmount()
	})

	it("a template using an unread app names it, every name whole", () => {
		const v = libraryShuffleView({ requires_shuffle_apps: ["Big App", "TheHive 5"], shuffle_missing_apps: [], shuffle_unchecked_apps: ["Big App"] })
		expect(v?.unchecked).toBe("CoPilot didn't load the actions of: Big App (this organization has more apps than CoPilot reads actions for)")
		expect(libraryShuffleView({ requires_shuffle_apps: ["TheHive 5"], shuffle_unchecked_apps: [] })?.unchecked).toBeUndefined()
	})
})

describe("a name: reference resolves to the newest version, as the backend does (SB-25D review)", () => {
	it("reads versions as numbers (1.10.0 after 1.9.0; no number sorts first)", () => {
		expect(shuffleVersionKey("1.10.0")).toEqual([1, 10, 0])
		expect(compareShuffleVersions(shuffleVersionKey("1.10.0"), shuffleVersionKey("1.9.0"))).toBe(1)
		expect(compareShuffleVersions(shuffleVersionKey(""), shuffleVersionKey("0.1"))).toBe(-1)
		expect(compareShuffleVersions(shuffleVersionKey("1.0"), shuffleVersionKey("1.0.0"))).toBe(-1)
		expect(compareShuffleVersions(shuffleVersionKey("v2"), shuffleVersionKey("2"))).toBe(0)
	})

	it("picks the newest app of that name; null when two share the newest version, or none has the name", () => {
		const older: ShuffleApp = { ...unreadApp("app-old", "Dup", "1.9.0"), actions_unread: false }
		const cat = catalogue({}, [older, unreadApp("app-new", "Dup", "1.10.0")])
		const state = shuffleState({ data: shuffleData(CUSTOMER, { catalogue: cat }) })
		expect(shuffleNewestNamed(state, "Dup")).toBe("app-new")
		const tie = catalogue({}, [unreadApp("app-a", "Twin", "2.0"), unreadApp("app-b", "Twin", "2.0")])
		expect(shuffleNewestNamed(shuffleState({ data: shuffleData(CUSTOMER, { catalogue: tie }) }), "Twin")).toBeNull()
		expect(shuffleNewestNamed(state, "Nope")).toBeNull()
		expect(shuffleNewestNamed(undefined, "Dup")).toBeNull()
	})
})
