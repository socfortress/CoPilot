import type {
	DeploymentState,
	DeploymentStep,
	DeployPreview,
	FileAction,
	FilePlan,
	PackStatus,
	ParentProblem,
	Silence,
	SkipReason
} from "@/types/wazuh-rule-packs"

// The deploy wizard's and the history's words (#1447, PR D), pure. Every state is a word and an icon, never a colour alone.

type Tone = "success" | "warning" | "error" | "info" | "default"

export const DEPLOYMENT_STATES: Record<DeploymentState, { label: string; tone: Tone; icon: string }> = {
	running: { label: "Running", tone: "info", icon: "carbon:in-progress" },
	succeeded: { label: "Succeeded", tone: "success", icon: "carbon:checkmark-filled" },
	failed: { label: "Stopped, nothing changed", tone: "warning", icon: "carbon:close-filled" },
	rolled_back: { label: "Failed, files put back", tone: "warning", icon: "carbon:undo" },
	rollback_failed: { label: "Failed, needs a look", tone: "error", icon: "carbon:warning-filled" },
	interrupted: { label: "Interrupted", tone: "error", icon: "carbon:warning-alt-filled" }
}

// The ruleset transaction's steps (backend ruleset_transaction.py), plus the deploy's own review
const STEP_LABELS: Record<string, string> = {
	review: "Review checked again",
	snapshot: "Keep the current files",
	write: "Write the files",
	sync: "Wait for the cluster's nodes",
	validate: "Validate the configuration",
	gate: "Load the rules in logtest",
	restart: "Restart the manager",
	confirm: "Wait for analysisd",
	check: "Read analysisd's log",
	rollback: "Put the files back"
}

export function stepLabel(name: string): string {
	return STEP_LABELS[name] ?? name
}

export const STEP_STATUSES: Record<DeploymentStep["status"], { label: string; tone: Tone; icon: string }> = {
	running: { label: "Running", tone: "info", icon: "carbon:in-progress" },
	done: { label: "Done", tone: "success", icon: "carbon:checkmark-outline" },
	failed: { label: "Failed", tone: "error", icon: "carbon:close-outline" },
	skipped: { label: "Skipped", tone: "default", icon: "carbon:subtract-alt" }
}

export const FILE_ACTIONS: Record<FileAction, { label: string; tone: Tone }> = {
	add: { label: "Add", tone: "success" },
	update: { label: "Update", tone: "info" },
	rename: { label: "Rename", tone: "info" },
	skip: { label: "Leave as it is", tone: "default" }
}

const SKIP_REASONS: Record<SkipReason, string> = {
	current: "Already the release's",
	changed_here: "Changed on this manager: never replaced",
	owned_elsewhere: "Kept current by Sysmon health",
	unreadable: "Couldn't be read on the manager"
}

export function isFinished(state: DeploymentState): boolean {
	return state !== "running"
}

export function plural(count: number, one: string, many: string): string {
	return `${count} ${count === 1 ? one : many}`
}

/** Packs a deploy starts with: those with an update nobody dismissed. */
export function defaultSelection(packs: PackStatus[]): string[] {
	return packs.filter(p => p.state === "update_available" && !p.ignored).map(p => p.id)
}

/** The packs the wizard lists: those with something to deploy first, then by title. */
export function selectablePacks(packs: PackStatus[], search: string): PackStatus[] {
	const words = search.trim().toLowerCase().split(/\s+/).filter(Boolean)
	const rank = (p: PackStatus) =>
		p.state === "update_available" ? 0 : p.state === "not_installed" || p.state === "partly_installed" ? 1 : 2
	return packs
		.filter(p => words.every(w => `${p.title} ${p.id}`.toLowerCase().includes(w)))
		.sort((a, b) => rank(a) - rank(b) || a.title.localeCompare(b.title))
}

/** Why a file is left as it is, its earlier name, and the earlier copies a deploy deletes or keeps. */
export function fileActionNote(file: FilePlan): string | null {
	const notes: string[] = []
	if (file.action === "skip" && file.skip_reason) {
		notes.push(SKIP_REASONS[file.skip_reason])
		if (file.reason === "rules_disabled" && file.disabled_rules.length)
			notes.push(`rules disabled in CoPilot: ${file.disabled_rules.join(", ")}`)
	}
	if (file.action === "rename" && file.installed_as) notes.push(`replaces ${file.installed_as}`)
	for (const old of file.old_names) {
		notes.push(
			old.delete ? `deletes ${old.name}, an earlier name` : `keeps ${old.name}: ${old.reason ?? "left as it is"}`
		)
	}
	return notes.length ? notes.join("; ") : null
}

/** One sentence per parent problem, as analysisd would say it at load. */
export function parentText(problem: ParentProblem): string {
	const missing = problem.missing.join(", ")
	const what = problem.kind
	const who =
		problem.owner === "manager"
			? `Rule ${problem.rule_id} staying on the manager (${problem.file})`
			: `Rule ${problem.rule_id} (${problem.file})`
	const lost = problem.owner === "manager" ? "loses" : "hangs on"
	const effect = problem.blocks ? "Wazuh would ignore the rule" : "Wazuh ignores that parent, the rule still loads"
	return `${who} ${lost} ${what} ${missing}, which wouldn't be loaded before it: ${effect} (${problem.code}).`
}

/** What a rule that hides events does. */
export function silenceText(silence: Silence): string {
	if (silence.kind === "level0") {
		return `Rule ${silence.rule_id} is level 0: the events it matches raise no alert${silence.new ? " (new)" : ""}.`
	}
	const target = silence.target_file ?? "another file"
	const from = silence.target_level ?? "?"
	return `Rule ${silence.rule_id} replaces the rule in ${target} (level ${from} → ${silence.level})${silence.new ? " (new)" : ""}.`
}

/** "Deploying restarts the Wazuh manager (manager)." with every node of a cluster named. */
export function restartText(preview: Pick<DeployPreview, "clustered" | "nodes">): string {
	const nodes = preview.nodes.length ? preview.nodes : ["manager"]
	if (!preview.clustered) return "Deploying restarts the Wazuh manager: analysis pauses while analysisd starts again."
	return `Deploying restarts the Wazuh cluster, ${plural(nodes.length, "node", "nodes")} (${nodes.join(", ")}): analysis pauses on each while analysisd starts again.`
}

/** What a deploy writes and deletes, in words. */
export function changesText(writes: number, deletes: number): string {
	const parts = [`${plural(writes, "file", "files")} written`]
	if (deletes) parts.push(`${deletes} deleted`)
	return parts.join(", ")
}

/** The new preview a 409 carries when the manager or the release changed since a review, if it does. */
export function previewFromConflict(err: any): DeployPreview | null {
	const data = err?.response?.status === 409 ? err.response.data : null
	return data && typeof data === "object" && data.preview && typeof data.preview === "object" ? data.preview : null
}
