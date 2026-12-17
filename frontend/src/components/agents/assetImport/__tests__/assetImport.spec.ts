/**
 * An imported asset list's review in words (#1430).
 */
import type { AssetImportFieldReview, AssetImportReview } from "@/types/agents"
import { describe, expect, it } from "vitest"
import {
	attachmentName,
	fieldRow,
	fileProblem,
	importReviewRows,
	MAX_FILE_BYTES,
	summaryText,
	templateName,
	unlistedProblems
} from "../assetImport"

function field(changes: Partial<AssetImportFieldReview> = {}): AssetImportFieldReview {
	return {
		field: "criticality",
		filled: 0,
		replaced: 0,
		unchanged: 0,
		kept: 0,
		from_rule: 0,
		values: [],
		replaced_values: [],
		...changes
	}
}

describe("asset list import (#1430)", () => {
	it("names the template as the backend does", () => {
		expect(templateName("ACME")).toBe("asset-list-ACME.csv")
		expect(templateName("a b/c")).toBe("asset-list-a_b_c.csv")
		expect(attachmentName('attachment; filename="asset-list-ACME.csv"', "x.csv")).toBe("asset-list-ACME.csv")
		// A name that would climb out of the downloads folder isn't taken.
		expect(attachmentName('attachment; filename="../evil.csv"', "x.csv")).toBe("x.csv")
		expect(attachmentName(undefined, "x.csv")).toBe("x.csv")
	})

	it("refuses an empty file and one over 5 MB before sending it", () => {
		expect(fileProblem(null)).toBeNull()
		expect(fileProblem({ name: "a.csv", size: 10 })).toBeNull()
		expect(fileProblem({ name: "a.csv", size: 0 })).toBe("The file is empty")
		expect(fileProblem({ name: "a.csv", size: MAX_FILE_BYTES + 1 })).toBe("The file is larger than 5 MB: split it")
	})

	it("says what each column does, and leaves out one no row fills", () => {
		const row = fieldRow(
			field({
				filled: 10,
				replaced: 3,
				unchanged: 40,
				from_rule: 1,
				values: [
					{ value: "High", agents: 12 },
					{ value: "Critical", agents: 1 }
				],
				replaced_values: [{ value: "Low", agents: 2 }]
			})
		)
		expect(row).toEqual({
			key: "criticality",
			label: "Criticality",
			value: "12 High, 1 Critical, 1 other",
			lines: [
				"Set on 10",
				"Replaced on 3: 2 Low, 1 other",
				"Set by hand on 1, where a rule gave another level",
				"Already on 40"
			]
		})
		expect(fieldRow(field({ field: "owner", unchanged: 3 }))?.value).toBe("No change")
		expect(fieldRow(field({ field: "owner", kept: 2 }))?.lines).toEqual(["Kept on 2"])
		expect(fieldRow(field({ field: "business_unit" }))).toBeNull()
	})

	it("lists the services and tags added, the rest counted, then what the rules do", () => {
		const rows = importReviewRows({
			fields: [field({ field: "role" })],
			items: [{ field: "tags", action: "add", value: "PCI", changed: 2, unchanged: 1 }],
			items_total: 51,
			rules: [{ criticality: "High", rule: "Web servers", agents: 2 }]
		})
		expect(rows.map(row => [row.label, row.value, row.lines])).toEqual([
			["Add tag", "PCI", ["Added to 2", "Already on 1"]],
			["And", "50 more services and tags", []],
			["Right after that", "Criticality rules", ["2 agents get High from “Web servers”"]]
		])
	})

	it("sums up the rows", () => {
		const review = { rows: 9, empty_rows: 1, agents: 5, changing: 3, problems_total: 3 }
		expect(summaryText(review)).toBe("3 of 5 agents will change. 1 row sets nothing. 3 rows are left out.")
		expect(summaryText({ ...review, changing: 0, empty_rows: 0, problems_total: 1 })).toBe(
			"The list names 5 agents, and none would change. 1 row is left out."
		)
		expect(summaryText({ rows: 2, empty_rows: 2, agents: 0, changing: 0, problems_total: 0 })).toBe(
			"The list names no agent this can change. 2 rows set nothing."
		)
		const problems = { problems: [], problems_total: 2 } as Pick<AssetImportReview, "problems" | "problems_total">
		expect(unlistedProblems(problems)).toBe(2)
	})
})
