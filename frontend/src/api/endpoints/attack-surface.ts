import type {
	AgentsUpdate,
	AssetListResponse,
	AssetQuery,
	AssetResponse,
	AttackSurfaceExclusion,
	AttackSurfaceGlobalResponse,
	AttackSurfaceRunnerResponse,
	AttackSurfaceSeed,
	AttackSurfaceSettingsResponse,
	AttackSurfaceSettingsUpdate,
	EventListResponse,
	EventQuery,
	ExclusionCreate,
	ExclusionListResponse,
	FindingListResponse,
	FindingQuery,
	FixListResponse,
	FixQuery,
	OverviewResponse,
	RunListResponse,
	RunQuery,
	ScanResponse,
	SeedImportItem,
	SeedImportResult,
	SeedKind,
	SeedListResponse,
	ServiceListResponse,
	ServiceQuery,
	ServiceResponse,
	StartableProfile,
	SuggestionListResponse,
	TriageUpdate
} from "@/types/attack-surface"
import type { FlaskBaseResponse } from "@/types/flask"
import { HttpClient } from "../http-client"

// External attack surface (#1468). A copilot-easm failure comes back as a fixed text, never 401/403, so it
// shows as an ordinary error and never ends the session. Every list takes `customer_codes` (none: every
// customer the caller sees) and refuses a parameter it doesn't know: send only what is set.
const BASE = "/attack_surface"
const own = (customerCode: string) => `${BASE}/${encodeURIComponent(customerCode)}`

// Repeated keys (severity=high&severity=low), which is what FastAPI reads as a list.
const repeated = { paramsSerializer: { indexes: null } }

/** The query without what isn't set: the backend refuses nothing it knows, but an empty list or text is noise. */
function params<T extends object>(query: T): Partial<T> {
	return Object.fromEntries(
		Object.entries(query).filter(([, value]) => value !== undefined && value !== null && value !== "" && !(Array.isArray(value) && !value.length))
	) as Partial<T>
}

export default {
	// --- the deployment and its runner -------------------------------------------------------------------
	getRunner(signal?: AbortSignal) {
		return HttpClient.get<AttackSurfaceRunnerResponse>(`${BASE}/runner`, { signal })
	},
	getGlobal(signal?: AbortSignal) {
		return HttpClient.get<AttackSurfaceGlobalResponse>(`${BASE}/global`, { signal })
	},
	/** Admin only. */
	setGlobal(scanningEnabled: boolean) {
		return HttpClient.put<AttackSurfaceGlobalResponse>(`${BASE}/global`, { scanning_enabled: scanningEnabled })
	},

	// --- every customer the caller may see ---------------------------------------------------------------
	getOverview(customerCodes: string[] = [], signal?: AbortSignal) {
		return HttpClient.get<OverviewResponse>(`${BASE}/overview`, {
			params: params({ customer_codes: customerCodes }),
			signal,
			...repeated
		})
	},
	getRuns(query: RunQuery, signal?: AbortSignal) {
		return HttpClient.get<RunListResponse>(`${BASE}/scans`, { params: params(query), signal, ...repeated })
	},
	getAssets(query: AssetQuery, signal?: AbortSignal) {
		return HttpClient.get<AssetListResponse>(`${BASE}/assets`, { params: params(query), signal, ...repeated })
	},
	getServices(query: ServiceQuery, signal?: AbortSignal) {
		return HttpClient.get<ServiceListResponse>(`${BASE}/services`, { params: params(query), signal, ...repeated })
	},
	getFindings(query: FindingQuery, signal?: AbortSignal) {
		return HttpClient.get<FindingListResponse>(`${BASE}/findings`, { params: params(query), signal, ...repeated })
	},
	/** What to fix, the most urgent first. */
	getFixes(query: FixQuery, signal?: AbortSignal) {
		return HttpClient.get<FixListResponse>(`${BASE}/fixes`, { params: params(query), signal, ...repeated })
	},
	getEvents(query: EventQuery, signal?: AbortSignal) {
		return HttpClient.get<EventListResponse>(`${BASE}/events`, { params: params(query), signal, ...repeated })
	},

	// --- a customer's scans -----------------------------------------------------------------------------
	/** Admin only. A customer's first scan is a small sample. */
	startScan(customerCode: string, profile: StartableProfile) {
		return HttpClient.post<ScanResponse>(`${own(customerCode)}/scans`, { profile })
	},
	getScan(customerCode: string, scanId: number, signal?: AbortSignal) {
		return HttpClient.get<ScanResponse>(`${own(customerCode)}/scans/${scanId}`, { signal })
	},
	cancelScan(customerCode: string, scanId: number) {
		return HttpClient.post<ScanResponse>(`${own(customerCode)}/scans/${scanId}/cancel`)
	},

	// --- a customer's assets and services ---------------------------------------------------------------
	getAsset(customerCode: string, assetId: number, signal?: AbortSignal) {
		return HttpClient.get<AssetResponse>(`${own(customerCode)}/assets/${assetId}`, { signal })
	},
	/** TCP ports only. */
	recheckAsset(customerCode: string, assetId: number) {
		return HttpClient.post<ScanResponse>(`${own(customerCode)}/assets/${assetId}/recheck`)
	},
	setTriage(customerCode: string, assetId: number, body: TriageUpdate) {
		return HttpClient.put<AssetResponse>(`${own(customerCode)}/assets/${assetId}/triage`, body)
	},
	setCriticality(customerCode: string, assetId: number, body: { expected_version: number; criticality: string | null }) {
		return HttpClient.put<AssetResponse>(`${own(customerCode)}/assets/${assetId}/criticality`, body)
	},
	/** Which agents answer on a port, or on every port. It takes the place of what was said there before. */
	setAgents(customerCode: string, assetId: number, body: AgentsUpdate) {
		return HttpClient.put<AssetResponse>(`${own(customerCode)}/assets/${assetId}/agents`, body)
	},
	/** Admin only. Its open findings are resolved. */
	dismissAsset(customerCode: string, assetId: number, body: { expected_version: number; reason: string }) {
		return HttpClient.post<AssetResponse>(`${own(customerCode)}/assets/${assetId}/dismiss`, body)
	},
	/** Admin only. */
	restoreAsset(customerCode: string, assetId: number, body: { expected_version: number }) {
		return HttpClient.post<AssetResponse>(`${own(customerCode)}/assets/${assetId}/restore`, body)
	},
	getService(customerCode: string, serviceId: number, signal?: AbortSignal) {
		return HttpClient.get<ServiceResponse>(`${own(customerCode)}/services/${serviceId}`, { signal })
	},

	// --- a customer's setup -----------------------------------------------------------------------------
	getSettings(customerCode: string, signal?: AbortSignal) {
		return HttpClient.get<AttackSurfaceSettingsResponse>(`${own(customerCode)}/settings`, { signal })
	},
	/** Admin only. Every setting, with the version read. */
	saveSettings(customerCode: string, body: AttackSurfaceSettingsUpdate) {
		return HttpClient.put<AttackSurfaceSettingsResponse>(`${own(customerCode)}/settings`, body)
	},
	getSeeds(customerCode: string, signal?: AbortSignal) {
		return HttpClient.get<SeedListResponse>(`${own(customerCode)}/seeds`, { signal })
	},
	/** Admin only. */
	addSeed(customerCode: string, body: { kind: SeedKind; value: string; note?: string | null }) {
		return HttpClient.post<FlaskBaseResponse & { seed: AttackSurfaceSeed }>(`${own(customerCode)}/seeds`, body)
	},
	/** Admin only. Asks the customer's WAFs. */
	getSuggestions(customerCode: string, signal?: AbortSignal) {
		return HttpClient.get<SuggestionListResponse>(`${own(customerCode)}/seeds/suggestions`, { signal })
	},
	/** Admin only. */
	importSeeds(customerCode: string, items: SeedImportItem[]) {
		return HttpClient.post<FlaskBaseResponse & { results: SeedImportResult[] }>(`${own(customerCode)}/seeds/import`, {
			items
		})
	},
	/** Admin only. Asks the internet registries or Microsoft again. */
	checkSeed(customerCode: string, seedId: number) {
		return HttpClient.post<FlaskBaseResponse & { seed: AttackSurfaceSeed }>(`${own(customerCode)}/seeds/${seedId}/check`)
	},
	/** Admin only. */
	deleteSeed(customerCode: string, seedId: number) {
		return HttpClient.delete<FlaskBaseResponse>(`${own(customerCode)}/seeds/${seedId}`)
	},
	getExclusions(customerCode: string, signal?: AbortSignal) {
		return HttpClient.get<ExclusionListResponse>(`${own(customerCode)}/exclusions`, { signal })
	},
	/** Admin only. */
	addExclusion(customerCode: string, body: ExclusionCreate) {
		return HttpClient.post<FlaskBaseResponse & { exclusion: AttackSurfaceExclusion }>(`${own(customerCode)}/exclusions`, body)
	},
	/** Admin only. */
	deleteExclusion(customerCode: string, exclusionId: number) {
		return HttpClient.delete<FlaskBaseResponse>(`${own(customerCode)}/exclusions/${exclusionId}`)
	}
}
