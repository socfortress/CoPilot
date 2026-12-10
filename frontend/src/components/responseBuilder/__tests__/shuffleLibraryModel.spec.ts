/**
 * SH8's pure pieces: a library answer read defensively, pages merged without repeats, the next page from the server's
 * echoed page, the credential link only for a plain http(s) URL, the activation confirmation, the credential-setup
 * need, the installed app found, and the Singul pseudo-app's explanation on the Shuffle app and in its documentation.
 */
import { describe, expect, it } from "vitest"
import { buildActionDoc } from "../actionDoc"
import { buildCatalog, shuffleAppState } from "../catalog"
import {
	activateConfirmText,
	clampQuery,
	coveredByCopilot,
	credentialSetup,
	deactivateConfirmText,
	excludedTag,
	FACET_SENDABLE,
	facetCounts,
	facetOptions,
	httpStatus,
	installedCatalogueApp,
	LIBRARY_OFF_TEXT,
	libraryConflict,
	libraryFailure,
	libraryPage,
	libraryPreview,
	mergeLibrary,
	nextPage,
	removedText,
	RISK_NOTE_TEXT,
	safeWebUrl,
	SINGUL_APP_ID,
	SINGUL_EXPLANATION
} from "../shuffleLibrary"
import { catalogueAnswer, CUSTOMER, shuffleData, shuffleSources, shuffleState } from "./fixtures/shuffle"

const RLO = String.fromCharCode(0x202E)

function singulCatalogue() {
	const cat = catalogueAnswer()
	cat.apps.push({
		app_id: SINGUL_APP_ID,
		name: "Any tool (Shuffle Singul)",
		categories: ["EDR", "IAM"],
		credential_required: false,
		credentials: [],
		actions: [
			{ name: "isolate_host", title: "Isolate host", description: "Isolates a host on the customer's EDR.", risk: "change", hints: { destructive: true } },
			{ name: "send_message", title: "Send message", description: "Sends a message on the customer's chat tool.", risk: "write", hints: { read_only: false } }
		]
	})
	return cat
}

describe("libraryPage", () => {
	it("keeps good rows and drops malformed ones", () => {
		const p = libraryPage({
			success: true,
			message: "ok",
			apps: [
				{ library_id: "lib-1", name: "CrowdStrike Falcon", description: "EDR", categories: ["EDR", 7, " ", null], labels: ["Isolate host", 3, ""], installed: true, app_id: "org-cs", actions_count: 42, credential_required: true },
				{ library_id: "lib-2", name: "Okta", installed: "true", app_id: "  ", actions_count: Number.NaN },
				{ name: "no id" },
				{ library_id: 5, name: "numeric id" },
				{ library_id: "lib-3", name: "   " },
				null,
				"text"
			],
			total: 3000,
			page: 1,
			has_more: true
		})
		expect(p.apps.map(a => a.libraryId)).toEqual(["lib-1", "lib-2"])
		expect(p.apps[0]).toEqual({
			libraryId: "lib-1",
			name: "CrowdStrike Falcon",
			description: "EDR",
			categories: ["EDR"],
			labels: ["Isolate host"],
			installed: true,
			appId: "org-cs",
			actionsCount: 42,
			credentialRequired: true
		})
		expect(p.apps[1]).toMatchObject({ installed: false, appId: null, actionsCount: null, credentialRequired: null, categories: [], labels: [], description: "" })
		expect(p).toMatchObject({ total: 3000, page: 1, hasMore: true })
	})

	it("reads a malformed answer as an empty page", () => {
		const empty = {
			apps: [],
			leftOut: 0,
			total: null,
			page: null,
			hasMore: false,
			facets: { categories: [], labels: [] },
			installedUnknown: false,
			installedNote: null,
			libraryTotal: null,
			libraryPartial: false
		}
		expect(libraryPage(null)).toEqual(empty)
		expect(libraryPage({ apps: "x", total: -1, has_more: "yes", page: "2", facets: "x", installed_unknown: "yes" })).toEqual(empty)
	})
})

describe("apps CoPilot covers", () => {
	it("leaves TheHive and IRIS out by their whole name, never an app that only contains the word", () => {
		for (const n of ["TheHive", "TheHive 5", "thehive4", "The Hive", "IRIS", "DFIR-IRIS", "dfir iris", "Iris 2"]) expect(coveredByCopilot(n)).toBe(true)
		for (const n of ["DomainTools Iris", "Hive Ransomware Intel", "Cortex", "Okta", "IRIS Connector Plus"]) expect(coveredByCopilot(n)).toBe(false)
	})

	it("counts the rows left out of an answer", () => {
		const p = libraryPage({ apps: [{ library_id: "a", name: "TheHive 5" }, { library_id: "b", name: "Okta" }, { library_id: "c", name: "DFIR-IRIS" }] })
		expect(p.apps.map(x => x.libraryId)).toEqual(["b"])
		expect(p.leftOut).toBe(2)
	})

	it("reads a failed request's HTTP status, else null", () => {
		expect(httpStatus({ response: { status: 409 } })).toBe(409)
		expect(httpStatus({ response: { status: "409" } })).toBeNull()
		expect(httpStatus(null)).toBeNull()
		expect(httpStatus(new Error("x"))).toBeNull()
	})
})

describe("mergeLibrary and nextPage", () => {
	it("appends a page without repeating a row already listed", () => {
		const a = libraryPage({ apps: [{ library_id: "a", name: "A" }, { library_id: "b", name: "B" }] }).apps
		const b = libraryPage({ apps: [{ library_id: "b", name: "B again" }, { library_id: "c", name: "C" }, { library_id: "c", name: "C2" }] }).apps
		expect(mergeLibrary(a, b).map(x => `${x.libraryId}:${x.name}`)).toEqual(["a:A", "b:B", "c:C"])
	})

	it("asks for the page after the one the server answered, else after the one asked", () => {
		expect(nextPage(1, null)).toBe(2)
		expect(nextPage(0, null)).toBe(1)
		expect(nextPage(null, 3)).toBe(4)
		expect(nextPage(null, null)).toBe(2)
	})
})

describe("safeWebUrl", () => {
	it("accepts http and https", () => {
		expect(safeWebUrl("https://shuffle.example/apps/authentication")).toBe("https://shuffle.example/apps/authentication")
		expect(safeWebUrl("http://shuffle.lan:3001/apps")).toBe("http://shuffle.lan:3001/apps")
	})

	it("refuses anything else", () => {
		for (const bad of [
			"javascript:alert(1)",
			"data:text/html,x",
			"ftp://shuffle.example/x",
			"https://user:pass@shuffle.example/",
			"https://shuffle.example/a b",
			"https://shuffle.example\\@evil.example/",
			`https://shuffle.example/${RLO}fdp.exe`,
			"/relative/path",
			"",
			null,
			42
		]) {
			expect(safeWebUrl(bad), String(bad)).toBeNull()
		}
	})
})

describe("activation, credentials and the installed app", () => {
	it("names the app and the customer in the confirmation", () => {
		expect(activateConfirmText("Okta", "acme")).toBe("This adds Okta to acme's Shuffle organization.")
	})

	it("needs a credential only when one is required and none is saved", () => {
		const url = "https://shuffle.example/apps/authentication"
		expect(credentialSetup({ credentialRequired: true, credentials: [], credentialSetupUrl: url })).toEqual({ needed: true, href: url })
		expect(credentialSetup({ credentialRequired: true, credentials: [], credentialSetupUrl: "javascript:x" })).toEqual({ needed: true, href: null })
		expect(credentialSetup({ credentialRequired: true, credentials: [{ id: "c" }], credentialSetupUrl: url }).needed).toBe(false)
		expect(credentialSetup({ credentialRequired: false, credentials: [], credentialSetupUrl: url }).needed).toBe(false)
		expect(credentialSetup({ credentialRequired: null }).needed).toBe(false)
	})

	it("finds the catalogue app by its org id, else by its exact name", () => {
		const apps = catalogueAnswer().apps
		expect(installedCatalogueApp(apps, "app-wazuh", "whatever")?.name).toBe("Wazuh")
		expect(installedCatalogueApp(apps, "lib-mismatch", "TheHive 5")?.app_id).toBe("app-thehive")
		expect(installedCatalogueApp(apps, null, "thehive 5")).toBeNull()
		expect(installedCatalogueApp(null, "app-wazuh", "Wazuh")).toBeNull()
	})
})

describe("the Singul pseudo-app", () => {
	it("is explained on the Shuffle app, and its actions are entries like any app's", () => {
		const state = shuffleState({ data: shuffleData(CUSTOMER, { catalogue: singulCatalogue() }) })
		expect(shuffleAppState(state).notes).toContain(`Any tool (Shuffle Singul): ${SINGUL_EXPLANATION}`)
		const model = buildCatalog(shuffleSources({ data: shuffleData(CUSTOMER, { catalogue: singulCatalogue() }) }))
		const isolate = model.entries.find(e => e.meta.shuffle?.appId === SINGUL_APP_ID && e.identifier === "isolate_host")
		if (!isolate) throw new Error("no Singul entry")
		expect(isolate.groupPath).toEqual(["Any tool (Shuffle Singul)"])
		expect(isolate.risk).toBe("change")
		const app = model.apps.find(a => a.id === "shuffle") ?? null
		const doc = buildActionDoc(isolate, app)
		expect(doc.facts).toContainEqual({ label: "Runs on", value: SINGUL_EXPLANATION })
	})

	it("no other app gets the explanation", () => {
		const state = shuffleState()
		expect(shuffleAppState(state).notes.some(n => n.includes(SINGUL_EXPLANATION))).toBe(false)
	})

	it("carries the credential-setup link as Shuffle sent it", () => {
		const cat = catalogueAnswer()
		cat.apps[0] = { ...cat.apps[0], credentials: [], credential_setup_url: "https://shuffle.example/apps/authentication" }
		const model = buildCatalog(shuffleSources({ data: shuffleData(CUSTOMER, { catalogue: cat }) }))
		const e = model.entries.find(x => x.meta.shuffle?.appId === "app-thehive")
		expect(e?.meta.shuffle?.credentialSetupUrl).toBe("https://shuffle.example/apps/authentication")
	})
})

describe("sH9: facets", () => {
	it("keeps sendable names with whole, non-negative counts, most common first then by name", () => {
		const facets = facetCounts({
			"SIEM": 49,
			"EDR": 12,
			"Cases": 12,
			"-neg": 3,
			"\"q\"": 3,
			[`Hid${RLO}den`]: 3,
			[`A${"b".repeat(64)}`]: 3,
			"NaN count": Number.NaN,
			"Negative": -1,
			"Half": 1.5,
			"Text": "4",
			"Zero": 0
		})
		expect(facets).toEqual([
			{ name: "SIEM", count: 49 },
			{ name: "Cases", count: 12 },
			{ name: "EDR", count: 12 },
			{ name: "Zero", count: 0 }
		])
		expect(facetCounts(null)).toEqual([])
		expect(facetCounts(["SIEM"])).toEqual([])
		expect(facetCounts("SIEM")).toEqual([])
	})

	it("a facet name the server takes passes FACET_SENDABLE; a 64-character one too, never 65", () => {
		expect(FACET_SENDABLE.test("Isolate host")).toBe(true)
		expect(FACET_SENDABLE.test("Email (IMAP/SMTP) & co, v1.2+")).toBe(true)
		expect(FACET_SENDABLE.test(`A${"b".repeat(63)}`)).toBe(true)
		expect(FACET_SENDABLE.test(`A${"b".repeat(64)}`)).toBe(false)
		expect(FACET_SENDABLE.test(" SIEM")).toBe(false)
	})

	it("options read 'SIEM (49)'; a selected value no longer listed stays first", () => {
		const list = [{ name: "SIEM", count: 1049 }, { name: "EDR", count: 12 }]
		expect(facetOptions(list, null)).toEqual([
			{ label: `SIEM (${(1049).toLocaleString()})`, value: "SIEM" },
			{ label: "EDR (12)", value: "EDR" }
		])
		expect(facetOptions(list, "EDR")).toHaveLength(2)
		expect(facetOptions(list, "Cases")[0]).toEqual({ label: "Cases", value: "Cases" })
	})

	it("libraryPage reads the facets and whether installed is unknown", () => {
		const p = libraryPage({ apps: [], facets: { categories: { SIEM: 2, "-x": 1 }, labels: { "Isolate host": 5 } }, installed_unknown: true })
		expect(p.facets).toEqual({ categories: [{ name: "SIEM", count: 2 }], labels: [{ name: "Isolate host", count: 5 }] })
		expect(p.installedUnknown).toBe(true)
		expect(libraryPage({ facets: { categories: "x", labels: null }, installed_unknown: "true" })).toMatchObject({
			facets: { categories: [], labels: [] },
			installedUnknown: false
		})
	})

	it("sB-1: libraryPage keeps the server's installed_note (a fixed text), else null", () => {
		const note = "This customer's Shuffle organization is shared with other customers, so CoPilot won't use it for this customer"
		expect(libraryPage({ apps: [], installed_unknown: true, installed_note: note })).toMatchObject({ installedUnknown: true, installedNote: note })
		expect(libraryPage({ apps: [], installed_note: "   " }).installedNote).toBeNull()
		expect(libraryPage({ apps: [], installed_note: 42 }).installedNote).toBeNull()
	})
})

describe("sH9: the app preview", () => {
	it("reads garbage as null, and an answer without actions as an empty list with the default risk note", () => {
		expect(libraryPreview(null)).toBeNull()
		expect(libraryPreview({ app: "x" })).toBeNull()
		expect(libraryPreview({ app: [] })).toBeNull()
		const p = libraryPreview({ app: { library_id: "lib-cs", name: "CrowdStrike", actions: "x", risk_note: "  " } })
		expect(p).toEqual({ libraryId: "lib-cs", name: "CrowdStrike", installed: false, actions: [], actionsTruncated: false, riskNote: RISK_NOTE_TEXT, categories: [], credentialRequired: null })
	})

	it("separates required inputs from optional ones, drops nameless actions, keeps the reason an action is excluded", () => {
		const p = libraryPreview({
			app: {
				library_id: "lib-cs",
				name: "CrowdStrike",
				installed: true,
				actions_truncated: true,
				risk_note: "Known once activated",
				actions: [
					{
						name: "contain_host",
						label: "Contain host",
						description: "Contains a host.",
						parameters: [{ name: "host_id", required: true }, { name: "comment" }, { name: "note", required: "true" }, { required: true }, null],
						parameters_truncated: true
					},
					{ name: "run_script", label: "", excluded: true, excluded_reason: "runs code" },
					{ name: "secret", excluded: true, excluded_reason: "  " },
					{ label: "No name" },
					"text"
				]
			}
		})
		expect(p?.installed).toBe(true)
		expect(p?.actionsTruncated).toBe(true)
		expect(p?.riskNote).toBe("Known once activated")
		expect(p?.actions).toEqual([
			{
				name: "contain_host",
				label: "Contain host",
				description: "Contains a host.",
				required: ["host_id"],
				optionalCount: 2,
				parametersTruncated: true,
				excluded: false,
				excludedReason: null,
				destinationInputs: []
			},
			{ name: "run_script", label: "run_script", description: "", required: [], optionalCount: 0, parametersTruncated: false, excluded: true, excludedReason: "runs code", destinationInputs: [] },
			{ name: "secret", label: "secret", description: "", required: [], optionalCount: 0, parametersTruncated: false, excluded: true, excludedReason: null, destinationInputs: [] }
		])
	})

	it("an excluded action's tag names its reason when there is one", () => {
		expect(excludedTag("runs code")).toBe("Excluded: runs code")
		expect(excludedTag(null)).toBe("Excluded")
	})
})

describe("sH9: removing an app and the library's failures", () => {
	it("the removal confirmation names the app and the customer", () => {
		expect(deactivateConfirmText("CrowdStrike Falcon", "acme")).toBe("This removes CrowdStrike Falcon from acme's Shuffle organization.")
	})

	it("reads a 409's code, message and the playbooks using the app (strings only)", () => {
		const err = { response: { status: 409, data: { success: false, message: "In use", code: "in_use", playbooks: ["Isolate host playbook", 5, "", null, "Phishing triage"] } } }
		expect(libraryConflict(err)).toEqual({ code: "in_use", message: "In use", playbooks: ["Isolate host playbook", "Phishing triage"], appId: null })
		expect(libraryConflict({ response: { status: 409, data: { code: "already_installed", app_id: "org-1", message: " " } } })).toEqual({
			code: "already_installed",
			message: null,
			playbooks: [],
			appId: "org-1"
		})
		expect(libraryConflict(null)).toEqual({ code: null, message: null, playbooks: [], appId: null })
	})

	it("a 404 is the library turned off, a 503 busy, anything else failed", () => {
		expect(libraryFailure({ response: { status: 404, data: { success: false, message: LIBRARY_OFF_TEXT } } })).toBe("off")
		expect(libraryFailure({ response: { status: 404 } })).toBe("off")
		expect(libraryFailure({ response: { status: 404, data: { message: "Customer not found" } } })).toBe("failed")
		expect(libraryFailure({ response: { status: 503, data: { message: "busy" } } })).toBe("busy")
		expect(libraryFailure({ response: { status: 502 } })).toBe("failed")
		expect(libraryFailure({ code: "ECONNABORTED" })).toBe("failed")
		expect(libraryFailure(null)).toBe("failed")
	})
})

describe("clampQuery (SH9 review)", () => {
	it("leaves a text within the limit alone and cuts a longer one at 100", () => {
		expect(clampQuery("abc")).toBe("abc")
		expect(clampQuery("a".repeat(130))).toHaveLength(100)
	})

	it("never cuts a surrogate pair in half", () => {
		const q = `${"a".repeat(99)}\u{1F600}tail`
		const out = clampQuery(q)
		expect(out).toBe("a".repeat(99))
		expect(/[\uD800-\uDBFF]$/.test(out)).toBe(false)
		// a pair that ends exactly at the limit is kept whole
		const whole = `${"a".repeat(98)}\u{1F600}tail`
		expect(clampQuery(whole)).toBe(`${"a".repeat(98)}\u{1F600}`)
	})
})

describe("removedText (SH9 review)", () => {
	it("names the saved playbooks that still use a removed app, strings only", () => {
		expect(removedText("Okta removed", [])).toBe("Okta removed")
		expect(removedText("Okta removed", undefined)).toBe("Okta removed")
		expect(removedText("Okta removed.", ["A", 3, " ", "B"])).toBe("Okta removed. Saved playbooks that still use it: A, B")
	})
})
