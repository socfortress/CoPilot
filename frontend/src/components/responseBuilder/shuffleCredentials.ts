// SB-8D: the "Re-check credentials" control's pure half. The re-check answer read without trusting its shape, merged
// into the customer's cached Shuffle catalogue by app id, each credential's validity as Shuffle reported it (never
// inferred), the "Checked HH:MM" and countdown texts, and a refusal read as the server wrote it (its `message` first,
// then `detail`; a 503's wait from the body's `retry_after_seconds` first, then the Retry-After header).
import type { ShuffleCatalogueResponse, ShuffleCredentialApp, ShuffleCredentialCheck, ShuffleCredentialRecheckResponse } from "@/types/playbooks.d"
import { reactive } from "vue"
import { readApproveRefusal } from "@/views/responseBuilder/approvals"
import { isoMs } from "./blockView"
import { sharedOrgRefusal } from "./shuffle"

export const RECHECK_LABEL = "Re-check credentials"
export const RECHECKING_LABEL = "Re-checking credentials"
/** Said when a 200 carries no message of its own (backend domain/shuffle.py CREDENTIALS_RECHECKED, word for word). */
export const RECHECKED_FALLBACK = "Credentials re-checked in Shuffle"
/** The 503's fixed text (backend domain/shuffle.py CREDENTIALS_RATE_LIMITED, word for word): the server's own wins. */
export const CREDENTIALS_RATE_LIMITED_TEXT =
	"Shuffle is rate-limiting this organization, so the credentials were not re-checked; try again shortly"
/** Said for any other failure that carries no message of its own. */
export const RECHECK_FAILED_TEXT = "The credentials could not be re-checked"
/** Every saved credential of the app failed Shuffle's last check: said instead of a plain ready look. */
export const ALL_INVALID_TEXT = "Shuffle reports this credential failed its last check"
/** The issue codes whose rows carry the control (a credential is needed, none is saved, or one must be picked). */
export const CREDENTIAL_ISSUE_CODES: ReadonlySet<string> = new Set(["shuffle_credential_needed", "shuffle_credential_none", "shuffle_credential_required"])
/** The wait when a 503 gives none: the server's own window (one Shuffle read per org per 30 s). */
export const RECHECK_FALLBACK_SECONDS = 30
/** The backend lists at most this many apps (services/shuffle_catalogue.py MAX_APPS): a listing that long may be cut. */
export const RECHECK_MAX_APPS = 200
/** Said (to a screen reader) when the wait after a re-check ends. */
export const RECHECK_READY_TEXT = "You can re-check credentials again"
const RATE_LIMITED_CODE = "shuffle_rate_limited"

function isObj(v: unknown): v is Record<string, unknown> {
	return !!v && typeof v === "object" && !Array.isArray(v)
}

function str(v: unknown): string {
	return typeof v === "string" ? v : ""
}

function seconds(v: unknown): number {
	return typeof v === "number" && Number.isFinite(v) && v >= 0 ? v : 0
}

function readCheck(v: unknown): ShuffleCredentialCheck | null {
	if (!isObj(v) || typeof v.id !== "string" || !v.id) return null
	return { id: v.id, label: str(v.label), valid: typeof v.valid === "boolean" ? v.valid : null }
}

function readApp(v: unknown): ShuffleCredentialApp | null {
	if (!isObj(v) || typeof v.app_id !== "string" || !v.app_id) return null
	const creds = Array.isArray(v.credentials) ? v.credentials.map(readCheck).filter((c): c is ShuffleCredentialCheck => c !== null) : []
	return {
		app_id: v.app_id,
		name: str(v.name),
		version: str(v.version),
		credential_required: typeof v.credential_required === "boolean" ? v.credential_required : null,
		credentials: creds,
		ready: typeof v.ready === "boolean" ? v.ready : null,
		credential_setup_url: typeof v.credential_setup_url === "string" && v.credential_setup_url ? v.credential_setup_url : null
	}
}

/** A re-check answer read defensively: only apps with an id, only credentials with an id, `valid` a boolean or null. */
export function readRecheckAnswer(data: unknown): ShuffleCredentialRecheckResponse {
	const d = isObj(data) ? data : {}
	const apps = Array.isArray(d.apps) ? d.apps.map(readApp).filter((a): a is ShuffleCredentialApp => a !== null) : []
	return {
		success: d.success === true,
		message: str(d.message),
		apps,
		checked_at: str(d.checked_at),
		cached: d.cached === true,
		next_recheck_in_seconds: seconds(d.next_recheck_in_seconds),
		catalogue_updated: d.catalogue_updated === true,
		shared: d.shared === true
	}
}

/**
 * The cached catalogue with the re-check's credentials in it (a new object; the input is never changed): a listed app
 * takes the answer's credentials (id and label only: `valid` is never stored in the catalogue) and its setup link; an
 * app the answer doesn't list has none (the answer lists every app that needs or has a credential).
 */
export function mergeRecheckIntoCatalogue(cat: ShuffleCatalogueResponse, answer: Pick<ShuffleCredentialRecheckResponse, "apps">): ShuffleCatalogueResponse {
	const byId = new Map(answer.apps.map(a => [a.app_id, a]))
	const apps = (Array.isArray(cat.apps) ? cat.apps : []).map(app => {
		const listed = byId.get(app.app_id)
		if (!listed) return { ...app, credentials: [], credential_setup_url: null }
		return {
			...app,
			credentials: listed.credentials.map(c => ({ id: c.id, label: c.label })),
			credential_setup_url: listed.credential_setup_url ?? null
		}
	})
	return { ...cat, apps }
}

export interface ValidityTag {
	word: "Valid" | "Not valid" | "Not checked"
	type: "success" | "error" | "default"
	icon: string
}

/** A credential's tag, from `valid` exactly as Shuffle sent it: true, false, or null (not checked). Never inferred. */
export function validityTag(valid: boolean | null): ValidityTag {
	if (valid === true) return { word: "Valid", type: "success", icon: "carbon:checkmark-filled" }
	if (valid === false) return { word: "Not valid", type: "error", icon: "carbon:warning-filled" }
	return { word: "Not checked", type: "default", icon: "carbon:help" }
}

/** Whether every saved credential failed Shuffle's last check: a non-empty list whose every `valid` is false. */
export function allCredentialsInvalid(list: readonly ShuffleCredentialCheck[] | null | undefined): boolean {
	return Array.isArray(list) && list.length > 0 && list.every(c => c.valid === false)
}

/** "Checked 14:05" in local time from the answer's `checked_at`; "" when the time can't be read. */
export function checkedAtText(iso: string | null | undefined): string {
	const ms = isoMs(iso)
	if (!Number.isFinite(ms)) return ""
	const d = new Date(ms)
	const hh = String(d.getHours()).padStart(2, "0")
	const mm = String(d.getMinutes()).padStart(2, "0")
	return `Checked ${hh}:${mm}`
}

export function countdownText(n: number): string {
	return `Re-check again in ${Math.max(0, Math.ceil(n))} s`
}

/** A failed request's text as the server wrote it: its `message` first, then `detail`, a timeout said as such. */
export function recheckErrorText(err: unknown, fallback: string): string {
	const e = isObj(err) ? err : {}
	if (e.code === "ECONNABORTED" || e.code === "ETIMEDOUT") return "The re-check timed out"
	const data = isObj(e.response) && isObj(e.response.data) ? e.response.data : null
	const msg = data && (data.message || data.detail)
	return typeof msg === "string" && msg.trim() ? msg : fallback
}

export type RecheckRefusal =
	| { kind: "shared"; message: string; retryAfterSeconds: null }
	| { kind: "rate_limited"; message: string; retryAfterSeconds: number }
	| { kind: "error"; message: string; retryAfterSeconds: number | null }

/**
 * A re-check failure: SB-1's shared org (hide the button for that customer), Shuffle rate-limiting (wait the body's
 * `retry_after_seconds`, else the Retry-After header, else 30 s), or anything else (its message; when the server
 * answered, a 30 s wait: it remembers the failure for its window and gives it back without asking Shuffle).
 */
export function recheckRefusal(err: unknown): RecheckRefusal {
	const shared = sharedOrgRefusal(err)
	if (shared !== null) return { kind: "shared", message: shared, retryAfterSeconds: null }
	const r = readApproveRefusal(err)
	const response = isObj(err) && isObj(err.response) ? err.response : null
	const data = response && isObj(response.data) ? response.data : null
	if (r.status === 503 || data?.code === RATE_LIMITED_CODE) {
		const wait = r.retryAfterSeconds ?? RECHECK_FALLBACK_SECONDS
		return { kind: "rate_limited", message: recheckErrorText(err, CREDENTIALS_RATE_LIMITED_TEXT), retryAfterSeconds: wait }
	}
	return { kind: "error", message: recheckErrorText(err, RECHECK_FAILED_TEXT), retryAfterSeconds: response ? RECHECK_FALLBACK_SECONDS : null }
}

// The copies of the control shown per catalogue handle, in the order they were shown. Every copy on one builder's
// catalogue shares one customer's re-check, so only one of them may say it aloud (ShuffleCredentialRecheck.vue's
// speaker: the copy clicked while it is shown, else the first shown). Keyed by the handle, so another catalogue (a
// test's, a later builder's) never counts these copies.
const shownCopies = new WeakMap<object, Set<string>>()

/** The reactive set of the control copies shown on this catalogue handle (by their ids). */
export function shownRecheckCopies(handle: object): Set<string> {
	let set = shownCopies.get(handle)
	if (!set) {
		set = reactive(new Set<string>())
		shownCopies.set(handle, set)
	}
	return set
}
