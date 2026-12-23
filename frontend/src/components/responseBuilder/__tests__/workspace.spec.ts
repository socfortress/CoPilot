/**
 * The editor's three-pane workspace logic (SOAR_BUILDER_DESIGN.md sections 2.1–2.7), as pure functions:
 * which layout a window gets, what each pane shows, the run order the Data pane steps through, what Esc does
 * where, and the top bar's banners and blast-radius chips. Pinned here without mounting anything.
 */
import type { CatalogSources } from "../catalog"
import { describe, expect, it } from "vitest"
import { MAX_WRITES_PER_RUN } from "../actionDoc"
import {
	blastChips,
	escapeAction,
	ignoresEscape,
	layerOwnsEscape,
	OPEN_LAYERS,
	paneState,
	rightCollapsedDefault,
	runOrder,
	stepFrom,
	topBanners,
	workspaceMode
} from "../workspace"

describe("workspaceMode", () => {
	it("is a sheet up to a 700px window; else by the workspace's width: overlays, split, docked", () => {
		expect(workspaceMode(700, 700)).toBe("sheet")
		// under 760px of workspace both panes fold to rails
		expect(workspaceMode(900, 759)).toBe("overlay")
		// the Console layout's narrow window: the left pane docks, the right one opens over the canvas
		expect(workspaceMode(900, 760)).toBe("split")
		expect(workspaceMode(1000, 1000)).toBe("split")
		expect(workspaceMode(1200, 1024)).toBe("split")
		// a wide window with a narrow workspace is split too
		expect(workspaceMode(1600, 850)).toBe("split")
		expect(workspaceMode(1600, 1119)).toBe("split")
		expect(workspaceMode(1300, 1120)).toBe("docked")
		expect(workspaceMode(1440, 1400)).toBe("docked")
		// before the workspace is measured the window stands in
		expect(workspaceMode(1000, 0)).toBe("overlay")
		expect(workspaceMode(1440, 0)).toBe("docked")
	})
})

describe("paneState", () => {
	it("split: the left pane docks (or folds by hand), the right one is a rail that opens over the canvas", () => {
		const split = { mode: "split" as const, collapsed: false, overlayOpen: null, maximized: false }
		expect(paneState({ ...split, side: "left" })).toBe("docked")
		expect(paneState({ ...split, side: "left", collapsed: true })).toBe("rail")
		expect(paneState({ ...split, side: "right" })).toBe("rail")
		expect(paneState({ ...split, side: "right", overlayOpen: "right" })).toBe("overlay")
		// never maximized: the right pane is not docked
		expect(paneState({ ...split, side: "right", overlayOpen: "right", maximized: true })).toBe("overlay")
	})

	const base = { mode: "docked" as const, side: "left" as const, collapsed: false, overlayOpen: null, maximized: false }
	it("docks an open pane, rails a collapsed one, and maximizes the right pane", () => {
		expect(paneState(base)).toBe("docked")
		expect(paneState({ ...base, collapsed: true })).toBe("rail")
		expect(paneState({ ...base, side: "right", maximized: true })).toBe("maximized")
		// only the right pane maximizes
		expect(paneState({ ...base, side: "left", maximized: true })).toBe("docked")
	})
	it("rails a closed overlay/sheet pane and floats the open one", () => {
		expect(paneState({ ...base, mode: "overlay", overlayOpen: null })).toBe("rail")
		expect(paneState({ ...base, mode: "overlay", overlayOpen: "left" })).toBe("overlay")
		expect(paneState({ ...base, mode: "sheet", side: "right", overlayOpen: "right" })).toBe("sheet")
		expect(paneState({ ...base, mode: "sheet", side: "right", overlayOpen: "left" })).toBe("rail")
	})
})

describe("rightCollapsedDefault", () => {
	it("folds the Data pane on a 1280–1439px window without a run; a stored boolean wins", () => {
		expect(rightCollapsedDefault(null, 1300, false)).toBe(true)
		expect(rightCollapsedDefault(null, 1300, true)).toBe(false)
		expect(rightCollapsedDefault(null, 1500, false)).toBe(false)
		expect(rightCollapsedDefault(false, 1300, false)).toBe(false)
		expect(rightCollapsedDefault(true, 1500, true)).toBe(true)
	})
})

describe("runOrder + stepFrom", () => {
	const pos = { a: { x: 0, y: 200 }, b: { x: 0, y: 0 }, c: { x: 0, y: 100 } }
	it("puts the run's own order first, drops sub-playbook inner ids, then sorts the rest top to bottom", () => {
		// run reported c then a; b was never run; sp/x is an inner id not on the canvas
		expect(runOrder(["a", "b", "c"], pos, ["c", "a", "sp/x"])).toEqual(["c", "a", "b"])
		// no run: pure top-to-bottom
		expect(runOrder(["a", "b", "c"], pos, [])).toEqual(["b", "c", "a"])
	})
	it("steps through the order and returns null at either end", () => {
		const order = ["b", "c", "a"]
		expect(stepFrom(order, "b", 1)).toBe("c")
		expect(stepFrom(order, "c", -1)).toBe("b")
		expect(stepFrom(order, "a", 1)).toBeNull()
		expect(stepFrom(order, "b", -1)).toBeNull()
		expect(stepFrom([], "b", 1)).toBeNull()
		// an unknown current steps to an end
		expect(stepFrom(order, null, 1)).toBe("b")
		expect(stepFrom(order, "zzz", -1)).toBe("a")
	})
})

describe("ignoresEscape", () => {
	const el = (sel: string) => ({ closest: (q: string) => (q.split(",").some(p => sel.includes(p.trim())) ? {} : null) }) as unknown as Element
	it("leaves Esc to a field, a select menu, a modal, an IME or a handler that took it", () => {
		expect(ignoresEscape({ defaultPrevented: true, isComposing: false, target: null })).toBe(true)
		expect(ignoresEscape({ defaultPrevented: false, isComposing: true, target: null })).toBe(true)
		expect(ignoresEscape({ defaultPrevented: false, isComposing: false, target: el("input") })).toBe(true)
		expect(ignoresEscape({ defaultPrevented: false, isComposing: false, target: el(".n-base-selection") })).toBe(true)
		expect(ignoresEscape({ defaultPrevented: false, isComposing: false, target: el(".n-modal-container") })).toBe(true)
		expect(ignoresEscape({ defaultPrevented: false, isComposing: false, target: el(".rb-canvas") })).toBe(false)
	})
	// DE-5b: real DOM, so `closest` walks the tree as it does in the browser
	function inside(path: string[], leaf: string): Element {
		let parent: Element = document.createElement("div")
		for (const cls of path) {
			const d = document.createElement("div")
			d.className = cls
			parent.appendChild(d)
			parent = d
		}
		const t = document.createElement(leaf)
		parent.appendChild(t)
		return t
	}
	const esc = (target: Element, fieldsCloseFloat?: boolean) =>
		ignoresEscape({ defaultPrevented: false, isComposing: false, target }, { fieldsCloseFloat })
	it("lets a plain field of a floating pane give Esc up when asked (DE-5b)", () => {
		for (const leaf of ["input", "textarea"]) {
			expect(esc(inside(["rb-pane rb-pane-float", "rb-build-pane"], leaf), true), leaf).toBe(false)
			// not asked (a docked pane, or no pane floating): the field keeps it, as before
			expect(esc(inside(["rb-pane rb-pane-float", "rb-build-pane"], leaf)), leaf).toBe(true)
			// a field elsewhere (a docked pane, the canvas) keeps it even when asked
			expect(esc(inside(["rb-pane rb-pane-docked", "rb-build-pane"], leaf), true), leaf).toBe(true)
		}
	})
	it("keeps Esc for a select, a native select, the datapath picker or a modal even inside a floating pane (DE-5b)", () => {
		expect(esc(inside(["rb-pane rb-pane-float", "n-base-selection"], "input"), true)).toBe(true)
		expect(esc(inside(["rb-pane rb-pane-float"], "select"), true)).toBe(true)
		expect(esc(inside(["rb-pane rb-pane-float", "rb-dp"], "input"), true)).toBe(true)
		expect(esc(inside(["rb-pane rb-pane-float", "rb-dp"], "button"), true)).toBe(true)
		expect(esc(inside(["n-modal-container", "n-modal"], "input"), true)).toBe(true)
	})
	it("still yields to an IME or a handler that took the Esc, even for a floating pane's field (DE-5b)", () => {
		const t = inside(["rb-pane rb-pane-float"], "input")
		expect(ignoresEscape({ defaultPrevented: true, isComposing: false, target: t }, { fieldsCloseFloat: true })).toBe(true)
		expect(ignoresEscape({ defaultPrevented: false, isComposing: true, target: t }, { fieldsCloseFloat: true })).toBe(true)
	})
})

describe("escapeAction", () => {
	const base = { zone: "build" as string | null, buildMode: "add" as const, hasSelection: false, overlayOpen: false, maximized: false }
	it("restores a maximized pane first", () => {
		expect(escapeAction({ ...base, maximized: true })).toBe("restore")
	})
	it("leaves Configure for Add, closes an overlay, clears the add anchor, else does nothing", () => {
		expect(escapeAction({ ...base, buildMode: "configure" })).toBe("back-to-add")
		expect(escapeAction({ ...base, zone: "data", overlayOpen: true })).toBe("close-overlay")
		expect(escapeAction({ ...base, hasSelection: true })).toBe("clear-anchor")
		expect(escapeAction({ ...base, zone: "canvas" })).toBeNull()
	})
	// DE-5b: a floating pane (overlay or sheet) closes on Esc from wherever focus is in the editor, Configure included
	it("closes an open overlay from the canvas, the editor or Configure; never from outside the builder", () => {
		expect(escapeAction({ ...base, zone: "canvas", overlayOpen: true })).toBe("close-overlay")
		expect(escapeAction({ ...base, zone: "build", buildMode: "configure", overlayOpen: true })).toBe("close-overlay")
		expect(escapeAction({ ...base, zone: "build", hasSelection: true, overlayOpen: true })).toBe("close-overlay")
		expect(escapeAction({ ...base, zone: "editor", overlayOpen: true })).toBe("close-overlay")
		expect(escapeAction({ ...base, zone: null, overlayOpen: true })).toBeNull()
		expect(escapeAction({ ...base, zone: "editor", overlayOpen: false })).toBeNull()
		// a maximized pane still restores first
		expect(escapeAction({ ...base, zone: "canvas", overlayOpen: true, maximized: true })).toBe("restore")
	})
	it("keeps the docked rules: Configure goes back to Add and the canvas does nothing", () => {
		expect(escapeAction({ ...base, zone: "build", buildMode: "configure", overlayOpen: false })).toBe("back-to-add")
		expect(escapeAction({ ...base, zone: "canvas", hasSelection: true, overlayOpen: false })).toBeNull()
		expect(escapeAction({ ...base, zone: "data", overlayOpen: false })).toBeNull()
	})
})

describe("layerOwnsEscape (DE-5b)", () => {
	const rootWith = (cls: string) => {
		const root = document.createElement("div")
		const el = document.createElement("div")
		el.className = cls
		root.appendChild(el)
		return root
	}
	it("is true while a modal, drawer, dialog, popconfirm, dropdown or select menu is open", () => {
		for (const cls of ["n-modal", "n-drawer", "n-dialog", "n-popover n-popconfirm", "n-dropdown-menu", "n-base-select-menu"]) {
			expect(layerOwnsEscape(rootWith(cls)), cls).toBe(true)
		}
	})
	it("is false for the inline datapath picker, which handles its own Esc", () => {
		expect(OPEN_LAYERS).not.toContain(".rb-dp")
		expect(layerOwnsEscape(rootWith("rb-dp"))).toBe(false)
	})
	it("ignores a layer left mounted but hidden (Naive's select menu after it closed), by itself or an ancestor", () => {
		const own = rootWith("n-base-select-menu")
		const menu = own.querySelector<HTMLElement>(".n-base-select-menu")
		if (!menu) throw new Error("no menu")
		menu.style.display = "none"
		expect(layerOwnsEscape(own)).toBe(false)
		// shown again: it owns Esc
		menu.style.display = ""
		expect(layerOwnsEscape(own)).toBe(true)
		// hidden by its follower wrapper
		const root = document.createElement("div")
		const wrap = document.createElement("div")
		wrap.style.display = "none"
		const inner = document.createElement("div")
		inner.className = "n-base-select-menu"
		wrap.appendChild(inner)
		root.appendChild(wrap)
		expect(layerOwnsEscape(root)).toBe(false)
		// one hidden menu and one shown: the shown one owns it
		const shown = document.createElement("div")
		shown.className = "n-dropdown-menu"
		root.appendChild(shown)
		expect(layerOwnsEscape(root)).toBe(true)
	})
	it("is false with nothing open, for a tooltip, for a modal container left mounted after closing, and for no root", () => {
		expect(layerOwnsEscape(document.createElement("div"))).toBe(false)
		expect(layerOwnsEscape(rootWith("n-popover n-tooltip"))).toBe(false)
		expect(layerOwnsEscape(rootWith("n-modal-container"))).toBe(false)
		expect(layerOwnsEscape(null)).toBe(false)
		expect(layerOwnsEscape(undefined)).toBe(false)
	})
})

function sources(over: Partial<Record<"artifacts" | "actions", unknown>> = {}): CatalogSources {
	const empty = { data: null, loading: false, error: null }
	return {
		nodeTypes: empty,
		artifacts: empty,
		actions: empty,
		library: empty,
		...(over as object)
	} as CatalogSources
}

describe("topBanners", () => {
	it("warns on simulation, a degraded Velociraptor, and the CoPilot Actions state", () => {
		expect(topBanners(false, sources())).toEqual([])
		expect(topBanners(true, sources()).map(b => b.kind)).toEqual(["simulate"])
		const degraded = topBanners(false, sources({ artifacts: { data: { degraded: true, degraded_reason: "down" }, loading: false, error: null } }))
		expect(degraded[0].kind).toBe("artifacts")
		expect(degraded[0].text).toContain("down")
		const notConfigured = topBanners(false, sources({ actions: { data: { status: "not_configured", status_reason: "no key" }, loading: false, error: null } }))
		expect(notConfigured[0].kind).toBe("actions")
		expect(notConfigured[0].text).toContain("no key")
		const unavailable = topBanners(false, sources({ actions: { data: { status: "unavailable", status_reason: "boom" }, loading: false, error: null } }))
		expect(unavailable[0].text).toContain("boom")
	})
})

describe("blastChips", () => {
	const node = (risk: string | null) => ({ data: { def: { risk } } })
	it("counts blocks, write-backs and approvals in words, singular and plural", () => {
		expect(blastChips([])).toEqual([])
		const chips = blastChips([node(null), node("write"), node("write"), node("change")])
		expect(chips.map(c => c.key)).toEqual(["blocks", "write", "change"])
		expect(chips[0].text).toContain("4 blocks")
		expect(chips[1].text).toContain("2 write")
		expect(chips[2].text).toContain("1 need")
		expect(blastChips([node("write")])[0].text).toContain("1 block")
	})
})

// D23 + D31: the blast radius names where indicators go, a close of the alert or case, and the write ceiling.
describe("blastChips: egress, closes and the write ceiling (D23, D31)", () => {
	interface Def { type?: string; risk?: string | null; egress?: string | null; egress_to?: string[] | null }
	interface Extra { bindings?: Record<string, unknown>; foreach?: { node: string; path?: string | null } | null }
	const block = (def: Def, extra: Extra = {}) => ({ data: { def, ...extra } })
	const vt = block({ type: "virustotal_ioc", risk: "read", egress: "indicator", egress_to: ["VirusTotal"] })
	const octi = block({ type: "opencti_ioc", risk: "read", egress: "indicator", egress_to: ["OpenCTI"] })
	const chip = (chips: ReturnType<typeof blastChips>, key: string) => chips.find(c => c.key === key)

	it("lists the distinct destinations of the canvas's blocks, exactly as the backend names them", () => {
		const chips = blastChips([vt, octi, vt])
		const egress = chips.filter(c => c.key.startsWith("egress"))
		expect(egress).toHaveLength(1)
		expect(egress[0]).toEqual({ key: "egress-indicators", icon: "carbon:data-share", text: "Sends indicators to: VirusTotal, OpenCTI", tone: "warning" })
	})

	it("has no egress chip when nothing leaves CoPilot, and keeps the old chips first", () => {
		const chips = blastChips([block({ type: "event_search", risk: "read" }), block({ type: "agent_info", risk: "read", egress: null, egress_to: [] })])
		expect(chips.some(c => c.key.startsWith("egress"))).toBe(false)
		const keys = blastChips([block({ risk: null }), block({ risk: "write" }), block({ risk: "change" }), vt]).map(c => c.key)
		expect(keys).toEqual(["blocks", "write", "change", "egress-indicators"])
	})

	it("marks hidden characters in a destination, splits kinds, and fails closed on an unnamed or unknown egress", () => {
		const rlo = String.fromCharCode(0x202E)
		const bad = block({ type: "x", risk: "read", egress: "indicator", egress_to: [`Virus${rlo}Total`] })
		expect(chip(blastChips([bad]), "egress-indicators")?.text).toBe("Sends indicators to: Virus\u27E8U+202E\u27E9Total")
		const content = block({ type: "y", risk: "read", egress: "content", egress_to: ["Pastebin"] })
		const two = blastChips([vt, content])
		expect(chip(two, "egress-indicators")?.text).toBe("Sends indicators to: VirusTotal")
		expect(chip(two, "egress-content")?.text).toBe("Sends content to: Pastebin")
		expect(chip(blastChips([block({ type: "z", egress: "indicator" })]), "egress-indicators")?.text).toBe("Sends indicators to: an unnamed service")
		expect(chip(blastChips([block({ type: "z", egress: "files", egress_to: ["X"] })]), "egress-data")?.text).toBe("Sends data to: X")
	})

	it("says a literal CLOSED status closes the alert or case, in red", () => {
		const alertClose = blastChips([block({ type: "alert_status", risk: "write" }, { bindings: { status: "CLOSED" } })])
		expect(chip(alertClose, "closes-alert")).toEqual({ key: "closes-alert", icon: "carbon:close-outline", text: "Closes the alert", tone: "error" })
		const caseClose = blastChips([block({ type: "case_status", risk: "write" }, { bindings: { status: " closed " } })])
		expect(chip(caseClose, "closes-case")?.text).toBe("Closes the case")
		for (const status of ["OPEN", undefined, { node: "x", path: "status" }]) {
			const chips = blastChips([block({ type: "alert_status", risk: "write" }, { bindings: status === undefined ? {} : { status } })])
			expect(chips.some(c => c.key.startsWith("closes")), JSON.stringify(status)).toBe(false)
		}
		const may = block({ type: "alert_status", risk: "write" }, { bindings: { status: { entity: "host" } } })
		expect(chip(blastChips([may]), "closes-alert")?.text).toBe("May close the alert")
		const sure = block({ type: "alert_status", risk: "write" }, { bindings: { status: "CLOSED" } })
		for (const order of [[may, sure], [sure, may]]) {
			const closes = blastChips(order).filter(c => c.key.startsWith("closes"))
			expect(closes.map(c => c.text)).toEqual(["Closes the alert"])
		}
		const both = blastChips([sure, block({ type: "case_status", risk: "write" }, { bindings: { status: "CLOSED" } })])
		expect(both.filter(c => c.key.startsWith("closes")).map(c => c.text)).toEqual(["Closes the alert", "Closes the case"])
	})

	it("says how many times a for-each write can write, capped at the run's write limit", () => {
		const each = block({ type: "alert_add_ioc", risk: "write" }, { foreach: { node: "ex", path: "items" } })
		expect(MAX_WRITES_PER_RUN).toBe(25)
		expect(chip(blastChips([each]), "write-times")).toEqual({ key: "write-times", icon: "carbon:repeat", text: "Writes up to 25 times", tone: "warning" })
		const tag = block({ type: "alert_tag", risk: "write" })
		expect(chip(blastChips([each, tag], { listLength: () => 3 }), "write-times")?.text).toBe("Writes up to 4 times")
		expect(chip(blastChips([each], { listLength: () => 1 }), "write-times")?.text).toBe("Writes up to 1 time")
		expect(chip(blastChips([each], { listLength: () => 0 }), "write-times")).toBeUndefined()
		expect(chip(blastChips([each], { listLength: () => 900 }), "write-times")?.text).toBe("Writes up to 25 times")
		const readEach = block({ type: "virustotal_ioc", risk: "read" }, { foreach: { node: "ex", path: "items" } })
		expect(chip(blastChips([readEach, tag, tag]), "write-times")).toBeUndefined()
	})
})
