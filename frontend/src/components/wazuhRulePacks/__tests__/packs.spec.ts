import type { PackFile, PackStatus } from "@/types/wazuh-rule-packs"
import { describe, expect, it } from "vitest"
import { diffLines, fileContents, fileNote, FILTERS, PACK_STATES, plainLines, rulesText, visiblePacks } from "../packs"

function pack(id: string, state: PackStatus["state"], extra: Partial<PackStatus> = {}): PackStatus {
	return {
		id,
		title: id.toUpperCase(),
		summary: `${id} summary`,
		folder: id,
		ranges: ["100000-100999"],
		state,
		changed_in: 4,
		changed_since_previous: false,
		ignored: false,
		rule_count: 3,
		files: [],
		prerequisites: [],
		review_by: [],
		readme: null,
		warnings: [],
		...extra
	}
}

function file(extra: Partial<PackFile>): PackFile {
	return {
		name: "100-a.xml",
		dir: "etc/rules",
		state: "changed_here",
		reason: null,
		installed_as: null,
		leftovers: [],
		rule_count: 2,
		disabled_rules: [],
		...extra
	}
}

describe("the SOCFortress packs list", () => {
	const packs = [
		pack("zeta", "up_to_date"),
		pack("alpha", "not_installed"),
		pack("beta", "update_available", { ignored: true }),
		pack("gamma", "update_available"),
		pack("delta", "changed_here")
	]

	it("puts updates first, a dismissed one after them, then the rest by state", () => {
		expect(visiblePacks(packs, "all", "").map(p => p.id)).toEqual(["gamma", "beta", "delta", "alpha", "zeta"])
	})

	it("counts a dismissed update out of the updates", () => {
		expect(visiblePacks(packs, "updates", "").map(p => p.id)).toEqual(["gamma"])
	})

	it("searches the title, id and summary, every word", () => {
		expect(visiblePacks(packs, "all", "delta summary").map(p => p.id)).toEqual(["delta"])
		expect(visiblePacks(packs, "all", "delta nothing")).toEqual([])
	})

	it("names every state with a word and an icon", () => {
		for (const state of Object.values(PACK_STATES)) expect(state.label && state.icon).toBeTruthy()
	})

	it("says why a file reads as changed", () => {
		expect(fileNote(file({ reason: "rules_disabled", disabled_rules: [100620] }))).toBe(
			"Rules disabled in CoPilot: 100620"
		)
		expect(fileNote(file({ reason: "edited", installed_as: "200-b.xml" }))).toBe(
			"Edited on this manager: never replaced. On the manager as 200-b.xml"
		)
		expect(fileNote(file({ state: "current", leftovers: ["200-b.xml"] }))).toBe(
			"Earlier copy still loaded: 200-b.xml"
		)
		expect(fileNote(file({ state: "current" }))).toBeNull()
	})

	it("offers a filter for every list it can show, each with its count", () => {
		expect(FILTERS.map(f => f.value)).toEqual(["all", "updates", "changed_here", "not_installed", "up_to_date"])
		expect(FILTERS.find(f => f.value === "updates")?.count).toBe("update_available")
	})

	it("reads a diff line by line, the headers apart from the lines they name", () => {
		const diff = "--- manager/etc/rules/a.xml\n+++ release 742/etc/rules/a.xml\n@@ -1 +1 @@\n-old\n+new\n same"
		expect(diffLines(diff).map(l => l.kind)).toEqual(["header", "header", "hunk", "removed", "added", "same"])
		// After the first hunk, "--- " starts a removed line, not a header.
		expect(diffLines(`${diff}\n@@ -9 +9 @@\n--- a line starting with two dashes`).at(-1)?.kind).toBe("removed")
	})

	it("shows a new file's lines as they are, and nothing for an empty one", () => {
		expect(plainLines("<group>\n</group>\n")).toEqual([
			{ kind: "same", text: "<group>" },
			{ kind: "same", text: "</group>" }
		])
		expect(plainLines("")).toEqual([])
	})
})

describe("rule counts", () => {
	it("says rule for one and rules otherwise", () => {
		expect([0, 1, 2, 1191].map(rulesText)).toEqual(["0 rules", "1 rule", "2 rules", "1191 rules"])
	})

	it("calls a decoders file decoders, never 0 rules", () => {
		expect(fileContents(file({ dir: "etc/decoders", name: "b_decoders.xml", rule_count: 0 }))).toBe("Decoders")
		expect(fileContents(file({ rule_count: 1 }))).toBe("1 rule")
	})
})
