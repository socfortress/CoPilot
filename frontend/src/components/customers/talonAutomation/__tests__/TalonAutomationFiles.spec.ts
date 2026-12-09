/**
 * Level 2's single files (talon-analyst plan AP-6f, SPEC D107) on the AI Automation section: their own
 * mode, with what it runs as while level 2 is stricter; a box of globs per system, one per line, that
 * says which line is wrong; a stored glob CoPilot refuses, shown beside the box and only removable; the
 * caution to leave Linux empty; what is never collected; and the deployment's approval with its pin
 * state, never a wrong one after a failed read. `files.spec.ts` covers the rules behind it.
 */
import type { FilesForm } from "../files"
import type { TalonAutomationPolicy, TalonCollectionSettings } from "@/api/endpoints/talonAutomation"
import { enableAutoUnmount, mount } from "@vue/test-utils"
import { afterEach, describe, expect, it } from "vitest"
import { filesForm } from "../files"
import TalonAutomationFiles from "../TalonAutomationFiles.vue"

const DOWNLOADS = "C:\\Users\\*\\Downloads\\**"

function policy(over: Partial<TalonAutomationPolicy> = {}) {
	return {
		level_2_mode: "shadow",
		level_gates: [{ level: 2, effective_mode: "shadow" }],
		file_mode: "shadow",
		file_effective_mode: "shadow",
		file_allow_globs: { windows: [DOWNLOADS] },
		file_invalid_globs: {},
		file_collection_approved: true,
		...over
	} as TalonAutomationPolicy
}

function settings(over: Partial<TalonCollectionSettings> = {}): TalonCollectionSettings {
	return {
		success: true,
		message: "Talon collection setting retrieved",
		level_2_artifacts: null,
		file_collection_approved: true,
		file_definition_matches: true,
		...over
	}
}

function render(
	read: TalonAutomationPolicy = policy(),
	props: { settings?: TalonCollectionSettings | null; settingsFailed?: boolean; disabled?: boolean } = {}
) {
	const wrapper = mount(TalonAutomationFiles, {
		props: {
			policy: read,
			level2Mode: read.level_2_mode,
			settings: props.settings === undefined ? settings() : props.settings,
			settingsFailed: props.settingsFailed ?? false,
			disabled: props.disabled ?? false,
			modelValue: filesForm(read) as FilesForm,
			"onUpdate:modelValue": (value: FilesForm) => wrapper.setProps({ modelValue: value })
		}
	})
	return wrapper
}

type Wrapper = ReturnType<typeof render>

function textOf(wrapper: Wrapper, testId: string) {
	const found = wrapper.find(`[data-testid="automation-files${testId}"]`)
	return found.exists() ? found.text().replace(/\s+/g, " ") : null
}

function box(wrapper: Wrapper, os: string) {
	return wrapper.get<HTMLTextAreaElement>(`[data-testid="automation-files-${os}-globs"] textarea`)
}

function emitted(wrapper: Wrapper) {
	return wrapper.emitted<[FilesForm]>("update:modelValue")?.at(-1)?.[0]
}

enableAutoUnmount(afterEach)

describe("level 2's single files", () => {
	it("shows the mode and each system's globs, one per line, as CoPilot stores them", () => {
		const wrapper = render(policy({ file_allow_globs: { windows: ["C:\\Temp\\*", DOWNLOADS] } }))
		const mode = wrapper.get<HTMLInputElement>('[data-testid="automation-files-shadow"] input')
		expect(mode.element.checked).toBe(true)
		expect(textOf(wrapper, "-mode-text")).toContain("nothing is collected")
		expect(textOf(wrapper, "-runs-as")).toBeNull()
		expect(textOf(wrapper, "-saved-mode")).toBeNull()
		expect(box(wrapper, "windows").element.value).toBe(`C:\\Temp\\*\n${DOWNLOADS}`)
		expect(box(wrapper, "windows").attributes("aria-label")).toBe("Windows file globs, one per line")
		expect(textOf(wrapper, "-windows-count")).toBe("2 of at most 32")
		expect(box(wrapper, "linux").element.value).toBe("")
		expect(textOf(wrapper, "-linux-count")).toBe("None: no file is collected")
	})

	it("always says to leave Linux empty, and only Linux", () => {
		const wrapper = render()
		expect(textOf(wrapper, "-linux-caution")).toMatch(
			/^Leave Linux empty for now\. On Linux, Velociraptor follows links/
		)
		expect(wrapper.get('[data-testid="automation-files-windows"]').text()).not.toContain("links")
	})

	it("a mode is chosen on its own, and says what files run as while level 2 is stricter", async () => {
		const wrapper = render()
		await wrapper.get('[data-testid="automation-files-auto"] input').setValue(true)
		expect(emitted(wrapper)?.mode).toBe("auto")
		expect(textOf(wrapper, "-saved-mode")).toBe("Saved mode: Shadow")
		expect(textOf(wrapper, "-mode-text")).toContain("while level 2 itself runs on auto")
		expect(textOf(wrapper, "-runs-as")).toBe(
			"Runs as shadow: level 2 runs as shadow, and a file runs in the stricter of the two modes."
		)
		// Level 2's choice on the card counts before it is saved.
		await wrapper.setProps({ level2Mode: "off" })
		expect(textOf(wrapper, "-runs-as")).toBe("Level 2 is off, so no file is collected or recorded.")
		await wrapper.get('[data-testid="automation-files-propose"] input').setValue(true)
		expect(textOf(wrapper, "-mode-text")).toContain(
			"The file becomes a card on the alert and on the AI Analyst page's Approvals tab"
		)
	})

	it("says which line is wrong and why, its invisible characters shown", async () => {
		const wrapper = render()
		await box(wrapper, "windows").setValue(`${DOWNLOADS}\nTemp\\*\nC:\\a\u202Etxt.exe`)
		const errors = wrapper.findAll('[data-testid="automation-files-windows-error"]')
		expect(errors.map(error => error.text().replace(/\s+/g, " "))).toEqual([
			"Line 2 Temp\\* must start with a drive, like C:\\",
			"Line 3 C:\\a⟨U+202E⟩txt.exe has an invisible or look-alike character"
		])
		expect(wrapper.get('[data-testid="automation-files-windows-globs"]').classes()).toContain(
			"n-input--error-status"
		)
		expect(wrapper.find('[data-testid="automation-files-linux-error"]').exists()).toBe(false)
		await box(wrapper, "windows").setValue(DOWNLOADS)
		expect(wrapper.find('[data-testid="automation-files-windows-error"]').exists()).toBe(false)
	})

	it("marks more globs than CoPilot stores", async () => {
		const wrapper = render()
		await box(wrapper, "windows").setValue(Array.from({ length: 33 }, (_, n) => `C:\\Temp\\${n}`).join("\n"))
		expect(textOf(wrapper, "-windows-count")).toBe("33 of at most 32")
		expect(wrapper.get('[data-testid="automation-files-windows-count"]').classes()).toContain("text-error")
	})

	it("shows a stored glob CoPilot refuses beside the box, never in it, and takes it off", async () => {
		const bad = "C:\\Users\\*\nC:\\**"
		const wrapper = render(
			policy({ file_allow_globs: { windows: [bad, DOWNLOADS] }, file_invalid_globs: { windows: [bad] } })
		)
		expect(box(wrapper, "windows").element.value).toBe(DOWNLOADS)
		const invalid = wrapper.get('[data-testid="automation-files-windows-invalid"]')
		expect(invalid.text()).toContain("Not a valid glob: never matches")
		expect(invalid.get('[data-testid="talon-command-text"]').element.textContent).toBe(bad)
		await invalid.get("button").trigger("click")
		expect(emitted(wrapper)?.removed).toEqual({ windows: [bad], linux: [] })
		expect(wrapper.find('[data-testid="automation-files-windows-invalid"]').exists()).toBe(false)
		expect(textOf(wrapper, "-windows-count")).toBe("1 of at most 32")
	})

	it("says what is never collected, and lists it when opened", async () => {
		const wrapper = render()
		expect(textOf(wrapper, "-never")).toMatch(/^Never collected, whatever the globs allow: credentials, keys/)
		expect(textOf(wrapper, "-never-list")).toBeNull()
		await wrapper.get('[data-testid="automation-files-never"]').trigger("click")
		const list = textOf(wrapper, "-never-list")
		for (const pattern of ["id_rsa*", "Windows\\System32\\config", "Login Data*", "etc/shadow*"]) {
			expect(list).toContain(pattern)
		}
	})

	it("shows the deployment's approval, and how to give it", () => {
		expect(textOf(render(), "-approval")).toBe("Approved for this CoPilot")
		const wrapper = render(policy({ file_collection_approved: false }), {
			settings: settings({ file_collection_approved: false, file_definition_matches: null })
		})
		expect(textOf(wrapper, "-approval")).toBeNull()
		expect(textOf(wrapper, "-not-approved")).toContain("no file is collected, whatever the mode")
		expect(textOf(wrapper, "-not-approved")).toContain("file_collection_approved")
	})

	it("says when the approved definition changed or wasn't checked, and never guesses", () => {
		const approval = (props: Parameters<typeof render>[1]) => textOf(render(policy(), props), "-approval")
		expect(approval({ settings: settings({ file_definition_matches: false }) })).toBe(
			"Definition changed: won't run until approved again"
		)
		expect(approval({ settings: settings({ file_definition_matches: null }) })).toBe(
			"Approved; definition not checked"
		)
		expect(approval({ settings: null, settingsFailed: true })).toBe("Approved; definition not checked")
		// Not read yet, or read before the approval: the policy's own answer is all there is.
		expect(approval({ settings: null })).toBe("Approved for this CoPilot")
		expect(
			approval({ settings: settings({ file_collection_approved: false, file_definition_matches: null }) })
		).toBe("Approved for this CoPilot")
	})

	it("can't be changed while the policy saves", () => {
		const bad = "C:\\"
		const wrapper = render(
			policy({ file_allow_globs: { windows: [bad] }, file_invalid_globs: { windows: [bad] } }),
			{ disabled: true }
		)
		expect(box(wrapper, "windows").attributes("disabled")).toBeDefined()
		expect(wrapper.get('[data-testid="automation-files-auto"] input').attributes("disabled")).toBeDefined()
		expect(
			wrapper.get('[data-testid="automation-files-windows-invalid"] button').attributes("disabled")
		).toBeDefined()
	})
})
