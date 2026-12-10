/**
 * PB-4 / PB-8: reading an alert's assets. An asset with role "collector" is the server that received or forwarded the
 * event's log (the Wazuh manager, agent 000; or, for a syslog or network-device alert, the log server such as a Graylog
 * node), never the device the alert is about. Its OS says nothing about which catalogue platform fits the alert, and it
 * is never offered as the alert's host.
 */
import type { AlertContextAsset } from "@/types/playbooks.d"

/** The OS of the alert's first endpoint asset (not a collector) whose OS is known, else null. Pure. */
export function endpointHostOs(assets: readonly AlertContextAsset[] | null | undefined): string | null {
	for (const asset of assets ?? []) {
		if (asset.role === "collector") continue
		if (typeof asset.os === "string" && asset.os.trim()) return asset.os
	}
	return null
}

/** PB-8: the hostnames of the alert's collector assets, each once, in order. Pure. */
export function collectorNames(assets: readonly AlertContextAsset[] | null | undefined): string[] {
	const out: string[] = []
	for (const asset of assets ?? []) {
		const name = typeof asset.hostname === "string" ? asset.hostname.trim() : ""
		if (asset.role === "collector" && name && !out.includes(name)) out.push(name)
	}
	return out
}

/** PB-8: why a collector isn't offered as the alert's host, for the Run inputs panel. Pure. */
export function collectorNote(names: readonly string[]): string {
	if (!names.length) return ""
	// every name, whole: "a", "a and b", "a, b and c"
	const listed = names.reduce((text, name, i) => (i === 0 ? name : `${text}${i === names.length - 1 ? " and " : ", "}${name}`), "")
	const verb = names.length === 1 ? "is the server that received" : "are the servers that received"
	return `${listed} ${verb} this alert's log, not the device it is about, so it is not offered as the host.`
}

/**
 * PB-10: why some of the alert's indicators aren't offered as run inputs (the server dropped them: a hidden character,
 * past the length limit, or not shaped like their type), for the Run inputs panel; "" when none was. Pure.
 */
export function droppedIocsNote(count: unknown): string {
	if (typeof count !== "number" || !Number.isInteger(count) || count <= 0) return ""
	const subject = count === 1 ? "1 indicator from this alert can't be used as a run input: it holds" : `${count} indicators from this alert can't be used as run inputs: they hold`
	return `${subject} a character or a length a command could misread. Type a value yourself if you need it.`
}
