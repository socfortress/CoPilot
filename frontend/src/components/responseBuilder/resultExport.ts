// Copies and downloads of a block's result. Exports carry exactly the rows and columns on screen, every
// value raw (hidden characters included: only the screen shows markers). CSV cells that a spreadsheet
// would run as a formula are prefixed with "'"; the JSON export is the lossless one.
import type { TableModel, TableRow } from "./resultShape"
import { saveAs } from "file-saver"
import { compactValue } from "./blockView"
import { cellValue } from "./resultShape"

/** The header of the column that holds list items that are not records. */
export const ITEM_COLUMN = "(item)"

/** One CSV cell: quoted when it must be, formula-like strings defused with a leading "'". */
export function csvCell(v: unknown): string {
	if (v === undefined || v === null) return ""
	let s: string
	if (typeof v === "string") {
		s = /^[=+\-@\t\r]/.test(v) ? `'${v}` : v
	} else if (typeof v === "number" || typeof v === "boolean" || typeof v === "bigint") {
		s = String(v)
	} else {
		s = compactValue(v)
	}
	return /[",\r\n]/.test(s) || s !== s.trim() ? `"${s.replace(/"/g, "\"\"")}"` : s
}

/** A CSV document with CRLF line ends. */
export function toCsv(header: readonly unknown[], rows: readonly (readonly unknown[])[]): string {
	return [header, ...rows].map(r => r.map(csvCell).join(",")).join("\r\n")
}

/** The table on screen as CSV: these rows, these columns, plus the item column when the list has one. */
export function viewCsv(model: Pick<TableModel, "itemColumn">, rows: readonly TableRow[], cols: readonly string[]): string {
	const header: string[] = [...cols]
	if (model.itemColumn) header.push(ITEM_COLUMN)
	const body = rows.map(row => {
		const cells: unknown[] = cols.map(c => cellValue(row, c))
		if (model.itemColumn) cells.push(cellValue(row, null))
		return cells
	})
	return toCsv(header, body)
}

/** The table on screen as JSON: each record whole, or only its visible keys when columns are hidden. */
export function viewJson(model: Pick<TableModel, "columns">, rows: readonly TableRow[], cols: readonly string[]): string {
	const all = cols.length === model.columns.length
	const out = rows.map(row => {
		if (!row.rec) return row.raw
		if (all) return row.rec
		// No prototype: a "__proto__" column (JSON.parse makes it an own key) stays a plain key, not
		// a call to the prototype setter that would drop it from the export.
		const picked: Record<string, unknown> = Object.create(null)
		for (const c of cols) {
			if (Object.hasOwn(row.rec, c)) picked[c] = row.rec[c]
		}
		return picked
	})
	return JSON.stringify(out, null, 2)
}

const NAME_MAX = 80

/** A safe file name: ASCII letters, digits, ".", "_" and "-" only. */
export function exportFileName(label: string, part: string, ext: string): string {
	const clean = (s: string) =>
		String(s ?? "")
			.replace(/[^\w.-]+/g, "_")
			.replace(/^[._]+|[._]+$/g, "")
	const joined = [clean(label), clean(part)].filter(Boolean).join("_")
	const base = joined.substring(0, NAME_MAX) || "result" // rb-allow-slice: a file name, not display text
	return `${base}.${ext}`
}

/** Saves text as a file; a CSV gets a byte-order mark so spreadsheets read it as UTF-8. */
export function downloadText(text: string, name: string, mime: string): void {
	const body = mime.startsWith("text/csv") ? `\uFEFF${text}` : text
	saveAs(new Blob([body], { type: mime }), name)
}
