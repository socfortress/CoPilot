// The expanded run (RunExpanded.vue): a block of the run as a step, and the group its state falls in for the progress
// bar and the flow map. The state's word and icon are always blockView's (resultStatusView): this only groups them.
import type { StatusView } from "./blockView"
import type { FlowNode } from "@/views/responseBuilder/useBuilder"
import { resultStatusView } from "./blockView"

/** succeeded, failed, waiting for someone, running now, a dry run's "would run", settled without running, not started */
export type StepGroup = "ok" | "failed" | "waiting" | "running" | "would" | "closed" | "idle"

export interface RunStep {
	id: string
	node: FlowNode
	/** Its place in the run, from 1. */
	n: number
	label: string
	/** The state as every surface says it (icon + word + tone); null for a block that has not run. */
	status: StatusView | null
	group: StepGroup
	/** The line under the name: its result's summary, its error, or when its approval or prompt expires. */
	sub: string
	subTone: "muted" | "error" | "warning"
	/** When its approval or prompt expires, to the second (the line's tooltip); empty for any other line. */
	subTitle: string
	duration: string
	/** It reached a final state (the "N of M steps" count). */
	settled: boolean
	/** It waits for a person (an approval, an answer, a recovery), or is a sub-playbook whose inner blocks may. */
	decision: boolean
}

export const NOT_STARTED = "Not started"

/**
 * The steps' order: a block after every block that leads to it, so the numbers follow the graph; of the blocks that could
 * come next, the one that started (else finished) first, the ones without a time (not reached) last. For a run whose
 * times follow its flow that is the run timeline's order. `ids` breaks what ties are left.
 */
export function stepOrder(
	ids: readonly string[],
	edges: readonly { source: string; target: string }[],
	timeOf: (id: string) => number
): string[] {
	const known = new Set(ids)
	const flow = edges.filter(e => known.has(e.source) && known.has(e.target) && e.source !== e.target)
	const time = (id: string) => {
		const t = timeOf(id)
		return Number.isFinite(t) ? t : Number.MAX_VALUE
	}
	const placed: string[] = []
	const left = new Set(ids)
	while (left.size) {
		// of the blocks whose every parent is placed, the one that started first; in a loop of connections, of all that are left
		const ready = [...left].filter(id => !flow.some(e => e.target === id && left.has(e.source)))
		const next = (ready.length ? ready : [...left]).reduce((a, b) => (time(b) < time(a) ? b : a))
		left.delete(next)
		placed.push(next)
	}
	return placed
}

type ResultLike = Parameters<typeof resultStatusView>[0]

/** The group a block's result falls in. A dry run's "Would be refused" and an interrupted block both need a person's eye: waiting. */
export function stepGroup(result: ResultLike | null | undefined): StepGroup {
	if (!result || result.status === "pending") return "idle"
	const view = resultStatusView(result)
	if (view.tone === "error") return "failed"
	if (view.tone === "warning") return "waiting"
	if (view.tone === "info") return result.status === "running" ? "running" : "would"
	if (result.status === "ok" || result.status === "empty") return "ok"
	return "closed"
}

/** The order the progress bar and its legend list the groups in. */
export const GROUP_ORDER: readonly StepGroup[] = ["ok", "would", "failed", "waiting", "running", "closed", "idle"]

/** A group's count in words ("3 succeeded"). */
export function groupText(group: StepGroup, count: number): string {
	switch (group) {
		case "ok":
			return `${count} succeeded`
		case "would":
			return `${count} would run`
		case "failed":
			return `${count} failed`
		case "waiting":
			return `${count} waiting`
		case "running":
			return `${count} running`
		case "closed":
			return `${count} skipped or closed`
		default:
			return `${count} not started`
	}
}

/** How many steps each group holds, in GROUP_ORDER, empty groups left out. */
export function groupCounts(steps: readonly Pick<RunStep, "group">[]): { group: StepGroup; count: number }[] {
	return GROUP_ORDER.map(group => ({ group, count: steps.filter(s => s.group === group).length })).filter(g => g.count > 0)
}
