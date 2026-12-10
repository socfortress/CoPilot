/**
 * SB-6: "Recent runs of a Shuffle workflow" (`shuffle_workflow_runs`) as the registry declares it (backend
 * domain/nodes.py: read, enrichment, untrusted, no egress; `workflow_id` a select, `limit` a select of 1 to 10 with the
 * server's option labels; domain/outputs.py's table) and its result (backend services/shuffle_runs.py run_recent).
 * Mocked data only. Kept apart from fixtures/shuffle.ts so the other suites' counts don't move.
 */
import type { CatalogSources, ShuffleSourceState } from "../../catalog"
import type { PlaybookNodeType, ShuffleRecentRunsOutput } from "@/types/playbooks.d"
import { fixtureSources, loaded } from "./catalogSources"
import { nodeTypesWithShuffle, shuffleState } from "./shuffle"

export const RUNS_TYPE = "shuffle_workflow_runs"

export function runsDef(): PlaybookNodeType {
	return {
		type: RUNS_TYPE,
		label: "Recent runs of a Shuffle workflow",
		category: "enrichment",
		description:
			"List the last runs (at most 10) of one of this customer's Shuffle workflows, newest first, with each step's status and a scrubbed result. Runs nothing in Shuffle and uses no app run.",
		icon: "carbon:recently-viewed",
		inputs: [
			{ name: "workflow_id", label: "Shuffle workflow", kind: "select", required: true, help: "One of this customer's Shuffle workflows, whatever its risk: nothing is run." },
			{
				name: "limit",
				label: "How many runs",
				kind: "select",
				required: false,
				options: ["1", "2", "3", "4", "5", "6", "7", "8", "9", "10"],
				placeholder: "5",
				help: "1 to 10, newest first (5 when empty).",
				option_labels: { 1: "The last run", ...Object.fromEntries([2, 3, 4, 5, 6, 7, 8, 9, 10].map(n => [String(n), `The last ${n} runs`])) }
			}
		],
		required_scopes: ["admin", "analyst"],
		output_kind: "shuffle_runs",
		risk: "read",
		output_fields: ["workflow_name", "count", "runs", "more"],
		outputs: [
			{ path: "workflow_id", type: "string", description: "The Shuffle workflow's id." },
			{ path: "workflow_name", type: "string", description: "The Shuffle workflow's name." },
			{
				path: "runs",
				type: "list",
				description: "The workflow's most recent runs, newest first.",
				item_fields: [
					"execution_id",
					"status",
					"started_at",
					"completed_at",
					"duration_seconds",
					"step_count",
					"steps",
					"steps_truncated",
					"steps_listed",
					"app_refused",
					"result",
					"result_truncated"
				]
			},
			{ path: "count", type: "number", description: "How many runs the list holds." },
			{ path: "more", type: "boolean", description: "Shuffle has more runs." }
		],
		app: "shuffle",
		taint: "untrusted",
		egress: null,
		available: true
	}
}

/** Two runs, newest first: a finished one (two steps, a result) and an aborted one (no times, no steps listed). */
export function runsData(over: Partial<ShuffleRecentRunsOutput> = {}): ShuffleRecentRunsOutput {
	return {
		workflow_id: "wf-1",
		workflow_name: "Enrich IP",
		runs: [
			{
				execution_id: "3f1c9a2e-7b1d-4c55-9a0e-1d2b3c4d5e6f",
				status: "FINISHED",
				started_at: "2026-11-26T10:00:00+00:00",
				completed_at: "2026-11-26T10:03:20+00:00",
				duration_seconds: 200,
				step_count: 2,
				steps: [
					{ label: "Look up IP", app: "OpenCTI", action: "search", status: "SUCCESS" },
					{ label: "Open case", app: "TheHive 5", action: "create_case", status: "FAILURE" }
				],
				steps_truncated: false,
				steps_listed: true,
				app_refused: true,
				result: { verdict: "benign", score: 3 },
				result_truncated: false
			},
			{
				execution_id: "9a8b7c6d-0000-4111-8222-333344445555",
				status: "ABORTED",
				started_at: null,
				completed_at: null,
				duration_seconds: null,
				step_count: 0,
				steps: [],
				steps_truncated: false,
				steps_listed: false,
				app_refused: false,
				result: null,
				result_truncated: false
			}
		],
		count: 2,
		limit: 5,
		more: false,
		...over
	}
}

/** Every source loaded, Shuffle's block types plus "Recent runs" in the registry, the customer's Shuffle answered. */
export function runsSources(state: Partial<ShuffleSourceState> = {}, opts: { withShuffleDefs?: boolean } = {}): CatalogSources {
	const nt = nodeTypesWithShuffle()
	if (opts.withShuffleDefs === false) nt.node_types = nt.node_types.filter(d => !d.type.startsWith("shuffle_"))
	nt.node_types = [...nt.node_types, runsDef()]
	return fixtureSources({ nodeTypes: loaded(nt), shuffle: shuffleState(state) })
}
