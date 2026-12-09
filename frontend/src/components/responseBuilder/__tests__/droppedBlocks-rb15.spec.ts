/**
 * RB-15's pure helpers: which blocks a load leaves out (a type this CoPilot no longer offers), the edges it keeps (never
 * one touching a dropped block or an id the graph never had), and the warning and Save confirmation, which list every
 * dropped block as text (hidden characters marked, nothing cut) with the right singular or plural.
 */
import { describe, expect, it } from "vitest"
import { detachedBlockText, detachFromDropped, droppedBlockText, droppedLoadToast, droppedSaveConfirm, splitLoadable } from "../droppedBlocks"

const KNOWN = new Set(["a_type", "b_type"])
const known = (t: string) => KNOWN.has(t)

describe("splitLoadable (RB-15)", () => {
	it("drops the unknown blocks as {id, name, type} and keeps the known ones", () => {
		const { dropped } = splitLoadable(
			{
				nodes: [
					{ id: "a", type: "a_type" },
					{ id: "x", type: "gone_type", name: "old_x" },
					{ id: "y", type: "other_gone", name: null },
					{ id: "b", type: "b_type" }
				],
				edges: []
			},
			known
		)
		expect(dropped).toEqual([
			{ id: "x", name: "old_x", type: "gone_type" },
			{ id: "y", name: null, type: "other_gone" }
		])
	})

	it("drops every edge touching a dropped block or a nonexistent id, and keeps the rest with their branch", () => {
		const { edges } = splitLoadable(
			{
				nodes: [
					{ id: "a", type: "a_type" },
					{ id: "x", type: "gone_type" },
					{ id: "b", type: "b_type" }
				],
				edges: [
					{ source: "a", target: "b", branch: "true" as const },
					{ source: "a", target: "x" },
					{ source: "x", target: "b" },
					{ source: "b", target: "ghost" },
					{ source: "ghost", target: "a" },
					{ source: "b", target: "a", branch: "failure" as const }
				]
			},
			known
		)
		expect(edges).toEqual([
			{ source: "a", target: "b", branch: "true" },
			{ source: "b", target: "a", branch: "failure" }
		])
	})

	it("a graph with nothing unknown drops nothing; missing lists read as empty", () => {
		expect(splitLoadable({ nodes: [{ id: "a", type: "a_type" }], edges: [] }, known).dropped).toEqual([])
		expect(splitLoadable({}, known)).toEqual({ dropped: [], edges: [] })
	})
})

describe("the dropped blocks' texts (RB-15)", () => {
	it("names a block by its name, else its id, with its type; hidden characters are marked", () => {
		expect(droppedBlockText({ id: "x", name: "old_x", type: "gone_type" })).toBe("old_x (gone_type)")
		expect(droppedBlockText({ id: "x", name: null, type: "gone_type" })).toBe("x (gone_type)")
		const t = droppedBlockText({ id: "x", name: "evil‮txt.exe", type: "t​y" })
		expect(t).toBe("evil⟨U+202E⟩txt.exe (t⟨U+200B⟩y)")
		expect(t).not.toContain("‮")
	})

	it("the load warning lists one block in the singular", () => {
		const s = droppedLoadToast("My ‮playbook", [{ id: "x", name: "old_x", type: "gone_type" }], { overwrites: true })
		expect(s).toBe(
			"Loaded “My ⟨U+202E⟩playbook” without 1 block this CoPilot no longer offers: old_x (gone_type). It is not on the canvas. Saving it would remove it from the stored playbook; Save as a copy keeps the stored one as it is."
		)
	})

	it("the load warning and the confirmation list every block (more than 10 too), in the plural, never cut", () => {
		const many = Array.from({ length: 12 }, (_, i) => ({ id: `n${i}`, name: `block_${i}`, type: `type_${i}` }))
		const s = droppedLoadToast("P", many, { overwrites: true })
		expect(s).toContain("without 12 blocks")
		expect(s).toContain("They are not on the canvas. Saving it would remove them")
		for (const b of many) expect(s).toContain(`${b.name} (${b.type})`)
		expect(s).not.toContain("…")
		expect(s).not.toContain("...")
		const c = droppedSaveConfirm("P", many)
		expect(c.title).toBe("Save without 12 blocks?")
		expect(c.positiveText).toBe("Save without them")
		expect(c.copyText).toBe("Save as copy")
		expect(c.lines).toHaveLength(14)
		for (const b of many) expect(c.lines).toContain(`• ${b.name} (${b.type})`)
		expect(c.lines.join("\n")).toContain("these blocks and their connections")
		expect(c.lines.join("\n")).not.toContain("…")
	})

	it("the confirmation for one block is singular and marks hidden characters", () => {
		const c = droppedSaveConfirm("Mine‮", [{ id: "x", name: null, type: "gone_type" }])
		expect(c.title).toBe("Save without 1 block?")
		expect(c.lines[0]).toBe("“Mine⟨U+202E⟩” was loaded without 1 block this CoPilot no longer offers:")
		expect(c.lines[1]).toBe("• x (gone_type)")
		expect(c.lines[2]).toContain("this block and its connections")
	})
})

// RB-15 (review): only a load whose Save replaces the stored playbook says so (a template's Save opens Save as).
describe("the load warning when Save would not replace it (RB-15)", () => {
	it("leaves the saving sentence out", () => {
		const s = droppedLoadToast("Tpl", [{ id: "x", name: null, type: "gone_type" }], { overwrites: false })
		expect(s).toBe("Loaded “Tpl” without 1 block this CoPilot no longer offers: x (gone_type). It is not on the canvas.")
	})
})

// RB-15 (review): a kept block reading a dropped one through a block output or a for-each list would make the confirmed
// Save a refusal (noderef_unknown_target, foreach_source_missing); those inputs are cleared and listed instead.
describe("detachFromDropped (RB-15)", () => {
	const gone = new Set(["gone"])

	it("clears a block output naming a dropped block, and keeps every other binding as it was", () => {
		const r = detachFromDropped(
			{
				id: "k",
				name: "kept_1",
				inputs: { a: { node: "gone", path: "x" }, b: { node: "other", path: "y" }, c: "literal", d: { entity: "host" }, e: { item: "ip" } },
				foreach: null
			},
			gone
		)
		expect(r.inputs).toEqual({ b: { node: "other", path: "y" }, c: "literal", d: { entity: "host" }, e: { item: "ip" } })
		expect(r.foreachDropped).toBe(false)
		expect(r.detached).toEqual({ id: "k", name: "kept_1", inputs: ["a"], foreach: false })
	})

	it("clears a for-each list over a dropped block, and every for-each item with it", () => {
		const r = detachFromDropped({ id: "k", inputs: { ip: { item: "value" }, note: "x" }, foreach: { node: "gone" } }, gone)
		expect(r.foreachDropped).toBe(true)
		expect(r.inputs).toEqual({ note: "x" })
		expect(r.detached).toEqual({ id: "k", name: null, inputs: ["ip"], foreach: true })
	})

	it("a block reading nothing dropped is unchanged and not listed", () => {
		const inputs = { a: { node: "other" }, b: "x" }
		const r = detachFromDropped({ id: "k", inputs, foreach: { node: "other" } }, gone)
		expect(r.inputs).toEqual(inputs)
		expect(r.foreachDropped).toBe(false)
		expect(r.detached).toBeNull()
		expect(detachFromDropped({ id: "k" }, gone).detached).toBeNull()
	})

	it("names what was cleared as text in the warning and the confirmation", () => {
		const d = { id: "k", name: "kept‮_1", inputs: ["a", "b"], foreach: true }
		expect(detachedBlockText(d)).toBe("kept⟨U+202E⟩_1: a, b, its for-each list")
		const dropped = [{ id: "gone", name: null, type: "gone_type" }]
		const t = droppedLoadToast("P", dropped, { overwrites: false, detached: [d] })
		expect(t).toContain("What read it was cleared: kept⟨U+202E⟩_1: a, b, its for-each list.")
		const c = droppedSaveConfirm("P", dropped, [d])
		expect(c.lines).toContain("The inputs that read it were cleared:")
		expect(c.lines).toContain("• kept⟨U+202E⟩_1: a, b, its for-each list")
	})
})
