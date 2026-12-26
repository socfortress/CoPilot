/**
 * An exposure's evidence, and the other records a scan keeps, as lines to show (#1468). Pure.
 *
 * The keys are CoPilot's (`services/exposure.py`), the values what a scanned host sent: text, never markup.
 * A key this CoPilot doesn't name shows as it is, so nothing the backend adds is hidden.
 */

export interface EvidenceEntry {
	key: string
	label: string
	value: string
}

const LABELS: Record<string, string> = {
	port: "Port",
	product: "Product",
	version: "Version",
	identified: "Recognised",
	host_name: "Computer",
	accepts: "Accepts",
	answered: "Answered without a password",
	// What it was called before that was an exposure of its own.
	without_authentication: "Without a password",
	smb1: "SMB version 1",
	dialects: "SMB dialects",
	writable: "Anyone can write",
	database: "Database",
	computer: "Computer",
	netbios_computer: "NetBIOS computer",
	domain: "Domain",
	netbios_domain: "NetBIOS domain",
	forest: "Forest",
	subject: "Certificate for",
	sha256: "Certificate SHA-256",
	not_after: "Expires",
	weak: "Weak because",
	offers: "Offers"
}

/** What a value says: a list joined, a flag in words, anything else as JSON. */
export function valueText(key: string, value: unknown): string {
	if (key === "identified" && value === false) return "No, named only by its port's number"
	if (typeof value === "boolean") return value ? "Yes" : "No"
	if (typeof value === "string") return value
	if (typeof value === "number") return String(value)
	if (Array.isArray(value) && value.every(item => typeof item === "string" || typeof item === "number")) {
		return value.join(", ")
	}
	return JSON.stringify(value)
}

export function labelOf(key: string): string {
	return LABELS[key] ?? key.replace(/_/g, " ").replace(/^./, first => first.toUpperCase())
}

export function evidenceEntries(evidence: Record<string, unknown> | null | undefined): EvidenceEntry[] {
	return Object.entries(evidence ?? {})
		.filter(([, value]) => value !== null && value !== undefined && value !== "")
		.map(([key, value]) => ({ key, label: labelOf(key), value: valueText(key, value) }))
}
