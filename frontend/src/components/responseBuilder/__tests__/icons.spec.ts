/**
 * Icons (D01 acceptance 2: no "Failed to load icon"). The Carbon collection is not installed in the
 * frontend (Icon.vue fetches icons from Iconify at runtime), so this checks every icon name the builder
 * can render against a list verified against the Iconify Carbon collection on 2026-11-13
 * (api.iconify.design/carbon.json: all of these answered, and virus-scan, bug, compliance and
 * dry-weather were "not_found"). A new icon name fails here until it is checked and added.
 * D04 added chevron-right, close, renew, settings-adjust, star and star-filled, each answered by
 * api.iconify.design/carbon.json on 2026-11-13 (and already rendered elsewhere in CoPilot).
 *
 * The names come from the node registry (backend nodes.py, every `icon=`), the builder's own files
 * (STATUS_VIEW, badges, template icons) and each passes through rbIcon, as the card and palette do.
 */
import type { NodeDefLike } from "../blockView"
import { readdirSync, readFileSync } from "node:fs"
import { join } from "node:path"
import { describe, expect, it } from "vitest"
import { blockBadges, STATUS_VIEW } from "../blockView"
import { RB_ICON_RENAMES, rbIcon } from "../icons"

const VERIFIED_CARBON = new Set([
	"add",
	// D05: Back in the action documentation and the Apps page; CoPilot already renders carbon:arrow-left in 18 places.
	"arrow-left",
	// DE-5: a block card's "View results" button; CoPilot already renders carbon:arrow-right in 21 files.
	"arrow-right",
	"arrow-shift-down",
	"bare-metal-server",
	"box",
	"branch",
	"catalog",
	"chat",
	"checkmark",
	"checkmark-filled",
	"chevron-right",
	"circle-dash",
	"close",
	"close-outline",
	"collapse-all",
	"copy",
	"data-collection",
	// D23: the egress badge and chip ("Sends indicators to: …"); CoPilot already renders carbon:data-share in 4 places.
	"data-share",
	"debug",
	"document-add",
	"edit",
	"enterprise",
	// The run timeline's failed-block glyph (design board A5); in @iconify-json/carbon, and CoPilot already renders carbon:error-filled in 5 places.
	"error-filled",
	"filter",
	"fingerprint-recognition",
	"flag",
	"flow",
	"folder-add",
	"folder-details",
	"function",
	"help",
	"help-filled",
	"idea",
	"information",
	"join-inner",
	// D06: "Open full view"; the same name CoPilot already renders in 65 places.
	"launch",
	"link",
	"locked",
	"meter",
	"network-3",
	"notebook",
	"play-filled-alt",
	"play-outline",
	"renew",
	"repeat",
	"rule",
	"scan-alt",
	"search",
	"security",
	"settings-adjust",
	"skip-forward",
	"star",
	"star-filled",
	"string-integer",
	"string-text",
	"subtract-alt",
	"tag",
	"terminal",
	"time",
	"trash-can",
	"user",
	"user-follow",
	"view",
	"warning-alt",
	"warning-alt-filled",
	"warning-filled",
	"web-services-cluster",
	// D07: the three-pane shell (top bar, build/data panes, rails). Each answered by
	// api.iconify.design/carbon.json (standard Carbon glyphs, several already rendered elsewhere in CoPilot).
	"add-alt",
	"chevron-down",
	"chevron-left",
	"data-view-alt",
	"list",
	"maximize",
	"minimize",
	"overflow-menu-horizontal",
	"pin",
	"pin-filled",
	"side-panel-close",
	// D38: the Approvals view in the top bar; CoPilot already renders carbon:checkmark-outline in 17 places.
	"checkmark-outline",
	// D18: the identity top bar (Save split, settings gear, Export JSON). Each answered by
	// api.iconify.design/carbon.json (standard Carbon glyphs).
	"download",
	"save",
	"settings",
	// D19: the keyboard-shortcut sheet. Answered by api.iconify.design/carbon.json (a standard Carbon glyph).
	"keyboard",
	// SH2: the Shuffle app and its run (CoPilot already renders carbon:flow-connection in 3 places) and the
	// saved-credential badge (carbon:password, already rendered in 4 places).
	"flow-connection",
	"password",
	// SH10: the "Any Email" app's tile; CoPilot already renders carbon:email in 6 places.
	"email",
	// SB-6: recent runs of a Shuffle workflow (answered by api.iconify.design/carbon.json on 2026-11-26; CoPilot already
	// renders carbon:recently-viewed in SearchDialog.vue).
	"recently-viewed",
	// SB-10D: the "Value hidden" tag of a Shuffle datastore value the server hid; CoPilot already renders carbon:view-off
	// in 4 places (MemoryDrawers.vue, IncidentReportCard.vue, AlertCorrelation.vue twice).
	"view-off",
	// the canvas toolbar's Undo and Redo (in @iconify-json/carbon 1.2.29, read on 2026-12-21)
	"undo",
	"redo",
	// the library page's navigation (General and Other, Windows); both in @iconify-json/carbon 1.2.29, read on 2026-12-22
	"folder",
	"laptop",
	// the Console look's canvas toolbar: layout direction, zoom out and fit (each in @iconify-json/carbon 1.2.29, read on 2026-12-22)
	"arrows-vertical",
	"arrows-horizontal",
	"subtract",
	"fit-to-screen"
])
const NOT_IN_CARBON = ["carbon:virus-scan", "carbon:bug", "carbon:compliance", "carbon:dry-weather"]

const ICON = /carbon:[a-z0-9-]+/g
const NODES_PY = join(__dirname, "../../../../../backend/app/playbooks/domain/nodes.py")
const BUILDER_DIRS = [join(__dirname, ".."), join(__dirname, "../../../views/responseBuilder")]

function builderSources(): string[] {
	const out: string[] = []
	for (const dir of BUILDER_DIRS) {
		for (const entry of readdirSync(dir, { recursive: true }) as string[]) {
			const rel = String(entry).replace(/\\/g, "/")
			if (rel.split("/").includes("__tests__") || rel.endsWith("icons.ts")) continue
			if (/\.(?:vue|ts)$/.test(rel)) out.push(readFileSync(join(dir, rel), "utf8").replace(/\r\n/g, "\n"))
		}
	}
	return out
}

function inCarbon(name: string): boolean {
	return name.startsWith("carbon:") && VERIFIED_CARBON.has(name.substring("carbon:".length)) // rb-allow-slice: prefix
}

describe("icons the builder renders", () => {
	it("every node-registry icon resolves to a Carbon icon", () => {
		const names = [...new Set(readFileSync(NODES_PY, "utf8").replace(/\r\n/g, "\n").match(ICON) ?? [])]
		expect(names.length).toBeGreaterThan(20)
		const broken = names.filter(n => !inCarbon(rbIcon(n)))
		expect(broken).toEqual([])
	})

	it("every icon named in the builder's own files resolves to a Carbon icon", () => {
		const names = [...new Set(builderSources().flatMap(src => src.match(ICON) ?? []))]
		expect(names.length).toBeGreaterThan(10)
		expect(names.filter(n => !inCarbon(rbIcon(n)))).toEqual([])
	})

	it("every status and badge icon is a Carbon icon", () => {
		for (const s of Object.values(STATUS_VIEW)) expect(inCarbon(s.icon), s.icon).toBe(true)
		const defs = [
			{ type: "virustotal_ioc", category: "enrichment", risk: "read", inputs: [] },
			{ type: "copilot_action", category: "response", risk: "change", inputs: [] },
			{ type: "alert_comment", category: "action", risk: "write", inputs: [] },
			{ type: "prompt", category: "prompt", risk: "prompt", inputs: [] }
		] as NodeDefLike[]
		const seen = new Set<string>()
		for (const def of defs) {
			for (const b of blockBadges(def, { node: "a", path: "items" }, {})) {
				seen.add(b.key)
				expect(inCarbon(b.icon), b.icon).toBe(true)
			}
		}
		expect([...seen].sort()).toEqual(["approval", "customer", "foreach", "prompt", "untrusted", "write"])
	})

	it("renames exactly the names Carbon does not have", () => {
		expect(Object.keys(RB_ICON_RENAMES).sort()).toEqual([...NOT_IN_CARBON].sort())
		for (const n of NOT_IN_CARBON) expect(inCarbon(rbIcon(n))).toBe(true)
	})
})
