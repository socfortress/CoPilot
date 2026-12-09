/**
 * Keyboard shortcuts (D19): resolveShortcut's table and the central handler's focus gate. The builder NEVER
 * claims Ctrl/Cmd+K (CoPilot's search), Ctrl/Cmd+F (the browser's find), Ctrl/Cmd+D or Ctrl+<digit>; leaves
 * Save, Go to, Esc and the debugger to their own handlers; and is inert in a field, so typing a comment never
 * adds a block while Ctrl+S still saves (TopBar's handler, which resolveShortcut never takes). Copy and paste
 * never take the key from selected text, and Enter never takes a focused button's.
 */
import { afterEach, describe, expect, it } from "vitest"
import { claims, focusKind, resolveShortcut, SHORTCUTS } from "../shortcuts"

function key(k: string, code: string, mods: Partial<Pick<KeyboardEvent, "ctrlKey" | "metaKey" | "shiftKey" | "altKey">> = {}): KeyboardEvent {
	return new KeyboardEvent("keydown", { key: k, code, ...mods })
}

describe("resolveShortcut never claims what belongs to CoPilot or the browser", () => {
	it.each([
		["Ctrl+K", key("k", "KeyK", { ctrlKey: true })],
		["Cmd+K", key("k", "KeyK", { metaKey: true })],
		["Ctrl+F", key("f", "KeyF", { ctrlKey: true })],
		["Cmd+F", key("f", "KeyF", { metaKey: true })],
		["Ctrl+D", key("d", "KeyD", { ctrlKey: true })],
		["Cmd+D", key("d", "KeyD", { metaKey: true })],
		["Ctrl+1", key("1", "Digit1", { ctrlKey: true })],
		["Ctrl+6", key("6", "Digit6", { ctrlKey: true })],
		["Cmd+8", key("8", "Digit8", { metaKey: true })],
		["Ctrl+S (TopBar saves)", key("s", "KeyS", { ctrlKey: true })],
		["Cmd+S", key("s", "KeyS", { metaKey: true })],
		["Ctrl+` (the debugger)", key("`", "Backquote", { ctrlKey: true })],
		["g (Go to)", key("g", "KeyG")],
		["Esc", key("Escape", "Escape")],
		["Cmd+Y (macOS History)", key("y", "KeyY", { metaKey: true })],
		["Alt+6", key("6", "Digit6", { altKey: true })],
		["9", key("9", "Digit9")]
	])("%s → null", (_label, e) => {
		expect(resolveShortcut(e)).toBe(null)
	})
})

describe("resolveShortcut's own keys", () => {
	it.each([
		["1", key("1", "Digit1"), { id: "add-block", blockKey: "1" }],
		["2", key("2", "Digit2"), { id: "add-block", blockKey: "2" }],
		["3", key("3", "Digit3"), { id: "no-code" }],
		["6", key("6", "Digit6"), { id: "add-block", blockKey: "6" }],
		["8", key("8", "Digit8"), { id: "add-block", blockKey: "8" }],
		["Numpad 5 (NumLock on)", key("5", "Numpad5"), { id: "add-block", blockKey: "5" }],
		["AZERTY 1 (Shift+Digit1 types 1)", key("1", "Digit1", { shiftKey: true }), { id: "add-block", blockKey: "1" }],
		["Shift+1", key("!", "Digit1", { shiftKey: true }), { id: "fit" }],
		["Ctrl+C", key("c", "KeyC", { ctrlKey: true }), { id: "copy" }],
		["Cmd+V", key("v", "KeyV", { metaKey: true }), { id: "paste" }],
		["Ctrl+Z", key("z", "KeyZ", { ctrlKey: true }), { id: "undo" }],
		["Ctrl+Shift+Z", key("Z", "KeyZ", { ctrlKey: true, shiftKey: true }), { id: "redo" }],
		["Ctrl+Y", key("y", "KeyY", { ctrlKey: true }), { id: "redo" }],
		["Ctrl+Shift+F", key("F", "KeyF", { ctrlKey: true, shiftKey: true }), { id: "arrange" }],
		["Ctrl+B", key("b", "KeyB", { ctrlKey: true }), { id: "apps-search" }],
		["/", key("/", "Slash"), { id: "apps-search" }],
		["+", key("+", "Equal", { shiftKey: true }), { id: "zoom-in" }],
		["-", key("-", "Minus"), { id: "zoom-out" }],
		["ArrowDown", key("ArrowDown", "ArrowDown"), { id: "nav-next" }],
		["ArrowLeft", key("ArrowLeft", "ArrowLeft"), { id: "nav-prev" }],
		["Enter", key("Enter", "Enter"), { id: "enter-config" }],
		["Ctrl+Enter", key("Enter", "Enter", { ctrlKey: true }), { id: "dry-run" }],
		["?", key("?", "Slash", { shiftKey: true }), { id: "shortcut-sheet" }]
	])("%s", (_label, e, intent) => {
		expect(resolveShortcut(e)).toEqual(intent)
	})

	it("numpad keys with NumLock off navigate instead of adding a block", () => {
		expect(resolveShortcut(key("ArrowRight", "Numpad6"))).toEqual({ id: "nav-next" })
		expect(resolveShortcut(key("ArrowUp", "Numpad8"))).toEqual({ id: "nav-prev" })
		expect(resolveShortcut(key("End", "Numpad1"))).toBe(null)
		expect(resolveShortcut(key("Home", "Numpad7"))).toBe(null)
	})
})

describe("the focus gate", () => {
	afterEach(() => {
		document.body.innerHTML = ""
	})

	function mountDom() {
		document.body.innerHTML = `
			<div class="rb-body">
				<div class="vue-flow">
					<div class="vue-flow__node" data-id="a" tabindex="0"><button class="plus">+</button></div>
					<button class="toolbar">Fit</button>
				</div>
				<textarea class="notes"></textarea>
				<input class="name" />
				<div class="ed" contenteditable="true"></div>
				<button class="panel-btn">Docs</button>
			</div>
			<button class="elsewhere">CoPilot</button>`
		const q = (s: string) => document.querySelector(s) as Element
		return q
	}

	it("classifies where focus is", () => {
		const q = mountDom()
		expect(focusKind(null, document.body)).toBe("body")
		expect(focusKind(document.body, document.body)).toBe("body")
		expect(focusKind(q(".notes"), document.body)).toBe("field")
		expect(focusKind(q(".name"), document.body)).toBe("field")
		expect(focusKind(q(".vue-flow__node"), document.body)).toBe("canvas-item")
		expect(focusKind(q(".plus"), document.body)).toBe("canvas-control")
		expect(focusKind(q(".toolbar"), document.body)).toBe("canvas-control")
		expect(focusKind(q(".panel-btn"), document.body)).toBe("panel")
		expect(focusKind(q(".elsewhere"), document.body)).toBe("outside")
	})

	it("typing in a comment or a name field never triggers a shortcut", () => {
		for (const id of ["add-block", "no-code", "copy", "paste", "undo", "nav-next", "enter-config", "shortcut-sheet", "zoom-in", "dry-run"] as const) {
			expect(claims(id, "field", false)).toBe(false)
		}
	})

	it("keys pressed outside the builder are never taken", () => {
		expect(claims("undo", "outside", false)).toBe(false)
		expect(claims("add-block", "outside", false)).toBe(false)
	})

	it("copy and paste leave selected text, and the side panes, to the browser", () => {
		expect(claims("copy", "body", true)).toBe(false)
		expect(claims("copy", "canvas-item", true)).toBe(false)
		expect(claims("copy", "panel", false)).toBe(false)
		expect(claims("paste", "panel", false)).toBe(false)
		expect(claims("copy", "body", false)).toBe(true)
		expect(claims("copy", "canvas-item", false)).toBe(true)
		expect(claims("paste", "canvas-control", false)).toBe(true)
	})

	it("arrows and Enter are the canvas's only with nothing focused or on a block, never on a button", () => {
		expect(claims("enter-config", "canvas-control", false)).toBe(false)
		expect(claims("nav-next", "canvas-control", false)).toBe(false)
		expect(claims("nav-prev", "panel", false)).toBe(false)
		expect(claims("enter-config", "canvas-item", false)).toBe(true)
		expect(claims("nav-next", "body", false)).toBe(true)
	})

	it("the rest work anywhere in the builder", () => {
		expect(claims("undo", "panel", false)).toBe(true)
		expect(claims("add-block", "canvas-control", false)).toBe(true)
		expect(claims("shortcut-sheet", "body", true)).toBe(true)
	})
})

describe("the shortcut table", () => {
	it("lists every key the builder claims and the ones others own", () => {
		const ids = SHORTCUTS.map(s => s.id)
		for (const id of ["add-action", "no-code", "apps-search", "arrange", "fit", "zoom-in", "zoom-out", "go-to", "copy", "paste", "undo", "redo", "delete", "box-select", "multi-select", "nav", "enter-config", "escape", "save", "dry-run", "debugger", "shortcut-sheet"]) {
			expect(ids).toContain(id)
		}
		expect(new Set(ids).size).toBe(ids.length)
	})

	it("never shows two alternative keys as a chord", () => {
		const del = SHORTCUTS.find(s => s.id === "delete")
		expect(del?.keys).toEqual(["Delete"])
		expect(del?.label).toContain("Backspace")
	})
})
