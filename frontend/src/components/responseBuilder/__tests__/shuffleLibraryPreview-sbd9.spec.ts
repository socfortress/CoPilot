/**
 * SBD-9: the Shuffle library preview shows, before an app is activated, each action's destination inputs ("Sends data
 * to: …"), the app's categories and whether it needs a credential. Every value is Shuffle's (hidden characters marked),
 * whole, as text.
 */
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import {
	libraryPreview,
	PREVIEW_CREDENTIAL_REQUIRED,
	PREVIEW_DEST_HINT,
	PREVIEW_NO_CREDENTIAL
} from "../shuffleLibrary"
import ShuffleLibraryPreview from "../ShuffleLibraryPreview.vue"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({
		name: "Icon",
		props: { name: String, size: Number },
		setup: props => () => h("i", { class: "icon-stub", "data-icon": props.name })
	})
}))

const LONG = `https_destination_${"x".repeat(200)}`

function app(over: Record<string, unknown> = {}) {
	return {
		app: {
			library_id: "lib-mail",
			name: "Mailer",
			categories: ["SIEM", "EDR", 3, "  ", null],
			credential_required: true,
			actions: [
				{ name: "send_mail", label: "Send mail", parameters: [{ name: "url", required: true }], destination_inputs: ["url", "recipient", LONG] },
				{ name: "get_status", label: "Get status", parameters: [] },
				{ name: "garbage", destination_inputs: "url" }
			],
			...over
		}
	}
}

describe("the model (SBD-9)", () => {
	it("reads categories, the credential flag and each action's destination inputs defensively", () => {
		const p = libraryPreview(app())
		expect(p?.categories).toEqual(["SIEM", "EDR"])
		expect(p?.credentialRequired).toBe(true)
		expect(p?.actions.map(a => a.destinationInputs)).toEqual([["url", "recipient", LONG], [], []])
		expect(libraryPreview(app({ credential_required: false }))?.credentialRequired).toBe(false)
		expect(libraryPreview(app({ credential_required: "true" }))?.credentialRequired).toBeNull()
		expect(libraryPreview(app({ credential_required: undefined, categories: "SIEM" }))?.credentialRequired).toBeNull()
		expect(libraryPreview(app({ categories: "SIEM" }))?.categories).toEqual([])
	})
})

function render(data: unknown) {
	return mount(ShuffleLibraryPreview, { props: { state: { loading: false, error: null, preview: libraryPreview(data) } } })
}

describe("shuffleLibraryPreview (SBD-9)", () => {
	it("says where an action sends data, on that action only, in full", () => {
		const w = render(app())
		const actions = w.findAll("[data-test=shuffle-library-action]")
		const dest = actions[0].find("[data-test=shuffle-library-dest]")
		expect(dest.text()).toBe(`Sends data to: url, recipient, ${LONG}`)
		// the explanation is visible text, not only a hover title
		expect(actions[0].find("[data-test=shuffle-library-dest-hint]").text()).toBe(PREVIEW_DEST_HINT)
		expect(PREVIEW_DEST_HINT).toContain("input names")
		expect(dest.text()).not.toContain("…")
		expect(actions[1].find("[data-test=shuffle-library-dest]").exists()).toBe(false)
		expect(actions[1].find("[data-test=shuffle-library-dest-hint]").exists()).toBe(false)
	})

	it("marks a hidden character in a destination input, never shows it raw", () => {
		const w = render(app({ actions: [{ name: "send", destination_inputs: ["re‮cipient"] }] }))
		const dest = w.find("[data-test=shuffle-library-dest]").text()
		expect(dest).toContain("⟨U+202E⟩")
		expect(dest).not.toContain("‮")
	})

	it("lists the app's categories", () => {
		expect(render(app()).find("[data-test=shuffle-library-preview-categories]").text()).toBe("Categories: SIEM, EDR")
		expect(render(app({ categories: [] })).find("[data-test=shuffle-library-preview-categories]").exists()).toBe(false)
	})

	it("says whether the app needs a credential, and nothing when the answer doesn't say", () => {
		const needs = render(app()).find("[data-test=shuffle-library-credential]")
		expect(needs.text()).toBe(PREVIEW_CREDENTIAL_REQUIRED)
		expect(needs.find(".icon-stub").attributes("data-icon")).toBe("carbon:locked")
		expect(render(app({ credential_required: false })).find("[data-test=shuffle-library-credential]").text()).toBe(PREVIEW_NO_CREDENTIAL)
		expect(render(app({ credential_required: null })).find("[data-test=shuffle-library-credential]").exists()).toBe(false)
	})
})
