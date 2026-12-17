/**
 * The deploy wizard's and the history's words (#1447, PR D): which packs a deploy starts with, and every finding of a
 * review as a whole sentence.
 */
import type { FilePlan, PackStatus, ParentProblem } from "@/types/wazuh-rule-packs"
import { describe, expect, it } from "vitest"
import {
	changesText,
	defaultSelection,
	DEPLOYMENT_STATES,
	fileActionNote,
	isFinished,
	parentText,
	previewFromConflict,
	restartText,
	selectablePacks,
	silenceText,
	stepLabel
} from "../deploy"

function pack(id: string, state: PackStatus["state"], extra: Partial<PackStatus> = {}): PackStatus {
	return {
		id,
		title: `Pack ${id}`,
		summary: "",
		folder: id,
		ranges: [],
		state,
		changed_in: 1,
		changed_since_previous: false,
		ignored: false,
		rule_count: 1,
		files: [],
		prerequisites: [],
		review_by: [],
		readme: null,
		warnings: [],
		...extra
	}
}

function file(extra: Partial<FilePlan>): FilePlan {
	return {
		name: "100100-auth.xml",
		dir: "etc/rules",
		pack: "auth",
		state: "new",
		reason: null,
		disabled_rules: [],
		action: "add",
		skip_reason: null,
		installed_as: null,
		old_names: [],
		before_sha256: null,
		after_sha256: "a".repeat(64),
		rule_count: 2,
		diff: null,
		diff_truncated: false,
		...extra
	}
}

function parent(extra: Partial<ParentProblem>): ParentProblem {
	return {
		rule_id: 100101,
		file: "etc/rules/100100-auth.xml",
		owner: "deployed",
		kind: "if_sid",
		missing: ["999998"],
		code: 7617,
		blocks: false,
		provided_by: [],
		...extra
	}
}

describe("the deploy's words", () => {
	it("starts with the updates nobody dismissed", () => {
		const packs = [
			pack("a", "update_available"),
			pack("b", "update_available", { ignored: true }),
			pack("c", "not_installed"),
			pack("d", "up_to_date")
		]
		expect(defaultSelection(packs)).toEqual(["a"])
	})

	it("lists what has something to deploy first, and searches titles and ids", () => {
		const packs = [pack("z", "up_to_date"), pack("y", "not_installed"), pack("x", "update_available")]
		expect(selectablePacks(packs, "").map(p => p.id)).toEqual(["x", "y", "z"])
		expect(selectablePacks(packs, "pack y").map(p => p.id)).toEqual(["y"])
	})

	it("says why a file is left alone, and what an earlier name becomes", () => {
		expect(fileActionNote(file({}))).toBeNull()
		expect(
			fileActionNote(
				file({
					action: "skip",
					skip_reason: "changed_here",
					reason: "rules_disabled",
					disabled_rules: [100100]
				})
			)
		).toBe("Changed on this manager: never replaced; rules disabled in CoPilot: 100100")
		expect(
			fileActionNote(
				file({
					action: "rename",
					installed_as: "auth_rules.xml",
					old_names: [
						{ name: "old_auth.xml", delete: true, reason: null },
						{ name: "older_auth.xml", delete: false, reason: "it was changed on this manager" }
					]
				})
			)
		).toBe(
			"replaces auth_rules.xml; deletes old_auth.xml, an earlier name; keeps older_auth.xml: it was changed on this manager"
		)
	})

	it("words a parent problem as analysisd would act on it", () => {
		expect(parentText(parent({}))).toBe(
			"Rule 100101 (etc/rules/100100-auth.xml) hangs on if_sid 999998, which wouldn't be loaded before it: " +
				"Wazuh ignores that parent, the rule still loads (7617)."
		)
		expect(
			parentText(parent({ blocks: true, code: 7619, owner: "manager", file: "etc/rules/local_rules.xml" }))
		).toBe(
			"Rule 100101 staying on the manager (etc/rules/local_rules.xml) loses if_sid 999998, which wouldn't be " +
				"loaded before it: Wazuh would ignore the rule (7619)."
		)
	})

	it("says what a rule that hides events does", () => {
		const base = {
			rule_id: 100100,
			file: "f",
			description: "",
			target_file: null,
			target_level: null,
			target_description: null
		}
		expect(silenceText({ ...base, kind: "level0", level: 0, new: true })).toBe(
			"Rule 100100 is level 0: the events it matches raise no alert (new)."
		)
		expect(
			silenceText({
				...base,
				kind: "override",
				level: 3,
				target_file: "ruleset/rules/0095-sshd_rules.xml",
				target_level: 10,
				new: false
			})
		).toBe("Rule 100100 replaces the rule in ruleset/rules/0095-sshd_rules.xml (level 10 → 3).")
	})

	it("names every node a restart reaches", () => {
		expect(restartText({ clustered: false, nodes: ["manager"] })).toBe(
			"Deploying restarts the Wazuh manager: analysis pauses while analysisd starts again."
		)
		expect(restartText({ clustered: true, nodes: ["master", "worker-1"] })).toBe(
			"Deploying restarts the Wazuh cluster, 2 nodes (master, worker-1): analysis pauses on each while analysisd starts again."
		)
	})

	it("counts the changes, labels steps and states", () => {
		expect(changesText(1, 0)).toBe("1 file written")
		expect(changesText(2, 1)).toBe("2 files written, 1 deleted")
		expect(stepLabel("gate")).toBe("Load the rules in logtest")
		expect(stepLabel("something new")).toBe("something new")
		expect(isFinished("running")).toBe(false)
		expect(isFinished("rolled_back")).toBe(true)
		for (const state of Object.values(DEPLOYMENT_STATES)) expect(state.label).not.toBe("")
	})

	it("reads the new preview a stale review's 409 carries, and nothing else", () => {
		const preview = { review_token: "b".repeat(64) }
		expect(previewFromConflict({ response: { status: 409, data: { preview } } })).toBe(preview)
		expect(previewFromConflict({ response: { status: 409, data: { detail: "busy" } } })).toBeNull()
		expect(previewFromConflict({ response: { status: 502, data: { preview } } })).toBeNull()
		expect(previewFromConflict(new Error("network"))).toBeNull()
	})
})
