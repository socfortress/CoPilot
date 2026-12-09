/**
 * Data-safety chains (D15): taintChain walks a node's binding ancestry and names the untrusted origin;
 * refusedUntrusted narrows that to the inputs the engine actually refuses. Mirrors backend
 * domain/taint.py compute_output_taint; pure, no Vue, no I/O.
 */
import type { GraphNodeLike } from "../datapaths"
import { describe, expect, it } from "vitest"
import {
	ancestorsOf,
	blockResultLeaves,
	computeTaint,
	declaredOutputs,
	discoverPaths,
	indicatorKindsFor,
	mergeLeaves,
	rankOf,
	refusedUntrusted,
	sourceCandidates,
	taintChain
} from "../datapaths"

/** A node builder: type + taint + trusted_paths + inputs + bindings (+ foreach). */
function node(
	id: string,
	type: string,
	opts: {
		taint?: string
		trusted_paths?: string[]
		inputs?: { name: string; refuses_untrusted?: boolean }[]
		bindings?: Record<string, unknown>
		foreach?: { node: string; path?: string } | null
	} = {}
): GraphNodeLike {
	return {
		id,
		data: {
			def: { type, taint: opts.taint, trusted_paths: opts.trusted_paths, inputs: (opts.inputs ?? []) as any },
			bindings: (opts.bindings ?? {}) as any,
			foreach: opts.foreach ?? null
		}
	}
}

const NAMES: Record<string, string> = {
	cmd1: "run_command_1",
	host_details_1: "host_details_1",
	format_1: "format_1"
}
const labelOf = (id: string) => NAMES[id]

describe("taintChain", () => {
	it("names the untrusted origin of a command bound directly to an untrusted fetch block", () => {
		const host = node("host_details_1", "agent_info", { taint: "untrusted" })
		const cmd = node("cmd1", "velociraptor_command", {
			inputs: [{ name: "command", refuses_untrusted: true }, { name: "hostname" }],
			bindings: { command: { node: "host_details_1", path: "" }, hostname: { entity: "host" } }
		})
		const rows = taintChain(cmd, [cmd, host], labelOf)
		expect(rows).toHaveLength(1)
		expect(rows[0].input).toBe("command")
		expect(rows[0].origin).toEqual({ id: "host_details_1", name: "host_details_1", type: "agent_info" })
		expect(rows[0].chain.map(c => c.id)).toEqual(["host_details_1"])
	})

	it("carries the chain through a propagate block to the untrusted origin", () => {
		const host = node("host_details_1", "agent_info", { taint: "untrusted" })
		const fmt = node("format_1", "format", { taint: "propagate", bindings: { template: { node: "host_details_1", path: "" } } })
		const cmd = node("cmd1", "velociraptor_command", {
			inputs: [{ name: "command", refuses_untrusted: true }],
			bindings: { command: { node: "format_1", path: "" } }
		})
		const rows = taintChain(cmd, [cmd, fmt, host], labelOf)
		expect(rows).toHaveLength(1)
		// command ← format_1 ← host_details_1
		expect(rows[0].chain.map(c => c.id)).toEqual(["format_1", "host_details_1"])
		expect(rows[0].origin.id).toBe("host_details_1")
	})

	it("raises no row for a trusted, literal or entity binding", () => {
		const cmd = node("cmd1", "velociraptor_command", {
			inputs: [{ name: "command", refuses_untrusted: true }, { name: "hostname" }],
			bindings: { command: "whoami", hostname: { entity: "host" } }
		})
		expect(taintChain(cmd, [cmd], labelOf)).toEqual([])
	})

	it("treats a missing node reference as trusted (no row)", () => {
		const cmd = node("cmd1", "velociraptor_command", {
			inputs: [{ name: "command", refuses_untrusted: true }],
			bindings: { command: { node: "gone", path: "" } }
		})
		expect(taintChain(cmd, [cmd], labelOf)).toEqual([])
	})

	it("terminates and resolves a propagate cycle to untrusted (fail safe)", () => {
		const a = node("nodeA", "format", { taint: "propagate", bindings: { x: { node: "nodeB", path: "" } } })
		const b = node("nodeB", "format", { taint: "propagate", bindings: { y: { node: "nodeA", path: "" } } })
		const cmd = node("cmd1", "velociraptor_command", {
			inputs: [{ name: "command", refuses_untrusted: true }],
			bindings: { command: { node: "nodeA", path: "" } }
		})
		const t = computeTaint([a, b])
		expect(t.nodeA).toBe(true)
		expect(t.nodeB).toBe(true)
		const rows = taintChain(cmd, [cmd, a, b], labelOf)
		expect(rows).toHaveLength(1)
		expect(rows[0].origin.id).toBeTruthy()
	})

	it("reads the taint from def.taint, with the interim propagate/untrusted sets only as fallback", () => {
		// No def.taint sent: agent_info falls back to untrusted (blockView set), format to propagate (interim).
		const host = node("host_details_1", "agent_info")
		const fmt = node("format_1", "format", { bindings: { template: { node: "host_details_1", path: "" } } })
		const cmd = node("cmd1", "velociraptor_command", {
			inputs: [{ name: "command", refuses_untrusted: true }],
			bindings: { command: { node: "format_1", path: "" } }
		})
		const rows = taintChain(cmd, [cmd, fmt, host], labelOf)
		expect(rows[0].chain.map(c => c.id)).toEqual(["format_1", "host_details_1"])
	})

	it("fails CLOSED: an unknown block with no taint propagates its inputs' taint, not reads as trusted", () => {
		// The backend's _taint_class returns "propagate" for a node it can't classify ("fail closed"); the
		// frontend must match it, not default such a block's output to trusted.
		const host = node("host_details_1", "agent_info", { taint: "untrusted" })
		const unknown = node("x1", "mystery_block", { bindings: { body: { node: "host_details_1", path: "" } } })
		const t = computeTaint([host, unknown])
		expect(t.x1).toBe(true)
		const cmd = node("cmd1", "velociraptor_command", {
			inputs: [{ name: "command", refuses_untrusted: true }],
			bindings: { command: { node: "x1", path: "" } }
		})
		const rows = taintChain(cmd, [cmd, host, unknown], labelOf)
		expect(rows).toHaveLength(1)
		expect(rows[0].origin.id).toBe("host_details_1")
	})

	it("is path-aware: reading a propagate block's trusted path (decision.result) carries no taint", () => {
		const host = node("host_details_1", "agent_info", { taint: "untrusted" })
		// decision reads untrusted data in its body, but its `result` is one of its (typed) options — trusted.
		const dec = node("decision_1", "decision", {
			taint: "propagate",
			trusted_paths: ["result"],
			bindings: { value: { node: "host_details_1", path: "" } }
		})
		const onResult = node("cmd1", "velociraptor_command", {
			inputs: [{ name: "command", refuses_untrusted: true }],
			bindings: { command: { node: "decision_1", path: "result" } }
		})
		expect(taintChain(onResult, [onResult, dec, host], labelOf)).toEqual([])
		// but the whole output (empty path) still carries the untrusted body
		const onWhole = node("cmd2", "velociraptor_command", {
			inputs: [{ name: "command", refuses_untrusted: true }],
			bindings: { command: { node: "decision_1", path: "" } }
		})
		const rows = taintChain(onWhole, [onWhole, dec, host], labelOf)
		expect(rows).toHaveLength(1)
		expect(rows[0].chain.map(c => c.id)).toEqual(["decision_1", "host_details_1"])
		expect(rows[0].origin.id).toBe("host_details_1")
	})

	it("resolves an untrusted for-each item source", () => {
		const host = node("host_details_1", "agent_info", { taint: "untrusted" })
		const loop = node("cmd1", "velociraptor_command", {
			inputs: [{ name: "command", refuses_untrusted: true }],
			bindings: { command: { item: "name" } },
			foreach: { node: "host_details_1", path: "items" }
		})
		const rows = taintChain(loop, [loop, host], labelOf)
		expect(rows).toHaveLength(1)
		expect(rows[0].input).toBe("command")
		expect(rows[0].origin.id).toBe("host_details_1")
	})
})

describe("refusedUntrusted", () => {
	it("returns only the inputs whose def refuses untrusted data", () => {
		const host = node("host_details_1", "agent_info", { taint: "untrusted" })
		// A made-up block (not in the interim refuse map): only the input with refuses_untrusted set is refused.
		const blk = node("x1", "xblock", {
			inputs: [{ name: "cmd", refuses_untrusted: true }, { name: "note" }],
			bindings: { cmd: { node: "host_details_1", path: "" }, note: { node: "host_details_1", path: "" } }
		})
		const all = taintChain(blk, [blk, host], labelOf)
		expect(all.map(r => r.input).sort()).toEqual(["cmd", "note"])
		const refused = refusedUntrusted(blk, [blk, host], labelOf)
		expect(refused.map(r => r.input)).toEqual(["cmd"])
	})

	it("falls back to the interim command-surface map when the def sends no refuses flag", () => {
		const host = node("host_details_1", "agent_info", { taint: "untrusted" })
		// velociraptor_command.command is a free-text surface in the interim REFUSES_UNTRUSTED_INPUTS map.
		const cmd = node("cmd1", "velociraptor_command", {
			inputs: [{ name: "command" }],
			bindings: { command: { node: "host_details_1", path: "" } }
		})
		expect(refusedUntrusted(cmd, [cmd, host], labelOf).map(r => r.input)).toEqual(["command"])
	})
})

// --- D16: the picker's sources and fields ------------------------------------------------------------
describe("ancestorsOf (downstream detection, cycle = can't pick)", () => {
	it("returns the transitive upstream set via NodeRef bindings", () => {
		const a = node("a", "event_search", { taint: "untrusted" })
		const b = node("b", "format", { taint: "propagate", bindings: { x: { node: "a", path: "" } } })
		const c = node("c", "format", { taint: "propagate", bindings: { y: { node: "b", path: "" } } })
		expect([...ancestorsOf("c", [a, b, c])].sort()).toEqual(["a", "b"])
		expect([...ancestorsOf("a", [a, b, c])]).toEqual([])
	})

	it("folds in a for-each source and, crucially, flow edges", () => {
		const a = node("a", "event_search", { taint: "untrusted" })
		const loop = node("b", "format", { taint: "propagate", foreach: { node: "a", path: "items" } })
		// c depends on b by a flow EDGE only (no data binding) — still downstream of a and b
		const c = node("c", "format", { taint: "propagate" })
		const edges = [{ source: "b", target: "c" }]
		expect([...ancestorsOf("b", [a, loop, c])]).toEqual(["a"])
		expect([...ancestorsOf("c", [a, loop, c], edges)].sort()).toEqual(["a", "b"])
		// picking c as a source for b would loop: b is in c's ancestors
		expect(ancestorsOf("c", [a, loop, c], edges).has("b")).toBe(true)
	})

	it("terminates on a cycle", () => {
		const a = node("a", "format", { bindings: { x: { node: "b", path: "" } } })
		const b = node("b", "format", { bindings: { y: { node: "a", path: "" } } })
		expect(() => ancestorsOf("a", [a, b])).not.toThrow()
	})
})

describe("rankOf (run-order layering)", () => {
	it("ranks a chain 0,1,2 and an unrelated node 0", () => {
		const a = node("a", "event_search")
		const b = node("b", "format", { bindings: { x: { node: "a", path: "" } } })
		const c = node("c", "format", { bindings: { y: { node: "b", path: "" } } })
		const d = node("d", "event_search")
		const rank = rankOf([a, b, c, d])
		expect(rank.get("a")).toBe(0)
		expect(rank.get("b")).toBe(1)
		expect(rank.get("c")).toBe(2)
		expect(rank.get("d")).toBe(0)
	})
})

describe("discoverPaths (walk the last-run data)", () => {
	it("yields scalar leaves and no intermediate object row", () => {
		const leaves = discoverPaths({ last_analysis_stats: { malicious: 3 }, reputation: -5 })
		expect(leaves).toEqual([
			{ path: "last_analysis_stats.malicious", type: "number", value: 3 },
			{ path: "reputation", type: "number", value: -5 }
		])
	})

	it("yields one list leaf with count + item fields, never per-index rows", () => {
		const leaves = discoverPaths({ events: [{ ip: "1.1.1.1", rule: "x" }], total: 1 })
		const list = leaves.find(l => l.path === "events")
		expect(list).toMatchObject({ path: "events", type: "list", isList: true, count: 1, itemFields: ["ip", "rule"] })
		expect(leaves.some(l => l.path.startsWith("events.0"))).toBe(false)
		expect(leaves.find(l => l.path === "total")).toMatchObject({ type: "number", value: 1 })
	})

	it("flags a key containing '.' as unaddressable and does not recurse into it", () => {
		const leaves = discoverPaths({ "a.b": 1, c: { d: 2 } })
		expect(leaves.find(l => l.path === "a.b")).toMatchObject({ unaddressable: true, value: 1 })
		expect(leaves.find(l => l.path === "c.d")).toMatchObject({ value: 2 })
	})

	it("drops a dotted item-field key (the engine can't reach <list>.0.<a.b>)", () => {
		const leaves = discoverPaths({ events: [{ "a.b": 1, ip: "x" }] })
		expect(leaves.find(l => l.path === "events")?.itemFields).toEqual(["ip"])
	})

	it("types a null value as null and ignores a non-object top level", () => {
		expect(discoverPaths({ x: null })).toEqual([{ path: "x", type: "null", value: null }])
		expect(discoverPaths([1, 2])).toEqual([])
		expect(discoverPaths("plain")).toEqual([])
	})
})

describe("declaredOutputs + mergeLeaves", () => {
	it("maps the D13 output table, then falls back to output_fields", () => {
		expect(declaredOutputs({ outputs: [{ path: "found", type: "boolean" }] })).toEqual([{ path: "found", type: "boolean", contains: undefined, itemFields: undefined }])
		expect(declaredOutputs({ output_fields: ["malicious", "harmless"] })).toEqual([{ path: "malicious" }, { path: "harmless" }])
	})

	it("collapses a path in both to one row (declared type + discovered value + lastRun)", () => {
		const declared = [{ path: "last_analysis_stats.malicious", type: "number" as const }]
		const discovered = discoverPaths({ last_analysis_stats: { malicious: 3 } })
		const merged = mergeLeaves(declared, discovered)
		expect(merged).toHaveLength(1)
		expect(merged[0]).toMatchObject({ path: "last_analysis_stats.malicious", type: "number", value: 3, declared: true, lastRun: true })
	})

	it("tags a declared-only row lastRun:false and a discovered-only row declared:false", () => {
		const merged = mergeLeaves([{ path: "declared_only", type: "string" }], discoverPaths({ seen_only: 9 }))
		expect(merged.find(m => m.path === "declared_only")).toMatchObject({ declared: true, lastRun: false })
		expect(merged.find(m => m.path === "seen_only")).toMatchObject({ declared: false, lastRun: true, value: 9 })
	})

	it("treats a declared `list` output as a list before any run (so the loop/first-item actions show)", () => {
		const merged = mergeLeaves([{ path: "hashes", type: "list", itemFields: ["algorithm", "hash"] }], [])
		expect(merged[0]).toMatchObject({ path: "hashes", type: "list", isList: true, itemFields: ["algorithm", "hash"], declared: true, lastRun: false })
		// a non-list declared output is not a list
		expect(mergeLeaves([{ path: "score", type: "number" }], [])[0].isList).toBeUndefined()
	})
})

describe("sourceCandidates + indicatorKindsFor", () => {
	it("lists other blocks, untrusted from the taint walk, a downstream block disabled, enabled first", () => {
		const fetch = node("fetch", "event_search", { taint: "untrusted" })
		const fmt = node("fmt", "format", { taint: "propagate", bindings: { x: { node: "fetch", path: "" } } })
		const cmd = node("cmd", "velociraptor_command", { inputs: [{ name: "command" }], bindings: {} })
		// cmd is the block being configured; fetch and fmt are candidates. Make cmd downstream of fmt via a binding
		// on fmt → no; instead give fmt a binding on cmd so fmt is downstream of cmd (can't be picked for cmd).
		const fmt2 = node("fmt", "format", { taint: "propagate", bindings: { x: { node: "cmd", path: "" } } })
		const rows = sourceCandidates(cmd, [cmd, fetch, fmt2])
		const byId = Object.fromEntries(rows.map(r => [r.id, r]))
		expect(byId.fetch.untrusted).toBe(true)
		expect(byId.fmt.disabled).toBe(true) // fmt reads cmd → picking fmt for cmd would loop
		expect(byId.fetch.disabled).toBe(false)
		// enabled sources come before disabled ones
		expect(rows[rows.length - 1].id).toBe("fmt")
		expect(fmt).toBeDefined()
	})

	it("maps contains / entity_type to indicator kinds, empty → all five", () => {
		expect(indicatorKindsFor({ contains: ["ipv4"] })).toEqual(["ip"])
		expect(indicatorKindsFor({ entity_type: "sha256" })).toEqual(["hash"])
		expect(indicatorKindsFor({}).sort()).toEqual(["cve", "domain", "hash", "ip", "url"])
		expect(indicatorKindsFor(null).sort()).toEqual(["cve", "domain", "hash", "ip", "url"])
	})
})

// --- CF-7: a block's own result (block_status / block_error) in the taint walk and the picker -----------------
describe("block results: taint and picker rows (CF-7)", () => {
	const TRUSTED = ["block_status"]
	const vt = () => node("vt", "virustotal_ip", { taint: "untrusted" })
	const cmdReading = (path: string) =>
		node("cmd1", "velociraptor_command", { inputs: [{ name: "command", refuses_untrusted: true }], bindings: { command: { node: "vt", path } } })

	it("block_status of an untrusted block is trusted with the server's trusted paths: no chain, no refusal", () => {
		const cmd = cmdReading("block_status")
		expect(taintChain(cmd, [cmd, vt()], labelOf, TRUSTED)).toEqual([])
		expect(refusedUntrusted(cmd, [cmd, vt()], labelOf, TRUSTED)).toEqual([])
	})

	it("block_error keeps the block's own taint", () => {
		const cmd = cmdReading("block_error")
		expect(refusedUntrusted(cmd, [cmd, vt()], labelOf, TRUSTED).map(r => r.input)).toEqual(["command"])
	})

	it("fails closed without the server's trusted paths", () => {
		const cmd = cmdReading("block_status")
		expect(refusedUntrusted(cmd, [cmd, vt()], labelOf).map(r => r.input)).toEqual(["command"])
	})

	it("a for-each list path named block_status keeps the block's taint (a list is read from its own data)", () => {
		const loop = node("f1", "format", { taint: "propagate", foreach: { node: "vt", path: "block_status" }, bindings: { value1: { item: "" } } })
		expect(taintChain(loop, [loop, vt()], labelOf, TRUSTED).map(r => r.input)).toEqual(["value1"])
		expect(computeTaint([loop, vt()], TRUSTED).f1).toBe(true)
	})

	it("a propagate block reading only block_status of an untrusted one is trusted downstream", () => {
		const fmt = node("format_1", "format", { taint: "propagate", bindings: { value1: { node: "vt", path: "block_status" } } })
		expect(computeTaint([fmt, vt()], TRUSTED).format_1).toBe(false)
		expect(computeTaint([fmt, vt()]).format_1).toBe(true)
		expect(sourceCandidates(fmt, [fmt, vt()], [], TRUSTED).find(c => c.id === "vt")?.untrusted).toBe(true)
	})

	const BLOCK_OUTPUTS = [
		{ path: "block_status", type: "string" as const, description: "How the block ended" },
		{ path: "block_error", type: "string" as const, contains: ["text"] }
	]

	it("blockResultLeaves lists the two rows, none in for-each mode or for a Sub-playbook block", () => {
		expect(blockResultLeaves({ type: "format" }, BLOCK_OUTPUTS, "foreach")).toEqual([])
		expect(blockResultLeaves({ type: "subplaybook" }, BLOCK_OUTPUTS, "input")).toEqual([])
		const rows = blockResultLeaves({ type: "virustotal_ip" }, BLOCK_OUTPUTS, "input")
		expect(rows.map(r => r.path)).toEqual(["block_status", "block_error"])
		expect(rows.every(r => r.declared && !r.lastRun && r.isList === false && r.value === undefined)).toBe(true)
		expect(blockResultLeaves({ type: "format" }, [], "input")).toEqual([])
	})

	it("blockResultLeaves shows what each row read in the last run", () => {
		const read = (result: { status: string; data?: unknown; error?: string | null }) =>
			blockResultLeaves({ type: "format" }, BLOCK_OUTPUTS, "input", result).map(r => r.value)
		expect(read({ status: "ok" })).toEqual(["success", ""])
		expect(read({ status: "error", error: "VirusTotal timed out" })).toEqual(["failed", "VirusTotal timed out"])
		expect(read({ status: "error", error: "sent?", data: { may_have_run: true } })).toEqual(["unknown", "sent?"])
		expect(read({ status: "error" })).toEqual(["failed", ""])
	})

	it("blockResultLeaves shows no value for a block that has not ended, nor for a dry run's preview", () => {
		const rows = (result: { status: string; data?: unknown; error?: string | null }) =>
			blockResultLeaves({ type: "format" }, BLOCK_OUTPUTS, "input", result)
		for (const status of ["pending", "running", "awaiting_approval", "awaiting_prompt", "skipped", "interrupted"]) {
			const r = rows({ status })
			expect(r.map(x => x.path)).toEqual(["block_status", "block_error"])
			expect(r.every(x => x.declared && !x.lastRun && x.value === undefined)).toBe(true)
		}
		const dry = rows({ status: "ok", data: { dry_run: true } })
		expect(dry.every(x => !x.lastRun && x.value === undefined)).toBe(true)
		expect(rows({ status: "blocked" }).map(x => x.value)).toEqual(["success", ""])
		expect(rows({ status: "empty" })[0]).toMatchObject({ lastRun: true, value: "success" })
	})
})
