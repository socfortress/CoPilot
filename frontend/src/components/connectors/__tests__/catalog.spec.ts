import type { Connector } from "@/types/connectors"
import { describe, expect, it } from "vitest"
import {
	CONNECTOR_CATALOG,
	CONNECTOR_SECTIONS,
	connectorLogo,
	connectorState,
	connectorView,
	extraFieldFor,
	groupConnectors,
	noteSegments,
	stateCounts
} from "../catalog"

function connector(name: string, overrides: Partial<Connector> = {}): Connector {
	return {
		id: name.length,
		connector_name: name,
		connector_type: "3",
		connector_url: "https://service.internal",
		connector_last_updated: "2026-12-01T09:00:00",
		connector_description: `Connection to ${name}.`,
		connector_supports: "Not specified.",
		connector_configured: true,
		connector_verified: true,
		connector_accepts_api_key: true,
		connector_accepts_host_only: false,
		connector_accepts_file: false,
		connector_accepts_username_password: false,
		connector_accepts_extra_data: false,
		connectionSuccessful: false,
		name,
		history_logs: [],
		...overrides
	}
}

const ALL = CONNECTOR_CATALOG.map(entry => connector(entry.name))
const NO_FILTER = { state: null, query: "" }

/** The Connectors page's sections (#1392). */
describe("connector catalog", () => {
	it("lists every connector once, each in one of the page's sections", () => {
		const names = CONNECTOR_CATALOG.map(entry => entry.name)
		expect(new Set(names).size).toBe(names.length)
		const sections = new Set(CONNECTOR_SECTIONS.map(section => section.id))
		expect(CONNECTOR_CATALOG.every(entry => sections.has(entry.section))).toBe(true)
		// "Other" is for connectors the catalog doesn't know, never a place to put one.
		expect(CONNECTOR_CATALOG.map(entry => entry.section as string)).not.toContain("other")
	})

	it("shows the sections in order, each connector in catalog order, whatever order the API used", () => {
		const groups = groupConnectors([...ALL].reverse(), NO_FILTER)

		expect(groups.map(group => group.section.title)).toEqual(["Core SIEM", "SOCFortress", "Third-party"])
		expect(groups[0].items.map(item => item.name)).toEqual([
			"Wazuh-Indexer",
			"Wazuh-Manager",
			"Graylog",
			"Graylog-Network",
			"Event Shipper",
			"Velociraptor",
			"Shuffle",
			"OpenCTI",
			"Grafana",
			"InfluxDB",
			"Portainer"
		])
		expect(groups[1].items.map(item => item.name)).toEqual([
			"Talon",
			"Talon Phoenix",
			"SOCFortress UBA",
			"Wazuh Worker Provisioning",
			"HAProxy Provisioning"
		])
		expect(groups[2].items.map(item => item.name)).toEqual(["VirusTotal", "Sublime", "Resend"])
	})

	it("puts a connector it doesn't know under Other, with its stored description, never hiding it", () => {
		const legacy = connector("Alert Creation Provisioning", {
			connector_description: "Connection to Alert Creation Provisioning."
		})
		const groups = groupConnectors([...ALL, legacy], NO_FILTER)
		const other = groups.at(-1)

		expect(other?.section.id).toBe("other")
		expect(other?.items.map(item => item.summary)).toEqual(["Connection to Alert Creation Provisioning."])
		expect(other?.items[0].logo).toBe("/images/connectors/alert%20creation%20provisioning.svg")
	})

	it("counts a section's verified connectors over the whole section, whatever the filter shows", () => {
		const connectors = ALL.map(item =>
			item.connector_name === "Sublime" ? { ...item, connector_verified: false, connector_url: "" } : item
		)
		const groups = groupConnectors(connectors, { state: "not-set-up", query: "" })

		expect(groups.map(group => group.section.id)).toEqual(["third-party"])
		expect(groups[0].items.map(item => item.name)).toEqual(["Sublime"])
		expect([groups[0].verified, groups[0].total]).toEqual([2, 3])
	})

	it("searches names, summaries, descriptions and section titles, and drops what's left empty", () => {
		expect(groupConnectors(ALL, { state: null, query: "  gelf " }).flatMap(g => g.items.map(i => i.name))).toEqual([
			"Event Shipper"
		])
		expect(groupConnectors(ALL, { state: null, query: "third" }).map(group => group.section.id)).toEqual([
			"third-party"
		])
		expect(groupConnectors(ALL, { state: null, query: "nothing like this" })).toEqual([])
	})
})

describe("connector state", () => {
	it("is verified once the last check passed", () => {
		expect(connectorState(connector("Graylog"))).toBe("verified")
	})

	it("is not set up without a URL, whatever connector_configured says", () => {
		expect(connectorState(connector("Talon Phoenix", { connector_verified: false, connector_url: " " }))).toBe(
			"not-set-up"
		)
	})

	it("is not verified with a URL the check hasn't passed", () => {
		expect(connectorState(connector("Shuffle", { connector_verified: false }))).toBe("not-verified")
	})

	it("counts an uploaded file as set up for a connector that takes one", () => {
		const velociraptor = connector("Velociraptor", {
			connector_verified: false,
			connector_url: "",
			connector_accepts_file: true,
			connector_api_key: "file-keys/api.config.yaml"
		})
		expect(connectorState(velociraptor)).toBe("not-verified")
		expect(connectorState({ ...velociraptor, connector_api_key: "" })).toBe("not-set-up")
	})

	it("counts each state", () => {
		const connectors = [
			connector("Graylog"),
			connector("Shuffle", { connector_verified: false }),
			connector("OpenCTI", { connector_verified: false, connector_url: "" })
		]
		expect(stateCounts(connectors)).toEqual({ verified: 1, "not-verified": 1, "not-set-up": 1 })
	})
})

describe("connector card details", () => {
	it("labels the extra setting the card shows", () => {
		const influx = connector("InfluxDB", {
			connector_accepts_extra_data: true,
			connector_extra_data: "SOCFORTRESS,telegraf"
		})
		expect(connectorView(influx).setting).toEqual({ label: "Organization, bucket", value: "SOCFORTRESS,telegraf" })
		expect(connectorView({ ...influx, connector_extra_data: "" }).setting).toBeNull()
		expect(extraFieldFor("Event Shipper").label).toBe("GELF input port")
		expect(extraFieldFor("Portainer").label).toBe("Endpoint ID")
		expect(extraFieldFor("Resend").label).toBe("Default From address")
		expect(extraFieldFor("Unknown").label).toBe("Extra data")
	})

	it("takes the logo from the catalog, encoded, else the file named after the connector", () => {
		expect(connectorLogo("Event Shipper")).toBe("/images/connectors/graylog.png")
		expect(connectorLogo("SOCFortress UBA")).toBe("/images/connectors/socfortress%20uba.svg")
		expect(connectorLogo("Cortex")).toBe("/images/connectors/cortex.svg")
	})
})

describe("setup notes", () => {
	it("links an http(s) address and leaves the punctuation after it as text", () => {
		expect(
			noteSegments("Provided by SOCFortress: https://github.com/socfortress/Customer-Provisioning-Worker.")
		).toEqual([
			{ kind: "text", text: "Provided by SOCFortress: " },
			{ kind: "link", text: "https://github.com/socfortress/Customer-Provisioning-Worker" },
			{ kind: "text", text: "." }
		])
	})

	it("shows an example address as code: it names a host the browser can't open", () => {
		expect(noteSegments("Set the URL (e.g. http://opencti:8080) here")).toEqual([
			{ kind: "text", text: "Set the URL (e.g. " },
			{ kind: "code", text: "http://opencti:8080" },
			{ kind: "text", text: ") here" }
		])
	})

	it("shows backticks as code, and an unclosed one as text", () => {
		expect(noteSegments("Run `uba-admin api-keys create` first, then `this")).toEqual([
			{ kind: "text", text: "Run " },
			{ kind: "code", text: "uba-admin api-keys create" },
			{ kind: "text", text: " first, then " },
			{ kind: "text", text: "`this" }
		])
	})

	it("never links another scheme", () => {
		const segments = noteSegments("javascript:alert(1) or ftp://files.example.com")
		expect(segments.every(segment => segment.kind === "text")).toBe(true)
	})

	it("has nothing to show without a description", () => {
		expect(noteSegments(undefined)).toEqual([])
		expect(noteSegments("   ")).toEqual([])
	})
})
