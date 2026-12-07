import type { TalonAction } from "@/types/talonActions"

export const APPROVAL_ID = "3f1c9a2e-5b7d-4e8f-9a01-2c3d4e5f6a7b"
export const THREAD_ID = "0b6f0c55-7a39-4e57-9d6e-3f1a2b3c4d5e"

/** CoPilot's naive UTC `DATETIME`, `hours` from now. */
export function naiveUtc(hours: number): string {
	return new Date(Date.now() + hours * 3600_000).toISOString().slice(0, 19)
}

/** A proposal as `GET /api/talon/actions/{id}` answers it (`ActionOut`). */
export function talonAction(extra: Partial<TalonAction> = {}): TalonAction {
	return {
		id: APPROVAL_ID,
		thread_id: THREAD_ID,
		customer_code: "ACME",
		requester_user_id: "7",
		requester_username: "ana",
		action: "set_alert_status",
		side_effect: "external-action",
		executes_through: "PUT /api/incidents/db_operations/alert/status",
		target: { alert_id: 840 },
		args: { alert_id: 840, status: "CLOSED" },
		reason: "a known scanner",
		links: false,
		provenance: { untrusted_seen: false, injection_detected: false, web_used: false },
		talon_status: "pending",
		state: "pending",
		state_reason: null,
		expired: false,
		expires_at: naiveUtc(4),
		expires_in_seconds: 4 * 3600,
		result_due_by: null,
		created_at: naiveUtc(0),
		decision: null,
		approver_user_id: null,
		approver_username: null,
		decided_at: null,
		execution_result: null,
		executed_at: null,
		outcome_reported: false,
		can_decide: true,
		is_requester: true,
		...extra
	}
}

/** A quarantine proposal, bound to its host's Velociraptor client. */
export function quarantineAction(extra: Partial<TalonAction> = {}): TalonAction {
	return talonAction({
		action: "quarantine_host",
		side_effect: "endpoint-action",
		executes_through: "POST /api/artifacts/quarantine",
		target: { customer_code: "ACME", agent_id: "001", velociraptor_id: "C.1234567890abcdef", hostname: "WIN-DC01" },
		args: {
			hostname: "WIN-DC01",
			velociraptor_id: "C.1234567890abcdef",
			action: "quarantine",
			artifact_name: "Windows.Remediation.Quarantine"
		},
		...extra
	})
}

const HOST_TARGET = {
	customer_code: "ACME",
	agent_id: "001",
	velociraptor_id: "C.1234567890abcdef",
	hostname: "WIN-DC01",
	os: "windows"
}

/** A catalogue collection (talon-analyst EA-3's record): CoPilot's `{env: [{key, value}]}` parameters. */
export function collectAction(extra: Partial<TalonAction> = {}): TalonAction {
	return talonAction({
		action: "collect_artifact",
		side_effect: "endpoint-action",
		executes_through: "POST /api/artifacts/collect",
		target: { ...HOST_TARGET },
		args: {
			hostname: "WIN-DC01",
			velociraptor_id: "C.1234567890abcdef",
			artifact_name: "Windows.System.Pslist",
			parameters: {
				env: [
					{ key: "ProcessRegex", value: "powershell" },
					{ key: "CalculateHashes", value: "N" }
				]
			}
		},
		provenance: { untrusted_seen: false, injection_detected: false, web_used: false, endpoint_output_used: false },
		...extra
	})
}

export const JOB_ID = "copilot-inv-840-1764496800000"

/**
 * An automatic investigation's card (talon-analyst AP-5, D106) as CoPilot mirrors it: a level-2
 * collection bound to the job (no thread), requested by `talon-investigation`, with CoPilot's
 * alert, level and the investigation model, and the run's provenance.
 */
export function investigationCard(extra: Partial<TalonAction> = {}): TalonAction {
	return collectAction({
		thread_id: null,
		job_id: JOB_ID,
		alert_id: 840,
		level: 2,
		model: "claude-sonnet-5-5",
		requester_user_id: "talon-investigation",
		requester_username: null,
		is_requester: false,
		args: {
			hostname: "WIN-DC01",
			velociraptor_id: "C.1234567890abcdef",
			artifact_name: "Windows.System.DNSCache",
			parameters: { env: [] }
		},
		reason: "The alert names a lookup of a rare domain; the DNS cache shows whether the host resolved it.",
		provenance: {
			untrusted_seen: false,
			injection_detected: false,
			review_signal: false,
			unscanned_chars: 0,
			injection_detections: 0,
			catalogue_note: "The host's DNS resolver cache.",
			source: "investigation",
			alert_id: 840,
			level: 2,
			endpoint_collection_id: "ec-1",
			downgraded_from: null,
			downgrade: null,
			model: "claude-sonnet-5-5"
		},
		expires_at: naiveUtc(24),
		expires_in_seconds: 24 * 3600,
		deny_reason: null,
		...extra
	})
}

export const FILE_PATH = "C:\\Users\\bob\\Downloads\\invoice.exe"
export const FILE_SHA256 = "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08"

/**
 * A single file's card (talon-analyst AP-6b, D107): an investigation's card whose arguments are the
 * host, its client and one path, with what named the path.
 */
export function fileCard(extra: Partial<TalonAction> = {}, path: string = FILE_PATH): TalonAction {
	return investigationCard({
		action: "collect_endpoint_file",
		executes_through: "CoPilot's single-file collection",
		args: { hostname: "WIN-DC01", velociraptor_id: "C.1234567890abcdef", file_path: path },
		reason: "The program the alert says ran.",
		provenance: {
			...investigationCard().provenance,
			catalogue_note: undefined,
			file_source: "data_win_eventdata_image"
		},
		file: null,
		...extra
	})
}

/** The card once approved: its run only started the collection; `file` is where it is. */
export function startedFileCard(file: TalonAction["file"], extra: Partial<TalonAction> = {}): TalonAction {
	return fileCard({
		state: "executed",
		talon_status: "executed",
		decision: "approve",
		approver_username: "rita",
		can_decide: false,
		execution_result: { success: true, message: "Collection started", flow_id: "F.FILE1" },
		outcome_reported: true,
		file,
		...extra
	})
}

/** A command run as the shell's artifact (talon-analyst EA-3's record), verbatim. */
export function commandAction(command: string, extra: Partial<TalonAction> = {}): TalonAction {
	return talonAction({
		action: "endpoint_command",
		side_effect: "endpoint-action",
		executes_through: "POST /api/artifacts/command",
		target: { ...HOST_TARGET },
		args: {
			hostname: "WIN-DC01",
			velociraptor_id: "C.1234567890abcdef",
			artifact_name: "Windows.System.PowerShell",
			command
		},
		provenance: {
			untrusted_seen: false,
			injection_detected: false,
			web_used: false,
			endpoint_output_used: false,
			copied_from_output: false,
			risk_labels: [],
			shape: "read-only"
		},
		...extra
	})
}

export function axiosError(status: number, data: unknown) {
	return Object.assign(new Error("Request failed"), { isAxiosError: true, response: { status, data } })
}

export function response(action: TalonAction, success = true, message = "Action retrieved") {
	return { data: { success, message, action } }
}

/** CoPilot's list answer (`GET /api/talon/actions?scope=…`). */
export function listOf(actions: TalonAction[]) {
	return { data: { success: true, message: `${actions.length} action(s)`, actions } }
}
