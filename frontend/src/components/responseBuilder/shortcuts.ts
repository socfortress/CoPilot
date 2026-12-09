// The Response Builder's keyboard shortcuts (D19, SOAR_BUILDER_DESIGN.md section 8.5). Pure: a metadata table
// that drives the shortcut sheet and the toolbar tooltips, and `resolveShortcut`, which turns a KeyboardEvent
// into the intent the builder's central handler owns — or null when the key belongs to someone else. The
// central handler is INERT while a field is focused (`focusKind` / `claims` below decide that), so these bare
// keys never fire while an analyst is typing a block name or a comment.
//
// Four combinations are NEVER claimed, so CoPilot's global search (Ctrl/Cmd+K), the browser's find
// (Ctrl/Cmd+F), Ctrl/Cmd+D and Ctrl+<digit> keep working: resolveShortcut returns null for them and the
// handler never calls preventDefault. Save (Ctrl/Cmd+S), Go-to (g), Esc and the debugger (Ctrl/Cmd+`) are
// owned by other handlers, so they are listed in the sheet but resolve to null here (no double-fire).

/** An intent the builder's central handler acts on. */
export type ShortcutId =
	| "add-block"
	| "no-code"
	| "copy"
	| "paste"
	| "undo"
	| "redo"
	| "arrange"
	| "fit"
	| "zoom-in"
	| "zoom-out"
	| "apps-search"
	| "nav-next"
	| "nav-prev"
	| "enter-config"
	| "dry-run"
	| "shortcut-sheet"

/**
 * RB-41: the intents that change the canvas. While a sheet or the maximized Data pane hides it (inert behind them), none
 * of them acts: nothing may change a playbook the analyst can't see. Copy, zoom, fit and the Data pane's stepping still do.
 */
export const CANVAS_EDIT_SHORTCUTS: ReadonlySet<ShortcutId> = new Set<ShortcutId>(["add-block", "paste", "undo", "redo", "arrange"])

export interface ShortcutIntent {
	id: ShortcutId
	/** For `add-block`: the block menu's key cap ("1", "2", "4"–"8") the digit stands for. */
	blockKey?: string
}

/** One row of the shortcut sheet (and a tooltip source). `ownedElsewhere` rows are shown but not resolved here. */
export interface ShortcutRow {
	id: string
	keys: string[]
	label: string
	section: "Blocks" | "Canvas" | "Edit" | "Navigate" | "Run"
	ownedElsewhere?: boolean
}

export const SHORTCUTS: readonly ShortcutRow[] = [
	// Blocks
	{ id: "add-action", keys: ["1"], label: "Add an Action block", section: "Blocks" },
	{ id: "add-playbook", keys: ["2"], label: "Add a Playbook block", section: "Blocks" },
	{ id: "add-utility", keys: ["4"], label: "Add a Utility block (Extract)", section: "Blocks" },
	{ id: "add-filter", keys: ["5"], label: "Add a Filter block", section: "Blocks" },
	{ id: "add-decision", keys: ["6"], label: "Add a Decision block", section: "Blocks" },
	{ id: "add-format", keys: ["7"], label: "Add a Format block", section: "Blocks" },
	{ id: "add-prompt", keys: ["8"], label: "Add a Prompt block", section: "Blocks" },
	{ id: "no-code", keys: ["3"], label: "There is no code block in CoPilot", section: "Blocks" },
	// Canvas
	{ id: "apps-search", keys: ["Ctrl / Cmd", "B"], label: "Focus the Apps & Actions search (or /)", section: "Canvas" },
	{ id: "arrange", keys: ["Ctrl / Cmd", "Shift", "F"], label: "Auto-arrange the blocks", section: "Canvas" },
	{ id: "fit", keys: ["Shift", "1"], label: "Fit the response to view", section: "Canvas" },
	{ id: "zoom-in", keys: ["+"], label: "Zoom in", section: "Canvas" },
	{ id: "zoom-out", keys: ["−"], label: "Zoom out", section: "Canvas" },
	{ id: "go-to", keys: ["G"], label: "Go to block", section: "Canvas", ownedElsewhere: true },
	// Edit
	{ id: "copy", keys: ["Ctrl / Cmd", "C"], label: "Copy the selected blocks", section: "Edit" },
	{ id: "paste", keys: ["Ctrl / Cmd", "V"], label: "Paste blocks at the cursor", section: "Edit" },
	{ id: "undo", keys: ["Ctrl / Cmd", "Z"], label: "Undo", section: "Edit" },
	{ id: "redo", keys: ["Ctrl / Cmd", "Shift", "Z"], label: "Redo (or Ctrl+Y)", section: "Edit" },
	{ id: "delete", keys: ["Delete"], label: "Delete the selected blocks (or Backspace)", section: "Edit", ownedElsewhere: true },
	{ id: "box-select", keys: ["Shift", "drag"], label: "Box-select blocks", section: "Edit", ownedElsewhere: true },
	{ id: "multi-select", keys: ["Ctrl / Cmd", "click"], label: "Add a block to the selection", section: "Edit", ownedElsewhere: true },
	// Navigate
	{ id: "nav", keys: ["↑ ↓ ← →"], label: "Move between blocks in run order", section: "Navigate" },
	{ id: "enter-config", keys: ["Enter"], label: "Configure the selected block", section: "Navigate" },
	{ id: "escape", keys: ["Esc"], label: "Close an overlay, or clear the selection", section: "Navigate", ownedElsewhere: true },
	// Run
	{ id: "save", keys: ["Ctrl / Cmd", "S"], label: "Save the playbook", section: "Run", ownedElsewhere: true },
	{ id: "dry-run", keys: ["Ctrl / Cmd", "Enter"], label: "Dry run", section: "Run" },
	{ id: "debugger", keys: ["Ctrl / Cmd", "`"], label: "Open the debugger", section: "Run", ownedElsewhere: true },
	{ id: "shortcut-sheet", keys: ["?"], label: "Show this shortcut sheet", section: "Run" }
]

/** The digit (1–8) a Digit/Numpad code names, or null for any other code. */
function digitOf(code: string): string | null {
	const m = /^(?:Digit|Numpad)([1-8])$/.exec(code)
	return m ? m[1] : null
}

/** The block menu key cap a digit adds a block for (3 has none — there is no code block). */
const BLOCK_DIGITS = new Set(["1", "2", "4", "5", "6", "7", "8"])

/**
 * The intent a key press carries, or null when the key is not one the central handler owns. Returns null (and
 * so the handler never preventDefaults) for Ctrl/Cmd+K, Ctrl/Cmd+F, Ctrl/Cmd+D, Ctrl+<digit>, and for the keys
 * other handlers own (Save, g, Esc, the debugger). The focus gate is the handler's, not this function's.
 */
export function resolveShortcut(e: KeyboardEvent): ShortcutIntent | null {
	const ctrl = e.ctrlKey || e.metaKey
	const key = e.key
	const lower = key.length === 1 ? key.toLowerCase() : key
	const digit = digitOf(e.code)
	// A bare digit is a digit only when the key says so too: Numpad keys with NumLock off send arrows / Home / End.
	const typedDigit = digit && /^[1-8]$/.test(key) ? digit : null

	if (ctrl) {
		// Auto-arrange, checked before the never-claimed f/k/d below (its key is "f" too).
		if (e.shiftKey && lower === "f") return { id: "arrange" }
		// Never claimed: CoPilot's search, the browser's find, Ctrl/Cmd+D, and Ctrl+<digit>.
		if (lower === "k" || lower === "f" || lower === "d") return null
		if (digit) return null
		if (lower === "c") return { id: "copy" }
		if (lower === "v") return { id: "paste" }
		if (lower === "z") return { id: e.shiftKey ? "redo" : "undo" }
		// Ctrl+Y only: Cmd+Y is the browser's History on macOS.
		if (lower === "y" && e.ctrlKey && !e.metaKey && !e.shiftKey) return { id: "redo" }
		if (lower === "b") return { id: "apps-search" }
		if (key === "Enter") return { id: "dry-run" }
		// Save (S), the debugger (`) and anything else under Ctrl/Cmd are not ours.
		return null
	}

	if (e.altKey) return null

	// Shift+1 (the top-row key, whatever it types) is Fit. A layout whose digits need Shift (AZERTY) types "1".
	if (e.code === "Digit1" && e.shiftKey && key !== "1") return { id: "fit" }
	if (typedDigit) {
		if (typedDigit === "3") return { id: "no-code" }
		if (BLOCK_DIGITS.has(typedDigit)) return { id: "add-block", blockKey: typedDigit }
		return null
	}

	if (key === "+" || key === "=") return { id: "zoom-in" }
	if (key === "-" || key === "_") return { id: "zoom-out" }
	if (key === "/") return { id: "apps-search" }
	if (key === "?") return { id: "shortcut-sheet" }
	if (key === "ArrowDown" || key === "ArrowRight") return { id: "nav-next" }
	if (key === "ArrowUp" || key === "ArrowLeft") return { id: "nav-prev" }
	if (key === "Enter") return { id: "enter-config" }

	// Bare g (Go to block), Esc and everything else are owned elsewhere or unbound.
	return null
}

/**
 * Where keyboard focus is, as the central handler sees it:
 * - `field`: an input, textarea, select or contenteditable (every single-key shortcut is off);
 * - `body`: nothing focused;
 * - `canvas-item`: the canvas itself, a block's wrapper or the box-selection (arrow keys and Enter are ours);
 * - `canvas-control`: a button or link inside the canvas (Enter clicks it, arrows are not claimed);
 * - `panel`: anything else inside the builder; `outside`: anywhere else on the page.
 */
export type FocusKind = "field" | "body" | "canvas-item" | "canvas-control" | "panel" | "outside"

const CANVAS_ITEM = ".vue-flow, .vue-flow__pane, .vue-flow__node, .vue-flow__nodesselection-rect"

export function focusKind(el: Element | null, body: Element | null): FocusKind {
	if (!el || el === body) return "body"
	const h = el as HTMLElement
	if (h.tagName === "INPUT" || h.tagName === "TEXTAREA" || h.tagName === "SELECT" || h.isContentEditable) return "field"
	if (h.matches?.(CANVAS_ITEM)) return "canvas-item"
	if (h.closest?.(".vue-flow")) return "canvas-control"
	if (h.closest?.(".rb-body")) return "panel"
	return "outside"
}

/**
 * Whether the central handler claims an intent where focus is (and so calls preventDefault):
 * - never in a field or outside the builder;
 * - copy / paste only on the canvas or with nothing focused, and never while text is selected, so copying an
 *   IOC from a result, a doc or an error still reaches the system clipboard;
 * - arrow navigation and Enter only with nothing focused or on a canvas item, never on a button (Enter clicks it);
 * - every other intent anywhere inside the builder.
 */
export function claims(id: ShortcutId, focus: FocusKind, textSelected: boolean): boolean {
	if (focus === "field" || focus === "outside") return false
	if (id === "copy" || id === "paste") return !textSelected && (focus === "body" || focus === "canvas-item" || focus === "canvas-control")
	if (id === "nav-next" || id === "nav-prev" || id === "enter-config") return focus === "body" || focus === "canvas-item"
	return true
}

// RB-40: what describes a block and a connection on the canvas, in place of Vue Flow's own key descriptions (which name
// keys the builder takes over: on a focused block it owns the arrows and Enter, and Delete never removes a connection).
// ResponseBuilder.vue renders both texts, hidden, under these ids; useBuilder points each node and edge at them.
export const CANVAS_BLOCK_KEYS_ID = "rb-canvas-block-keys"
export const CANVAS_EDGE_KEYS_ID = "rb-canvas-edge-keys"
export const CANVAS_TERMINAL_KEYS_ID = "rb-canvas-terminal-keys"
export const CANVAS_BLOCK_KEYS =
	"Arrow keys move to the next or previous block in run order. Enter configures the block. Delete or Backspace removes the selected blocks. Press ? to see every shortcut."
// Start and End can be neither configured nor removed: their description names only the keys that do something there.
export const CANVAS_TERMINAL_KEYS = "Arrow keys move to the next or previous block in run order. Press ? to see every shortcut."
export const CANVAS_EDGE_KEYS =
	"Enter or Space selects this connection, and shows its Delete and Insert buttons. Backspace then removes it, and Esc clears the selection."
