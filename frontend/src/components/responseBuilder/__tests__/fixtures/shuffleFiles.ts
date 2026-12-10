/**
 * SB-26: "Read a Shuffle file" as backend /node-types sends it (domain/nodes.py: app shuffle, read, untrusted output,
 * no egress, carbon:download, one `file_id` entity input with the server's help), an answer of GET
 * /playbooks/shuffle/files (routes/playbooks.py, schema ShuffleFilesResponse) and the block's result data in each of its
 * shapes (services/shuffle_files.py). Mocked data only.
 */
import type { PlaybookNodeType, ShuffleFile, ShuffleFilesResponse } from "@/types/playbooks.d"

export const FILE_ID_HELP =
	"One of this customer's Shuffle files, chosen while building the playbook (pick it from the files list or type its id), or the output of a Shuffle block that runs earlier in this playbook. Other fetched data, such as a VirusTotal or event search result, can't choose it."

export const FILE_A = "file_0b5e2f8e-3c1d-4a4e-9f2b-6d7c8e9f0a1b"
export const FILE_B = "file_1c6f3a9f-4d2e-4b5f-8a3c-7e8d9f0a1b2c"
export const FILE_DELETED = "file_2d7a4b0a-5e3f-4c6a-9b4d-8f9e0a1b2c3d"
export const SHA_A = "a".repeat(64)
export const ORDER_NOTE = "Newest first, as CoPilot sorted what Shuffle listed; Shuffle lists every file of the organization at once"

export function fileReadDef(): PlaybookNodeType {
	return {
		type: "shuffle_file_read",
		label: "Read a Shuffle file",
		category: "enrichment",
		description:
			"Read one of this customer's Shuffle files (a report or an export a Shuffle workflow saved), chosen while building the playbook or given by a Shuffle block that runs earlier: its details, and its content when it is text, at most 256 KB with secrets removed.",
		icon: "carbon:download",
		inputs: [{ name: "file_id", label: "Shuffle file", kind: "entity", required: true, placeholder: "file_", help: FILE_ID_HELP }],
		required_scopes: ["admin", "analyst"],
		output_kind: "generic",
		risk: "read",
		output_fields: ["found", "file_id", "filename", "namespace", "size", "content", "sha256", "sha256_matches"],
		app: "shuffle",
		taint: "untrusted",
		egress: null,
		egress_to: [],
		available: true
	}
}

export function fileRow(over: Partial<ShuffleFile> = {}): ShuffleFile {
	return {
		id: FILE_A,
		filename: "weekly-report.csv",
		namespace: "reports",
		status: "active",
		content_type: "text/csv",
		size: 1234,
		created_at: "2026-11-30T10:00:00+00:00",
		updated_at: "2026-11-30T11:00:00+00:00",
		workflow_id: "wf-1",
		workflow_name: "Weekly export",
		description: "",
		tags: [],
		shuffle_md5: null,
		shuffle_sha256: SHA_A,
		readable: true,
		truncated: false,
		...over
	}
}

export function filesAnswer(over: Partial<ShuffleFilesResponse> = {}): { data: ShuffleFilesResponse } {
	return {
		data: {
			success: true,
			message: "2 Shuffle file(s)",
			files: [
				fileRow(),
				fileRow({
					id: FILE_B,
					filename: "rapport-été.json",
					namespace: "Rapports-été",
					content_type: "application/json",
					size: 200,
					workflow_name: null,
					workflow_id: "wf-9",
					status: "uploading",
					readable: false,
					shuffle_sha256: null
				})
			],
			count: 2,
			limit: 20,
			namespace: null,
			namespaces: ["Rapports-été", "reports"],
			listed: 2,
			more: false,
			dropped: 0,
			inactive: 0,
			note: ORDER_NOTE,
			checked_at: "2026-11-30T12:00:00+00:00",
			...over
		}
	}
}

/** The fields every result carries (services/shuffle_files.py _base / _shown). */
function shown(): Record<string, unknown> {
	return {
		found: true,
		file_id: FILE_A,
		filename: "weekly-report.csv",
		namespace: "reports",
		status: "active",
		size: 21,
		content_type: "text/csv",
		created_at: "2026-11-30T10:00:00+00:00",
		updated_at: "2026-11-30T11:00:00+00:00",
		workflow_id: "wf-1",
		workflow_name: "Weekly export",
		execution_id: null,
		description: "",
		tags: [],
		shuffle_md5: null,
		shuffle_sha256: SHA_A,
		is_text: null,
		content: null,
		content_truncated: false,
		bytes_read: 0,
		sha256: null,
		hash_complete: false,
		sha256_matches: null,
		run_note: "Shuffle does not record which run made a file, only its workflow"
	}
}

export function textResult(over: Record<string, unknown> = {}): Record<string, unknown> {
	return {
		...shown(),
		is_text: true,
		content: "host,score\nwin-01,7\n",
		content_encoding: "utf-8",
		content_lossy: false,
		bytes_read: 21,
		sha256: SHA_A,
		hash_complete: true,
		sha256_matches: true,
		...over
	}
}

export function binaryResult(over: Record<string, unknown> = {}): Record<string, unknown> {
	return {
		...shown(),
		filename: "dump.bin",
		content_type: "application/octet-stream",
		size: 4096,
		is_text: false,
		content: null,
		bytes_read: 4096,
		sha256: "b".repeat(64),
		hash_complete: true,
		sha256_matches: false,
		content_unavailable_reason:
			"Not readable as text (it is not UTF-8 or UTF-16 text, or it holds NUL bytes): its content is never shown, only its size and SHA-256",
		...over
	}
}

export function notFoundResult(): Record<string, unknown> {
	return {
		found: false,
		file_id: FILE_A,
		filename: null,
		namespace: null,
		status: null,
		size: null,
		content_type: null,
		created_at: null,
		updated_at: null,
		workflow_id: null,
		workflow_name: null,
		execution_id: null,
		description: null,
		tags: [],
		shuffle_md5: null,
		shuffle_sha256: null,
		is_text: null,
		content: null,
		content_truncated: false,
		bytes_read: 0,
		sha256: null,
		hash_complete: false,
		sha256_matches: null
	}
}

export function notActiveResult(): Record<string, unknown> {
	return {
		...shown(),
		status: "deleted",
		content_unavailable_reason: "This Shuffle file is not active (deleted or not yet uploaded), so its content was not read"
	}
}

export function refusal(status: number, data: Record<string, unknown>, headers: Record<string, string> = {}): Error {
	return Object.assign(new Error(`Request failed with status code ${status}`), { response: { status, data, headers } })
}
