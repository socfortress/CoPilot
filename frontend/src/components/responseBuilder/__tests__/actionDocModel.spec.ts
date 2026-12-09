/**
 * An action's documentation model (D05, actionDoc.ts): every CoPilot Action's parameters in full, an
 * artifact's OS, category and degraded line, the risk sentences (customer-visible comments, the change
 * rules), the typed output datapaths with their auto-name, the data safety of each taint, and the
 * constants mirrored from the backend checked against its source.
 * (Named apart from ActionDoc.spec.ts, the component's spec: Windows file names ignore case.)
 */
import type { CatalogApp, CatalogEntry, CatalogModel } from "../catalog"
import { readFileSync } from "node:fs"
import { join } from "node:path"
import { describe, expect, it } from "vitest"
import {
	APPROVAL_TTL_MINUTES,
	APPROVER_TEXT,
	BIND_HINT,
	buildActionDoc,
	MAX_CHANGE_BLOCKS_PER_RUN,
	MAX_COMMENTS_PER_RUN,
	MAX_WRITES_PER_RUN,
	NO_OUTPUTS,
	NO_PARAMETERS,
	REFUSES_UNTRUSTED_INPUTS,
	requiredRoleText,
	safeHttpsUrl,
	UNREVIEWED_ARTIFACT_SENTENCE
} from "../actionDoc"
import { buildCatalog, SLUG_MAX } from "../catalog"
import { actionsData, artifactsData, fixtureSources, loaded, nodeTypesData } from "./fixtures/catalogSources"
import { nodeTypesD13 } from "./fixtures/d13"

const BACKEND = join(__dirname, "../../../../../backend/app/playbooks")
const RLO = String.fromCharCode(0x202E)

function d13Model(): CatalogModel {
	return buildCatalog(fixtureSources({ nodeTypes: loaded(nodeTypesD13()) }))
}

function entryOf(model: CatalogModel, key: string): CatalogEntry {
	const e = model.byKey.get(key)
	if (!e) throw new Error(`no entry ${key}`)
	return e
}

function appOf(model: CatalogModel, id: string): CatalogApp {
	const a = model.apps.find(x => x.id === id)
	if (!a) throw new Error(`no app ${id}`)
	return a
}

function doc(model: CatalogModel, key: string) {
	const e = entryOf(model, key)
	return buildActionDoc(e, appOf(model, e.appId))
}

describe("actionDoc: VirusTotal", () => {
	it("writes each datapath with the block's auto-name, typed, optional ones flagged, and says the output is untrusted", () => {
		const d = doc(d13Model(), "node:virustotal_ioc")
		const mal = d.outputs.rows.find(r => r.key === "last_analysis_stats.malicious")
		expect(mal?.display).toBe("virustotal_reputation_1:last_analysis_stats.malicious")
		// Copy gives the path alone: no block on the canvas has a name yet, and the inspector's path box takes the path
		expect(mal?.copyText).toBe("last_analysis_stats.malicious")
		expect(mal?.typeWord).toBe("Number")
		expect(mal?.description).toBe("Engines that flagged it malicious.")
		expect(d.outputs.rows.find(r => r.key === "last_analysis_stats.confirmed-timeout")?.optional).toBe(true)
		expect(d.outputs.rows.find(r => r.key === "ioc")?.containsWords).toBe("IP address, Domain, File hash")
		expect(d.outputs.rows.find(r => r.key === "tags")?.typeWord).toBe("List · items vary")
		expect(d.safety.word).toBe("Untrusted output")
		expect(d.safety.text).toContain("fetched from VirusTotal")
		expect(d.safety.text).toContain("approver")
		expect(d.risk.sentence).toBe("Reads data; changes nothing.")
		expect(d.inputs[0].accepts).toBe("IP address, Domain, File hash")
		expect(d.params).toBeNull()
	})
})

describe("actionDoc: Comment on alert", () => {
	it("says comments are customer-visible, redacted and at most 10 per run, and that its output carries its inputs' trust", () => {
		const d = doc(d13Model(), "node:alert_comment")
		expect(d.risk.word).toBe("Writes to CoPilot")
		expect(d.risk.sentence).toContain("visible to the customer")
		expect(d.risk.sentence).toContain("at most 10 comments per run")
		expect(d.safety.word).toBe("As trusted as its inputs")
		expect(d.description).toContain("Visible to the customer")
	})
})

describe("actionDoc: CoPilot Actions", () => {
	it("lists every parameter of every action with label, name, required word, type, default, description and enum", () => {
		const m = d13Model()
		const actions = actionsData().actions
		expect(actions).toHaveLength(44)
		let total = 0
		for (const a of actions) {
			const d = doc(m, `copilot-actions:${a.name}`)
			expect(d.params, a.name).not.toBeNull()
			const rows = d.params?.rows ?? []
			expect(rows).toHaveLength(a.parameters.length)
			total += rows.length
			a.parameters.forEach((p, i) => {
				const r = rows[i]
				expect(r.label).toBe(p.label || p.name)
				expect(r.name).toBe(p.name !== (p.label || p.name) ? p.name : null)
				expect(r.required).toBe(p.required ? "Required" : "Optional")
				expect(r.type).toBe(p.type || "—")
				expect(r.default).toBe(p.default === null || p.default === undefined || p.default === "" ? "—" : String(p.default))
				expect(r.description).toBe(p.description || "—")
				expect(r.enumValues).toEqual(p.enum ? p.enum.map(String) : [])
			})
			if (!a.parameters.length) expect(d.params?.empty).toBe(NO_PARAMETERS)
			expect(d.description).toBe(a.description)
		}
		expect(total).toBe(21)
	})

	it("shows Firewall IP block's Direction default and its script, version and last update", () => {
		const d = doc(d13Model(), "copilot-actions:WINDOWS-FIREWALL-IP-BLOCK-COPILOT-ACTION")
		expect(d.params?.rows.find(r => r.label === "Direction")?.default).toBe("Inbound")
		expect(d.script?.name).toBe("windows-firewall-ip-block.ps1")
		expect(d.script?.version).toBe("1.0.0")
		expect(d.script?.lastUpdated).toBe("2025-08-22T00:00:00.000Z")
		expect(d.script?.href).toMatch(/^https:\/\/raw\.githubusercontent\.com\//)
		expect(d.identifierLabel).toBe("CoPilot Action")
		expect(d.breadcrumb).toEqual(["CoPilot Actions", "Windows", "Firewall IP block"])
	})
})

describe("actionDoc: change blocks", () => {
	it("names the approver, the per-run cap, the approval expiry, the critical-asset re-type and self-approval", () => {
		const d = doc(d13Model(), "copilot-actions:WINDOWS-FIREWALL-IP-BLOCK-COPILOT-ACTION")
		expect(d.risk.word).toBe("Needs approval")
		for (const part of ["An admin approves it, or the launcher if they hold the admin or responder role", "self-approval confirmation", "runs as the approver", "10 endpoint changes", "60 minutes", "re-types the host name", "approving your own launch"]) {
			expect(d.risk.sentence).toContain(part)
		}
		expect(d.roleText).toBe(`Any analyst can add it and launch the run. ${APPROVER_TEXT}`)
		// approve_node answers 404 to anyone but the launcher or an admin: a responder colleague can't approve
		expect(d.risk.sentence).not.toMatch(/an admin or responder approves/i)
		expect(d.roleText).not.toMatch(/an admin or responder approves/i)
		expect(d.facts.find(f => f.label === "Required role")?.value).toBe(d.roleText)
		expect(d.safety.text).toContain("endpoint's own answer")
	})

	it("names the analyst allowlist for an artifact an analyst can't collect", () => {
		const art = artifactsData()
		art.artifacts[0].analyst_allowed = false
		const m = buildCatalog(fixtureSources({ artifacts: loaded(art) }))
		const e = entryOf(m, `velociraptor:collect:${art.artifacts[0].name}`)
		expect(requiredRoleText(e)).toBe("Admin or responder only: not on the analyst allowlist.")
	})

	it("never says the collect block refuses every artifact that changes the host: the check is by name only", () => {
		const art = artifactsData()
		art.artifacts[0].analyst_allowed = false
		art.artifacts[1].analyst_allowed = true
		const m = buildCatalog(fixtureSources({ artifacts: loaded(art) }))
		const unreviewed = buildActionDoc(entryOf(m, `velociraptor:collect:${art.artifacts[0].name}`), appOf(m, "velociraptor"))
		const reviewed = buildActionDoc(entryOf(m, `velociraptor:collect:${art.artifacts[1].name}`), appOf(m, "velociraptor"))
		expect(unreviewed.risk.sentence).toBe(UNREVIEWED_ARTIFACT_SENTENCE)
		expect(reviewed.risk.sentence).toBe("Reads data; changes nothing.")
		for (const d of [unreviewed, reviewed]) {
			const said = `${d.risk.sentence} ${d.safety.text} ${d.safety.extra ?? ""}`
			expect(said).not.toMatch(/anything that would change the host/i)
			expect(said).not.toMatch(/(every|all|any)[^.]*(changes?|changing) the (host|endpoint)[^.]*refused/i)
			expect(d.safety.extra).toContain("checks the name, not what the artifact does")
			expect(d.safety.extra).toContain("not been reviewed as read-only")
		}
	})

	it("an artifact whose review status isn't sent is not called read-only", () => {
		const art = artifactsData()
		art.artifacts[0].analyst_allowed = null
		const m = buildCatalog(fixtureSources({ artifacts: loaded(art) }))
		const d = buildActionDoc(entryOf(m, `velociraptor:collect:${art.artifacts[0].name}`), appOf(m, "velociraptor"))
		expect(d.risk.sentence).toBe(UNREVIEWED_ARTIFACT_SENTENCE)
	})
})

describe("actionDoc: binding hint", () => {
	it("tells the analyst to choose 'Output of' the block and the path, never a name:path the editor can't take", () => {
		expect(BIND_HINT).toContain("Output of")
		expect(BIND_HINT).not.toContain("name:path")
	})
})

describe("actionDoc: Velociraptor artifacts", () => {
	it("gives Pslist its OS, category, six parameters and the degraded line", () => {
		const m = d13Model()
		const d = doc(m, "velociraptor:collect:Windows.System.Pslist")
		const degraded = appOf(m, "velociraptor").statusText
		expect(d.identifier).toBe("Windows.System.Pslist")
		expect(d.identifierLabel).toBe("Velociraptor artifact")
		expect(d.facts.find(f => f.label === "OS")?.value).toBe("Windows")
		expect(d.facts.find(f => f.label === "Category")?.value).toBe("System")
		expect(d.facts.find(f => f.label === "Availability")?.value).toContain(degraded)
		expect(d.params?.rows).toHaveLength(6)
		expect(d.params?.degraded).toBe(degraded)
		expect(d.description).toBe(`No description. ${degraded}`)
		expect(d.breadcrumb).toEqual(["Velociraptor", "Collect", "Windows", "System", "Pslist"])
		expect(d.safety.extra).toContain("Refused by name: command, script, quarantine and remediation artifacts")
	})

	it("says No parameters you can set for an artifact without any, with the degraded line", () => {
		const m = d13Model()
		const none = artifactsData().artifacts.filter(a => !a.parameters.length)
		expect(none).toHaveLength(37)
		const d = doc(m, `velociraptor:collect:${none[0].name}`)
		expect(d.params?.rows).toEqual([])
		expect(d.params?.empty).toBe(NO_PARAMETERS)
		expect(d.params?.degraded).toBe(appOf(m, "velociraptor").statusText)
	})
})

describe("actionDoc: taint words", () => {
	it("explains untrusted, propagate, trusted and a missing taint", () => {
		const m = d13Model()
		expect(doc(m, "node:virustotal_ioc").safety.word).toBe("Untrusted output")
		expect(doc(m, "node:format").safety.word).toBe("As trusted as its inputs")
		expect(doc(m, "node:join").safety.word).toBe("Trusted output")
		const nt = nodeTypesD13()
		const epss = nt.node_types.find(t => t.type === "epss_cve")
		if (!epss) throw new Error("fixture")
		delete epss.taint
		epss.type = "epss_unknown"
		epss.app = "epss"
		const other = buildCatalog(fixtureSources({ nodeTypes: loaded(nt) }))
		const d = doc(other, "node:epss_unknown")
		expect(d.safety.word).toBe("Not stated")
		expect(d.safety.text).toContain("treat it as untrusted")
	})
})

describe("actionDoc: inputs", () => {
	it("flags the free-text command inputs the engine refuses untrusted data in; the API's own answer wins", () => {
		const m = d13Model()
		const action = doc(m, "copilot-actions:WINDOWS-FIREWALL-IP-BLOCK-COPILOT-ACTION")
		expect(action.inputs.find(i => i.name === "parameters")?.refusesUntrusted).toBe(true)
		expect(action.inputs.find(i => i.name === "hostname")?.refusesUntrusted).toBe(false)
		expect(action.safety.refusing).toEqual([action.inputs.find(i => i.name === "parameters")?.label])
		const pslist = doc(m, "velociraptor:collect:Windows.System.Pslist")
		expect(pslist.inputs.filter(i => i.refusesUntrusted).map(i => i.name).sort()).toEqual(["artifact_name", "parameters"])
		const nt = nodeTypesD13()
		const ca = nt.node_types.find(t => t.type === "copilot_action")
		const params = ca?.inputs.find(i => i.name === "parameters")
		if (!params) throw new Error("fixture")
		params.refuses_untrusted = false
		const m2 = buildCatalog(fixtureSources({ nodeTypes: loaded(nt) }))
		expect(doc(m2, "copilot-actions:WINDOWS-FIREWALL-IP-BLOCK-COPILOT-ACTION").inputs.find(i => i.name === "parameters")?.refusesUntrusted).toBe(false)
	})

	it("says what each input accepts: a pick list, a list, the choices with their labels", () => {
		const nt = nodeTypesD13()
		const search = nt.node_types.find(t => t.type === "event_search")
		const src = search?.inputs.find(i => i.name === "source_name")
		if (!src) throw new Error("fixture")
		src.picker = "event_source"
		const m = buildCatalog(fixtureSources({ nodeTypes: loaded(nt) }))
		const d = doc(m, "node:event_search")
		expect(d.inputs.find(i => i.name === "source_name")?.accepts).toBe("Picked from the customer's event sources, or typed")
		expect(d.inputs.find(i => i.name === "timerange")?.accepts).toContain("Last 24 hours (24h)")
		expect(d.inputs.find(i => i.name === "timerange")?.kind).toBe("Choice")
		expect(doc(m, "node:filter").inputs.find(i => i.name === "source")?.accepts).toBe("A list")
		expect(doc(m, "node:format").inputs.some(i => i.accepts === "Any value")).toBe(true)
	})

	it("says what a new block starts as: the action it runs, the run's host", () => {
		const d = doc(d13Model(), "copilot-actions:WINDOWS-FIREWALL-IP-BLOCK-COPILOT-ACTION")
		expect(d.inputs.find(i => i.name === "action_name")?.startsAs).toBe("WINDOWS-FIREWALL-IP-BLOCK-COPILOT-ACTION")
		expect(d.inputs.find(i => i.name === "hostname")?.startsAs).toBe("input:host")
		expect(d.inputs.find(i => i.name === "hostname")?.kind).toContain("Run input, block output or typed value")
	})
})

describe("actionDoc: outputs", () => {
	it("lists a list's item fields as <list>.<n>.<field>, copied with index 0", () => {
		const d = doc(d13Model(), "node:opencti_ioc")
		const value = d.outputs.rows.find(r => r.key === "labels.<n>.value")
		expect(value?.display).toBe("opencti_lookup_1:labels.<n>.value")
		expect(value?.copyText).toBe("labels.0.value")
		expect(value?.child).toBe(true)
		expect(d.outputs.rows.find(r => r.key === "labels")?.typeWord).toBe("List")
	})

	it("falls back to output_fields without a typed table, and says join outputs nothing", () => {
		const m = buildCatalog(fixtureSources())
		const d = doc(m, "node:virustotal_ioc")
		expect(d.outputs.rows.length).toBe(nodeTypesData().node_types.find(t => t.type === "virustotal_ioc")?.output_fields?.length)
		expect(d.outputs.rows.every(r => !r.declared && r.typeWord === "Not stated")).toBe(true)
		expect(doc(d13Model(), "node:join").outputs.empty).toBe(NO_OUTPUTS)
		expect(doc(d13Model(), "node:join").outputs.rows).toEqual([])
	})
})

describe("actionDoc: links", () => {
	it("links only a clean https URL", () => {
		expect(safeHttpsUrl("https://example.org/a.ps1")).toBe("https://example.org/a.ps1")
		for (const bad of [
			"http://example.org/a",
			"javascript:alert(1)",
			"https://user@example.org/a",
			"https://user:pw@example.org/a",
			`https://exa${RLO}mple.org/a`,
			"https://example.org/a b",
			"https://example.org\\@evil.test/",
			"",
			null
		]) {
			expect(safeHttpsUrl(bad), String(bad)).toBeNull()
		}
	})
})

// The constants actionDoc.ts mirrors from the backend, read from its source (as icons.spec reads nodes.py).
describe("actionDoc: drift from the backend", () => {
	function constant(file: string, name: string): number {
		const m = new RegExp(`^${name}\\s*=\\s*(\\d+)`, "m").exec(readFileSync(join(BACKEND, file), "utf8").replace(/\r\n/g, "\n"))
		if (!m) throw new Error(`${name} not found in ${file}`)
		return Number(m[1])
	}

	it("keeps the run caps, the approval expiry and the block-name length equal to the backend's", () => {
		expect(MAX_CHANGE_BLOCKS_PER_RUN).toBe(constant("services/executor.py", "MAX_CHANGE_NODES_PER_RUN"))
		expect(MAX_COMMENTS_PER_RUN).toBe(constant("services/executor.py", "MAX_COMMENT_WRITES_PER_RUN"))
		expect(MAX_WRITES_PER_RUN).toBe(constant("services/executor.py", "MAX_WRITE_ACTIONS_PER_RUN"))
		expect(APPROVAL_TTL_MINUTES).toBe(constant("services/executor.py", "APPROVAL_TTL_MINUTES"))
		expect(SLUG_MAX).toBe(constant("domain/block_names.py", "BLOCK_NAME_MAX") - 2)
	})

	it("keeps the refused free-text inputs equal to domain/taint.py COMMAND_FREE_TEXT_INPUTS", () => {
		const src = readFileSync(join(BACKEND, "domain/taint.py"), "utf8").replace(/\r\n/g, "\n")
		const block = /COMMAND_FREE_TEXT_INPUTS[^=]*=\s*\{([\s\S]*?)\n\}/.exec(src)?.[1] ?? ""
		const parsed: Record<string, string[]> = {}
		for (const m of block.matchAll(/"(\w+)":\s*\[([^\]]*)\]/g)) parsed[m[1]] = [...m[2].matchAll(/"(\w+)"/g)].map(x => x[1])
		expect(Object.keys(parsed).length).toBeGreaterThan(0)
		expect(parsed).toEqual(REFUSES_UNTRUSTED_INPUTS)
	})
})
