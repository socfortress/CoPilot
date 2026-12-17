import type { DefaultConfigResponse, InstallDirSource, SysmonInstallDir } from "@/types/sysmon-config"

/**
 * A customer's install folder: the folder the Windows installer puts its tools in (C:\Program Files\<folder>\), which
 * __INSTALLDIRNAME__ stands for in this CoPilot's default Sysmon config. The backend resolves it (its own, else
 * SYSMON_INSTALL_DIR_NAME, else the customer code: services/sysmon_install_dir.py) and is the judge of the rule; the
 * copy here only says what is wrong before a save it would refuse.
 */
export const INSTALL_DIR_PLACEHOLDER = "__INSTALLDIRNAME__"
export const INSTALL_DIR_RULE = "letters, digits, '.', '_' and '-', at most 64 characters, not only dots"
const INSTALL_DIR = /^(?!\.+$)[\w.-]{1,64}$/

/** Why the installer would refuse this folder name, or null. Empty is no problem: it clears the customer's own. */
export function installDirProblem(value: string): string | null {
	const name = value.trim()
	if (!name) return null
	if (name === INSTALL_DIR_PLACEHOLDER || !INSTALL_DIR.test(name)) {
		return `The installer takes ${INSTALL_DIR_RULE}.`
	}
	return null
}

/** Where a customer's install folder comes from, in words. */
export function installDirSourceText(source: InstallDirSource | null | undefined): string {
	switch (source) {
		case "customer":
			return "this customer's own"
		case "deployment":
			return "this CoPilot's, SYSMON_INSTALL_DIR_NAME"
		case "customer_code":
			return "the customer code"
		default:
			return ""
	}
}

/** What the folder falls back to when the customer's own is cleared. */
export function installDirFallbackText(value: Pick<SysmonInstallDir, "customer_code" | "deployment_value">): string {
	if (value.deployment_value) {
		return `this CoPilot's install folder, "${value.deployment_value}" (SYSMON_INSTALL_DIR_NAME)`
	}
	return `the customer code, "${value.customer_code}"`
}

export interface PrefillNotice {
	tone: "info" | "warning"
	text: string
}

type PrefillResponse = Pick<
	DefaultConfigResponse,
	"rendered_for" | "placeholders" | "install_dir" | "install_dir_source" | "install_dir_warnings"
>

/**
 * What "Add new Configuration" says about the default it opened: the install folder it put in and where that comes
 * from, or why it put none in. Plain text: the folder and the customer code are data.
 */
export function prefillMessage(customerCode: string, res: PrefillResponse): PrefillNotice {
	const ignored = res.install_dir_warnings ?? []
	const warnings = ignored.length ? ` ${ignored.join(" ")}` : ""
	const end = " Nothing is stored until you upload."
	if (res.rendered_for && res.placeholders > 0) {
		const folder = res.install_dir ?? res.rendered_for
		const source = res.install_dir_source
		const from = {
			customer: "this customer's own install folder",
			deployment: "this CoPilot's install folder (SYSMON_INSTALL_DIR_NAME)",
			customer_code: "the customer code"
		}[source ?? "customer_code"]
		const change =
			source === "customer"
				? ""
				: ` If this customer's installer uses another folder, set it under "Install folder" above.`
		return {
			tone: ignored.length ? "warning" : "info",
			text: `Pre-filled from this CoPilot's default Sysmon config. Install-folder paths use "${folder}", ${from}.${change}${warnings}${end}`
		}
	}
	if (res.placeholders > 0) {
		// No usable install folder: the backend left the placeholders in
		return {
			tone: "warning",
			text: `Pre-filled from this CoPilot's default Sysmon config. "${customerCode}" cannot be used as an install folder name and no install folder is set for this customer, so the ${INSTALL_DIR_PLACEHOLDER} placeholder is still in it: set this customer's install folder under "Install folder" above, or replace the placeholder before uploading.${warnings}${end}`
		}
	}
	return {
		tone: "warning",
		text: `Pre-filled from this CoPilot's default Sysmon config, which has no ${INSTALL_DIR_PLACEHOLDER} placeholder, so its install-folder paths were not set for "${customerCode}". Check them before uploading: they may name another customer's install folder.${end}`
	}
}
