/**
 * Block names (D09, SOAR_BUILDER_DESIGN.md section 3.5): every block gets a unique name
 * (`virustotal_reputation_1`) shown everywhere; the slug reuses catalog.ts, numbering and validation mirror
 * the backend's block_names.py, and assignNames is deterministic and idempotent. Pure — no Vue, no mount.
 */
import type { NameNode } from "../blockNames"
import { readFileSync } from "node:fs"
import { join } from "node:path"
import { describe, expect, it } from "vitest"
import {
	assignNames,
	autoNameFor,
	BLOCK_NAME_MAX,
	BLOCK_NOTES_MAX,
	blockSubtitle,
	cleanBlockName,
	cleanBlockNotes,
	clearCustomName,
	DUPLICATE_BLOCK_NAMES,
	INVALID_BLOCK_NAME,
	isBlockName,
	nameCustomOnLoad,
	nextName,
	renameBlock,
	reslugAutoName,
	slugFor,
	untrustedSourceRows,
	validName
} from "../blockNames"

const BACKEND = join(__dirname, "../../../../../backend/app/playbooks")

// The 32 block types the backend registry declares (domain/nodes.py). slugFor must cover every one.
const NODE_TYPES = [
	"agent_info",
	"agent_packages",
	"agent_sca",
	"agent_vulnerabilities",
	"alert_add_ioc",
	"alert_assign",
	"alert_comment",
	"alert_comments",
	"alert_details",
	"alert_status",
	"alert_tag",
	"case_comment",
	"case_from_alert",
	"case_status",
	"copilot_action",
	"decision",
	"epss_cve",
	"event_search",
	"extract",
	"filter",
	"format",
	"host_cases",
	"join",
	"merge",
	"opencti_ioc",
	"prompt",
	"socfortress_intel",
	"subplaybook",
	"velociraptor_collect",
	"velociraptor_command",
	"velociraptor_quarantine",
	"virustotal_ioc"
]

interface MkOpts {
	bindings?: Record<string, unknown>
	name?: string | null
	pos?: { x: number; y: number }
	id?: string
}
function node(type: string, o: MkOpts = {}) {
	return {
		id: o.id ?? type,
		position: o.pos ?? { x: 0, y: 0 },
		data: { def: { type, label: "" }, bindings: o.bindings ?? {}, name: o.name ?? undefined }
	}
}

describe("blockNames: slugFor", () => {
	it("gives every one of the 32 node types a non-empty slug", () => {
		for (const type of NODE_TYPES) {
			expect(slugFor(node(type)), type).toMatch(/^[a-z0-9_]{1,48}$/)
		}
	})

	it("slugs by the chosen action / artifact / shell / playbook", () => {
		expect(slugFor(node("virustotal_ioc"))).toBe("virustotal_reputation")
		expect(slugFor(node("copilot_action", { bindings: { action_name: "WINDOWS-FIREWALL-IP-BLOCK-COPILOT-ACTION" } }))).toBe("firewall_ip_block")
		expect(slugFor(node("velociraptor_collect", { bindings: { artifact_name: "Windows.System.Foo" } }))).toBe("collect_foo")
		expect(slugFor(node("velociraptor_command", { bindings: { shell: "Windows.System.PowerShell" } }))).toBe("run_powershell")
		expect(slugFor(node("velociraptor_quarantine", { bindings: { action: "quarantine" } }))).toBe("quarantine_host")
		expect(slugFor(node("subplaybook", { bindings: { playbook: "p1" } }), { playbookNames: { p1: "Enrich escalate" } })).toBe(
			"playbook_enrich_escalate"
		)
		expect(slugFor(node("agent_info"))).toBe("host_details")
	})
})

describe("blockNames: nextName", () => {
	it("starts at _1 and skips names already taken (case-insensitive)", () => {
		expect(nextName("virustotal_reputation", new Set())).toBe("virustotal_reputation_1")
		expect(nextName("virustotal_reputation", new Set(["virustotal_reputation_1"]))).toBe("virustotal_reputation_2")
		expect(nextName("vt", new Set(["vt_1"]))).toBe("vt_2") // lowercase keys
	})

	it("keeps a 48-char slug within the maximum even at the 10th suffix", () => {
		const slug = "a".repeat(48)
		const taken = new Set(Array.from({ length: 9 }, (_, i) => `${slug}_${i + 1}`.toLowerCase()))
		const name = nextName(slug, taken)
		expect(name.endsWith("_10")).toBe(true)
		expect(name.length).toBeLessThanOrEqual(BLOCK_NAME_MAX)
	})
})

describe("blockNames: validName", () => {
	it("accepts a plain name and refuses an ill-formed or duplicate one", () => {
		expect(validName("vt_1", new Set())).toBe("")
		expect(validName("", new Set())).toBe(INVALID_BLOCK_NAME)
		expect(validName("a".repeat(51), new Set())).toBe(INVALID_BLOCK_NAME)
		for (const bad of ["has space", "has.dot", "has-dash"]) expect(validName(bad, new Set())).toBe(INVALID_BLOCK_NAME)
		expect(validName("vt_1", new Set(["vt_1"]))).toBe(DUPLICATE_BLOCK_NAMES)
		expect(validName("VT_1", new Set(["vt_1"]))).toBe(DUPLICATE_BLOCK_NAMES) // case-insensitive
	})

	it("matches the backend's block_names.py constants and texts", () => {
		const src = readFileSync(join(BACKEND, "domain/block_names.py"), "utf8").replace(/\r\n/g, "\n")
		expect(/^BLOCK_NAME_MAX\s*=\s*50\b/m.test(src)).toBe(true)
		expect(BLOCK_NAME_MAX).toBe(50)
		expect(src).toContain("Block names must be unique")
		expect(src).toContain("up to {BLOCK_NAME_MAX} characters")
		expect(INVALID_BLOCK_NAME).toBe(`Block names use only letters, digits and underscores, up to ${BLOCK_NAME_MAX} characters`)
		expect(DUPLICATE_BLOCK_NAMES).toBe("Block names must be unique")
	})
})

describe("blockNames: assignNames", () => {
	it("numbers two blocks of a type by position", () => {
		const names = assignNames([node("virustotal_ioc", { id: "b", pos: { x: 0, y: 100 } }), node("virustotal_ioc", { id: "a", pos: { x: 0, y: 0 } })])
		expect(names.a).toBe("virustotal_reputation_1")
		expect(names.b).toBe("virustotal_reputation_2")
	})

	it("keeps a valid authored name and numbers the rest around it", () => {
		const nodes = [
			node("virustotal_ioc", { id: "a", pos: { x: 0, y: 0 }, name: "my_lookup" }),
			node("virustotal_ioc", { id: "b", pos: { x: 0, y: 100 } })
		]
		const names = assignNames(nodes)
		expect(names.a).toBe("my_lookup")
		expect(names.b).toBe("virustotal_reputation_1")
	})

	it("repairs the second of two colliding custom names", () => {
		const nodes = [
			node("virustotal_ioc", { id: "a", pos: { x: 0, y: 0 }, name: "dup" }),
			node("virustotal_ioc", { id: "b", pos: { x: 0, y: 100 }, name: "dup" })
		]
		const names = assignNames(nodes)
		expect(names.a).toBe("dup")
		expect(names.b).not.toBe("dup")
		expect(names.b).toMatch(/^virustotal_reputation_\d+$/)
	})

	it("names an older graph (no names) deterministically and is idempotent", () => {
		const build = () => [
			node("agent_info", { id: "a", pos: { x: 0, y: 0 } }),
			node("copilot_action", { id: "b", pos: { x: 0, y: 100 }, bindings: { action_name: "WINDOWS-FIREWALL-IP-BLOCK-COPILOT-ACTION" } })
		]
		const first = assignNames(build())
		expect(first).toEqual({ a: "host_details_1", b: "firewall_ip_block_1" })
		// apply and re-run: the same map comes back
		const applied = build().map(n => ({ ...n, data: { ...n.data, name: first[n.id] } }))
		expect(assignNames(applied)).toEqual(first)
	})
})

describe("blockNames: blockSubtitle", () => {
	it("reads App · action from the catalog and the chosen action", () => {
		const copilot = blockSubtitle({ type: "copilot_action", label: "CoPilot Action" }, { action_name: "WINDOWS-FIREWALL-IP-BLOCK-COPILOT-ACTION" })
		expect(copilot).toEqual({ app: "CoPilot Actions", action: "Firewall IP block" })
		const unblock = blockSubtitle({ type: "copilot_action", label: "CoPilot Action" }, { action_name: "WINDOWS-FIREWALL-IP-UNBLOCK-COPILOT-ACTION" })
		expect(unblock.action).toBe("Firewall IP unblock")
		// unset action falls back to the block label
		expect(blockSubtitle({ type: "copilot_action", label: "CoPilot Action" }, {}).action).toBe("CoPilot Action")
	})
})

describe("blockNames: untrustedSourceRows", () => {
	it("names the source block from untrusted_sources, falling back to the names table", () => {
		const rows = untrustedSourceRows({ untrusted_sources: { hostname: { block_id: "h1", block_name: "host_details_1", block_type: "agent_info" } } }, {})
		expect(rows).toEqual([{ input: "hostname", source: "host_details_1", blockType: "agent_info" }])
		const fallback = untrustedSourceRows({ untrusted_sources: { hostname: { block_id: "h1", block_name: null, block_type: "agent_info" } } }, { h1: "host_details_2" })
		expect(fallback[0].source).toBe("host_details_2")
	})

	it("maps the legacy untrusted_inputs through the names table", () => {
		expect(untrustedSourceRows({ untrusted_inputs: { hostname: "h1" } }, { h1: "host_details_1" })).toEqual([{ input: "hostname", source: "host_details_1" }])
		expect(untrustedSourceRows({ untrusted_inputs: { hostname: "h9" } }, {})).toEqual([{ input: "hostname", source: "h9" }])
		expect(untrustedSourceRows(undefined, {})).toEqual([])
	})
})

describe("blockNames: isBlockName", () => {
	it("accepts a valid name and refuses the rest", () => {
		expect(isBlockName("vt_1")).toBe(true)
		expect(isBlockName("")).toBe(false)
		expect(isBlockName("a b")).toBe(false)
		expect(isBlockName("vt\n")).toBe(false)
		expect(isBlockName(null)).toBe(false)
	})
})

// A node typed as NameNode (so a test can read `data.nameCustom`), with an optional starting custom flag.
function mk(type: string, o: MkOpts & { nameCustom?: boolean } = {}): NameNode {
	const n: NameNode = node(type, o)
	if (o.nameCustom != null) n.data.nameCustom = o.nameCustom
	return n
}

// The auto-name lifecycle useBuilder delegates to (D09 acceptance 2): a block's auto name follows its chosen
// action/artifact until the analyst renames it by hand, then the hand name is pinned; Use auto name releases
// it. These are the exact functions `onSelectAction` / `setBlockName` / `useAutoName` call, with nodes.value.
describe("blockNames: auto-name lifecycle (D09 acceptance 2)", () => {
	function copilotAction(action: string) {
		const n = mk("copilot_action", { id: "a", bindings: { action_name: action } })
		n.data.name = autoNameFor(n, [n])
		return n
	}

	it("auto-names a firewall action, follows a new action, then freezes on a hand rename", () => {
		const n = copilotAction("WINDOWS-FIREWALL-IP-BLOCK-COPILOT-ACTION")
		expect(n.data.name).toBe("firewall_ip_block_1")
		// the chosen action changes → the auto name follows it
		n.data.bindings.action_name = "WINDOWS-FIREWALL-IP-UNBLOCK-COPILOT-ACTION"
		reslugAutoName(n, [n])
		expect(n.data.name).toBe("firewall_ip_unblock_1")
		// a hand rename pins the block (nameCustom)
		expect(renameBlock(n, "kill_the_ip", [n])).toBe(true)
		expect(n.data.name).toBe("kill_the_ip")
		expect(n.data.nameCustom).toBe(true)
		// a later action change now leaves the hand name alone
		n.data.bindings.action_name = "WINDOWS-FIREWALL-IP-BLOCK-COPILOT-ACTION"
		reslugAutoName(n, [n])
		expect(n.data.name).toBe("kill_the_ip")
		// Use auto name → it follows the action again
		clearCustomName(n, [n])
		expect(n.data.nameCustom).toBe(false)
		expect(n.data.name).toBe("firewall_ip_block_1")
	})

	it("numbers a second block of a type around a sibling's name", () => {
		const a = node("virustotal_ioc", { id: "a", name: "virustotal_reputation_1" })
		const b = node("virustotal_ioc", { id: "b" })
		expect(autoNameFor(b, [a, b])).toBe("virustotal_reputation_2")
	})

	it("refuses an invalid or duplicate hand name, leaving the block's name untouched", () => {
		const a = mk("virustotal_ioc", { id: "a", name: "virustotal_reputation_1" })
		const b = mk("virustotal_ioc", { id: "b", name: "virustotal_reputation_2" })
		expect(renameBlock(b, "has space", [a, b])).toBe(false)
		expect(renameBlock(b, "virustotal_reputation_1", [a, b])).toBe(false) // duplicate of a
		expect(b.data.name).toBe("virustotal_reputation_2")
		expect(b.data.nameCustom).toBeFalsy()
		// a name no other block holds applies (a is excluded from the set)
		expect(renameBlock(b, "virustotal_reputation_1", [b])).toBe(true)
		expect(b.data.name).toBe("virustotal_reputation_1")
	})
})

// A rename never touches a binding (D09 acceptance 4): bindings, edges, taint and approvals name blocks by
// id, so renaming a source block only changes `data.name` and every reference still resolves to the same id.
describe("blockNames: a rename breaks no binding (D09 acceptance 4)", () => {
	it("keeps every reference by id when a source block is renamed; the display map follows the name", () => {
		const a = node("agent_info", { id: "a", name: "host_details_1" })
		const b = node("virustotal_ioc", { id: "b", name: "virustotal_reputation_1", bindings: { ip: { node: "a", path: "ip_address" } } })
		expect(renameBlock(a, "the_host", [a, b])).toBe(true)
		// the binding still points at a's id — names are display only, never stored in a binding
		expect(b.data.bindings.ip).toEqual({ node: "a", path: "ip_address" })
		// the id → name map (nodeLabels / blockRef) resolves the new name, with the ids unchanged
		expect(assignNames([a, b])).toEqual({ a: "the_host", b: "virustotal_reputation_1" })
	})
})

// The clean helpers loadPlaybook calls on an unvalidated saved graph (mirror block_names.py).
describe("blockNames: cleanBlockName / cleanBlockNotes", () => {
	it("trims, replaces non-word characters and caps a stored name; empty or non-string is null", () => {
		expect(cleanBlockName("my_name")).toBe("my_name")
		expect(cleanBlockName("  spaced out ")).toBe("spaced_out")
		expect(cleanBlockName("has.dot-dash")).toBe("has_dot_dash")
		expect(cleanBlockName("x".repeat(60))).toBe("x".repeat(BLOCK_NAME_MAX))
		expect(cleanBlockName("")).toBe(null)
		expect(cleanBlockName("   ")).toBe(null)
		expect(cleanBlockName(42)).toBe(null)
		expect(cleanBlockName(null)).toBe(null)
	})

	it("caps notes at the maximum and drops a non-string", () => {
		expect(cleanBlockNotes("a note")).toBe("a note")
		expect(cleanBlockNotes("z".repeat(600))).toHaveLength(BLOCK_NOTES_MAX)
		expect(cleanBlockNotes(7)).toBeUndefined()
		expect(cleanBlockNotes(undefined)).toBeUndefined()
	})
})

// Save then reload keeps names and notes (D09 acceptance 5), reproducing loadPlaybook's mapping from the same
// helpers it calls: cleanBlockName → assignNames → nameCustomOnLoad, plus cleanBlockNotes for the note.
describe("blockNames: save then reload keeps names and notes (D09 acceptance 5)", () => {
	interface Stored {
		id: string
		type: string
		bindings?: Record<string, unknown>
		name?: unknown
		notes?: unknown
		pos?: { x: number; y: number }
	}
	function reload(stored: Stored[]) {
		const authoredOf: Record<string, string | null> = {}
		const rebuilt = stored.map(s => {
			const authored = cleanBlockName(s.name)
			authoredOf[s.id] = authored
			return {
				id: s.id,
				position: s.pos ?? { x: 0, y: 0 },
				data: {
					def: { type: s.type, label: "" },
					bindings: s.bindings ?? {},
					name: authored ?? undefined,
					notes: cleanBlockNotes(s.notes)
				}
			}
		})
		const names = assignNames(rebuilt)
		return rebuilt.map(n => ({
			id: n.id,
			name: names[n.id],
			nameCustom: nameCustomOnLoad(authoredOf[n.id] ?? null, names[n.id]),
			notes: n.data.notes
		}))
	}

	it("keeps a hand name (custom) and its note, and fills an older unnamed block with an auto name", () => {
		const out = reload([
			{
				id: "a",
				type: "copilot_action",
				bindings: { action_name: "WINDOWS-FIREWALL-IP-BLOCK-COPILOT-ACTION" },
				name: "kill_the_ip",
				notes: "only after review",
				pos: { x: 0, y: 0 }
			},
			{ id: "b", type: "virustotal_ioc", pos: { x: 0, y: 100 } } // older graph: no name
		])
		const [a, b] = out // reload preserves the input order
		expect(a).toMatchObject({ name: "kill_the_ip", nameCustom: true, notes: "only after review" })
		expect(b).toMatchObject({ name: "virustotal_reputation_1", nameCustom: false })
		expect(b.notes).toBeUndefined()
	})

	it("the loser of two colliding stored names keeps a name but reads as auto, so it follows the action", () => {
		const out = reload([
			{ id: "a", type: "virustotal_ioc", name: "dup", pos: { x: 0, y: 0 } },
			{ id: "b", type: "virustotal_ioc", name: "dup", pos: { x: 0, y: 100 } }
		])
		const [a, b] = out // reload preserves the input order
		expect(a).toMatchObject({ name: "dup", nameCustom: true })
		expect(b.name).not.toBe("dup")
		expect(b.nameCustom).toBe(false)
	})

	it("a non-conforming stored name is repaired and, surviving as the only copy, stays the block's name", () => {
		const out = reload([{ id: "a", type: "virustotal_ioc", name: "bad name!" }])
		expect(out[0].name).toBe("bad_name_") // trimmed, non-word → _, cut to max
		expect(out[0].nameCustom).toBe(true) // the repaired name survived re-numbering unchanged
	})
})
