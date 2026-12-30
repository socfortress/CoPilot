import type { AxiosRequestConfig } from "axios"
import type {
	AlertContextResponse,
	ArtifactCatalogResponse,
	CopilotActionCatalogResponse,
	PickersResponse,
	PlaybookApprovalScope,
	PlaybookApprovalsResponse,
	PlaybookApproveOptions,
	PlaybookDetailResponse,
	PlaybookGraph,
	PlaybookLibraryResponse,
	PlaybookNodeTypesResponse,
	PlaybookRunContext,
	PlaybookRunHistoryResponse,
	PlaybookRunRequest,
	PlaybookRunResponse,
	PlaybookRunScope,
	PlaybookRunStatusResponse,
	PlaybookSaveRequest,
	PlaybookSettleOutcome,
	PlaybookSummaryPosted,
	PlaybookValidateResponse,
	ShuffleCatalogueResponse,
	ShuffleCredentialRecheckResponse,
	ShuffleDatastoreCategoriesResponse,
	ShuffleDatastoreKeysResponse,
	ShuffleEnvironmentsResponse,
	ShuffleFilesResponse,
	ShuffleLibraryActivateResponse,
	ShuffleLibraryPreviewResponse,
	ShuffleLibraryResponse,
	ShuffleNotificationsResponse,
	ShuffleStatusResponse,
	ShuffleUsecasesResponse,
	ShuffleWorkflowsResponse,
	TemplateExportResponse,
	TemplateRepoPointer,
	TemplateRepoTestResponse,
	TemplateSourcesResponse
} from "@/types/playbooks.d"
import { HttpClient } from "../http-client"

const BASE = "/playbooks"

/** The backend's drift fingerprint shape (the approve route's own pattern). */
const FINGERPRINT_RE = /^[0-9a-f]{16}$/

/**
 * A node-scoped route's path. A sub-playbook's inner node id carries a slash (`sp/q`, R10), so the id is
 * percent-encoded: the backend declares `{node_id:path}` and decodes it. An id that is only dots (`.` or `..`) is
 * refused: encodeURIComponent leaves dots alone, and the URL parser would remove that segment (even as `%2e%2e`),
 * sending the decision to another route.
 */
export function nodePath(runId: string, nodeId: string): string {
	if (/^\.{1,2}$/.test(nodeId) || /^\.{1,2}$/.test(runId)) throw new Error("This block's id can't be sent in a URL; it can't be decided here")
	return `${BASE}/runs/${encodeURIComponent(runId)}/nodes/${encodeURIComponent(nodeId)}`
}

/**
 * A run-scoped route's path, with the same dot-only guard as `nodePath`: a run id of `.` or `..` would be removed by the
 * URL parser and send the request to another route.
 */
export function runPath(runId: string): string {
	if (/^\.{1,2}$/.test(runId)) throw new Error("This run's id can't be sent in a URL")
	return `${BASE}/runs/${encodeURIComponent(runId)}`
}

/**
 * A Shuffle library app's route (SH8/SH9), with the same dot-only guard: an empty id, or a `.` or `..` the URL parser
 * would remove, is refused rather than sent to another route.
 */
export function libraryPath(libraryId: string, suffix: "" | "/activate" | "/deactivate"): string {
	if (!libraryId || /^\.{1,2}$/.test(libraryId)) throw new Error("This app's id can't be sent in a URL")
	return `${BASE}/shuffle/library/${encodeURIComponent(libraryId)}${suffix}`
}

/** The two settle outcomes the backend accepts (its request model forbids anything else). */
const SETTLE_OUTCOMES: readonly string[] = ["rerun", "skip"]

/**
 * The approve route's query (R15). `self_approve` always; `confirm_hostname` only when typed; and the drift
 * acknowledgement only as a pair: `acknowledge_drift=true` with the 16-hex `drift_fingerprint` the refusal
 * returned, else neither (an acknowledgement that names no diff is never sent).
 * RB-40: the typed hostname goes as given (the builder already stripped it the server's way, which keeps a BOM that
 * JS trim() would remove); trim() only decides whether anything was typed.
 */
export function approveParams(o: PlaybookApproveOptions): Record<string, string | boolean> {
	const params: Record<string, string | boolean> = { self_approve: !!o.selfApprove }
	const host = o.confirmHostname ?? ""
	if (host.trim()) params.confirm_hostname = host
	if (o.acknowledgeDrift === true && typeof o.driftFingerprint === "string" && FINGERPRINT_RE.test(o.driftFingerprint)) {
		params.acknowledge_drift = true
		params.drift_fingerprint = o.driftFingerprint
	}
	return params
}

/** RB-16: an admin's re-read of a cached Shuffle list (the server answers 403 `{success, message}` to anyone else). */
export interface RefreshOpts {
	refresh?: boolean
}

/** A Shuffle list's query: the customer, and `refresh=true` only when re-reading (never a `refresh: false`). */
export function shuffleParams(customerCode: string, opts: RefreshOpts = {}): { customer_code: string; refresh?: true } {
	return opts.refresh === true ? { customer_code: customerCode, refresh: true } : { customer_code: customerCode }
}

export default {
	/** The vetted library of node types, for the builder palette. */
	nodeTypes(config?: AxiosRequestConfig) {
		return HttpClient.get<PlaybookNodeTypesResponse>(`${BASE}/node-types`, config)
	},
	/** Launch a response-playbook graph as the signed-in analyst; returns a run id to poll. */
	run(payload: PlaybookRunRequest, dryRun = false) {
		return HttpClient.post<PlaybookRunResponse>(`${BASE}/run`, payload, { params: { dry_run: dryRun } })
	},
	/**
	 * Structurally validate a graph (read-only: no run, no audit row); D22 rings the blocks it names. CF-D1: the
	 * `context` is what a launch sends (customer, alert, entities), so the server can run its Shuffle checks too.
	 */
	validateGraph(graph: PlaybookGraph, context: PlaybookRunContext = {}) {
		return HttpClient.post<PlaybookValidateResponse>(`${BASE}/validate`, { ...context, graph })
	},
	/** A run's live status + per-node results. */
	runStatus(runId: string) {
		return HttpClient.get<PlaybookRunStatusResponse>(`${BASE}/runs/${runId}`)
	},
	/**
	 * Recent playbook runs (yours; an admin sees all) for the history view. `scope` (R13): `mine` (runs you
	 * launched) or `decidable` (runs with a change action you may decide); omitted = the default view. RB-18: `before` is
	 * the previous page's `next_cursor` (opaque, sent exactly as given, with the same scope) for the next, older page.
	 */
	runHistory(limit = 30, scope?: PlaybookRunScope, before?: string) {
		return HttpClient.get<PlaybookRunHistoryResponse>(`${BASE}/runs`, {
			params: { limit, ...(scope ? { scope } : {}), ...(before ? { before } : {}) }
		})
	},
	/**
	 * D38 / R22: the approvals queue: every change action awaiting approval the caller may decide (`decidable`), or on
	 * the runs the caller launched (`mine`). Decisions go through the node routes below, with all their refusals.
	 */
	listApprovals(scope: PlaybookApprovalScope, config?: AxiosRequestConfig) {
		return HttpClient.get<PlaybookApprovalsResponse>(`${BASE}/approvals`, { params: { scope }, ...config })
	},
	/**
	 * Post a collated summary of a run's results as a comment on the alert it was launched from. Once per run, for a
	 * final run only (CF-5): otherwise a 409 `PlaybookSummaryRefusal` (`summary_not_final` / `summary_already_posted`,
	 * the latter with `summary_posted`). The answer names who posted it and when.
	 */
	postSummary(runId: string) {
		return HttpClient.post<{
			success: boolean
			message: string
			alert_id: number
			lines: number
			redactions?: number
			truncated?: boolean
			summary_posted: PlaybookSummaryPosted
		}>(`${BASE}/runs/${runId}/post-summary`)
	},
	/**
	 * Approve a pending change action (admin/responder). R12: it answers at once with the node `running`; the
	 * action finishes in the background, so keep polling the run. `selfApprove` confirms approving a change you
	 * launched yourself; `confirmHostname` re-types the host of a critical asset; `acknowledgeDrift` +
	 * `driftFingerprint` approve knowingly past the target host's drift. An R15 guard refuses with
	 * {success, message, code, ...} (PlaybookApprovalRefusal) and, on a 429, a Retry-After header.
	 */
	approveNode(runId: string, nodeId: string, opts: PlaybookApproveOptions = {}) {
		return HttpClient.post<PlaybookRunStatusResponse>(`${nodePath(runId, nodeId)}/approve`, {}, { params: approveParams(opts) })
	},
	/**
	 * Deny a pending change action so it never runs. Returns the updated run (its downstream settles in the background).
	 * RB-10: an optional reason (at most `decision_reason_max` code points; the server refuses hidden characters with a
	 * 422 `message`) is sent as `{reason}` only when non-empty; without one no body is sent.
	 */
	denyNode(runId: string, nodeId: string, reason?: string | null) {
		const path = `${nodePath(runId, nodeId)}/deny`
		return typeof reason === "string" && reason !== ""
			? HttpClient.post<PlaybookRunStatusResponse>(path, { reason })
			: HttpClient.post<PlaybookRunStatusResponse>(path)
	},
	/** Answer a Prompt block with one of its options; the deferred downstream then runs. Returns the updated run. */
	respondNode(runId: string, nodeId: string, option: string) {
		return HttpClient.post<PlaybookRunStatusResponse>(`${nodePath(runId, nodeId)}/respond`, { option })
	},
	/**
	 * Withdraw a change action you launched that still awaits approval, so it never runs (R13, launcher only). RB-10: an
	 * optional reason is sent as `{reason}` only when non-empty, as for a deny.
	 */
	withdrawNode(runId: string, nodeId: string, reason?: string | null) {
		const path = `${nodePath(runId, nodeId)}/withdraw`
		return typeof reason === "string" && reason !== ""
			? HttpClient.post<PlaybookRunStatusResponse>(path, { reason })
			: HttpClient.post<PlaybookRunStatusResponse>(path)
	},
	/**
	 * Cancel a run (R17): later waves never start, pending, awaiting-approval and awaiting-prompt blocks are cancelled,
	 * and a write or change already running finishes as its approver. Returns the updated run; keep polling while its
	 * `in_flight` is above 0, whatever its status.
	 */
	cancelRun(runId: string) {
		return HttpClient.post<PlaybookRunStatusResponse>(`${runPath(runId)}/cancel`)
	},
	/**
	 * Resume an interrupted run (R18): interrupted reads and pending blocks run again, an interrupted change is put back
	 * for a fresh approval (never run by a resume), and a write that may have run waits for `settleNode`. Keep polling.
	 */
	resumeRun(runId: string) {
		return HttpClient.post<PlaybookRunStatusResponse>(`${runPath(runId)}/resume`)
	},
	/**
	 * Settle an interrupted block (R18): `rerun` runs it once more (a change is re-queued for a fresh approval instead)
	 * or `skip` leaves it not re-run. A for-each write can only be skipped. Settling a block of an interrupted run
	 * resumes the rest of it too; the answer's `message` says so. Never sent for any other outcome.
	 */
	settleNode(runId: string, nodeId: string, outcome: PlaybookSettleOutcome) {
		if (!SETTLE_OUTCOMES.includes(outcome)) throw new Error("A block can only be re-run or skipped")
		return HttpClient.post<PlaybookRunStatusResponse>(`${nodePath(runId, nodeId)}/settle`, { outcome })
	},
	/**
	 * SB-3: check a Shuffle block that may have run in Shuffle: one read of Shuffle's own record of the run the block
	 * recorded as it started. Nothing is ever re-run, approved or stopped. The answer is the updated run; its
	 * `shuffle_outcome` (`ok` | `failed` | `unchanged`) and `message` say what the record showed. Refusals are CoPilot's
	 * `{success, message}` (409 for a block that can't be checked now, 404 for a run the caller can't see); a shared
	 * Shuffle organization adds `code: "shuffle_org_shared"`. Sent only on a click, never by itself.
	 */
	checkShuffleOutcome(runId: string, nodeId: string) {
		return HttpClient.post<PlaybookRunStatusResponse>(`${nodePath(runId, nodeId)}/shuffle_outcome`)
	},
	/**
	 * Saved playbooks the caller can see, plus the built-in starter templates. With an alert id,
	 * playbooks relevant to that alert are flagged and floated to the top (and the templates' Shuffle readiness is the
	 * alert's customer's). SBD-7: without an alert, a customer code asks the templates' Shuffle readiness for that
	 * customer; the alert wins when both are given (the server resolves the alert's customer itself).
	 */
	library(alertId?: number | null, config?: AxiosRequestConfig, customerCode?: string | null) {
		const params = alertId ? { alert_id: alertId } : customerCode ? { customer_code: customerCode } : {}
		return HttpClient.get<PlaybookLibraryResponse>(`${BASE}/library`, { params, ...config })
	},
	/** One saved playbook or template, with its graph. */
	/** #1473: the playbook as a template file, everything of this deployment or a customer removed. */
	exportTemplate(payload: { name: string; description: string; tags: string[]; graph: unknown }) {
		return HttpClient.post<TemplateExportResponse>(`${BASE}/export`, payload)
	},
	/** #1473: the template repos and what each gave at its last read. */
	templateSources() {
		return HttpClient.get<TemplateSourcesResponse>(`${BASE}/template-sources`)
	},
	/** #1473 (admin): read every template repo again now. */
	refreshTemplateSources() {
		return HttpClient.post<TemplateSourcesResponse>(`${BASE}/template-sources/refresh`)
	},
	/** #1473 (admin): every customer's template repo, never its token. */
	templateRepos() {
		return HttpClient.get<{ success: boolean; message: string; repos: TemplateRepoPointer[] }>(`${BASE}/template-repos`)
	},
	/** #1473 (admin): try a repo before saving it. */
	testTemplateRepo(payload: { repo: string; branch: string; token?: string | null; customer_code?: string | null }) {
		return HttpClient.post<TemplateRepoTestResponse>(`${BASE}/template-repos/test`, payload)
	},
	/** #1473 (admin): set a customer's template repo; an empty token keeps the stored one. */
	setTemplateRepo(customerCode: string, payload: { repo: string; branch: string; token?: string | null; enabled: boolean }) {
		return HttpClient.put<{ success: boolean; message: string; repo: TemplateRepoPointer }>(
			`${BASE}/template-repos/${encodeURIComponent(customerCode)}`,
			payload
		)
	},
	/** #1473 (admin): remove a customer's template repo. */
	deleteTemplateRepo(customerCode: string) {
		return HttpClient.delete<{ success: boolean; message: string }>(`${BASE}/template-repos/${encodeURIComponent(customerCode)}`)
	},
	libraryItem(id: string) {
		return HttpClient.get<PlaybookDetailResponse>(`${BASE}/library/${encodeURIComponent(id)}`)
	},
	/** Save the current graph as a reusable playbook. */
	saveLibrary(payload: PlaybookSaveRequest) {
		return HttpClient.post<PlaybookDetailResponse>(`${BASE}/library`, payload)
	},
	/** Update a saved (non-template) playbook in place; the backend's ownership checks remain the authority. */
	updateLibrary(id: string, payload: PlaybookSaveRequest) {
		return HttpClient.put<PlaybookDetailResponse>(`${BASE}/library/${encodeURIComponent(id)}`, payload)
	},
	/** Delete a saved playbook. While others use it as a sub-playbook the answer is R20's 409 in_use (PlaybookInUseBody). */
	deleteLibrary(id: string) {
		return HttpClient.delete<{ success: boolean; message: string }>(`${BASE}/library/${encodeURIComponent(id)}`)
	},
	/** An alert's entities (with provenance) and hosts, to pre-fill the builder. */
	alertContext(alertId: number) {
		return HttpClient.get<AlertContextResponse>(`${BASE}/alert-context/${alertId}`)
	},
	/** Read-only Velociraptor artifacts an analyst may collect, for the collect node. */
	velociraptorArtifacts(params?: { os?: string; search?: string }, config?: AxiosRequestConfig) {
		return HttpClient.get<ArtifactCatalogResponse>(`${BASE}/velociraptor/artifacts`, { params, ...config })
	},
	/**
	 * The SOCFortress CoPilot Actions an analyst may run on a host, for the copilot_action node. RB-16: `refresh: true`
	 * re-reads the inventory now instead of the cached copy: admin only (by the database role); anyone else gets a 403
	 * `{success, message}`. Send it only when re-reading.
	 */
	copilotActions(params?: { technology?: string; search?: string; refresh?: boolean }, config?: AxiosRequestConfig) {
		return HttpClient.get<CopilotActionCatalogResponse>(`${BASE}/copilot-actions`, { params, ...config })
	},
	/**
	 * Pick lists for the builder's typed inputs, for one customer: its event sources, the SOC users who can
	 * see it and the tags on its alerts the caller can see. A malformed code is a 400 `{success, message}`.
	 */
	pickers(customerCode: string, config?: AxiosRequestConfig) {
		return HttpClient.get<PickersResponse>(`${BASE}/pickers`, { params: { customer_code: customerCode }, ...config })
	},
	/** Whether this customer's Shuffle org can be used from a playbook (SH1), and the reason when it can't. */
	shuffleStatus(customerCode: string, config?: AxiosRequestConfig) {
		return HttpClient.get<ShuffleStatusResponse>(`${BASE}/shuffle/status`, { params: { customer_code: customerCode }, ...config })
	},
	/**
	 * The apps installed in the customer's Shuffle org, with each action's input schema, risk and hints (SH1). RB-16:
	 * `opts.refresh` re-reads them from Shuffle now (admin only; a 403 `{success, message}` otherwise).
	 */
	shuffleCatalogue(customerCode: string, config?: AxiosRequestConfig, opts: RefreshOpts = {}) {
		return HttpClient.get<ShuffleCatalogueResponse>(`${BASE}/shuffle/catalogue`, { params: shuffleParams(customerCode, opts), ...config })
	},
	/**
	 * SB-8: re-reads this customer's Shuffle credentials now (admins and analysts), at most once per 30 s per Shuffle
	 * organization: inside that window the first answer is served again (`cached`). A 409 `shuffle_org_shared` (SB-1)
	 * or a 503 `shuffle_rate_limited` (`retry_after_seconds`, Retry-After) is a refusal; read its `message` first,
	 * then `detail`. The code goes in the query string, encoded by axios as every other Shuffle call's.
	 */
	recheckShuffleCredentials(customerCode: string, config?: AxiosRequestConfig) {
		return HttpClient.post<ShuffleCredentialRecheckResponse>(`${BASE}/shuffle/credentials/recheck`, {}, { params: { customer_code: customerCode }, ...config })
	},
	/** The customer's existing Shuffle workflows, each with its risk (SH1). RB-16: `opts.refresh` as shuffleCatalogue. */
	shuffleWorkflows(customerCode: string, config?: AxiosRequestConfig, opts: RefreshOpts = {}) {
		return HttpClient.get<ShuffleWorkflowsResponse>(`${BASE}/shuffle/workflows`, { params: shuffleParams(customerCode, opts), ...config })
	},
	/**
	 * The customer's Shuffle runners (environments): name, cloud or on-prem, online or not, the default (SH3). RB-16:
	 * `opts.refresh` as shuffleCatalogue.
	 */
	shuffleEnvironments(customerCode: string, config?: AxiosRequestConfig, opts: RefreshOpts = {}) {
		return HttpClient.get<ShuffleEnvironmentsResponse>(`${BASE}/shuffle/environments`, { params: shuffleParams(customerCode, opts), ...config })
	},
	/**
	 * SH8: one page of Shuffle's whole public app library for this customer, each app marked installed or not.
	 * An empty `q` lists the popular apps first; the first page is asked without a page number.
	 */
	shuffleLibrary(
		customerCode: string,
		opts: { q?: string; page?: number | null; category?: string | null; label?: string | null } = {},
		config?: AxiosRequestConfig
	) {
		return HttpClient.get<ShuffleLibraryResponse>(`${BASE}/shuffle/library`, {
			params: {
				customer_code: customerCode,
				q: opts.q || undefined,
				page: opts.page ?? undefined,
				// SH9: a filter is sent only when set
				...(opts.category ? { category: opts.category } : {}),
				...(opts.label ? { label: opts.label } : {})
			},
			...config
		})
	},
	/** SH9: one library app's actions and their inputs' names, read through the customer's Shuffle. */
	shuffleLibraryPreview(libraryId: string, customerCode: string, config?: AxiosRequestConfig) {
		return HttpClient.get<ShuffleLibraryPreviewResponse>(libraryPath(libraryId, ""), { params: { customer_code: customerCode }, ...config })
	},
	/** SH8: adds a library app to the customer's Shuffle org (admin only; the server decides and audits). */
	shuffleLibraryActivate(libraryId: string, customerCode: string, config?: AxiosRequestConfig) {
		return HttpClient.post<ShuffleLibraryActivateResponse>(libraryPath(libraryId, "/activate"), {}, { params: { customer_code: customerCode }, ...config })
	},
	/**
	 * SH9: removes an app from the customer's Shuffle org (admin only, audited). A 409 `in_use` names the saved
	 * playbooks that use it; `force` removes it anyway.
	 */
	shuffleLibraryDeactivate(libraryId: string, customerCode: string, opts: { force?: boolean } = {}, config?: AxiosRequestConfig) {
		return HttpClient.post<ShuffleLibraryActivateResponse>(
			libraryPath(libraryId, "/deactivate"),
			{},
			{ params: { customer_code: customerCode, ...(opts.force ? { force: true } : {}) }, ...config }
		)
	},
	/**
	 * SB-17: the datastore categories of this customer's Shuffle org, read only, each with how many of the newest keys
	 * hold it (null: none seen). A refusal is `{success: false, message, code}`; read `message` first.
	 */
	shuffleDatastoreCategories(customerCode: string, config?: AxiosRequestConfig) {
		return HttpClient.get<ShuffleDatastoreCategoriesResponse>(`${BASE}/shuffle/datastore/categories`, { params: { customer_code: customerCode }, ...config })
	},
	/**
	 * SB-17: one page of a datastore category's keys (newest first), read only. `cursor` is the previous page's opaque
	 * `next_cursor`, sent as given (never read); a cursor or limit is sent only when set. Every value goes in the query
	 * string, encoded by axios.
	 */
	shuffleDatastoreKeys(
		customerCode: string,
		category: string,
		opts: { cursor?: string | null; limit?: number | null } = {},
		config?: AxiosRequestConfig
	) {
		return HttpClient.get<ShuffleDatastoreKeysResponse>(`${BASE}/shuffle/datastore/keys`, {
			params: {
				customer_code: customerCode,
				category,
				...(opts.cursor ? { cursor: opts.cursor } : {}),
				...(opts.limit ? { limit: opts.limit } : {})
			},
			...config
		})
	},
	/**
	 * SB-28: the newest notifications of this customer's Shuffle org (failed runs, app errors), read only: never marked
	 * read or cleared. `limit` (1 to 50) is sent only when set. A refusal is `{success: false, message, code}` (a 503
	 * also `retry_after_seconds`); read `message` first.
	 */
	shuffleNotifications(customerCode: string, limit?: number | null, config?: AxiosRequestConfig) {
		return HttpClient.get<ShuffleNotificationsResponse>(`${BASE}/shuffle/notifications`, {
			params: { customer_code: customerCode, ...(limit ? { limit } : {}) },
			...config
		})
	},
	/**
	 * SB-26: the files of this customer's Shuffle org (reports and exports its workflows saved), read only: never an
	 * upload, edit, delete or share, never a file's content. Newest first; `namespace` is sent exactly as the listing's
	 * `namespaces` names it (never trimmed or changed), `limit` (1 to 50) only when set. A refusal is
	 * `{success: false, message, code}` (a 503 also `retry_after_seconds`); read `message` first.
	 */
	listShuffleFiles(customerCode: string, opts: { namespace?: string | null; limit?: number | null } = {}, config?: AxiosRequestConfig) {
		return HttpClient.get<ShuffleFilesResponse>(`${BASE}/shuffle/files`, {
			params: {
				customer_code: customerCode,
				...(opts.namespace ? { namespace: opts.namespace } : {}),
				...(opts.limit ? { limit: opts.limit } : {})
			},
			...config
		})
	},
	/**
	 * SB-27: Shuffle's use-cases offered as starter templates for this customer (read only; cached 5 minutes per
	 * organization by the server). A template's id (`shuffle-usecase:<recipe>`) is never a /library id: its graph comes
	 * inline. A refusal is `{success: false, message, code}` (a 503 also `retry_after_seconds`); read `message` first.
	 */
	shuffleUsecases(customerCode: string, config?: AxiosRequestConfig) {
		return HttpClient.get<ShuffleUsecasesResponse>(`${BASE}/shuffle/usecases`, { params: { customer_code: customerCode }, ...config })
	}
}
