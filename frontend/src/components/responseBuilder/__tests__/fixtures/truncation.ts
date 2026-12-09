/**
 * D21: block results that carry R46's `truncated` note (a list cut by the block), and the comment
 * write-backs' boolean `truncated` (the comment was cut, not a list), as the backend outputs them.
 */

export function recs(n: number): { row: number; host: string }[] {
	return Array.from({ length: n }, (_, i) => ({ row: i, host: `h${i}` }))
}

/** velociraptor_command: 100 rows kept of 412. */
export function velociraptorCommandResult() {
	return {
		data: {
			hostname: "web-01",
			shell: "Windows.System.PowerShell",
			flow_id: "F.ABC",
			results: Array.from({ length: 100 }, (_, i) => ({ Stdout: `line ${i}`, Stderr: "", ReturnCode: 0 })),
			truncated: { field: "results", kept: 100, total: 412 }
		}
	}
}

/** alert_comment: the comment text was cut, not a list. */
export function alertCommentResult() {
	return { data: { alert_id: 7, comment: "hello", redactions: 0, escaped: false, truncated: true } }
}

/** A for-each over `total` items, cut to `cap`. */
export function forEachResult(total = 250, cap = 200) {
	return {
		data: {
			count: cap,
			ok: cap,
			failed: 0,
			items: recs(cap),
			results: Array.from({ length: cap }, () => ({ status: "ok", summary: "s", error: null })),
			truncated: { field: "items", kept: cap, total }
		}
	}
}

/** filter over a list of IP addresses: scalars, so there is no table to show it in. */
export function scalarFilterResult() {
	return {
		data: {
			items: Array.from({ length: 200 }, (_, i) => `10.0.${Math.floor(i / 250)}.${i % 250}`),
			count: 300,
			truncated: { field: "items", kept: 200, total: 300 }
		}
	}
}

/** filter over records, cut to 3 of 5: its `count` would also trigger D06's inference. */
export function filterRecordsCut() {
	return { data: { items: recs(3), count: 5, truncated: { field: "items", kept: 3, total: 5 } } }
}
