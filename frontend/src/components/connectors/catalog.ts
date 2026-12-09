import type { Connector } from "@/types/connectors"

/**
 * Where each connector sits on the Connectors page, and what the page says about it (#1392).
 *
 * Keyed by `connector_name`, exactly as the backend seeds it (`backend/app/db/db_populate.py:get_connectors_list`).
 * `backend/tests/test_connector_catalog.py` reads this file and fails when a seeded connector is missing here, or a
 * name here is no longer seeded: keep both lists in step when a connector is added or removed.
 *
 * A row the catalog doesn't know (a retired connector a deployment still has, until startup deletes it through
 * `delete_connectors_list`) goes to "Other" with its stored description, so the page never hides a connector.
 */

export type ConnectorSectionId = "core" | "socfortress" | "third-party" | "other"

export interface ConnectorSection {
	id: ConnectorSectionId
	title: string
	description: string
}

/** In the order the page shows them. */
export const CONNECTOR_SECTIONS: readonly ConnectorSection[] = [
	{ id: "core", title: "Core SIEM", description: "The self-hosted services the SIEM runs on." },
	{ id: "socfortress", title: "SOCFortress", description: "Services SOCFortress builds and ships for CoPilot." },
	{
		id: "third-party",
		title: "Third-party",
		description: "Outside services CoPilot enriches with or delivers through."
	},
	{ id: "other", title: "Other", description: "Connectors this version of CoPilot doesn't place in a section." }
]

/** The connector's one extra setting (`connector_extra_data`), as the dialog asks for it and the card shows it. */
export interface ExtraDataField {
	label: string
	placeholder?: string
	help?: string
	required: boolean
	url?: boolean
}

export const DEFAULT_EXTRA_DATA_FIELD: ExtraDataField = { label: "Extra data", required: true }

export interface CatalogEntry {
	/** `connector_name`, exactly as seeded. */
	name: string
	section: Exclude<ConnectorSectionId, "other">
	/** One line on the card. The stored description, with its setup notes, is shown in the dialog. */
	summary: string
	/** A file in `public/images/connectors/`. */
	logo: string
	extraField?: ExtraDataField
}

/** In the order the page lists them within their section: related connectors together. */
export const CONNECTOR_CATALOG: readonly CatalogEntry[] = [
	{
		name: "Wazuh-Indexer",
		section: "core",
		summary: "Alert and event storage and search",
		logo: "wazuh-indexer.svg"
	},
	{
		name: "Wazuh-Manager",
		section: "core",
		summary: "Agents, groups, rules and decoders",
		logo: "wazuh-manager.svg"
	},
	{
		name: "Graylog",
		section: "core",
		summary: "Log ingestion, streams and pipelines",
		logo: "graylog.png"
	},
	{
		name: "Graylog-Network",
		section: "core",
		summary: "Graylog for network and syslog sources (the same as Graylog if you run one)",
		logo: "graylog.png"
	},
	{
		name: "Event Shipper",
		section: "core",
		summary: "The Graylog GELF input integrations send events to",
		logo: "graylog.png",
		extraField: { label: "GELF input port", placeholder: "12201", required: true }
	},
	{
		name: "Velociraptor",
		section: "core",
		summary: "Endpoint forensics, collections and response",
		logo: "velociraptor.svg"
	},
	{ name: "Shuffle", section: "core", summary: "SOAR workflows", logo: "shuffle.svg" },
	{
		name: "OpenCTI",
		section: "core",
		summary: "Threat intelligence: indicators, reports and entities",
		logo: "opencti.svg",
		// The URL is what CoPilot calls; this is where analysts' browsers open OpenCTI (#1221).
		extraField: {
			label: "Public URL (for links)",
			placeholder: "https://cti.example.com",
			help: 'Optional. Used for "Open in OpenCTI" links when analysts reach OpenCTI at a different address than CoPilot does. Leave empty to link to the URL above.',
			required: false,
			url: true
		}
	},
	{ name: "Grafana", section: "core", summary: "Customer dashboards", logo: "grafana.svg" },
	{
		name: "InfluxDB",
		section: "core",
		summary: "Stack health metrics and checks",
		logo: "influxdb.svg",
		extraField: {
			label: "Organization, bucket",
			placeholder: "SOCFORTRESS,telegraf",
			help: "The InfluxDB organization and bucket, separated by a comma.",
			required: true
		}
	},
	{
		name: "Portainer",
		section: "core",
		summary: "Deploys customers' Wazuh worker stacks",
		logo: "portainer.svg",
		extraField: {
			label: "Endpoint ID",
			placeholder: "2",
			help: "The Portainer environment the stacks are deployed to.",
			required: true
		}
	},
	{
		name: "Talon",
		section: "socfortress",
		summary: "AI SOC analyst: alert investigations and chat",
		logo: "talon.png"
	},
	{
		name: "Talon Phoenix",
		section: "socfortress",
		summary: "Traces of Talon's investigations (read-only)",
		logo: "talon-phoenix.svg"
	},
	{
		name: "SOCFortress UBA",
		section: "socfortress",
		summary: "User behavior analytics",
		logo: "socfortress uba.svg"
	},
	{
		name: "Wazuh Worker Provisioning",
		section: "socfortress",
		summary: "Provisions a dedicated Wazuh worker per customer",
		logo: "wazuh worker provisioning.svg"
	},
	{
		name: "HAProxy Provisioning",
		section: "socfortress",
		summary: "Routes each customer's agents to their worker",
		logo: "haproxy provisioning.svg"
	},
	{
		name: "VirusTotal",
		section: "third-party",
		summary: "File, URL, domain and IP reputation",
		logo: "virustotal.svg"
	},
	{ name: "Sublime", section: "third-party", summary: "Email security alerts", logo: "sublime.svg" },
	{
		name: "Resend",
		section: "third-party",
		summary: "Email delivery for notifications",
		logo: "resend.svg",
		extraField: {
			label: "Default From address",
			placeholder: "alerts@example.com",
			help: "A notification route can send from another address.",
			required: true
		}
	}
]

const CATALOG_INDEX = new Map(CONNECTOR_CATALOG.map((entry, index) => [entry.name, index]))

export function catalogEntry(name: string): CatalogEntry | undefined {
	const index = CATALOG_INDEX.get(name)
	return index === undefined ? undefined : CONNECTOR_CATALOG[index]
}

export function extraFieldFor(name: string): ExtraDataField {
	return catalogEntry(name)?.extraField ?? DEFAULT_EXTRA_DATA_FIELD
}

const LOGO_DIR = "/images/connectors/"

/** The catalog's logo, else the file older versions looked up by name (`<name, lower case>.svg`). */
export function connectorLogo(name: string): string {
	const file = catalogEntry(name)?.logo ?? `${name.toLowerCase()}.svg`
	return `${LOGO_DIR}${encodeURIComponent(file)}`
}

export type ConnectorState = "verified" | "not-verified" | "not-set-up"

export interface ConnectorStateMeta {
	label: string
	icon: string
}

/** In the order the filters list them. Every state is a word and an icon, never a colour alone. */
export const CONNECTOR_STATES: Readonly<Record<ConnectorState, ConnectorStateMeta>> = {
	verified: { label: "Verified", icon: "carbon:checkmark-filled" },
	"not-verified": { label: "Not verified", icon: "carbon:warning-alt-filled" },
	"not-set-up": { label: "Not set up", icon: "carbon:circle-dash" }
}

export const CONNECTOR_STATE_ORDER: readonly ConnectorState[] = ["verified", "not-verified", "not-set-up"]

type StateFields = Pick<
	Connector,
	"connector_url" | "connector_verified" | "connector_accepts_file" | "connector_api_key"
>

/**
 * `connector_configured` can't tell these apart: every connector is seeded with it set, URL or not.
 *
 * A passing check wins over anything stored. Otherwise a connector is set up once it has a URL, or, for one that
 * takes a file (Velociraptor's API config), once a file was uploaded: its stored path is `connector_api_key`.
 */
export function connectorState(connector: StateFields): ConnectorState {
	if (connector.connector_verified) return "verified"
	const hasUrl = !!connector.connector_url?.trim()
	const hasFile = !!connector.connector_accepts_file && !!connector.connector_api_key?.trim()
	return hasUrl || hasFile ? "not-verified" : "not-set-up"
}

export interface ConnectorSetting {
	label: string
	value: string
}

export interface ConnectorView {
	connector: Connector
	name: string
	section: ConnectorSectionId
	summary: string
	logo: string
	state: ConnectorState
	/** The extra setting with its label, when the connector takes one and it is filled in. */
	setting: ConnectorSetting | null
	/** Catalog position; connectors the catalog doesn't know come after, by name. */
	order: number
}

export function connectorView(connector: Connector): ConnectorView {
	const name = connector.connector_name
	const entry = catalogEntry(name)
	const extra = connector.connector_accepts_extra_data ? connector.connector_extra_data?.trim() : ""
	return {
		connector,
		name,
		section: entry?.section ?? "other",
		summary: entry?.summary ?? connector.connector_description?.trim() ?? "",
		logo: connectorLogo(name),
		state: connectorState(connector),
		setting: extra ? { label: extraFieldFor(name).label, value: extra } : null,
		order: CATALOG_INDEX.get(name) ?? CONNECTOR_CATALOG.length
	}
}

export interface ConnectorFilter {
	state: ConnectorState | null
	query: string
}

export interface ConnectorGroup {
	section: ConnectorSection
	/** What the filter leaves of the section. */
	items: ConnectorView[]
	/** Counted over the whole section, whatever the filter. */
	verified: number
	total: number
}

function byOrder(a: ConnectorView, b: ConnectorView): number {
	return a.order - b.order || a.name.localeCompare(b.name)
}

function sectionTitle(id: ConnectorSectionId): string {
	return CONNECTOR_SECTIONS.find(section => section.id === id)?.title ?? ""
}

export function matchesFilter(view: ConnectorView, filter: ConnectorFilter): boolean {
	if (filter.state && view.state !== filter.state) return false
	const query = filter.query.trim().toLowerCase()
	if (!query) return true
	return [view.name, view.summary, view.connector.connector_description ?? "", sectionTitle(view.section)].some(
		text => text.toLowerCase().includes(query)
	)
}

/** The page's sections, in order, each with what the filter leaves of it. A section left empty is dropped. */
export function groupConnectors(connectors: Connector[], filter: ConnectorFilter): ConnectorGroup[] {
	const views = connectors.map(connectorView).sort(byOrder)
	return CONNECTOR_SECTIONS.map(section => {
		const all = views.filter(view => view.section === section.id)
		return {
			section,
			items: all.filter(view => matchesFilter(view, filter)),
			verified: all.filter(view => view.state === "verified").length,
			total: all.length
		}
	}).filter(group => group.items.length > 0)
}

export function stateCounts(connectors: Connector[]): Record<ConnectorState, number> {
	const counts: Record<ConnectorState, number> = { verified: 0, "not-verified": 0, "not-set-up": 0 }
	for (const connector of connectors) counts[connectorState(connector)]++
	return counts
}

export type NoteSegment =
	{ kind: "text"; text: string } | { kind: "code"; text: string } | { kind: "link"; text: string }

const URL_PATTERN = /https?:\/\/[^\s<>"'`]+/g
const TRAILING_PUNCTUATION = /[.,;:!?)\]}'"]+$/
const EXAMPLE_LEAD = /e\.g\.\s*$/i

/**
 * A connector's stored description, cut into text, code and links for the dialog's setup notes.
 *
 * Rendered as text nodes and `<a>` elements, never as markup. Only http(s) addresses become links, and an
 * address given as an example ("e.g. http://opencti:8080") is shown as code instead: it names a host on the
 * deployment's network, which the browser can't open. `backticks` are code too.
 */
export function noteSegments(description: string | null | undefined): NoteSegment[] {
	const segments: NoteSegment[] = []
	const text = description?.trim() ?? ""
	const parts = text.split("`")
	parts.forEach((part, index) => {
		// Odd parts sit between backticks; an unclosed one is text.
		if (index % 2 === 1 && index < parts.length - 1) {
			if (part) segments.push({ kind: "code", text: part })
			return
		}
		const piece = index % 2 === 1 ? `\`${part}` : part
		let last = 0
		for (const match of piece.matchAll(URL_PATTERN)) {
			const start = match.index ?? 0
			const url = match[0].replace(TRAILING_PUNCTUATION, "")
			const before = piece.slice(last, start)
			if (before) segments.push({ kind: "text", text: before })
			segments.push({ kind: EXAMPLE_LEAD.test(before) ? "code" : "link", text: url })
			last = start + url.length
		}
		const rest = piece.slice(last)
		if (rest) segments.push({ kind: "text", text: rest })
	})
	return segments
}
