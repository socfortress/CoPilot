// The Apps & Actions catalogue's data (SOAR_BUILDER_DESIGN.md section 4.1): the four answers it is built
// from, loaded in parallel, each with its own loading flag, error (the API's message) and reload. A slow
// source (the CoPilot Actions inventory takes seconds on a cold cache) never holds the others back.
//
// The answers are kept for the session, per signed-in user, so reopening the builder lists everything at
// once; signing out forgets them (and a different user never reads another's). Requests are kept alive
// across route changes on purpose: a navigation-cancelled GET never settles, which would leave the shared
// cache "loading" for the rest of the session. A 60 s timeout covers an upstream that never answers.
//
// SH2: a fifth source, the customer's Shuffle (status, then its apps' catalogue and its workflows), is per
// customer and loaded only on demand (the Shuffle app opened, a search, the block that needs it); never by
// loadAll. Its answers are listed only for the customer they were read for.
import type { Ref, ShallowRef } from "vue"
import type { CatalogModel, CatalogSources, CoreSourceKey, ShuffleData, SourceKey } from "./catalog"
import type { LibraryLoadState } from "./libraryLoad"
import type {
	ArtifactCatalogResponse,
	CopilotActionCatalogResponse,
	PlaybookLibraryResponse,
	PlaybookNodeTypesResponse,
	ShuffleCredentialCheck,
	ShuffleStatusResponse
} from "@/types/playbooks.d"
import { computed, getCurrentScope, reactive, ref, shallowRef, watch } from "vue"
import Api from "@/api"
import { useAuthStore } from "@/stores/auth"
import { buildCatalog } from "./catalog"
import { DECISION_REASON_MAX } from "./decisionReason"
import { LIBRARY_READ_FALLBACK } from "./libraryLoad"
import { BINDING_DEFAULT_MAX } from "./optionalBindings"
import { fieldLimitsFrom } from "./playbookLimits"
import { pushRecent, readFavourites, readRecents, toggleFavourite as toggleFav, writeFavourites, writeRecents } from "./prefs"
import { isOrgUnconfirmed, sharedOrgRefusal } from "./shuffle"
import {
	mergeRecheckIntoCatalogue,
	readRecheckAnswer,
	RECHECK_FALLBACK_SECONDS,
	RECHECK_MAX_APPS,
	RECHECKED_FALLBACK,
	recheckRefusal
} from "./shuffleCredentials"
import { clearShuffleLabels, forgetShuffleLabels, setShuffleLabelScope } from "./shuffleLabels"

export const REQUEST_TIMEOUT_MS = 60000
/**
 * How long a customer's Shuffle answer is listed before the next ask reads it again (an app opened, a search, a
 * Shuffle block selected): credentials and workflows added in Shuffle, and an outage that passed, show up.
 */
export const SHUFFLE_TTL_MS = 60000
const REQUEST = { keepOnNavigation: true, timeout: REQUEST_TIMEOUT_MS }

const FALLBACK: Readonly<Record<SourceKey, string>> = {
	nodeTypes: "the block library could not be read",
	artifacts: "the Velociraptor artifacts could not be read",
	actions: "the CoPilot Actions could not be read",
	library: LIBRARY_READ_FALLBACK,
	shuffle: "the Shuffle catalogue could not be read"
}

const CORE_KEYS: readonly CoreSourceKey[] = ["nodeTypes", "artifacts", "actions", "library"]

interface Source<T> {
	data: T | null
	loading: boolean
	error: string | null
	/** RB-31: the alert or customer the error was for (the request that failed); null with no error. */
	errorFor: number | string | null
	/** Bumped by every request: an answer whose generation moved on is dropped. */
	gen: number
	/** The alert (library) or customer (Shuffle) the data held was listed for. */
	loadedFor: number | string | null
	/** The alert or customer the request in flight asks for. */
	requestedFor: number | string | null
	/** When the data held was answered (Date.now()); 0 for none. */
	loadedAt: number
	/** RB-16: when the data held was re-read from its source by an admin (Date.now()); 0 when it was a cached read. */
	refreshedAt: number
	/** RB-16: a re-read from the source is in flight. */
	refreshing: boolean
	/** RB-16: the last request was a re-read from the source and it failed: its Retry re-reads again. */
	failedRefresh: boolean
}

/** RB-16: the catalogues an admin may re-read from their source (CoPilot Actions' inventory, the customer's Shuffle). */
export type RefreshableSource = "actions" | "shuffle"

/** RB-16: when a source's data was read, and whether it is being read (again) now. */
export interface SourceTimes {
	loadedAt: number
	refreshedAt: number
	refreshing: boolean
	loading: boolean
}

/**
 * SB-8D: one customer's credential re-check: in flight, hidden (SB-1's 409), what to say, when it was checked, until when
 * Shuffle may not be asked again (Date.now() ms), and the answer's credentials per app id with their validity. The
 * validity lasts only while the Shuffle answer it was merged into (or re-read after) is the one listed (`forGen`, the
 * Shuffle source's request generation; a timestamp could repeat within a millisecond): the next catalogue load carries
 * no `valid`.
 */
export interface CredentialRecheckState {
	loading: boolean
	hidden: boolean
	tone: "info" | "success" | "warning" | "error"
	message: string
	checkedAt: string
	untilMs: number
	apps: Record<string, ShuffleCredentialCheck[]> | null
	forGen: number
	/** The control that asked (its id): the one copy that says the answer aloud while it is shown. */
	origin: string | null
}

export interface CredentialRecheckView extends CredentialRecheckState {
	/** The customer re-checked (the catalogue's Shuffle customer); null when none is known. */
	customer: string | null
	/** The customer's Shuffle status says it isn't available: the control is hidden. */
	unavailable: boolean
}

function newRecheck(): CredentialRecheckState {
	return { loading: false, hidden: false, tone: "info", message: "", checkedAt: "", untilMs: 0, apps: null, forGen: -1, origin: null }
}

interface Session {
	user: string
	/** SB-8D: the credential re-check per customer. */
	rechecks: Record<string, CredentialRecheckState>
	sources: {
		nodeTypes: Source<PlaybookNodeTypesResponse>
		artifacts: Source<ArtifactCatalogResponse>
		actions: Source<CopilotActionCatalogResponse>
		library: Source<PlaybookLibraryResponse>
		shuffle: Source<ShuffleData>
	}
	favourites: Ref<string[]>
	recents: Ref<string[]>
	alertId: () => number | null
	/** The customer whose Shuffle the builder uses (set by the builder; none until then). */
	shuffleCustomer: ShallowRef<() => string | null>
	/** Said on the Shuffle app when that customer isn't the one a launch sends (set by the builder). */
	shuffleNote: ShallowRef<() => string | null>
}

const current = shallowRef<Session | null>(null)
let subscribed = false

function newSource<T>(): Source<T> {
	return reactive({
		data: null,
		loading: false,
		error: null,
		errorFor: null,
		gen: 0,
		loadedFor: null,
		requestedFor: null,
		loadedAt: 0,
		refreshedAt: 0,
		refreshing: false,
		failedRefresh: false
	}) as Source<T>
}

function newSession(user: string): Session {
	return {
		user,
		rechecks: reactive({}),
		sources: { nodeTypes: newSource(), artifacts: newSource(), actions: newSource(), library: newSource(), shuffle: newSource() },
		favourites: ref(readFavourites(user)),
		recents: ref(readRecents(user)),
		alertId: () => null,
		shuffleCustomer: shallowRef(() => null),
		shuffleNote: shallowRef(() => null)
	}
}

/** Forgets every answer and preference read (at logout, and between tests), and (RB-31) every Shuffle name and label. */
export function resetCatalog(): void {
	current.value = null
	clearShuffleLabels()
}

/** A failed request as the analyst reads it: the API's message first, a timeout said as such. */
export function sourceErrorText(err: unknown, fallback: string): string {
	const e = err as { code?: string; response?: { data?: { message?: unknown; detail?: unknown } } } | null
	if (e?.code === "ECONNABORTED" || e?.code === "ETIMEDOUT") return `Timed out after ${REQUEST_TIMEOUT_MS / 1000} s`
	const data = e?.response?.data
	const msg = data && (data.message || data.detail)
	return typeof msg === "string" && msg.trim() ? msg : fallback
}

/** A status answer read defensively: only `available: true` is available. */
function statusOf(data: unknown): ShuffleStatusResponse {
	const d = (data && typeof data === "object" ? data : {}) as Partial<ShuffleStatusResponse>
	return {
		success: d.success === true,
		message: typeof d.message === "string" ? d.message : "",
		available: d.available === true,
		reason: typeof d.reason === "string" ? d.reason : null,
		apps_count: typeof d.apps_count === "number" ? d.apps_count : null,
		runs_blocked: d.runs_blocked === true,
		runs_blocked_reason: typeof d.runs_blocked_reason === "string" ? d.runs_blocked_reason : null,
		// SB-1: the org is shared with another customer (a fixed text says what that means here)
		shared: d.shared === true,
		shared_reason: typeof d.shared_reason === "string" ? d.shared_reason : null
	}
}

/**
 * SB-1: a customer whose Shuffle organization is shared with another customer, as the server refused it (`text` is
 * its fixed text): nothing of the org is kept, nothing is listed, and no error asks for the same answer again.
 */
function sharedShuffle(code: string, text: string): ShuffleData {
	return {
		customer: code,
		status: {
			success: true,
			message: "",
			available: false,
			reason: text,
			apps_count: null,
			runs_blocked: false,
			runs_blocked_reason: null,
			shared: true,
			shared_reason: text
		},
		catalogue: null,
		workflows: null,
		catalogueError: null,
		workflowsError: null,
		environments: null,
		environmentsError: null
	}
}

/**
 * One customer's Shuffle: the status first; the catalogue, the workflows and (SH4) the runners only when it is
 * available. The runners failing never degrades the app: the Runner picker says so and Automatic still works.
 * RB-16: `refresh` (an admin's) re-reads the three lists from Shuffle; it is all or nothing, so a refused or failed
 * re-read throws and the good answer already listed stays (the status has no refresh: it is asked as always).
 */
async function fetchShuffle(code: string, refresh = false): Promise<{ data: ShuffleData; reread: boolean }> {
	let status: ShuffleStatusResponse
	try {
		status = statusOf((await Api.playbooks.shuffleStatus(code, REQUEST)).data)
	} catch (err) {
		const refused = sharedOrgRefusal(err)
		if (refused === null) throw err
		return { data: sharedShuffle(code, refused), reread: false }
	}
	const data: ShuffleData = {
		customer: code,
		status,
		catalogue: null,
		workflows: null,
		catalogueError: null,
		workflowsError: null,
		environments: null,
		environmentsError: null
	}
	// unavailable now: none of the three lists is asked, so nothing was re-read from Shuffle
	if (!status.available) return { data, reread: false }
	// the refresh flag is sent only when re-reading: a plain read keeps its two-argument call
	const again = { refresh: true }
	const [catalogue, workflows, environments] = await Promise.allSettled([
		refresh ? Api.playbooks.shuffleCatalogue(code, REQUEST, again) : Api.playbooks.shuffleCatalogue(code, REQUEST),
		refresh ? Api.playbooks.shuffleWorkflows(code, REQUEST, again) : Api.playbooks.shuffleWorkflows(code, REQUEST),
		// an older client mock (or API) without the call rejects here rather than throwing past allSettled
		(async () => (refresh ? Api.playbooks.shuffleEnvironments(code, REQUEST, again) : Api.playbooks.shuffleEnvironments(code, REQUEST)))()
	])
	// SB-1: the org became shared between the status and the lists: nothing of it is kept, never a Retry
	const refused = [catalogue, workflows, environments]
		.map(r => (r.status === "rejected" ? sharedOrgRefusal(r.reason) : null))
		.find((t): t is string => t !== null)
	if (refused !== undefined) return { data: sharedShuffle(code, refused), reread: false }
	if (refresh) {
		const failed = [catalogue, workflows, environments].find(r => r.status === "rejected")
		if (failed && failed.status === "rejected") throw failed.reason
	}
	if (catalogue.status === "fulfilled") data.catalogue = catalogue.value.data ?? null
	else data.catalogueError = sourceErrorText(catalogue.reason, FALLBACK.shuffle)
	if (workflows.status === "fulfilled") data.workflows = workflows.value.data ?? null
	else data.workflowsError = sourceErrorText(workflows.reason, "the Shuffle workflows could not be read")
	if (environments.status === "fulfilled") data.environments = environments.value.data ?? null
	else data.environmentsError = sourceErrorText(environments.reason, "the Shuffle runners could not be listed")
	return { data, reread: refresh }
}

/** SBD-7: the longest customer code GET /library takes (its Query max_length); a longer one is left out, never a 422. */
export const LIBRARY_CUSTOMER_MAX = 50

/**
 * SBD-7: what the library listing is read for: the alert (a number) when there is one, else the builder's customer (a
 * string, so the two never collide), else null. The alert's customer stays the server's to resolve.
 */
export function libraryFor(alertId: number | null, customer: string | null): number | string | null {
	if (alertId) return alertId
	return customer && customer.length <= LIBRARY_CUSTOMER_MAX ? customer : null
}

/** An answer, and (RB-16) whether it was re-read from its source rather than CoPilot's cached copy. */
interface Fetched {
	data: unknown
	reread?: boolean
}

function fetchSource(key: SourceKey, forKey: number | string | null, refresh = false): Promise<Fetched> {
	if (key === "shuffle") return fetchShuffle(String(forKey), refresh)
	if (key === "nodeTypes") return Api.playbooks.nodeTypes(REQUEST)
	if (key === "artifacts") return Api.playbooks.velociraptorArtifacts(undefined, REQUEST)
	// RB-16: an admin's re-read of the inventory; a plain read keeps its cached copy (and its call shape)
	if (key === "actions") return refresh ? Api.playbooks.copilotActions({ refresh: true }, REQUEST) : Api.playbooks.copilotActions(undefined, REQUEST)
	// SBD-7: an alert's listing (its customer's readiness), else a customer's, else the plain listing
	if (typeof forKey === "number") return Api.playbooks.library(forKey, REQUEST)
	if (typeof forKey === "string") return Api.playbooks.library(null, REQUEST, forKey)
	return Api.playbooks.library(null, REQUEST)
}

function subscribeLogout(store: ReturnType<typeof useAuthStore>): void {
	if (subscribed) return
	try {
		if (typeof store.$onAction !== "function") return
		store.$onAction(({ name, after }) => {
			if (name === "setLogout") after(resetCatalog)
		}, true)
		subscribed = true
	} catch {
		// the username key below still keeps one user's catalogue from another
	}
}

export function useCatalog(opts: { alertId?: () => number | null } = {}) {
	const store = useAuthStore()
	subscribeLogout(store)

	function session(): Session {
		const user = store.userName || ""
		if (!current.value || current.value.user !== user) {
			// RB-31: another user never reads the Shuffle names and labels the previous one's catalogue held
			if (current.value) clearShuffleLabels()
			current.value = newSession(user)
		}
		if (opts.alertId) current.value.alertId = opts.alertId
		return current.value
	}
	session()
	// RB-31: a Shuffle block's card names an app, credential or workflow only for the customer whose catalogue read them
	setShuffleLabelScope(() => current.value?.shuffleCustomer.value() ?? null)

	async function load(key: SourceKey, force = false, refresh = false): Promise<void> {
		const s = session()
		const src = s.sources[key] as Source<unknown>
		const forKey: number | string | null =
			key === "library" ? libraryFor(s.alertId(), s.shuffleCustomer.value()) : key === "shuffle" ? s.shuffleCustomer.value() : null
		// no customer, no Shuffle to ask for
		if (key === "shuffle" && !forKey) return
		// Only an answer marks what the data is for: a failed request for another alert is asked again,
		// never taken as listed (the old alert's suggestions would stay with no way to refresh them).
		const stale =
			((key === "library" || key === "shuffle") && src.loadedFor !== forKey)
			|| (key === "shuffle" && Date.now() - src.loadedAt >= SHUFFLE_TTL_MS)
		if (!force) {
			if (src.loading && src.requestedFor === forKey) return
			if (src.data && !stale) return
		}
		// RB-16: only the two sources an admin may re-read take the flag
		const again = refresh && (key === "actions" || key === "shuffle")
		const gen = ++src.gen
		src.loading = true
		src.refreshing = again
		src.requestedFor = forKey
		try {
			const res = await fetchSource(key, forKey, again)
			if (current.value !== s || src.gen !== gen) return
			src.data = res.data ?? null
			src.loadedFor = forKey
			src.loadedAt = Date.now()
			// Shuffle says whether the lists were re-read (an org unavailable now has none to re-read); the inventory always is
			src.refreshedAt = again && res.reread !== false ? src.loadedAt : 0
			src.error = null
			src.errorFor = null
			src.failedRefresh = false
			// RB-31: a customer whose Shuffle is unavailable now (or SB-1's shared org) keeps none of its names or labels
			if (key === "shuffle" && typeof forKey === "string" && (src.data as ShuffleData | null)?.status?.available !== true) {
				forgetShuffleLabels(forKey)
			}
		} catch (err) {
			if (current.value !== s || src.gen !== gen) return
			// a failed reload keeps the last good answer; the app says it couldn't refresh
			src.error = sourceErrorText(err, FALLBACK[key])
			src.errorFor = forKey
			src.failedRefresh = again
		} finally {
			if (current.value === s && src.gen === gen) {
				src.loading = false
				src.refreshing = false
			}
		}
	}

	/**
	 * RB-30: waits until a core source holds an answer, and says whether it does. An answer already held (a failed
	 * re-read keeps the last good one) is true at once; a request in flight (or a forced reload that replaced it) is
	 * waited for, never asked twice; with nothing held and nothing in flight (never asked, or it failed) it is asked once
	 * more. "held" when it holds one; "missing" when it still has none (the source's error says why); "stale" when the
	 * session changed meanwhile (a logout): nothing to tell the person who left.
	 */
	async function ensureLoaded(key: CoreSourceKey): Promise<"held" | "missing" | "stale"> {
		const s = session()
		const src = s.sources[key] as Source<unknown>
		if (src.data) return "held"
		if (!src.loading) void load(key)
		if (src.loading && current.value === s) {
			await new Promise<void>(resolve => {
				const stop = watch(
					() => !src.loading || current.value !== s,
					done => {
						if (done) {
							stop()
							resolve()
						}
					}
				)
			})
		}
		if (current.value !== s) return "stale"
		return src.data ? "held" : "missing"
	}

	/**
	 * RB-16: an admin's re-read of a catalogue from its source (the CoPilot Actions inventory, or the customer's Shuffle
	 * apps, workflows and runners), replacing the cached answer. A refusal (a 403 for anyone but an admin) or a failure
	 * keeps the answer listed and says it couldn't refresh. Shuffle needs a customer: none asks nothing.
	 */
	const refreshFromSource = (key: RefreshableSource) => load(key, true, true)

	/** RB-16: when a source's data was read; null when nothing is held (Shuffle: for the customer listed now). */
	function sourceTimes(key: RefreshableSource): SourceTimes | null {
		const s = current.value
		if (!s) return null
		const src = s.sources[key] as Source<unknown>
		if (key === "shuffle") {
			const cust = s.shuffleCustomer.value()
			if (!cust || src.loadedFor !== cust) return null
		}
		if (!src.loadedAt) return null
		return { loadedAt: src.loadedAt, refreshedAt: src.refreshedAt, refreshing: src.refreshing, loading: src.loading }
	}

	/** All four at once, none waiting for another. */
	function loadAll(): Promise<void[]> {
		return Promise.all(CORE_KEYS.map(k => load(k)))
	}

	/**
	 * Asks a source again. RB-16: after a failed re-read from the source (an admin's), Retry re-reads again rather than
	 * taking CoPilot's cached copy, which would clear the note and read as if the re-read had happened.
	 */
	const reload = (key: SourceKey) => {
		const s = current.value
		const src = s?.sources[key] as Source<unknown> | undefined
		// Shuffle's failure counts only for the customer it was asked for
		const sameTarget = key === "actions" || (key === "shuffle" && !!s && src?.requestedFor === s.shuffleCustomer.value())
		return load(key, true, !!src?.failedRefresh && sameTarget)
	}

	/** The customer whose Shuffle is listed (read inside a computed, so the refs the getter reads are tracked). */
	const shuffleCustomer = computed<string | null>(() => current.value?.shuffleCustomer.value() ?? null)

	// SBD-7: without an alert the library's Shuffle readiness is the builder's customer's, so a new customer reads it
	// again (only once it was listed: nothing is asked before the first listing; an alert's listing stays the alert's).
	// Only inside a component's (or a test's) scope, so it stops with its builder and never outlives it.
	if (getCurrentScope()) {
		watch(shuffleCustomer, () => {
			const s = current.value
			if (!s || s.alertId()) return
			const src = s.sources.library
			if (src.loadedAt > 0 || src.loading) void load("library")
		})
	}

	const sources = computed<CatalogSources>(() => {
		const s = current.value
		const empty = { data: null, loading: false, error: null }
		if (!s) {
			return {
				nodeTypes: empty,
				artifacts: empty,
				actions: empty,
				library: empty,
				shuffle: { ...empty, customer: null, requested: false, note: null }
			}
		}
		const view = <T>(src: Source<T>) => ({ data: src.data, loading: src.loading, error: src.error })
		const cust = shuffleCustomer.value
		const sh = s.sources.shuffle
		// only this customer's answer and request count: another customer's data never reaches the model
		const asked = !!cust && sh.requestedFor === cust
		return {
			nodeTypes: view(s.sources.nodeTypes),
			artifacts: view(s.sources.artifacts),
			actions: view(s.sources.actions),
			library: view(s.sources.library),
			shuffle: {
				data: cust && sh.data?.customer === cust ? sh.data : null,
				loading: asked && sh.loading,
				error: asked ? sh.error : null,
				customer: cust,
				requested: asked || (!!cust && sh.loadedFor === cust),
				note: cust ? s.shuffleNote.value() : null
			}
		}
	})
	const model = computed<CatalogModel>(() => buildCatalog(sources.value))

	const favourites = computed(() => current.value?.favourites.value ?? [])
	const recents = computed(() => current.value?.recents.value ?? [])

	/** Whether every answer is in and none is being asked again: only then can a key be called gone. */
	function settled(s: Session): boolean {
		return CORE_KEYS.every(k => {
			const src = s.sources[k]
			return !!src.data && !src.loading && !src.error
		})
	}

	/**
	 * Stars or unstars an entry; false when the star is refused (14 already). A star whose entry is gone (a
	 * deleted playbook, a removed action) is never shown, so it can't be unstarred: at the cap, those are
	 * dropped first, once every answer is in.
	 */
	function toggleFavourite(key: string): boolean {
		const s = session()
		let next = toggleFav(s.favourites.value, key)
		if (next.refused && settled(s)) {
			const byKey = model.value.byKey
			const live = s.favourites.value.filter(k => byKey.has(k))
			if (live.length < s.favourites.value.length) next = toggleFav(live, key)
		}
		if (next.refused) return false
		s.favourites.value = next.list
		writeFavourites(s.user, next.list)
		return true
	}

	/** Records an entry as just used (Recently used). */
	function noteUsed(key: string): void {
		const s = session()
		s.recents.value = pushRecent(s.recents.value, key)
		writeRecents(s.user, s.recents.value)
	}

	// --- SB-8D: re-check this customer's Shuffle credentials ---------------------------------------------------------

	function recheckState(s: Session, code: string): CredentialRecheckState {
		if (!s.rechecks[code]) s.rechecks[code] = newRecheck()
		return s.rechecks[code]
	}

	/**
	 * Re-reads the catalogue customer's Shuffle credentials (the code read at the click). A 200 merges them into the
	 * cached catalogue by app id (`catalogue_updated`), else the catalogue is read again; a library listing that says
	 * some playbook's apps lack a credential is read again too. True when it answered; the caller then re-validates.
	 * Nothing is sent while one is in flight, after SB-1's 409 for that customer, or before the wait ends. `origin` names
	 * the control that asked, so only that copy speaks the answer.
	 */
	async function recheckCredentials(origin: string | null = null): Promise<boolean> {
		const s = session()
		const code = s.shuffleCustomer.value()
		if (!code) return false
		const st = recheckState(s, code)
		if (st.loading || st.hidden || Date.now() < st.untilMs) return false
		st.loading = true
		st.origin = origin
		try {
			let res: { data?: unknown }
			try {
				res = await Api.playbooks.recheckShuffleCredentials(code, REQUEST)
			} catch (err) {
				if (current.value !== s) return false
				const refusal = recheckRefusal(err)
				st.message = refusal.message
				if (refusal.kind === "shared") {
					// SB-1: the org is shared with another customer: no re-check is offered again for this customer
					st.hidden = true
					st.tone = "warning"
					st.apps = null
				} else if (refusal.kind === "rate_limited") {
					st.tone = "warning"
					st.untilMs = Date.now() + (refusal.retryAfterSeconds || RECHECK_FALLBACK_SECONDS) * 1000
				} else {
					// SB-14D: Shuffle couldn't confirm the org's family (a 502): retryable, said as a warning, never an error
					st.tone = isOrgUnconfirmed(refusal.message) ? "warning" : "error"
					// the server remembers a failed re-check for its window and answers the same without asking Shuffle
					if (refusal.retryAfterSeconds !== null) st.untilMs = Date.now() + refusal.retryAfterSeconds * 1000
				}
				return false
			}
			if (current.value !== s) return false
			const answer = readRecheckAnswer(res.data)
			const sh = s.sources.shuffle
			st.message = answer.message || RECHECKED_FALLBACK
			st.tone = answer.cached ? "info" : "success"
			st.checkedAt = answer.checked_at
			st.untilMs = Date.now() + answer.next_recheck_in_seconds * 1000
			const apps: Record<string, ShuffleCredentialCheck[]> = {}
			for (const a of answer.apps) apps[a.app_id] = a.credentials
			st.apps = apps
			const cached = sh.data
			// Merged only into the catalogue listed now, when no read is in flight (its older answer would land over the
			// merge) and the answer is surely whole (the backend lists at most RECHECK_MAX_APPS apps): else read it again.
			const mergeable = answer.catalogue_updated && answer.apps.length < RECHECK_MAX_APPS && !sh.loading
			if (mergeable && cached && cached.customer === code && cached.catalogue && sh.loadedFor === code) {
				// the cached catalogue carries the new credentials at once: no Shuffle catalogue read
				sh.data = { ...cached, catalogue: mergeRecheckIntoCatalogue(cached.catalogue, answer) }
				st.forGen = sh.gen
			} else {
				// the backend had no catalogue cached (or this one is another customer's, or a read is in flight): read it
				// again; the forced read's new generation drops any older answer still on its way
				await load("shuffle", true)
				if (current.value !== s) return true
				st.forGen = sh.loadedFor === code ? sh.gen : -1
			}
			const lib = s.sources.library.data
			const unready = [...(lib?.templates ?? []), ...(lib?.playbooks ?? [])].some(
				p => Array.isArray(p.shuffle_unready_apps) && p.shuffle_unready_apps.length > 0
			)
			if (unready) void load("library", true)
			return true
		} finally {
			if (current.value === s) st.loading = false
		}
	}

	/** The catalogue customer's re-check, as the control shows it. */
	const credentialRecheck = computed<CredentialRecheckView>(() => {
		const s = current.value
		const customer = shuffleCustomer.value
		const st = s && customer ? s.rechecks[customer] : undefined
		const status = sources.value.shuffle?.data?.status
		return { ...(st ?? newRecheck()), customer, unavailable: status?.available === false }
	})

	/**
	 * The last re-check's credentials of one app, with their validity; null when it didn't list the app, or the Shuffle
	 * answer listed now is no longer the one it was merged into (validity lasts until the next catalogue load).
	 */
	function credentialChecks(appId: string | null | undefined): ShuffleCredentialCheck[] | null {
		const s = current.value
		const code = shuffleCustomer.value
		if (!s || !code || !appId) return null
		const st = s.rechecks[code]
		const sh = s.sources.shuffle
		if (!st?.apps || sh.loadedFor !== code || sh.gen !== st.forGen) return null
		return st.apps[appId] ?? null
	}

	return {
		model,
		sources,
		nodeTypes: computed(() => sources.value.nodeTypes.data?.node_types ?? []),
		simulate: computed(() => !!sources.value.nodeTypes.data?.simulate_endpoints),
		/** CF-7: the datapaths every block's result exposes (`block_status`, `block_error`); [] from an older backend. */
		blockOutputs: computed(() => sources.value.nodeTypes.data?.block_outputs ?? []),
		/** D13/SB-7: what a block run once per item outputs instead of its own table; [] from an older backend. */
		foreachOutputs: computed(() => sources.value.nodeTypes.data?.foreach_outputs ?? []),
		/** CF-7: every value `block_status` can read, for the Decision quick-picks. */
		blockStatusValues: computed(() => sources.value.nodeTypes.data?.block_status_values ?? []),
		/** CF-7: the block-result datapaths that stay trusted whatever the block fetched. */
		blockTrustedPaths: computed(() => sources.value.nodeTypes.data?.block_trusted_paths ?? []),
		/** CF-8: the longest default an optional binding may carry (code points); 1000 from an older backend. */
		bindingDefaultMax: computed(() => sources.value.nodeTypes.data?.binding_default_max ?? BINDING_DEFAULT_MAX),
		/** RB-10D: the longest Deny / Withdraw reason (code points, after trimming); 500 from an older backend. */
		decisionReasonMax: computed(() => {
			const max = sources.value.nodeTypes.data?.decision_reason_max
			return typeof max === "number" && Number.isInteger(max) && max > 0 ? max : DECISION_REASON_MAX
		}),
		/** RB-27D: the description, tag and entity limits the builder fields enforce (the defaults from an older backend). */
		fieldLimits: computed(() => fieldLimitsFrom(sources.value.nodeTypes.data?.playbook_limits)),
		artifacts: computed(() => sources.value.artifacts.data?.artifacts ?? []),
		actions: computed(() => sources.value.actions.data?.actions ?? []),
		/**
		 * SBD-7: what the library listing in hand was read for (an alert number, a customer code, or null), and whether
		 * that is what the builder asks for now. After a customer change the old answer stays until the new one is in (or
		 * for good, if the reload fails), so its per-customer Shuffle lines are only said while this is true.
		 */
		libraryListedFor: computed<number | string | null>(() => current.value?.sources.library.loadedFor ?? null),
		libraryCurrent: computed<boolean>(() => {
			const s = current.value
			if (!s) return true
			return s.sources.library.loadedFor === libraryFor(s.alertId(), s.shuffleCustomer.value())
		}),
		templates: computed(() => sources.value.library.data?.templates ?? []),
		/**
		 * RB-31: the library read's state, so a failure is said (never an empty list) and a stale list is said to be:
		 * whether an answer is held, a read is in flight, and the last read's error (the API's message first). The error
		 * counts only while the builder still asks for what it was for: a read that failed for another customer or alert
		 * says nothing once the builder is back on the one whose list it holds (load returns early there, keeping it).
		 */
		libraryLoad: computed<LibraryLoadState>(() => {
			const s = current.value
			if (!s) return { held: false, loading: false, error: null }
			const l = s.sources.library
			const want = libraryFor(s.alertId(), s.shuffleCustomer.value())
			return { held: !!l.data, loading: l.loading, error: l.errorFor === want ? l.error : null }
		}),
		savedPlaybooks: computed(() => sources.value.library.data?.playbooks ?? []),
		isLoading: (key: SourceKey) => sources.value[key]?.loading ?? false,
		load,
		ensureLoaded,
		reload,
		loadAll,
		refreshFromSource,
		sourceTimes,
		/**
		 * SH2: tells the catalogue which customer's Shuffle to list (resolveShuffleScope's), and what to say when it
		 * isn't the customer a launch sends.
		 */
		setShuffleCustomer: (fn: () => string | null, note: () => string | null = () => null) => {
			const s = session()
			s.shuffleCustomer.value = fn
			s.shuffleNote.value = note
		},
		shuffleCustomer,
		loadShuffle: () => load("shuffle"),
		/** SB-8D: the credential re-check (see recheckCredentials), its state and each app's checked credentials. */
		recheckCredentials,
		credentialRecheck,
		credentialChecks,
		favourites,
		recents,
		toggleFavourite,
		noteUsed,
		user: computed(() => current.value?.user ?? "")
	}
}

export type CatalogHandle = ReturnType<typeof useCatalog>
