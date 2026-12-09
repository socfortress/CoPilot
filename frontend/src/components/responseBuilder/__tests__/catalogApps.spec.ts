/**
 * The catalogue's D05 additions: auto-name slugs (section 3.5) for the output datapaths, typed outputs
 * from /node-types (D13) with the output_fields fallback, the URL's entry lookups, the Apps page's tabs
 * and risk counts, and the one-app list the page shows.
 */
import type { CatalogApp, CatalogEntry, CatalogModel, CatalogSources, SearchHit } from "../catalog"
import { existsSync, readFileSync } from "node:fs"
import { join } from "node:path"
import { describe, expect, it } from "vitest"
import {
	actionDisplayName,
	appBucket,
	appTabCounts,
	autoNameSlug,
	browserRows,
	buildCatalog,
	entryOutputs,
	entryRef,
	exampleDatapath,
	findEntry,
	riskCounts,
	searchCatalog,
	SLUG_MAX,
	snakeCase
} from "../catalog"
import { artifactsData, fixtureSources, loaded } from "./fixtures/catalogSources"
import { nodeTypesD13 } from "./fixtures/d13"

const ZWSP = String.fromCharCode(0x200B)

function app(model: { apps: CatalogApp[] }, id: string): CatalogApp {
	const a = model.apps.find(x => x.id === id)
	if (!a) throw new Error(`no app ${id}`)
	return a
}

function entry(model: CatalogModel, key: string): CatalogEntry {
	const e = model.byKey.get(key)
	if (!e) throw new Error(`no entry ${key}`)
	return e
}

function slugOf(nodeType: string, identifier: string, displayName = identifier): string {
	return autoNameSlug({ nodeType, identifier, displayName })
}

describe("catalogue: auto-name slugs", () => {
	it("follows section 3.5 for every kind of block", () => {
		expect(slugOf("virustotal_ioc", "virustotal_ioc")).toBe("virustotal_reputation")
		expect(slugOf("copilot_action", "WINDOWS-FIREWALL-IP-BLOCK-COPILOT-ACTION")).toBe("firewall_ip_block")
		expect(slugOf("velociraptor_collect", "Windows.System.Pslist")).toBe("collect_pslist")
		expect(slugOf("velociraptor_collect", "Windows.Network.NetstatEnriched")).toBe("collect_netstat_enriched")
		expect(slugOf("velociraptor_command", "Windows.System.PowerShell")).toBe("run_powershell")
		expect(slugOf("velociraptor_command", "Windows.System.CmdShell")).toBe("run_cmd")
		expect(slugOf("velociraptor_command", "Linux.Sys.BashShell")).toBe("run_bash")
		expect(slugOf("velociraptor_quarantine", "quarantine")).toBe("quarantine_host")
		expect(slugOf("velociraptor_quarantine", "remove_quarantine")).toBe("release_host")
		expect(slugOf("subplaybook", "template:ioc", "IOC triage")).toBe("playbook_ioc_triage")
		expect(slugOf("alert_comment", "alert_comment")).toBe("comment_on_alert")
		expect(slugOf("decision", "decision")).toBe("decision")
	})

	it("gives every fixture entry a slug a block name can carry", () => {
		const m = buildCatalog(fixtureSources())
		for (const e of m.entries) expect(autoNameSlug(e), e.key).toMatch(/^[a-z0-9_]{1,48}$/)
	})

	it("folds accents, falls back to the type for a name with nothing ASCII, and cuts a long one to 48 with no trailing _", () => {
		expect(snakeCase("Café Résumé")).toBe("cafe_resume")
		expect(slugOf("subplaybook", "x", "Équipe rouge")).toBe("playbook_equipe_rouge")
		expect(slugOf("subplaybook", "x", "調査")).toBe("subplaybook")
		expect(slugOf("subplaybook", "x", ZWSP)).toBe("subplaybook")
		const long = slugOf("subplaybook", "x", `${"ab_".repeat(60)}end`)
		expect(long.length).toBeLessThanOrEqual(SLUG_MAX)
		expect(long.endsWith("_")).toBe(false)
		expect(slugOf("copilot_action", "-COPILOT-ACTION")).toMatch(/^[a-z0-9_]+$/)
	})

	it("writes a datapath with the first block's name", () => {
		const e = { nodeType: "virustotal_ioc", identifier: "virustotal_ioc", displayName: "VirusTotal reputation" }
		expect(exampleDatapath(e, "last_analysis_stats.malicious")).toBe("virustotal_reputation_1:last_analysis_stats.malicious")
	})

	it("leaves the action display names as they were", () => {
		expect(actionDisplayName("WINDOWS-FIREWALL-IP-BLOCK-COPILOT-ACTION")).toBe("Firewall IP block")
		expect(actionDisplayName("LINUX-UFW-IP-UNBLOCK-COPILOT-ACTION")).toBe("UFW IP unblock")
	})
})

describe("catalogue: typed outputs", () => {
	it("reads the typed table when sent, else output_fields untyped; join has none", () => {
		const m = buildCatalog(fixtureSources({ nodeTypes: loaded(nodeTypesD13()) }))
		const vt = entry(m, "node:virustotal_ioc")
		const mal = vt.outputs.find(o => o.path === "last_analysis_stats.malicious")
		expect(mal).toMatchObject({ type: "number", declared: true, optional: false })
		expect(vt.outputs.find(o => o.path === "ioc")?.contains).toEqual(["ip", "domain", "hash"])
		expect(vt.outputs.find(o => o.path === "last_analysis_stats.confirmed-timeout")?.optional).toBe(true)
		expect(entry(m, "node:opencti_ioc").outputs.find(o => o.path === "labels")?.itemFields).toEqual(["value", "color"])
		expect(entry(m, "node:join").outputs).toEqual([])
		expect(vt.taint).toBe("untrusted")
		expect(vt.requiredScopes).toEqual(["admin", "analyst"])
		expect(entry(m, "node:alert_comment").taint).toBe("propagate")

		const plain = buildCatalog(fixtureSources())
		const vt0 = entry(plain, "node:virustotal_ioc")
		expect(vt0.outputs.length).toBeGreaterThan(0)
		expect(vt0.outputs.every(o => o.type === null && !o.declared)).toBe(true)
		expect(entryOutputs({ outputs: [{ path: "", type: "string" }], output_fields: ["a"] })).toEqual([
			{ path: "a", type: null, contains: [], description: "", itemFields: [], optional: false, declared: false }
		])
	})

	it("gives an artifact its own category", () => {
		const m = buildCatalog(fixtureSources())
		expect(entry(m, "velociraptor:collect:Windows.System.Pslist").meta.category).toBe("System")
	})
})

describe("catalogue: the URL's entry lookups", () => {
	it("round-trips every entry, a duplicate by its #2 key; case-insensitive identifiers match; another app gives null", () => {
		const art = artifactsData()
		const pslist = art.artifacts.find(a => a.name === "Windows.System.Pslist")
		if (!pslist) throw new Error("fixture")
		art.artifacts.push({ ...pslist, label: "Pslist again" })
		const m = buildCatalog(fixtureSources({ artifacts: loaded(art) }))
		for (const a of m.apps) {
			for (const e of a.entries) expect(findEntry(m, a.id, entryRef(a, e)), e.key).toBe(e)
		}
		const velo = app(m, "velociraptor")
		const dup = velo.entries.filter(e => e.identifier === "Windows.System.Pslist")
		expect(dup).toHaveLength(2)
		expect(dup.map(e => entryRef(velo, e)).sort()).toEqual(["velociraptor:collect:Windows.System.Pslist", "velociraptor:collect:Windows.System.Pslist#2"])
		expect(findEntry(m, "velociraptor", "windows.system.pslist")?.identifier).toBe("Windows.System.Pslist")
		expect(findEntry(m, "wazuh", "Windows.System.Pslist")).toBeNull()
		expect(findEntry(m, "nope", "x")).toBeNull()
		expect(findEntry(m, "velociraptor", null)).toBeNull()
	})
})

describe("catalogue: the Apps page's tabs and counts", () => {
	it("buckets every status, and counts a degraded Velociraptor under Needs setup", () => {
		expect(appBucket({ status: "ready" })).toBe("ready")
		expect(appBucket({ status: "simulated" })).toBe("ready")
		expect(appBucket({ status: "not_configured" })).toBe("needs_setup")
		expect(appBucket({ status: "degraded" })).toBe("needs_setup")
		expect(appBucket({ status: "unknown" })).toBe("needs_setup")
		// SH11: each app is in exactly one of Ready and Needs setup (its card says it is loading or failed)
		expect(appBucket({ status: "loading" })).toBe("needs_setup")
		expect(appBucket({ status: "error" })).toBe("needs_setup")
		expect(appBucket({ status: "idle" })).toBe("needs_setup")
		const m = buildCatalog(fixtureSources())
		expect(appTabCounts(m.apps)).toEqual({ all: 10, ready: 9, needs_setup: 1 })
	})

	it("sums the risk counts to each app's entries", () => {
		const m = buildCatalog(fixtureSources())
		for (const a of m.apps) {
			const counts = riskCounts(a.entries)
			expect(counts.reduce((n, r) => n + r.count, 0), a.id).toBe(a.entries.length)
			expect(counts.every(r => r.count > 0)).toBe(true)
		}
		expect(riskCounts(app(m, "velociraptor").entries)).toEqual([
			{ risk: "read", count: 111 },
			{ risk: "change", count: 5 }
		])
	})
})

describe("catalogue: one app's rows (the Apps page)", () => {
	const all = (entries: CatalogEntry[]): SearchHit[] => entries.map(e => ({ entry: e, score: 0 }))
	const opts = (m: CatalogModel, over: object = {}) => ({
		mode: "app" as const,
		filtering: false,
		isOpen: () => true,
		favourites: ["node:epss_cve"],
		recents: ["node:filter"],
		byKey: m.byKey,
		scoped: true,
		...over
	})

	it("lists Velociraptor's sections and actions, with no pins and no app headers", () => {
		const m = buildCatalog(fixtureSources())
		const velo = app(m, "velociraptor")
		const rows = browserRows([velo], all(velo.entries), opts(m))
		expect(rows.some(r => r.kind === "pin" || r.kind === "app")).toBe(false)
		expect(rows.filter(r => r.kind === "entry")).toHaveLength(116)
		const sections = rows.filter(r => r.kind === "section").map(r => (r.kind === "section" ? r.label : ""))
		expect(sections.length).toBeGreaterThan(1)
		expect(sections[0].startsWith("Collect › Windows › ")).toBe(true)
		expect(sections).toContain("Respond › Commands")
		expect(sections).toContain("Respond › Isolation")
		expect(rows[0].kind).toBe("section")
	})

	it("lists A to Z by action, and says a loading app is loading", () => {
		const m = buildCatalog(fixtureSources())
		const ca = app(m, "copilot_actions")
		const rows = browserRows([ca], all(ca.entries), opts(m, { mode: "action" }))
		const names = rows.filter(r => r.kind === "entry").map(r => (r.kind === "entry" ? r.entry.displayName : ""))
		expect(names).toHaveLength(44)
		expect([...names].sort((a, b) => a.localeCompare(b, undefined, { numeric: true, sensitivity: "base" }))).toEqual(names)
		const loading = buildCatalog(fixtureSources({ actions: { data: null, loading: true, error: null } }))
		const lca = app(loading, "copilot_actions")
		const lrows = browserRows([lca], [], opts(loading))
		expect(lrows).toHaveLength(1)
		expect(lrows[0].kind).toBe("status")
	})

	it("searches within the app only", () => {
		const m = buildCatalog(fixtureSources())
		const ca = app(m, "copilot_actions")
		const hits = searchCatalog(ca.entries, "firewall")
		const rows = browserRows([ca], hits, opts(m, { filtering: true }))
		expect(rows.every(r => r.kind === "entry" && r.entry.appId === "copilot_actions")).toBe(true)
		expect(rows.length).toBeGreaterThanOrEqual(4)
	})
})

// The live check (verify_D05.py) dumps the backend's answers into RB_CATALOG_LIVE_DIR: the typed outputs D13 sends.
const LIVE_DIR = process.env.RB_CATALOG_LIVE_DIR
describe("catalogue: live typed outputs", () => {
	it.runIf(!!LIVE_DIR)("every node type's outputs parse into typed rows, VirusTotal's malicious count a number", () => {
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
		for (const t of src.nodeTypes.data?.node_types ?? []) {
			const rows = entryOutputs(t)
			expect(rows.length, t.type).toBe((t.outputs || []).length || (t.output_fields || []).length)
			if ((t.outputs || []).length) expect(rows.every(r => r.declared && r.type !== null), t.type).toBe(true)
		}
		expect(entry(m, "node:virustotal_ioc").outputs.find(o => o.path === "last_analysis_stats.malicious")?.type).toBe("number")
		for (const e of m.entries) expect(autoNameSlug(e), e.key).toMatch(/^[a-z0-9_]{1,48}$/)
	})
})
