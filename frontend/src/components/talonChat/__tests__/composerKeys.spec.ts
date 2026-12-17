/**
 * The Talon chat composers' keys (#1442): Enter sends, Shift+Enter writes a new line, Ctrl or ⌘ with
 * Enter sends too, Alt with Enter is the browser's; never while an input method composes, which
 * Safari reports only as `keyCode` 229.
 */
import { describe, expect, it } from "vitest"
import { sendsMessage } from "../composerKeys"

function keydown(init: KeyboardEventInit & { keyCode?: number }): KeyboardEvent {
	const { keyCode, ...rest } = init
	const event = new KeyboardEvent("keydown", { bubbles: true, cancelable: true, ...rest })
	if (keyCode !== undefined) Object.defineProperty(event, "keyCode", { value: keyCode })
	return event
}

describe("talon chat composer keys", () => {
	it.each([
		["Enter", { key: "Enter", keyCode: 13 }],
		["the numeric keypad's Enter", { key: "Enter", code: "NumpadEnter", keyCode: 13 }],
		["Ctrl+Enter", { key: "Enter", ctrlKey: true }],
		["⌘+Enter", { key: "Enter", metaKey: true }]
	])("%s sends", (_name, init) => {
		expect(sendsMessage(keydown(init))).toBe(true)
	})

	it.each([
		["Shift+Enter", { key: "Enter", shiftKey: true }],
		["Ctrl+Shift+Enter", { key: "Enter", shiftKey: true, ctrlKey: true }],
		["Alt+Enter", { key: "Enter", altKey: true }],
		["Enter confirming a composition", { key: "Enter", isComposing: true }],
		["Safari's Enter confirming a composition", { key: "Enter", keyCode: 229 }],
		["a key an input method is processing", { key: "Process", keyCode: 229 }],
		["a letter", { key: "a" }],
		["Tab", { key: "Tab" }],
		["Escape", { key: "Escape" }]
	])("%s doesn't send", (_name, init) => {
		expect(sendsMessage(keydown(init))).toBe(false)
	})
})
