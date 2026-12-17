/**
 * A customer's install folder (#1444): the folder __INSTALLDIRNAME__ stands for in its paths. The backend resolves it
 * and decides the rule; these are the words and the early check the page shows.
 */
import { describe, expect, it } from "vitest"
import { installDirFallbackText, installDirProblem, installDirSourceText, prefillMessage } from "../installDir"

describe("the installer's rule for a folder name", () => {
	it.each(["acme", "msp-edr", "My_EDR.v2", "a".repeat(64), ".acme", "a..b", "  zeta-edr  "])("takes %j", name => {
		expect(installDirProblem(name)).toBeNull()
	})

	it("takes empty: it clears the customer's own", () => {
		expect(installDirProblem("")).toBeNull()
		expect(installDirProblem("   ")).toBeNull()
	})

	it.each([
		".",
		"..",
		"...",
		"a".repeat(65),
		"msp edr",
		"acmé",
		"ze\nta",
		"a\\b",
		"a/b",
		"C:\\Program Files\\x",
		"__INSTALLDIRNAME__"
	])("refuses %j, saying what it takes", name => {
		expect(installDirProblem(name)).toBe(
			"The installer takes letters, digits, '.', '_' and '-', at most 64 characters, not only dots."
		)
	})
})

describe("where the folder comes from", () => {
	it("names each source", () => {
		expect(installDirSourceText("customer")).toBe("this customer's own")
		expect(installDirSourceText("deployment")).toBe("this CoPilot's, SYSMON_INSTALL_DIR_NAME")
		expect(installDirSourceText("customer_code")).toBe("the customer code")
		expect(installDirSourceText(null)).toBe("")
	})

	it("says what clearing the customer's own falls back to", () => {
		expect(installDirFallbackText({ customer_code: "acme", deployment_value: "msp-edr" })).toBe(
			`this CoPilot's install folder, "msp-edr" (SYSMON_INSTALL_DIR_NAME)`
		)
		expect(installDirFallbackText({ customer_code: "acme", deployment_value: null })).toBe(
			`the customer code, "acme"`
		)
	})
})

describe("what Add new Configuration says", () => {
	const rendered = { rendered_for: "acme", placeholders: 2, install_dir_warnings: [] }

	it("names the folder and where it comes from", () => {
		expect(
			prefillMessage("acme", { ...rendered, install_dir: "zeta-edr", install_dir_source: "customer" })
		).toEqual({
			tone: "info",
			text: `Pre-filled from this CoPilot's default Sysmon config. Install-folder paths use "zeta-edr", this customer's own install folder. Nothing is stored until you upload.`
		})
		expect(
			prefillMessage("acme", { ...rendered, install_dir: "msp-edr", install_dir_source: "deployment" }).text
		).toBe(
			`Pre-filled from this CoPilot's default Sysmon config. Install-folder paths use "msp-edr", this CoPilot's install folder (SYSMON_INSTALL_DIR_NAME). If this customer's installer uses another folder, set it under "Install folder" above. Nothing is stored until you upload.`
		)
		expect(
			prefillMessage("acme", { ...rendered, install_dir: "acme", install_dir_source: "customer_code" }).text
		).toContain(
			`Install-folder paths use "acme", the customer code. If this customer's installer uses another folder`
		)
	})

	it("warns, with the reason, when a folder that is set was ignored", () => {
		const notice = prefillMessage("acme", {
			...rendered,
			install_dir: "acme",
			install_dir_source: "customer_code",
			install_dir_warnings: [
				"SYSMON_INSTALL_DIR_NAME is set, but is not a folder name the Windows installer accepts."
			]
		})
		expect(notice.tone).toBe("warning")
		expect(notice.text).toContain(
			"SYSMON_INSTALL_DIR_NAME is set, but is not a folder name the Windows installer accepts."
		)
	})

	it("says the placeholder is still in when no folder is usable", () => {
		const notice = prefillMessage("acme corp", {
			rendered_for: null,
			placeholders: 2,
			install_dir: null,
			install_dir_source: null
		})
		expect(notice.tone).toBe("warning")
		expect(notice.text).toContain(
			`"acme corp" cannot be used as an install folder name and no install folder is set for this customer`
		)
		expect(notice.text).toContain(`set this customer's install folder under "Install folder" above`)
	})

	it("warns that a default without the placeholder may name another customer's folder", () => {
		const notice = prefillMessage("acme", { rendered_for: null, placeholders: 0 })
		expect(notice.tone).toBe("warning")
		expect(notice.text).toContain("has no __INSTALLDIRNAME__ placeholder")
		expect(notice.text).not.toContain("Install-folder paths use")
	})

	it("takes the customer code from an older backend that names no folder", () => {
		expect(prefillMessage("acme", { rendered_for: "acme", placeholders: 1 }).text).toContain(
			`Install-folder paths use "acme", the customer code.`
		)
	})
})
