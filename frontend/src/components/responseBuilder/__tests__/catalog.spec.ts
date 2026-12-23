/**
 * The Apps & Actions catalogue (D04): every CoPilot Action, artifact, Respond action, playbook and block
 * becomes one entry with a preset; apps say why they can't be used; the search finds actions by name,
 * real identifier, description and parameter, typos included; the facets count disjunctively; and the
 * browser's preferences survive storage that throws.
 */
import type { CatalogApp, CatalogEntry, CatalogSources, FacetSelection } from "../catalog"
import { existsSync, readFileSync } from "node:fs"
import { join } from "node:path"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { highlightSegments } from "../blockView"
import {
	actionDefaultParams,
	actionDisplayName,
	actionParamsJson,
	appCountKnown,
	applyFacets,
	applyPreset,
	appOpen,
	breakdownText,
	browserRows,
	buildCatalog,
	defaultBindings,
	entryBadges,
	facetCounts,
	NO_FACETS,
	OTHER_APP_ID,
	searchCatalog,
	veloParamsJson,
	VIRTUAL_ROWS,
	withinOne
} from "../catalog"
import {
	clampPaneWidth,
	PANE_WIDTH,
	pushRecent,
	readFavourites,
	readLayout,
	readRecents,
	readViewPrefs,
	resetMemoryPrefs,
	stepWidth,
	toggleFavourite,
	writeFavourites,
	writeLayout,
	writeRecents,
	writeViewPrefs
} from "../prefs"
import { actionsData, artifactsData, fixtureSources, libraryData, loaded, nodeTypesData, ZWSP } from "./fixtures/catalogSources"

function must<T>(v: T | null | undefined): T {
	if (v === null || v === undefined) throw new Error("missing fixture value")
	return v
}

function app(model: { apps: CatalogApp[] }, id: string): CatalogApp {
	const a = model.apps.find(x => x.id === id)
	if (!a) throw new Error(`no app ${id}`)
	return a
}

function entry(model: { byKey: Map<string, CatalogEntry> }, key: string): CatalogEntry {
	const e = model.byKey.get(key)
	if (!e) throw new Error(`no entry ${key}`)
	return e
}

const FIREWALL_ACTIONS = [
	"WINDOWS-FIREWALL-APP-BLOCK-COPILOT-ACTION",
	"WINDOWS-FIREWALL-APP-UNBLOCK-COPILOT-ACTION",
	"WINDOWS-FIREWALL-IP-BLOCK-COPILOT-ACTION",
	"WINDOWS-FIREWALL-IP-UNBLOCK-COPILOT-ACTION"
]

describe("catalogue: counts", () => {
	const model = buildCatalog(fixtureSources())

	it("lists every app in the backend's order with its count and breakdown", () => {
		expect(model.apps.map(a => [a.id, a.entries.length])).toEqual([
			["copilot_actions", 44],
			["velociraptor", 116],
			["virustotal", 1],
			["opencti", 1],
			["socfortress_ti", 1],
			["epss", 1],
			["wazuh", 3],
			["copilot", 13],
			["playbooks", 18],
			["utilities", 7]
		])
		expect(model.entries).toHaveLength(205)
		expect(breakdownText(app(model, "copilot_actions"))).toBe("Windows 26 · Linux 18")
		expect(breakdownText(app(model, "velociraptor"))).toBe("Collect 111 (Windows 75 · Linux 24 · macOS 12) · Respond 5 (Commands 3 · Isolation 2)")
		expect(breakdownText(app(model, "copilot"))).toBe("Investigate 5 · Write back 8")
		expect(breakdownText(app(model, "playbooks"))).toBe("Starter templates 17 · Saved playbooks 1")
		expect(breakdownText(app(model, "wazuh"))).toBe("")
	})

	it("expands the catalogue blocks instead of listing them bare, and every key is unique", () => {
		for (const t of ["copilot_action", "velociraptor_collect", "velociraptor_command", "velociraptor_quarantine", "subplaybook"]) {
			expect(model.byKey.has(`node:${t}`), t).toBe(false)
		}
		const keys = model.entries.map(e => e.key)
		expect(new Set(keys).size).toBe(keys.length)
		expect(model.byKey.size).toBe(keys.length)
	})

	it("suffixes a duplicated key and puts an unknown app's blocks under Other", () => {
		const nt = nodeTypesData()
		const shiny = { ...must(nt.node_types.find(t => t.type === "format")), type: "shiny", label: "Shiny", app: "shiny_new" }
		const bare = { ...must(nt.node_types.find(t => t.type === "format")), type: "bare", label: "Bare", app: null }
		nt.node_types.push(shiny, bare)
		const actions = actionsData()
		actions.actions.push({ ...actions.actions[0] })
		const m = buildCatalog(fixtureSources({ nodeTypes: loaded(nt), actions: loaded(actions) }))
		expect(app(m, OTHER_APP_ID).entries.map(e => e.key).sort()).toEqual(["node:bare", "node:shiny"])
		expect(m.apps.at(-1)?.id).toBe(OTHER_APP_ID)
		const dup = actions.actions[0].name
		expect(m.byKey.has(`copilot-actions:${dup}`)).toBe(true)
		expect(m.byKey.has(`copilot-actions:${dup}#2`)).toBe(true)
		// Other is listed only when something lands in it
		expect(model.apps.some(a => a.id === OTHER_APP_ID)).toBe(false)
	})

	it("lists nothing before the node types arrive, and the plain apps while the other answers load", () => {
		expect(buildCatalog(fixtureSources({ nodeTypes: { data: null, loading: true, error: null } })).apps).toEqual([])
		const pending = { data: null, loading: true, error: null }
		const m = buildCatalog(fixtureSources({ actions: pending, artifacts: pending, library: pending }))
		expect(app(m, "copilot_actions").entries).toHaveLength(0)
		expect(app(m, "velociraptor").entries).toHaveLength(5)
		expect(app(m, "copilot").entries).toHaveLength(13)
	})
})

describe("catalogue: presets", () => {
	const model = buildCatalog(fixtureSources())

	it("presets a CoPilot Action with its name, defaults and the run's host", () => {
		const e = entry(model, "copilot-actions:WINDOWS-FIREWALL-IP-BLOCK-COPILOT-ACTION")
		expect(e.nodeType).toBe("copilot_action")
		expect(e.displayName).toBe("Firewall IP block")
		expect(e.identifier).toBe("WINDOWS-FIREWALL-IP-BLOCK-COPILOT-ACTION")
		expect(e.preset.bindings.action_name).toBe("WINDOWS-FIREWALL-IP-BLOCK-COPILOT-ACTION")
		expect(e.preset.bindings.hostname).toEqual({ entity: "host" })
		expect(e.preset.params).toEqual({ Direction: "Inbound" })
		expect(e.preset.bindings.parameters).toBe("{\"Direction\":\"Inbound\"}")
		expect(e.requiredRole).toBe("admin_or_responder")
		expect(e.os).toBe("Windows")
		expect(entryBadges(e).map(b => b.word)).toEqual(["Needs approval · admin or responder", "2 parameters (1 required)"])
	})

	it("gives the inspector's action picker the same parameter defaults as the browser's preset", () => {
		const a = must(actionsData().actions.find(x => x.name === "WINDOWS-FIREWALL-IP-BLOCK-COPILOT-ACTION"))
		expect(actionDefaultParams(a)).toEqual(entry(model, "copilot-actions:WINDOWS-FIREWALL-IP-BLOCK-COPILOT-ACTION").preset.params)
		expect(actionParamsJson(actionDefaultParams(a))).toBe("{\"Direction\":\"Inbound\"}")
		expect(actionDefaultParams(undefined)).toEqual({})
		expect(actionDefaultParams({ parameters: [{ name: "x", default: "" }, { name: "n", default: 3 }] as never })).toEqual({ n: "3" })
	})

	it("presets an artifact collection with its artifact", () => {
		const e = entry(model, "velociraptor:collect:Windows.System.Pslist")
		expect(e.nodeType).toBe("velociraptor_collect")
		expect(e.preset.bindings.artifact_name).toBe("Windows.System.Pslist")
		expect(e.preset.bindings.hostname).toEqual({ entity: "host" })
		expect(e.groupPath).toEqual(["Collect", "Windows", "System"])
		expect(entryBadges(e).map(b => b.word)).toContain("Analyst allowlist")
		expect(entryBadges(e).map(b => b.word)).toContain("Untrusted output")
	})

	it("lists three shells and two isolation actions, never presetting a command", () => {
		const commands = model.entries.filter(e => e.nodeType === "velociraptor_command")
		expect(commands.map(e => [e.displayName, e.preset.bindings.shell, e.os])).toEqual([
			["Run PowerShell", "Windows.System.PowerShell", "Windows"],
			["Run cmd", "Windows.System.CmdShell", "Windows"],
			["Run Bash", "Linux.Sys.BashShell", "Linux"]
		])
		for (const e of commands) expect(e.preset.bindings.command).toBe("")
		const isolation = model.entries.filter(e => e.nodeType === "velociraptor_quarantine")
		expect(isolation.map(e => [e.displayName, e.preset.bindings.action])).toEqual([
			["Quarantine host", "quarantine"],
			["Release host", "remove_quarantine"]
		])
		for (const e of [...commands, ...isolation]) expect(e.risk).toBe("change")
	})

	it("presets a playbook, which reads as running its blocks, never as read-only", () => {
		const e = entry(model, "playbooks:template:host-triage")
		expect(e.preset.bindings.playbook).toBe("template:host-triage")
		expect(e.risk).toBe("playbook")
		const words = entryBadges(e).map(b => b.word)
		expect(words).toContain("Runs its blocks · approvals still apply")
		expect(words).toContain("4 blocks")
		expect(words).toContain("Template")
		expect(words).not.toContain("Read-only")
		expect(entry(model, "playbooks:2").meta.author).toBe("analyst1")
	})

	it("fills the default bindings the canvas used to", () => {
		const search = must(nodeTypesData().node_types.find(t => t.type === "event_search"))
		expect(defaultBindings(search)).toEqual({ source_name: "", query: "", timerange: "24h" })
		const vt = must(nodeTypesData().node_types.find(t => t.type === "virustotal_ioc"))
		expect(defaultBindings(vt)).toEqual({ ioc: "" })
	})

	it("deep-clones a preset and drops blank parameter values", () => {
		const e = entry(model, "copilot-actions:WINDOWS-FIREWALL-IP-BLOCK-COPILOT-ACTION")
		const p = applyPreset(e)
		;(p.bindings.hostname as { entity: string }).entity = "ip"
		p.params.Direction = "Outbound"
		expect(e.preset.bindings.hostname).toEqual({ entity: "host" })
		expect(e.preset.params.Direction).toBe("Inbound")
		expect(actionParamsJson({ a: "1", b: "", c: "  " })).toBe("{\"a\":\"1\"}")
		expect(actionParamsJson({ a: "" })).toBe("")
		expect(veloParamsJson({ a: "1", b: "" })).toBe("{\"env\":[{\"key\":\"a\",\"value\":\"1\"}]}")
		expect(veloParamsJson({})).toBe("")
	})
})

describe("catalogue: display names", () => {
	it("strips the OS prefix and the suffix and keeps acronyms", () => {
		expect(actionDisplayName("WINDOWS-FIREWALL-IP-BLOCK-COPILOT-ACTION")).toBe("Firewall IP block")
		expect(actionDisplayName("LINUX-UFW-IP-UNBLOCK-COPILOT-ACTION")).toBe("UFW IP unblock")
		expect(actionDisplayName("LINUX-SSH-X")).toBe("SSH x")
		expect(actionDisplayName("WINDOWS--COPILOT-ACTION").length).toBeGreaterThan(0)
		expect(actionDisplayName("")).toBe("")
	})

	it("prefers the backend's display name and falls back when it is empty", () => {
		const actions = actionsData()
		actions.actions[0].display_name = "From the backend"
		actions.actions[1].display_name = ""
		const m = buildCatalog(fixtureSources({ actions: loaded(actions) }))
		expect(entry(m, `copilot-actions:${actions.actions[0].name}`).displayName).toBe("From the backend")
		expect(entry(m, `copilot-actions:${actions.actions[1].name}`).displayName).toBe(actionDisplayName(actions.actions[1].name))
	})

	it("never ends a name or a status in an ellipsis", () => {
		const m = buildCatalog(fixtureSources())
		const texts = [...m.entries.map(e => e.displayName), ...m.apps.flatMap(a => [a.statusText, ...a.notes])]
		for (const t of texts) expect(t, t).not.toMatch(/(?:…|\.\.\.)$/)
	})
})

describe("catalogue: search", () => {
	const model = buildCatalog(fixtureSources())
	const top = (q: string, n: number) => searchCatalog(model.entries, q).slice(0, n).map(h => h.entry.identifier) // rb-allow-slice: test

	it("ranks the four firewall actions first, then Firewall Rules, then the rest", () => {
		const hits = searchCatalog(model.entries, "firewall")
		expect(hits.slice(0, 4).map(h => h.entry.identifier).sort()).toEqual(FIREWALL_ACTIONS) // rb-allow-slice: test
		expect(new Set(hits.slice(0, 4).map(h => h.entry.displayName)).size).toBe(4) // rb-allow-slice: test
		expect(hits[4].entry.identifier).toBe("Windows.Sys.FirewallRules")
		const ids = hits.map(h => h.entry.identifier)
		expect(ids.indexOf("WINDOWS-ENSURE-FIREWALL-ENABLED-COPILOT-ACTION")).toBeGreaterThan(4)
		const ufw = hits.find(h => h.entry.identifier === "LINUX-ENSURE-UFWENABLED-COPILOT-ACTION")
		expect(ufw?.score).toBe(2) // found by its description only
	})

	it("finds the same four from a prefix or a one-letter typo", () => {
		for (const q of ["firewal", "frewall", "firewll"]) expect(top(q, 4).sort(), q).toEqual(FIREWALL_ACTIONS)
	})

	it("finds both Pslist artifacts with their OS, above any near miss", () => {
		const hits = searchCatalog(model.entries, "Pslist")
		expect(hits.slice(0, 2).map(h => [h.entry.identifier, h.entry.os, h.score])).toEqual([ // rb-allow-slice: test
			["Windows.System.Pslist", "Windows", 10],
			["Linux.Sys.Pslist", "Linux", 10]
		])
		// MacOS.System.Users has a UserPlistGlob parameter: one edit from "pslist", at half weight
		for (const h of hits.slice(2)) expect(h.score, h.entry.identifier).toBeLessThan(5)
	})

	it("finds an action by a parameter name and by a description word", () => {
		expect(top("targethash", 1)).toEqual(["WINDOWS-KILL-PROCESS-BYHASH-COPILOT-ACTION"])
		const byDesc = searchCatalog(model.entries, "uncomplicated").map(h => h.entry.identifier)
		expect(byDesc).toContain("LINUX-ENSURE-UFWENABLED-COPILOT-ACTION")
	})

	it("requires every token", () => {
		const hits = searchCatalog(model.entries, "firewall linux")
		expect(hits.length).toBeGreaterThan(0)
		expect(hits.filter(h => h.entry.os === "Windows")).toEqual([])
	})

	it("never matches a short token fuzzily", () => {
		expect(searchCatalog(model.entries, "fyre")).toEqual([])
		expect(withinOne("frewall", "firewall")).toBe(true)
		expect(withinOne("fyrewoll", "firewall")).toBe(false)
	})

	it("finds a name with a hidden character and says so", () => {
		const actions = actionsData()
		actions.actions[0].display_name = `Fire${ZWSP}wall audit`
		const m = buildCatalog(fixtureSources({ actions: loaded(actions) }))
		const hit = searchCatalog(m.entries, "firewall audit")
		expect(hit.map(h => h.entry.identifier)).toEqual([actions.actions[0].name])
		expect(entryBadges(hit[0].entry).map(b => b.word)).toContain("Hidden characters")
	})

	it("returns every entry in order for a blank query", () => {
		const hits = searchCatalog(model.entries, "   ")
		expect(hits.map(h => h.entry.key)).toEqual(model.entries.map(e => e.key))
	})
})

describe("catalogue: facets and highlight", () => {
	const model = buildCatalog(fixtureSources())
	const all = searchCatalog(model.entries, "")

	it("counts each group with the other groups' filters only", () => {
		const sel: FacetSelection = { ...NO_FACETS, os: ["Windows"] }
		const counts = facetCounts(all, sel, [])
		expect(counts.os.Linux).toBe(model.entries.filter(e => e.os === "Linux").length)
		expect(counts.os.Windows).toBe(model.entries.filter(e => e.os === "Windows").length)
		// risk counts follow the OS filter
		expect(counts.risk.change).toBe(model.entries.filter(e => e.os === "Windows" && e.risk === "change").length)
	})

	it("oRs within a group, ANDs across groups, and keeps the OS facet strict", () => {
		const both = applyFacets(all, { ...NO_FACETS, os: ["Windows", "Linux"] }, [])
		expect(both.every(h => h.entry.os === "Windows" || h.entry.os === "Linux")).toBe(true)
		const win = applyFacets(all, { ...NO_FACETS, os: ["Windows"] }, [])
		expect(win.some(h => h.entry.os === "Any")).toBe(false)
		const winChange = applyFacets(all, { ...NO_FACETS, os: ["Windows"], risk: ["change"] }, [])
		expect(winChange.every(h => h.entry.os === "Windows" && h.entry.risk === "change")).toBe(true)
		expect(winChange.length).toBe(26 + 2)
	})

	it("hides unavailable entries on request, and favourites-only uses the set", () => {
		const nt = nodeTypesData()
		const vt = must(nt.node_types.find(t => t.type === "virustotal_ioc"))
		vt.available = false
		vt.unavailable_reason = "VirusTotal connector is not configured"
		const m = buildCatalog(fixtureSources({ nodeTypes: loaded(nt) }))
		const hits = searchCatalog(m.entries, "")
		expect(facetCounts(hits, NO_FACETS, []).unavailable).toBe(1)
		expect(facetCounts(all, NO_FACETS, []).unavailable).toBe(0)
		expect(applyFacets(hits, { ...NO_FACETS, availableOnly: true }, []).some(h => h.entry.nodeType === "virustotal_ioc")).toBe(false)
		const e = entry(m, "node:virustotal_ioc")
		expect(e.available).toBe(false)
		expect(e.unavailableReason).toBe("VirusTotal connector is not configured")
		const favs = ["node:virustotal_ioc", "node:epss_cve"]
		expect(applyFacets(hits, { ...NO_FACETS, favouritesOnly: true }, favs).map(h => h.entry.key)).toEqual(["node:virustotal_ioc", "node:epss_cve"])
		expect(facetCounts(hits, NO_FACETS, favs).favourites).toBe(2)
	})

	it("highlights matches as segments that rejoin to the text", () => {
		const segs = highlightSegments("Firewall IP block", ["ip", "fire"])
		expect(segs.map(s => s.text).join("")).toBe("Firewall IP block")
		expect(segs.filter(s => s.mark).map(s => s.text)).toEqual(["Fire", "IP"])
		// "İ" lower-cases to two characters: offsets would drift, so nothing is marked
		expect(highlightSegments("İstanbul", ["stan"])).toEqual([{ text: "İstanbul", mark: false }])
		expect(highlightSegments("", ["a"])).toEqual([])
	})
})

describe("catalogue: app status", () => {
	it("says Velociraptor is degraded with its reason, or simulated", () => {
		const m = buildCatalog(fixtureSources())
		const v = app(m, "velociraptor")
		expect(v.status).toBe("degraded")
		expect(v.statusText).toBe(`Degraded: ${artifactsData().degraded_reason}`)
		const sim = artifactsData()
		sim.degraded = false
		sim.source = "simulated"
		expect(app(buildCatalog(fixtureSources({ artifacts: loaded(sim) })), "velociraptor").status).toBe("simulated")
		const live = artifactsData()
		live.degraded = false
		live.source = "live"
		expect(app(buildCatalog(fixtureSources({ artifacts: loaded(live) })), "velociraptor").statusText).toBe("Ready")
	})

	it("keeps a stale CoPilot Actions inventory ready with its reason, and says when it isn't configured", () => {
		const stale = actionsData()
		stale.status_reason = "Showing the inventory read 2 hours ago"
		const a = app(buildCatalog(fixtureSources({ actions: loaded(stale) })), "copilot_actions")
		expect(a.status).toBe("ready")
		expect(a.notes).toEqual(["Showing the inventory read 2 hours ago"])
		const off = { ...actionsData(), actions: [], status: "not_configured" as const, status_reason: "COPILOT_API_KEY is not set" }
		const b = app(buildCatalog(fixtureSources({ actions: loaded(off) })), "copilot_actions")
		expect(b.status).toBe("not_configured")
		expect(b.statusText).toBe("Not configured: COPILOT_API_KEY is not set")
	})

	it("says Loading, or Couldn't load with a Retry, while an answer is missing", () => {
		const loading = app(buildCatalog(fixtureSources({ actions: { data: null, loading: true, error: null } })), "copilot_actions")
		expect([loading.status, loading.statusText]).toEqual(["loading", "Loading"])
		const failed = app(buildCatalog(fixtureSources({ actions: { data: null, loading: false, error: "boom" } })), "copilot_actions")
		expect([failed.status, failed.statusText, failed.retry]).toEqual(["error", "Couldn't load: boom", "actions"])
		const refresh = app(buildCatalog(fixtureSources({ actions: { data: actionsData(), loading: false, error: "boom" } })), "copilot_actions")
		expect(refresh.status).toBe("ready")
		expect(refresh.notes).toEqual(["Couldn't refresh: boom"])
	})

	it("lets the source's own state speak over an apps[] 'unknown' (loading, failed with Retry, degraded)", () => {
		const nt = nodeTypesData()
		for (const a of must(nt.apps)) {
			if (a.id === "velociraptor" || a.id === "copilot_actions") {
				a.status = "unknown"
				a.reason = "Couldn't check the connector"
			}
		}
		const failed = app(buildCatalog(fixtureSources({ nodeTypes: loaded(nt), artifacts: { data: null, loading: false, error: "boom" } })), "velociraptor")
		expect([failed.status, failed.statusText, failed.retry]).toEqual(["error", "Couldn't load: boom", "artifacts"])
		const degraded = app(buildCatalog(fixtureSources({ nodeTypes: loaded(nt) })), "velociraptor")
		expect([degraded.status, degraded.statusText]).toEqual(["degraded", `Degraded: ${artifactsData().degraded_reason}`])
		const loading = app(buildCatalog(fixtureSources({ nodeTypes: loaded(nt), actions: { data: null, loading: true, error: null } })), "copilot_actions")
		expect(loading.status).toBe("loading")
		const unavailable = { ...actionsData(), actions: [], status: "unavailable" as const, status_reason: "The inventory could not be read" }
		const un = app(buildCatalog(fixtureSources({ nodeTypes: loaded(nt), actions: loaded(unavailable) })), "copilot_actions")
		expect([un.status, un.retry]).toEqual(["error", "actions"])
		// only where it would otherwise read Ready does "unknown" show
		const fine = app(buildCatalog(fixtureSources({ nodeTypes: loaded(nt) })), "copilot_actions")
		expect([fine.status, fine.statusText]).toEqual(["unknown", "Status unknown: Couldn't check the connector"])
	})

	it("offers a Retry when a refresh failed over good data", () => {
		const a = app(buildCatalog(fixtureSources({ library: { data: libraryData(), loading: false, error: "boom" } })), "playbooks")
		expect(a.status).toBe("ready")
		expect(a.notes).toEqual(["Couldn't refresh: boom"])
		expect(a.retry).toBe("library")
	})

	it("passes an apps[] not-configured status and reason through", () => {
		const nt = nodeTypesData()
		const o = must(must(nt.apps).find(a => a.id === "opencti"))
		o.status = "not_configured"
		o.reason = "OpenCTI connector is not configured"
		const a = app(buildCatalog(fixtureSources({ nodeTypes: loaded(nt) })), "opencti")
		expect(a.statusText).toBe("Not configured: OpenCTI connector is not configured")
		expect(a.entries).toHaveLength(1)
	})
})

describe("catalogue: browser rows", () => {
	const model = buildCatalog(fixtureSources())
	const all = searchCatalog(model.entries, "")
	const rows = (over: Partial<Parameters<typeof browserRows>[2]> = {}, hits = all, overrides: Record<string, boolean> = {}) =>
		browserRows(model.apps, hits, {
			mode: "app",
			filtering: false,
			isOpen: (a, shown) => appOpen(a, shown, overrides, over.filtering ?? false),
			favourites: [],
			recents: [],
			byKey: model.byKey,
			...over
		})

	it("starts with every app closed but the small ones", () => {
		const r = rows()
		const headers = r.filter(x => x.kind === "app")
		expect(headers).toHaveLength(10)
		const open = headers.filter(x => x.kind === "app" && x.open).map(x => (x.kind === "app" ? x.app.id : ""))
		expect(open).toEqual(["virustotal", "opencti", "socfortress_ti", "epss", "wazuh"])
		expect(r.filter(x => x.kind === "entry")).toHaveLength(7)
	})

	it("opens Velociraptor into sections and all 116 rows, and passes the virtual threshold with CoPilot Actions", () => {
		const r = rows({}, all, { velociraptor: true })
		const velo = r.filter(x => x.kind === "entry" && x.appId === "velociraptor")
		expect(velo).toHaveLength(116)
		expect(r.some(x => x.kind === "section" && x.label === "Collect › Windows › System")).toBe(true)
		expect(r.some(x => x.kind === "section" && x.label === "Respond › Commands" && x.count === 3)).toBe(true)
		expect(rows({}, all, { velociraptor: true, copilot_actions: true }).length).toBeGreaterThan(VIRTUAL_ROWS)
		const keys = r.map(x => x.key)
		expect(new Set(keys).size).toBe(keys.length)
	})

	it("searching skips apps without hits and drops sections; By action lists an unready app's status, then entries", () => {
		const hits = searchCatalog(model.entries, "firewall")
		const r = rows({ filtering: true }, hits)
		expect(r.some(x => x.kind === "section")).toBe(false)
		const apps = r.filter(x => x.kind === "app").map(x => (x.kind === "app" ? x.app.id : ""))
		expect(apps).toEqual(["copilot_actions", "velociraptor"])
		const flat = rows({ mode: "action", filtering: true }, hits)
		// Velociraptor is degraded in the fixture: By action has no header to say so, so a status row does
		expect(flat[0]).toMatchObject({ kind: "status", key: "status:velociraptor", named: true })
		expect(flat.slice(1).every(x => x.kind === "entry")).toBe(true) // rb-allow-slice: test
		expect(flat.filter(x => x.kind === "entry")).toHaveLength(hits.length)
		const az = rows({ mode: "action" }).filter(x => x.kind === "entry")
		const names = az.map(x => (x.kind === "entry" ? x.entry.displayName : ""))
		expect(names).toEqual([...names].sort((a, b) => a.localeCompare(b, undefined, { numeric: true, sensitivity: "base" })))
	})

	it("pins favourites and recents only without a query, skipping keys not loaded", () => {
		const favourites = ["node:epss_cve", "copilot-actions:NOT-LOADED-YET"]
		const recents = ["velociraptor:collect:Windows.System.Pslist"]
		const r = rows({ favourites, recents })
		expect(r[0]).toMatchObject({ kind: "pin", key: "pin:fav", count: 1 })
		expect(r[1]).toMatchObject({ kind: "entry", key: "fav:node:epss_cve" })
		expect(r[2]).toMatchObject({ kind: "pin", key: "pin:recent", count: 1 })
		expect(r[3]).toMatchObject({ kind: "entry", key: "recent:velociraptor:collect:Windows.System.Pslist" })
		expect(rows({ favourites, recents, filtering: true }).some(x => x.kind === "pin")).toBe(false)
		const keys = r.map(x => x.key)
		expect(new Set(keys).size).toBe(keys.length)
	})

	it("shows a status row in an open app that has nothing to list yet", () => {
		const m = buildCatalog(fixtureSources({ actions: { data: null, loading: false, error: "boom" } }))
		const r = browserRows(m.apps, searchCatalog(m.entries, ""), {
			mode: "app",
			filtering: false,
			isOpen: (a, shown) => appOpen(a, shown, {}, false),
			favourites: [],
			recents: [],
			byKey: m.byKey
		})
		expect(r[0]).toMatchObject({ kind: "app", key: "app:copilot_actions", open: true })
		expect(r[1]).toMatchObject({ kind: "status", key: "status:copilot_actions" })
		expect(r[1]).not.toHaveProperty("named")
	})

	it("keeps a loading app closed, so it doesn't open empty and close itself when its list arrives", () => {
		const loading = buildCatalog(fixtureSources({ actions: { data: null, loading: true, error: null }, library: { data: null, loading: true, error: null } }))
		const ca = app(loading, "copilot_actions")
		expect(appOpen(ca, 0, {}, false)).toBe(false)
		expect(appOpen(app(loading, "playbooks"), 0, {}, false)).toBe(false)
		expect(appCountKnown(ca)).toBe(false)
		const done = buildCatalog(fixtureSources())
		expect(appOpen(app(done, "copilot_actions"), 44, {}, false)).toBe(false)
		expect(appCountKnown(app(done, "copilot_actions"))).toBe(true)
		// a failed list is open (its Retry shows) but has no count either
		const failed = app(buildCatalog(fixtureSources({ actions: { data: null, loading: false, error: "boom" } })), "copilot_actions")
		expect(appOpen(failed, 0, {}, false)).toBe(true)
		expect(appCountKnown(failed)).toBe(false)
		// an app with no entries that is simply empty still says 0
		expect(appCountKnown({ status: "ready", entries: [] })).toBe(true)
	})

	it("by action, names every app that can't simply be used, with its Retry", () => {
		const m = buildCatalog(fixtureSources({ actions: { data: null, loading: false, error: "boom" } }))
		const r = browserRows(m.apps, searchCatalog(m.entries, ""), {
			mode: "action",
			filtering: false,
			isOpen: () => true,
			favourites: [],
			recents: [],
			byKey: m.byKey
		})
		const status = r.filter(x => x.kind === "status")
		expect(status.map(x => (x.kind === "status" ? [x.app.id, x.app.status, x.app.retry, x.named] : null))).toEqual([
			["copilot_actions", "error", "actions", true],
			["velociraptor", "degraded", null, true]
		])
		expect(r.slice(0, 2).every(x => x.kind === "status")).toBe(true) // rb-allow-slice: test
		expect(r.filter(x => x.kind === "entry")).toHaveLength(m.entries.length)
	})
})

describe("browser preferences", () => {
	beforeEach(() => {
		localStorage.clear()
		resetMemoryPrefs()
	})
	afterEach(() => vi.restoreAllMocks())

	it("keeps favourites and recents per user, refusing a 15th star", () => {
		let favs: string[] = []
		for (let i = 0; i < 14; i++) favs = toggleFavourite(favs, `k${i}`).list
		const refused = toggleFavourite(favs, "k14")
		expect(refused.refused).toBe(true)
		expect(refused.list).toHaveLength(14)
		writeFavourites("ana", favs)
		expect(readFavourites("ana")).toEqual(favs)
		expect(readFavourites("bob")).toEqual([])
		expect(toggleFavourite(favs, "k3").list).not.toContain("k3")
		let recents: string[] = []
		for (let i = 0; i < 10; i++) recents = pushRecent(recents, `r${i}`)
		recents = pushRecent(recents, "r5")
		expect(recents).toHaveLength(8)
		expect(recents[0]).toBe("r5")
		expect(recents.filter(k => k === "r5")).toHaveLength(1)
		writeRecents("ana", recents)
		expect(readRecents("ana")).toEqual(recents)
	})

	it("falls back to memory when storage throws, and never throws itself", () => {
		vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
			throw new Error("denied")
		})
		vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
			throw new Error("denied")
		})
		expect(readFavourites("ana")).toEqual([])
		expect(readLayout("ana")).toEqual({})
		expect(readViewPrefs("ana")).toEqual({ mode: "app", descriptions: "short", openApps: {} })
		writeFavourites("ana", ["node:epss_cve"])
		expect(readFavourites("ana")).toEqual(["node:epss_cve"])
		writeLayout("ana", { leftWidth: 500 })
		expect(readLayout("ana").leftWidth).toBe(500)
	})

	it("reads corrupt or mistyped values as defaults and keeps unknown layout keys", () => {
		localStorage.setItem("rb.catalog.favs.ana", "{not json")
		localStorage.setItem("rb.catalog.view.v1.ana", JSON.stringify({ mode: "grid", descriptions: 3, openApps: { a: true, b: "yes" } }))
		expect(readFavourites("ana")).toEqual([])
		expect(readViewPrefs("ana")).toEqual({ mode: "app", descriptions: "short", openApps: { a: true } })
		localStorage.setItem("rb.layout.v1.ana", JSON.stringify({ rightWidth: 420, leftWidth: 9999 }))
		expect(readLayout("ana")).toEqual({ rightWidth: 420, leftWidth: 640 })
		writeLayout("ana", { leftWidth: 400 })
		expect(JSON.parse(localStorage.getItem("rb.layout.v1.ana") || "{}")).toEqual({ rightWidth: 420, leftWidth: 400 })
		writeViewPrefs("ana", { mode: "action", descriptions: "full", openApps: { velociraptor: true } })
		expect(readViewPrefs("ana")).toEqual({ mode: "action", descriptions: "full", openApps: { velociraptor: true } })
	})

	it("clamps and steps the pane width", () => {
		// the Console layout's left pane: 304px by default, 280 to 640
		expect(clampPaneWidth(Number.NaN)).toBe(304)
		expect(clampPaneWidth(50)).toBe(280)
		expect(clampPaneWidth(9999)).toBe(640)
		expect(clampPaneWidth("abc")).toBe(PANE_WIDTH.def)
		expect(stepWidth(380, "ArrowRight", PANE_WIDTH)).toBe(396)
		expect(stepWidth(280, "ArrowLeft", PANE_WIDTH)).toBe(280)
		expect(stepWidth(380, "Home", PANE_WIDTH)).toBe(280)
		expect(stepWidth(380, "End", PANE_WIDTH)).toBe(640)
		expect(stepWidth(380, "a", PANE_WIDTH)).toBeNull()
	})
})

// The main loop's live check (verify_D04.py) dumps the backend's four answers into RB_CATALOG_LIVE_DIR and
// runs this block against them: the acceptance's counts and searches on the real data.
const LIVE_DIR = process.env.RB_CATALOG_LIVE_DIR
describe("catalogue: live answers", () => {
	it.runIf(!!LIVE_DIR)("live counts and searches match the acceptance", () => {
		const dir = LIVE_DIR as string
		const read = (name: string) => {
			const p = join(dir, name)
			expect(existsSync(p), p).toBe(true)
			return JSON.parse(readFileSync(p, "utf8"))
		}
		const src: CatalogSources = {
			nodeTypes: loaded(read("node_types.json")),
			artifacts: loaded(read("artifacts.json")),
			actions: loaded(read("copilot_actions.json")),
			library: loaded(read("library.json"))
		}
		const m = buildCatalog(src)
		const lib = must(src.library.data)
		expect(app(m, "copilot_actions").entries).toHaveLength(44)
		expect(breakdownText(app(m, "copilot_actions"))).toBe("Windows 26 · Linux 18")
		expect(app(m, "velociraptor").entries).toHaveLength(116)
		expect(breakdownText(app(m, "velociraptor"))).toBe("Collect 111 (Windows 75 · Linux 24 · macOS 12) · Respond 5 (Commands 3 · Isolation 2)")
		expect(app(m, "wazuh").entries).toHaveLength(3)
		expect(app(m, "copilot").entries).toHaveLength(13)
		expect(app(m, "playbooks").entries).toHaveLength(lib.templates.length + lib.playbooks.length)
		for (const id of ["virustotal", "opencti", "socfortress_ti", "epss"]) expect(app(m, id).entries, id).toHaveLength(1)
		if (src.artifacts.data?.degraded) expect(app(m, "velociraptor").statusText).toBe(`Degraded: ${src.artifacts.data.degraded_reason}`)

		const fw = searchCatalog(m.entries, "firewall").slice(0, 4).map(h => h.entry.identifier) // rb-allow-slice: test
		expect(fw.sort()).toEqual(FIREWALL_ACTIONS)
		expect(searchCatalog(m.entries, "firewal").slice(0, 4).map(h => h.entry.identifier).sort()).toEqual(FIREWALL_ACTIONS) // rb-allow-slice: test
		const ps = searchCatalog(m.entries, "Pslist").slice(0, 2).map(h => h.entry.identifier).sort() // rb-allow-slice: test
		expect(ps).toEqual(["Linux.Sys.Pslist", "Windows.System.Pslist"])
		expect(searchCatalog(m.entries, "targethash")[0].entry.identifier).toBe("WINDOWS-KILL-PROCESS-BYHASH-COPILOT-ACTION")
		expect(searchCatalog(m.entries, "uncomplicated").map(h => h.entry.identifier)).toContain("LINUX-ENSURE-UFWENABLED-COPILOT-ACTION")
		for (const e of m.entries) expect(e.displayName.trim().length, e.key).toBeGreaterThan(0)
	})
})

describe("catalogue: library sources", () => {
	it("lists templates before saved playbooks", () => {
		const m = buildCatalog(fixtureSources())
		const pb = app(m, "playbooks").entries
		expect(pb.at(-1)?.key).toBe("playbooks:2")
		expect(pb.filter(e => e.meta.isTemplate)).toHaveLength(libraryData().templates.length)
	})
})

// D23: the Apps & Actions row and action doc name where a block sends indicators (R08's egress fields).
describe("catalogue: egress (D23)", () => {
	function withEgress(destinations: string[]) {
		const nt = nodeTypesData()
		const vt = must(nt.node_types.find(t => t.type === "virustotal_ioc"))
		vt.egress = "indicator"
		vt.egress_to = destinations
		return buildCatalog(fixtureSources({ nodeTypes: loaded(nt) }))
	}

	it("shows a VirusTotal action's egress line, and none on a block that keeps its data", () => {
		const m = withEgress(["VirusTotal"])
		const e = entry(m, "node:virustotal_ioc")
		expect(e.egress).toEqual({ what: "indicators", to: ["VirusTotal"] })
		const badge = entryBadges(e).find(b => b.key === "egress")
		expect(badge).toEqual({ key: "egress", icon: "carbon:data-share", word: "Sends indicators to: VirusTotal", tone: "warning" })
		expect(e.hiddenChars).toBe(false)
		const es = entry(m, "node:event_search")
		expect(es.egress).toBeNull()
		expect(entryBadges(es).some(b => b.key === "egress")).toBe(false)
	})

	it("flags a destination that carries a hidden character", () => {
		const e = entry(withEgress([`Virus${String.fromCharCode(0x202E)}Total`]), "node:virustotal_ioc")
		expect(e.hiddenChars).toBe(true)
		const words = entryBadges(e).map(b => b.word)
		expect(words).toContain("Hidden characters")
		expect(words).toContain("Sends indicators to: Virus\u27E8U+202E\u27E9Total")
	})
})
