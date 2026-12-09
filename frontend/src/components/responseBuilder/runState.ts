// The open run's state as the builder reads it (D26, D27): whether it was simulated, whether to keep polling
// it, and how fast. Pure (no Vue, no I/O, no clock): useBuilder.ts wires it, and the specs pin it without
// mounting anything.
import type { Banner } from "./workspace"
import type { PlaybookNodeRun, PlaybookRunStatusResponse } from "@/types/playbooks.d"
import { MODE_CHANGED_TITLE, runModeChanged } from "./approvalCard"
import { dryRunExtras, dryRunHasRefusals, dryRunTally, runStatusView, stoppedForExpiredPrompt, stoppedForModeChange } from "./blockView"
import { isRecord } from "./resultShape"
import { httpStatus } from "./shuffleLibrary"
import { onlyWaitsForShuffleInput } from "./shuffleWaiting"

/** The banner a simulated run carries for as long as it is the run on screen (D26). */
export const SIMULATED_RUN_TEXT = "Simulated run — no endpoint was changed"

/** The polls made after every decision (approve, deny, withdraw, answer), whatever the run's status reads (D27). */
export const DECISION_SETTLE_POLLS = 3
/** At most this many polls while the run row still reads awaiting_approval with nothing open (a deny or withdraw resuming). */
export const MAX_SETTLE_POLLS = 8
/** The delay before the first poll that follows a decision or a reopen. */
export const FOLLOW_UP_POLL_MS = 800

/** Shown, in red, when a run launched simulated has a change action whose result doesn't say it was faked. */
export const SIMULATED_RUN_LIVE_TEXT =
	"Launched as a simulated run, but a change action's result doesn't say it was simulated — an endpoint may have been changed. Check the block's result."

/** The node types that change an endpoint (backend risk="change"); only these can make a simulated claim false. */
export const CHANGE_NODE_TYPES: ReadonlySet<string> = new Set(["velociraptor_quarantine", "velociraptor_command", "copilot_action"])
/** A change action in one of these has run (or may have): its own result must then say whether it was faked. */
const RAN_STATUSES: ReadonlySet<string> = new Set(["ok", "empty", "error", "interrupted"])

/** True only for a run the server marked `simulated: true` at launch (R11). */
export function isSimulatedRun(st: { simulated?: boolean } | null | undefined): boolean {
	return st?.simulated === true
}

/** Whether one block's action was faked (its result carries `data.simulated: true`, set by the backend nodes). */
export function isSimulatedNode(n: Pick<PlaybookNodeRun, "data">): boolean {
	return isRecord(n.data) && n.data.simulated === true
}

/**
 * The change actions of a run that ran (or may have) without their own result saying they were faked. The run's
 * `simulated` flag is set at launch, but each change action reads the simulation switch again when it runs (an
 * approval can come an hour later, after a restart), so only each block's own result proves it was faked.
 */
export function unconfirmedChanges(
	nodes: readonly Pick<PlaybookNodeRun, "node_id" | "node_type" | "status" | "data">[] | null | undefined,
	changeTypes: ReadonlySet<string> = CHANGE_NODE_TYPES
): string[] {
	return (nodes || []).filter(n => changeTypes.has(n.node_type) && RAN_STATUSES.has(n.status) && !isSimulatedNode(n)).map(n => n.node_id)
}

/**
 * What the run on screen may claim about simulation: `live` (not launched simulated), `simulated` (launched simulated
 * and every change action that ran says it was faked: "no endpoint was changed" holds), or `simulated-live`
 * (launched simulated, but a change action ran without saying so: the claim is never made).
 */
export type SimulationState = "live" | "simulated" | "simulated-live"
/** A run as the simulation checks read it. */
export interface RunSimLike {
	simulated?: boolean
	nodes?: readonly Pick<PlaybookNodeRun, "node_id" | "node_type" | "status" | "data">[] | null
}
export function simulationState(st: RunSimLike | null | undefined, changeTypes: ReadonlySet<string> = CHANGE_NODE_TYPES): SimulationState {
	if (!isSimulatedRun(st)) return "live"
	return unconfirmedChanges(st?.nodes, changeTypes).length ? "simulated-live" : "simulated"
}

/** The run's own banners: amber "Simulated run" while that claim holds, red when a change ran unconfirmed (D26). */
export function runBanners(st: RunSimLike | null | undefined, changeTypes: ReadonlySet<string> = CHANGE_NODE_TYPES): Banner[] {
	const state = simulationState(st, changeTypes)
	if (state === "simulated") return [{ kind: "simulated-run", text: SIMULATED_RUN_TEXT }]
	if (state === "simulated-live") return [{ kind: "simulated-run-live", text: SIMULATED_RUN_LIVE_TEXT }]
	return []
}

/** How many blocks are still running: the server's `in_flight` (R17) when it sent one, else counted from the nodes. */
export function inFlight(st: Pick<PlaybookRunStatusResponse, "nodes" | "in_flight">): number {
	return typeof st.in_flight === "number" ? st.in_flight : (st.nodes || []).filter(n => n.status === "running").length
}

/** The delay before poll number `attempt + 1`: fast while blocks are finishing, then backing off. */
export function pollDelay(attempt: number): number {
	if (attempt < 4) return 800
	if (attempt < 12) return 1500
	return 3000
}

/** Reads of the run that may fail in a row (a backend restart, a network blip) before the poller gives up. */
export const MAX_POLL_FAILURES = 4

/** The back-off before reading the run again after `failures` failed reads in a row. */
export function pollRetryDelay(failures: number): number {
	return Math.min(8000, 1000 * 2 ** Math.max(0, failures - 1))
}

/**
 * At most this many polls of an interrupted run while one of its blocks is still finishing in the background (R18
 * `still_finishing`): about ten minutes at the slowest poll delay, then the person reads it again by hand.
 */
export const MAX_FINISHING_POLLS = 200

/** What one answer means for the poller: keep the run live, read it a few times more to settle, or stop. */
export type PollVerdict = "poll" | "settle" | "stop"

/**
 * What to do after reading the run:
 * - `poll` while it runs, or while any block is still running (a cancelled run can finish an approved action);
 * - `settle`, on an interrupted run, while a block is still finishing in the background (R18 `still_finishing`), at
 *   most MAX_FINISHING_POLLS reads: its result is about to land and a person decides only once it has;
 * - `stop` once it has ended (completed, failed, cancelled, interrupted or an unknown status);
 * - `settle`, on a run awaiting approval, for the first `settleFloor` reads after a decision (another block's
 *   approval may still be open while the decided one's downstream settles), and while no block awaits anything
 *   (a deny or withdraw resumes in the background and leaves the row as it was), at most MAX_SETTLE_POLLS reads;
 * - `stop` otherwise: a decision is open and only a person moves the run on.
 */
export function pollVerdict(st: Pick<PlaybookRunStatusResponse, "status" | "nodes" | "in_flight">, attempt: number, settleFloor = 0): PollVerdict {
	if (st.status === "running" || inFlight(st) > 0) return "poll"
	if (st.status === "interrupted" && (st.nodes || []).some(n => n.still_finishing === true) && attempt < MAX_FINISHING_POLLS) return "settle"
	if (st.status !== "awaiting_approval") return "stop"
	if (attempt < settleFloor) return "settle"
	const open = (st.nodes || []).some(n => n.status === "awaiting_approval" || n.status === "awaiting_prompt")
	if (st.status === "awaiting_approval" && !open && attempt < MAX_SETTLE_POLLS) return "settle"
	return "stop"
}

/**
 * CF-D1: how often the open run is read again while it waits on a person (an approval or an answer), so a decision
 * someone makes from their own session shows here. Only while the tab is visible; nothing is ever decided by it.
 */
export const WAITING_POLL_MS = 30_000

/** CF-D1: the run waits on a person: it reads awaiting_approval and a block awaits an approval or an answer. */
export function waitingOnPerson(st: Pick<PlaybookRunStatusResponse, "status" | "nodes"> | null | undefined): boolean {
	if (!st || st.status !== "awaiting_approval") return false
	return (st.nodes || []).some(n => n.status === "awaiting_approval" || n.status === "awaiting_prompt")
}

/** CF-D1: the waiting run's banner (shown with a Refresh): what it waits for, and that the view reads it again. */
export interface WaitingBannerModel {
	title: string
	detail: string
}
/**
 * RB-6: the waiting banner's detail when the run's only open blocks are prompts and its endpoint mode changed since
 * launch: the server refuses every answer (409 mode_changed), so nobody can answer them and only cancelling closes them.
 */
export const MODE_CHANGED_WAIT_DETAIL =
	"Its prompts can't be answered: endpoint actions changed mode since this run was launched. Cancel the run to close them, or re-launch the playbook to act."

/** RB-6: the run waits only on prompts (no approval open) and its endpoint mode changed since launch: nobody can answer. */
export function promptsBlockedByMode(st: Pick<PlaybookRunStatusResponse, "status" | "nodes" | "mode_changed"> | null | undefined): boolean {
	if (!st || !waitingOnPerson(st) || !runModeChanged(st)) return false
	return !(st.nodes || []).some(n => n.status === "awaiting_approval")
}

export function waitingBanner(
	st: Pick<PlaybookRunStatusResponse, "run_id" | "status" | "nodes" | "mode_changed"> | null | undefined,
	runId: string | null | undefined
): WaitingBannerModel | null {
	if (!st || !runId || st.run_id !== runId || !waitingOnPerson(st)) return null
	// RB-6: never "someone may decide" about prompts the server refuses to anyone
	if (promptsBlockedByMode(st)) return { title: MODE_CHANGED_TITLE, detail: MODE_CHANGED_WAIT_DETAIL }
	const nodes = st.nodes || []
	const onlyPrompts = !nodes.some(n => n.status === "awaiting_approval")
	return {
		title: onlyPrompts ? "Waiting for an answer" : "Waiting for approval",
		detail:
			"Someone may decide from their own session. This view reads the run again every 30 seconds while this tab is in view, and at once when you come back to it."
	}
}

/** RB-28D: the fixed sentence shown once the open run can no longer be read by this analyst. */
export const RUN_UNAVAILABLE_TEXT = "This run is no longer available to you."

/** RB-28D: the open run became invisible to the caller: its id and the lines its notice shows, the server's text first. */
export interface RunUnavailableNotice {
	runId: string
	lines: string[]
}

/** The server's own text from a refusal body (`message` first, then `detail`), strings only, trimmed. */
function refusalText(err: unknown): string {
	const data = (err as { response?: { data?: unknown } } | null)?.response?.data
	if (!isRecord(data)) return ""
	for (const key of ["message", "detail"]) {
		const v = data[key]
		if (typeof v === "string" && v.trim()) return v.trim()
	}
	return ""
}

/**
 * RB-28D: what a failed read of the open run means. Since RB-28 the server answers 404 (never 403) for a run the
 * caller may no longer view (their customers or alert tags changed, or they only shared the launcher's name), so
 * only a 404 says the run is gone: a network error or a 5xx is a blip the poller retries (null here). The notice
 * shows the server's text, when it sent one, before the fixed sentence (never twice).
 */
export function runUnavailableNotice(err: unknown, runId: string): RunUnavailableNotice | null {
	if (httpStatus(err) !== 404) return null
	const server = refusalText(err)
	const lines = server && server !== RUN_UNAVAILABLE_TEXT ? [server, RUN_UNAVAILABLE_TEXT] : [RUN_UNAVAILABLE_TEXT]
	return { runId, lines }
}

/** How the end-of-run toast reads: a message type and its text. */
export interface RunDoneView {
	type: "success" | "error" | "warning" | "info"
	text: string
}

/**
 * The toast when a live run stops being live: worded and typed by how it ended (a failed containment never reads
 * as a green success), with a hint when it now waits on a person, and the simulation as the run's results prove it.
 */
export function runDoneView(
	st: Pick<PlaybookRunStatusResponse, "dry_run" | "status" | "nodes" | "node_count" | "simulated" | "mode_changed">,
	changeTypes: ReadonlySet<string> = CHANGE_NODE_TYPES
): RunDoneView {
	const nodes = st.nodes || []
	const ok = nodes.filter(n => n.status === "ok").length
	const what = st.dry_run ? "Dry run" : "Run"
	// DE-9: the toast's type is the run-status vocabulary's tone (runStatusView, given the block rows), so the toast never
	// disagrees with the End card, the Build pane or Recent runs; only the sentence is the toast's own
	const view = runStatusView(String(st.status || ""), { dryRun: st.dry_run === true, okCount: ok, nodeCount: st.node_count, nodes })
	let type: RunDoneView["type"] = view.tone === "success" || view.tone === "warning" || view.tone === "error" ? view.tone : "info"
	let phrase = `${what} ${String(st.status || "").replace(/_/g, " ")}`
	if (st.status === "completed") {
		// RB-6: a live run whose waiting blocks were skipped for a changed endpoint mode stopped (warning, from runStatusView)
		phrase = !st.dry_run && stoppedForModeChange(nodes) ? `${what} stopped: endpoint mode changed` : `${what} completed`
		// PB-5: a prompt nobody answered in time closed the blocks after it (warning, from runStatusView)
		if (!st.dry_run && !stoppedForModeChange(nodes) && stoppedForExpiredPrompt(nodes)) phrase = `${what} stopped: a prompt wasn't answered in time`
	} else if (st.status === "interrupted" && !st.dry_run && onlyWaitsForShuffleInput(nodes)) {
		// SB-15: the run waits for someone to answer a User Input step in Shuffle: a wait, never an error
		phrase = `${what} waiting for a User Input answer in Shuffle`
	} else if (st.status === "awaiting_approval") {
		if (promptsBlockedByMode(st)) {
			// RB-6: its prompts can't be answered by anyone (the server refuses them 409 mode_changed)
			phrase = `${what} waiting on a prompt that can't be answered (endpoint mode changed) — cancel the run to close it`
			type = "warning"
		} else {
			phrase = nodes.some(n => n.status === "awaiting_prompt") && !nodes.some(n => n.status === "awaiting_approval")
				? `${what} waiting for an answer — select the question block to answer it`
				: `${what} waiting for approval — select the locked block to decide`
		}
	}
	const sim = simulationState(st, changeTypes)
	let simText = ""
	if (sim === "simulated") {
		simText = " (simulated)"
	} else if (sim === "simulated-live") {
		simText = " (launched simulated, but a change action may have run live)"
		if (type === "success" || type === "info") type = "warning"
	}
	if (st.dry_run && st.status === "completed") {
		// DE-3: a finished dry run executed nothing: the toast says what would run (and what would be refused, in the
		// warning tone), never a success
		const t = dryRunTally(nodes, ok)
		const text = [`Dry run finished${simText} — ${t.wouldRun}/${st.node_count} would run`, ...dryRunExtras(t)].join(" · ")
		return { type: type === "warning" || dryRunHasRefusals(t) ? "warning" : "info", text }
	}
	return { type, text: `${phrase}${simText} — ${ok}/${st.node_count} with results` }
}

/** The toast's text alone (see runDoneView). */
export function runDoneText(
	st: Pick<PlaybookRunStatusResponse, "dry_run" | "status" | "nodes" | "node_count" | "simulated" | "mode_changed">,
	changeTypes: ReadonlySet<string> = CHANGE_NODE_TYPES
): string {
	return runDoneView(st, changeTypes).text
}
