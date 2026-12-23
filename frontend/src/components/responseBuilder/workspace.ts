// The editor's three-pane workspace (SOAR_BUILDER_DESIGN.md sections 2.1–2.7), as pure functions: which
// layout a window width gets, what each pane shows, the run order the Data pane steps through, what Esc
// does where, and the top bar's banners and blast-radius chips. useWorkspace.ts and the components read
// these; the tests pin them without mounting anything.
import type { Tone } from "./blockView"
import type { CatalogSources } from "./catalog"
import { MAX_COMMENTS_PER_RUN, MAX_WRITES_PER_RUN } from "./actionDoc"
import { egressOf, egressText, own } from "./blockView"
import { PANE_WIDTH, RIGHT_PANE } from "./prefs"

/**
 * The canvas's own minimum beside two docked panes. Section 2.3 says 360px, but CoPilot's open sidebar
 * (300px) and the view's padding leave a 1060px workspace at a 1440px window: 380 + 440 + 360 can't fit,
 * so the canvas keeps D04's 240px reserve and Fit still shows every block.
 */
export const CANVAS_MIN = 240
/** A folded pane's rail. */
export const RAIL_WIDTH = 40
/** The gap an overlay leaves on the far side of the canvas. */
export const OVERLAY_GAP = 8
export const WIDE_VIEWPORT = 1440
export const DOCK_VIEWPORT = 1280
export const SHEET_VIEWPORT = 700
/**
 * The Console layout's narrow window: a workspace narrower than this keeps the left pane docked and opens the right
 * one over the canvas, so the canvas stays wide (a 1024px workspace: 284 + a 740px canvas, the result over it).
 */
export const SPLIT_BODY = 1120
/** In the split layout the left pane is at most this wide. */
export const SPLIT_LEFT_MAX = 284
/** A workspace narrower than this folds both panes to rails (one opens over the canvas at a time). */
export const OVERLAY_BODY = 760

/**
 * Docked panes beside the canvas; split (the left pane docked, the right one over the canvas from its rail); both
 * panes over the canvas from their rails; or full-screen sheets.
 */
export type WorkspaceMode = "docked" | "split" | "overlay" | "sheet"
export type PaneSide = "left" | "right"
export type PaneState = "docked" | "rail" | "overlay" | "sheet" | "maximized"
export type BuildMode = "add" | "configure"
/** The editor's two modes: Build edits the graph, Run launches it and reads the run. */
export type BuilderMode = "build" | "run"
/** The right pane's tab in Build: the selected block's settings, or the playbook's own. */
export type InspectorTab = "block" | "playbook"
export type EscapeAction = "restore" | "back-to-add" | "close-overlay" | "clear-anchor"

/**
 * The layout for a window `vw` px wide whose workspace measures `body` px (0 before it is measured): sheets up to a
 * 700px window; else by the workspace's own width: both panes as overlays under 760px, split under 1120px, docked
 * from there. Before the workspace is measured the window's width stands in (under 1280px: overlays).
 */
export function workspaceMode(vw: number, body: number): WorkspaceMode {
	if (vw > 0 && vw <= SHEET_VIEWPORT) return "sheet"
	if (body > 0) {
		if (body < OVERLAY_BODY) return "overlay"
		if (body < SPLIT_BODY || body < PANE_WIDTH.min + RIGHT_PANE.min + CANVAS_MIN) return "split"
		return "docked"
	}
	if (vw > 0 && vw < DOCK_VIEWPORT) return "overlay"
	return "docked"
}

/** What one pane shows. */
export function paneState(o: { mode: WorkspaceMode; side: PaneSide; collapsed: boolean; overlayOpen: PaneSide | null; maximized: boolean }): PaneState {
	if (o.mode === "sheet") return o.overlayOpen === o.side ? "sheet" : "rail"
	if (o.mode === "overlay") return o.overlayOpen === o.side ? "overlay" : "rail"
	// split: the right pane opens over the canvas from its rail; the left one stays docked (or folded by hand)
	if (o.mode === "split" && o.side === "right") return o.overlayOpen === "right" ? "overlay" : "rail"
	if (o.collapsed) return "rail"
	if (o.side === "right" && o.maximized) return "maximized"
	return "docked"
}

/**
 * RB-41: what a floating pane covers. A sheet (a window up to 700px) or the maximized Data pane hides the canvas
 * completely, so the canvas is made inert (its blocks and toolbar leave the Tab order and the accessibility tree), and a
 * left sheet also covers the right pane's rail. Only the Build sheet gets a scrim: it leaves the 40px strip at the
 * stage's left edge (where its rail was) showing canvas, which the scrim dims and a click on it closes the sheet. The
 * Data sheet leaves nothing of the canvas (the Build rail beside it stays usable, so it is never dimmed), and the
 * maximized pane fills the canvas: neither needs one. An overlay (701-1279px) covers nothing: the canvas stays live
 * beside it (DE-5b: View results and a double-click work from under an open overlay).
 */
export interface FloatCover {
	canvas: boolean
	coveredRail: PaneSide | null
	scrim: PaneSide | null
	scrimLeft: number
}

export function floatCover(left: PaneState, right: PaneState): FloatCover {
	if (left === "sheet") return { canvas: true, coveredRail: "right", scrim: "left", scrimLeft: 0 }
	if (right === "sheet") return { canvas: true, coveredRail: null, scrim: null, scrimLeft: 0 }
	if (right === "maximized") return { canvas: true, coveredRail: null, scrim: null, scrimLeft: 0 }
	return { canvas: false, coveredRail: null, scrim: null, scrimLeft: 0 }
}

/** RB-41: whether keyboard focus is lost: nowhere, on the page itself, on a removed element, or inside inert content. */
export function focusStranded(active: Element | null, body: Element | null): boolean {
	return !active || active === body || !active.isConnected || !!active.closest("[inert]")
}

/**
 * RB-41: where focus goes when a pane starts or stops covering the canvas, only when it was stranded (a focused block
 * under a sheet, a Close button that unmounted): into the floating pane, back to the rail it folded to, or to the
 * docked pane's own control. Null leaves focus where it is (the name field, an opener card Esc returned it to).
 */
export function coverFocusTarget(o: { prev: PaneState | undefined; state: PaneState; stranded: boolean }): "float" | "rail" | "docked" | null {
	if (!o.stranded) return null
	const covering = (s: PaneState | undefined) => s === "sheet" || s === "maximized"
	if (covering(o.state) && !covering(o.prev)) return "float"
	if (covering(o.prev) && !covering(o.state)) {
		if (o.state === "rail") return "rail"
		if (o.state === "docked") return "docked"
	}
	return null
}

/** RB-41: a drawer's width on a window `vw` px wide (0: not measured, read as 1024): 92% of it, at most `max`. */
export function drawerWidth(vw: number, max: number): number {
	return Math.min(max, Math.round((vw > 0 ? vw : 1024) * 0.92))
}

/** The Data pane starts folded on a 1280–1439px window unless a run is loaded; a stored choice wins. */
export function rightCollapsedDefault(stored: boolean | null | undefined, vw: number, hasRun: boolean): boolean {
	if (typeof stored === "boolean") return stored
	return vw > 0 && vw < WIDE_VIEWPORT && !hasRun
}

/**
 * The blocks in run order: the run's own order first (only blocks on the canvas, so a sub-playbook's inner
 * `sp/*` inner ids drop out), then every other block top to bottom, left to right.
 */
export function runOrder(canvasIds: readonly string[], positions: Readonly<Record<string, { x: number; y: number }>>, runIds: readonly string[]): string[] {
	const onCanvas = new Set(canvasIds)
	const out: string[] = []
	for (const id of runIds) {
		if (onCanvas.has(id) && !out.includes(id)) out.push(id)
	}
	const rest = canvasIds.filter(id => !out.includes(id))
	const pos = (id: string) => (Object.hasOwn(positions, id) ? positions[id] : { x: 0, y: 0 })
	rest.sort((a, b) => pos(a).y - pos(b).y || pos(a).x - pos(b).x)
	return [...out, ...rest]
}

/** The block before (-1) or after (1) `current` in `order`; null at either end. An unknown current steps to an end. */
export function stepFrom(order: readonly string[], current: string | null, dir: 1 | -1): string | null {
	if (!order.length) return null
	const at = current === null ? -1 : order.indexOf(current)
	if (at < 0) return dir > 0 ? order[0] : order[order.length - 1]
	const next = at + dir
	return next >= 0 && next < order.length ? order[next] : null
}

// The datapath picker is listed too: it takes Esc on its own root (and stops it), so this only says so twice.
const ESCAPE_OWNERS = ".n-base-selection, .n-modal-container, .n-drawer-container, .n-dialog, .n-popover, .rb-dp"
const PLAIN_FIELDS = "input, textarea, [contenteditable=''], [contenteditable='true']"

/**
 * Whether Esc belongs to something else: a select, a modal, the datapath picker, an IME, a handler that took it, or a
 * focused field. DE-5b: with `fieldsCloseFloat` (a pane floating over the canvas), a plain text field inside that
 * floating pane no longer keeps Esc: it owns no Esc of its own, so one Esc closes the pane from Configure's fields
 * too. A native <select> always keeps it (its open list takes Esc).
 */
export function ignoresEscape(
	e: Pick<KeyboardEvent, "defaultPrevented" | "isComposing" | "target">,
	opts: { fieldsCloseFloat?: boolean } = {}
): boolean {
	if (e.defaultPrevented || e.isComposing) return true
	const t = e.target as Element | null
	if (!t || typeof t.closest !== "function") return false
	if (t.closest(ESCAPE_OWNERS)) return true
	if (t.closest("select")) return true
	if (t.closest(PLAIN_FIELDS)) return !(opts.fieldsCloseFloat && t.closest(".rb-pane-float"))
	return false
}

/**
 * The layers that take Esc themselves while they are open, wherever focus is: a Naive UI modal, drawer, dialog,
 * popconfirm, dropdown or select menu. Never `.n-modal-container`, which Naive's lazy teleport keeps mounted after a
 * modal closes, and no tooltips (a hover hint owns no key). The datapath picker is not one: it sits inline in the pane
 * and handles its own Esc (stopping it), so a picker left open while focus is elsewhere never makes Esc a dead key.
 */
export const OPEN_LAYERS = ".n-modal, .n-drawer, .n-dialog, .n-popconfirm, .n-dropdown-menu, .n-base-select-menu"

/** Whether `el` is shown: neither it nor an ancestor is `hidden` or `display: none` (inline or computed). */
function isShown(el: Element): boolean {
	const view = el.ownerDocument?.defaultView ?? null
	for (let n: Element | null = el; n; n = n.parentElement) {
		if (n instanceof HTMLElement && (n.hidden || n.style.display === "none")) return false
		if (view && view.getComputedStyle(n).display === "none") return false
	}
	return true
}

/**
 * DE-5b: whether an open layer under `root` (the document) owns Esc, so a floating pane must not close on it. Only a
 * shown layer counts: Naive's select keeps its menu mounted, hidden with `display: none` (displayDirective "show"),
 * once it has opened, and a hidden menu owns nothing.
 */
export function layerOwnsEscape(root: Pick<ParentNode, "querySelectorAll"> | null | undefined): boolean {
	if (!root) return false
	return Array.from(root.querySelectorAll(OPEN_LAYERS)).some(isShown)
}

/**
 * What Esc does, from where focus is (`zone`: build, canvas, data, editor (elsewhere in the builder, or nothing
 * focused), or null outside the builder).
 */
export function escapeAction(o: {
	zone: string | null
	buildMode: BuildMode
	hasSelection: boolean
	overlayOpen: boolean
	maximized: boolean
}): EscapeAction | null {
	if (o.maximized) return "restore"
	// DE-5b: a pane floating over the canvas (overlay or sheet) closes on one Esc from wherever focus is in the
	// editor, Configure included. Docked panes never have an overlay open, so the rules below are unchanged there.
	if (o.overlayOpen && o.zone !== null) return "close-overlay"
	if (o.zone === "build" && o.buildMode === "configure") return "back-to-add"
	if (o.zone === "build" && o.buildMode === "add" && o.hasSelection) return "clear-anchor"
	return null
}

export interface Banner {
	/**
	 * `simulated-run` (D26): the open run was launched simulated and every change action that ran says it was faked;
	 * `simulated-run-live`: launched simulated, but a change action ran without saying so. Both for the life of that run view.
	 */
	kind: "simulate" | "artifacts" | "actions" | "simulated-run" | "simulated-run-live"
	text: string
}

export const SIMULATION_TEXT =
	"Simulation mode — Velociraptor actions (collect / command / quarantine) are simulated, not run on live hosts."
export const DEGRADED_TEXT = "Velociraptor couldn't be reached: the catalogue shows the analyst allowlist without descriptions"

/** The banners under the top bar: simulation, a degraded Velociraptor, the CoPilot Actions inventory's state. */
export function topBanners(simulate: boolean, sources: CatalogSources): Banner[] {
	const out: Banner[] = []
	if (simulate) out.push({ kind: "simulate", text: SIMULATION_TEXT })
	const art = sources.artifacts.data
	if (art?.degraded) {
		const reason = (art.degraded_reason || "").trim()
		out.push({ kind: "artifacts", text: reason ? `${DEGRADED_TEXT} (${reason})` : DEGRADED_TEXT })
	}
	const act = sources.actions
	const reason = (act.data?.status_reason || "").trim()
	if (act.data?.status === "not_configured") {
		out.push({ kind: "actions", text: `CoPilot Actions: ${reason || "COPILOT_API_KEY is not set"}` })
	} else if (act.data?.status === "unavailable") {
		const why = reason || (act.error || "").trim()
		out.push({ kind: "actions", text: why ? `CoPilot Actions couldn't be loaded: ${why}` : "CoPilot Actions couldn't be loaded" })
	} else if (!act.data && act.error && !act.loading) {
		out.push({ kind: "actions", text: `CoPilot Actions couldn't be loaded: ${act.error}` })
	}
	return out
}

export interface BlastChip {
	key: string
	icon: string
	text: string
	/** muted (blocks), primary (writes), warning (data leaves CoPilot, a repeated write), error (approval, a close) */
	tone: Tone
}

/** The fields of a canvas block the blast radius reads (a builder FlowNode satisfies it). */
export interface BlastNode {
	data: {
		def: { type?: string; risk?: string | null; egress?: string | null; egress_to?: readonly string[] | null }
		bindings?: Readonly<Record<string, unknown>>
		foreach?: { node: string; path?: string | null } | null
	}
}

export interface BlastOptions {
	/**
	 * How many items a for-each list holds, when known. Unset in the builder: a for-each walks another block's
	 * run-time output, so before launch its length is unknown and the run's write cap is the honest ceiling.
	 */
	listLength?: (list: { node: string; path?: string | null }) => number | null | undefined
}

/** The comment blocks (executor.py COMMENT_NODE_TYPES): capped at MAX_COMMENTS_PER_RUN within the write cap. */
export const COMMENT_TYPES: ReadonlySet<string> = new Set(["alert_comment", "case_comment"])

const CLOSERS: Readonly<Record<string, { key: string; does: string; may: string }>> = {
	alert_status: { key: "closes-alert", does: "Closes the alert", may: "May close the alert" },
	case_status: { key: "closes-case", does: "Closes the case", may: "May close the case" }
}

/**
 * Whether a status binding closes: a literal reads CLOSED the way the engine reads it (trimmed, upper case);
 * a run input may (validation lets a select take one, and its value is only known at launch). A block or
 * item reference is refused by validation, and an unset status closes nothing.
 */
function closing(binding: unknown): "closes" | "may" | null {
	if (typeof binding === "string") return binding.trim().toUpperCase() === "CLOSED" ? "closes" : null
	return binding !== null && typeof binding === "object" && "entity" in binding ? "may" : null
}

/**
 * What the whole playbook does, in words: its blocks, those that write to CoPilot, those that need approval,
 * a close of the alert or case, the most writes a for-each can make (comments capped at the run's comment
 * limit, the total at its write limit), where indicators are sent (each destination once, in canvas order,
 * as the backend names it), and a warning that a sub-playbook's blocks are not counted.
 */
export function blastChips(nodes: readonly BlastNode[], opts: BlastOptions = {}): BlastChip[] {
	let write = 0
	// SH1: a Shuffle write lands in the customer's tools through Shuffle, never in CoPilot: counted apart
	let shuffleWrite = 0
	let change = 0
	let loop = false
	let writeTimes = 0
	// Comments are tallied apart: the engine stops posting them at MAX_COMMENTS_PER_RUN, inside the write cap.
	let commentTimes = 0
	let subplaybooks = 0
	const closes = new Map<string, BlastChip>()
	const egress = new Map<string, string[]>()
	for (const n of nodes) {
		const def = n.data.def
		if (def.risk === "change") {
			change++
		} else if (def.risk === "write") {
			if (def.type?.startsWith("shuffle_")) shuffleWrite++
			else write++
			const each = n.data.foreach
			if (each) {
				loop = true
				const len = opts.listLength?.(each)
				const n = typeof len === "number" && Number.isFinite(len) ? Math.max(0, len) : Number.POSITIVE_INFINITY
				if (def.type && COMMENT_TYPES.has(def.type)) commentTimes += n
				else writeTimes += n
			} else if (def.type && COMMENT_TYPES.has(def.type)) {
				commentTimes += 1
			} else {
				writeTimes += 1
			}
		}
		if (def.type === "subplaybook") subplaybooks++
		const closer = def.type ? own(CLOSERS, def.type) : undefined
		const how = closer ? closing(n.data.bindings ? own(n.data.bindings, "status") : undefined) : null
		if (closer && how && (how === "closes" || !closes.has(closer.key))) {
			closes.set(closer.key, { key: closer.key, icon: "carbon:close-outline", text: how === "closes" ? closer.does : closer.may, tone: "error" })
		}
		const e = egressOf(def)
		if (e) {
			const to = egress.get(e.what) ?? []
			for (const d of e.to) {
				if (!to.includes(d)) to.push(d)
			}
			egress.set(e.what, to)
		}
	}
	const out: BlastChip[] = []
	if (nodes.length) {
		out.push({ key: "blocks", icon: "carbon:flow", text: `${nodes.length.toLocaleString()} ${nodes.length === 1 ? "block" : "blocks"}`, tone: "muted" })
	}
	if (write) out.push({ key: "write", icon: "carbon:edit", text: `${write.toLocaleString()} ${write === 1 ? "writes" : "write"} to CoPilot`, tone: "primary" })
	if (shuffleWrite) {
		const text = `${shuffleWrite.toLocaleString()} ${shuffleWrite === 1 ? "writes" : "write"} via Shuffle`
		out.push({ key: "write-shuffle", icon: "carbon:edit", text, tone: "primary" })
	}
	if (change) {
		out.push({ key: "change", icon: "carbon:locked", text: `${change.toLocaleString()} ${change === 1 ? "needs" : "need"} approval`, tone: "error" })
	}
	for (const key of ["closes-alert", "closes-case"]) {
		const chip = closes.get(key)
		if (chip) out.push(chip)
	}
	const times = Math.min(MAX_WRITES_PER_RUN, Math.min(MAX_COMMENTS_PER_RUN, commentTimes) + writeTimes)
	if (loop && times > 0) {
		out.push({ key: "write-times", icon: "carbon:repeat", text: `Writes up to ${times.toLocaleString()} ${times === 1 ? "time" : "times"}`, tone: "warning" })
	}
	for (const [what, to] of egress) {
		out.push({ key: `egress-${what}`, icon: "carbon:data-share", text: egressText({ what, to }), tone: "warning" })
	}
	// A sub-playbook is inlined on the server at launch, so its blocks are unknown here: say so rather than
	// let its writes, closes and egress read as none (fail closed, as its output's taint does).
	if (subplaybooks) {
		const text =
			subplaybooks === 1
				? "Runs a sub-playbook: its writes, closes and data sent out are not counted here"
				: `Runs ${subplaybooks.toLocaleString()} sub-playbooks: their writes, closes and data sent out are not counted here`
		out.push({ key: "subplaybook", icon: "carbon:flow", text, tone: "warning" })
	}
	return out
}
