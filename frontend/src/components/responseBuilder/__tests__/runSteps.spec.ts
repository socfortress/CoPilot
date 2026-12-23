/**
 * The expanded run's step groups (runSteps.ts): where a block's state falls for the progress bar and the flow map.
 * The word and icon of a state are blockView's; this only groups them, by the tone every surface shows.
 */
import { describe, expect, it } from "vitest"
import { groupCounts, groupText, stepGroup, stepOrder } from "../runSteps"

describe("stepGroup", () => {
	it("a block without a result, or still pending, has not started", () => {
		expect(stepGroup(null)).toBe("idle")
		expect(stepGroup(undefined)).toBe("idle")
		expect(stepGroup({ status: "pending" })).toBe("idle")
	})

	it("groups a real run's states", () => {
		expect(stepGroup({ status: "ok" })).toBe("ok")
		// "No data" is still a block that ran and succeeded
		expect(stepGroup({ status: "empty" })).toBe("ok")
		expect(stepGroup({ status: "error" })).toBe("failed")
		expect(stepGroup({ status: "awaiting_approval" })).toBe("waiting")
		expect(stepGroup({ status: "awaiting_prompt" })).toBe("waiting")
		expect(stepGroup({ status: "interrupted" })).toBe("waiting")
		expect(stepGroup({ status: "running" })).toBe("running")
		for (const s of ["denied", "blocked", "skipped", "expired", "withdrawn", "cancelled", "dismissed"] as const) expect(stepGroup({ status: s }), s).toBe("closed")
	})

	it("a dry run's block would run, never succeeded; one the real run would refuse needs a look", () => {
		expect(stepGroup({ status: "ok", data: { dry_run: true } })).toBe("would")
		expect(stepGroup({ status: "ok", data: { dry_run: true, would_refuse: true } })).toBe("waiting")
	})
})

describe("stepOrder", () => {
	const edges = [
		{ source: "a", target: "b" },
		{ source: "b", target: "c" },
		{ source: "c", target: "d" }
	]
	const times = (t: Record<string, number>) => (id: string) => t[id] ?? Number.NaN

	it("goes by when each block started, whatever order the rows came in", () => {
		expect(stepOrder(["d", "b", "c", "a"], [], times({ a: 1, b: 2, c: 3, d: 4 }))).toEqual(["a", "b", "c", "d"])
	})

	it("puts the blocks without a time last, as the flow reaches them", () => {
		expect(stepOrder(["d", "c", "b", "a"], edges, times({ a: 1 }))).toEqual(["a", "b", "c", "d"])
		// started together: the flow's order too
		expect(stepOrder(["d", "c", "b", "a"], edges, times({ a: 1, b: 1, c: 1, d: 1 }))).toEqual(["a", "b", "c", "d"])
	})

	it("follows the flow where the recorded times go against it", () => {
		expect(stepOrder(["d", "c", "b", "a"], edges, times({ d: 1, c: 2, b: 3, a: 4 }))).toEqual(["a", "b", "c", "d"])
		// two branches of one block: the one that started first
		const fork = [
			{ source: "a", target: "b" },
			{ source: "a", target: "c" }
		]
		expect(stepOrder(["b", "c", "a"], fork, times({ a: 1, b: 3, c: 2 }))).toEqual(["a", "c", "b"])
	})

	it("keeps every block once, a loop of connections and an edge to a missing block included", () => {
		const loop = [...edges, { source: "d", target: "a" }, { source: "x", target: "a" }, { source: "b", target: "b" }]
		expect(stepOrder(["a", "b", "c", "d"], loop, times({})).sort()).toEqual(["a", "b", "c", "d"])
	})
})

describe("groupCounts and groupText", () => {
	it("counts each group in a fixed order, empty ones left out", () => {
		const steps = [{ group: "idle" }, { group: "failed" }, { group: "ok" }, { group: "ok" }, { group: "waiting" }] as const
		expect(groupCounts(steps)).toEqual([
			{ group: "ok", count: 2 },
			{ group: "failed", count: 1 },
			{ group: "waiting", count: 1 },
			{ group: "idle", count: 1 }
		])
	})

	it("says a group in words", () => {
		expect(groupText("ok", 3)).toBe("3 succeeded")
		expect(groupText("would", 11)).toBe("11 would run")
		expect(groupText("failed", 1)).toBe("1 failed")
		expect(groupText("waiting", 2)).toBe("2 waiting")
		expect(groupText("running", 1)).toBe("1 running")
		expect(groupText("closed", 1)).toBe("1 skipped or closed")
		expect(groupText("idle", 4)).toBe("4 not started")
	})
})
