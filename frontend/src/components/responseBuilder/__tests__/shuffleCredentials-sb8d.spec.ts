/**
 * SB-8D: the credential re-check's pure half. The answer is merged into the cached catalogue by app id (unlisted apps
 * emptied, no `valid` stored, the input untouched), each credential's validity is tagged as Shuffle sent it (never
 * inferred), and a refusal is read as the server wrote it: `message` before `detail`, a 503's wait from the body's
 * `retry_after_seconds` before the Retry-After header, SB-1's shared text for a 409.
 */
import type { ShuffleCatalogueResponse } from "@/types/playbooks.d"
import { describe, expect, it } from "vitest"
import {
	ALL_INVALID_TEXT,
	allCredentialsInvalid,
	checkedAtText,
	countdownText,
	CREDENTIAL_ISSUE_CODES,
	CREDENTIALS_RATE_LIMITED_TEXT,
	mergeRecheckIntoCatalogue,
	readRecheckAnswer,
	RECHECK_FAILED_TEXT,
	recheckErrorText,
	recheckRefusal,
	validityTag
} from "../shuffleCredentials"
import { catalogueAnswer, SHARED, sharedRefusal } from "./fixtures/shuffle"

function httpError(status: number, data: unknown, headers: Record<string, string> = {}) {
	return Object.assign(new Error(`Request failed with status code ${status}`), { response: { status, data, headers } })
}

function catalogue(): ShuffleCatalogueResponse {
	const cat = catalogueAnswer()
	cat.apps = cat.apps.map(a =>
		a.app_id === "app-thehive"
			? { ...a, credentials: [], credential_setup_url: "https://shuffle.example/apps/authentication" }
			: { ...a, credentials: [{ id: "w-old", label: "Wazuh old" }] }
	)
	return cat
}

describe("mergeRecheckIntoCatalogue", () => {
	it("replaces a listed app's credentials and setup link by app id, and empties every app not listed", () => {
		const before = catalogue()
		const snapshot = JSON.stringify(before)
		const answer = readRecheckAnswer({
			apps: [
				{
					app_id: "app-thehive",
					name: "TheHive 5",
					credential_required: true,
					credentials: [{ id: "cred-9", label: "TheHive new", valid: true }],
					credential_setup_url: null
				}
			]
		})
		const merged = mergeRecheckIntoCatalogue(before, answer)
		const hive = merged.apps.find(a => a.app_id === "app-thehive")
		const wazuh = merged.apps.find(a => a.app_id === "app-wazuh")
		expect(hive?.credentials).toEqual([{ id: "cred-9", label: "TheHive new" }])
		expect(hive?.credential_setup_url).toBeNull()
		// the catalogue's own facts are kept (the answer's `credential_required` is never written over them)
		expect(hive?.credential_required).toBe(true)
		expect(hive?.actions?.length).toBe(3)
		expect(wazuh?.credentials).toEqual([])
		expect(wazuh?.credential_setup_url).toBeNull()
		// `valid` is never stored in the catalogue
		expect(JSON.stringify(merged)).not.toContain("valid")
		// the input is not changed
		expect(JSON.stringify(before)).toBe(snapshot)
		expect(merged).not.toBe(before)
		expect(merged.apps).not.toBe(before.apps)
	})

	it("keeps a listed app's setup link while one is still needed", () => {
		const answer = readRecheckAnswer({ apps: [{ app_id: "app-thehive", credentials: [], credential_setup_url: "https://shuffle.example/x" }] })
		const merged = mergeRecheckIntoCatalogue(catalogue(), answer)
		expect(merged.apps[0].credentials).toEqual([])
		expect(merged.apps[0].credential_setup_url).toBe("https://shuffle.example/x")
	})
})

describe("validity tags", () => {
	it("says Valid, Not valid or Not checked from the value as sent, never inferred", () => {
		expect(validityTag(true).word).toBe("Valid")
		expect(validityTag(true).type).toBe("success")
		expect(validityTag(false).word).toBe("Not valid")
		expect(validityTag(false).type).toBe("error")
		expect(validityTag(null).word).toBe("Not checked")
		expect(validityTag(null).type).toBe("default")
	})

	it("reads a non-boolean `valid` as not checked", () => {
		const a = readRecheckAnswer({ apps: [{ app_id: "x", credentials: [{ id: "1", label: "a", valid: "true" }, { id: "2", label: "b" }, { id: "3", label: "c", valid: 0 }] }] })
		expect(a.apps[0].credentials.map(c => c.valid)).toEqual([null, null, null])
	})

	it("warns only when every saved credential failed its last check", () => {
		expect(allCredentialsInvalid([])).toBe(false)
		expect(allCredentialsInvalid(null)).toBe(false)
		expect(allCredentialsInvalid([{ id: "1", label: "a", valid: false }, { id: "2", label: "b", valid: true }])).toBe(false)
		expect(allCredentialsInvalid([{ id: "1", label: "a", valid: false }, { id: "2", label: "b", valid: null }])).toBe(false)
		expect(allCredentialsInvalid([{ id: "1", label: "a", valid: false }, { id: "2", label: "b", valid: false }])).toBe(true)
		expect(ALL_INVALID_TEXT).toBe("Shuffle reports this credential failed its last check")
	})
})

describe("texts", () => {
	it("says 'Checked HH:MM' in local time from an aware ISO time, and nothing for an unreadable one", () => {
		const iso = "2026-11-26T14:05:00Z"
		const d = new Date(Date.parse(iso))
		const hh = String(d.getHours()).padStart(2, "0")
		const mm = String(d.getMinutes()).padStart(2, "0")
		expect(checkedAtText(iso)).toBe(`Checked ${hh}:${mm}`)
		expect(checkedAtText("not a time")).toBe("")
		expect(checkedAtText("")).toBe("")
		expect(checkedAtText(null)).toBe("")
	})

	it("counts down in whole seconds", () => {
		expect(countdownText(25)).toBe("Re-check again in 25 s")
		expect(countdownText(0.2)).toBe("Re-check again in 1 s")
	})

	it("lists the three credential issue codes only", () => {
		expect([...CREDENTIAL_ISSUE_CODES].sort()).toEqual(["shuffle_credential_needed", "shuffle_credential_none", "shuffle_credential_required"])
		expect(CREDENTIAL_ISSUE_CODES.has("shuffle_credential_invalid")).toBe(false)
	})
})

describe("readRecheckAnswer", () => {
	it("keeps only what it can read", () => {
		expect(readRecheckAnswer(null)).toEqual({
			success: false,
			message: "",
			apps: [],
			checked_at: "",
			cached: false,
			next_recheck_in_seconds: 0,
			catalogue_updated: false,
			shared: false
		})
		const a = readRecheckAnswer({
			success: true,
			message: 7,
			apps: [null, "x", { app_id: "" }, { app_id: "ok", credentials: [null, { id: "" }, { id: "c", label: 3 }] }],
			next_recheck_in_seconds: -5,
			cached: "yes"
		})
		expect(a.message).toBe("")
		expect(a.apps).toHaveLength(1)
		expect(a.apps[0].credentials).toEqual([{ id: "c", label: "", valid: null }])
		expect(a.next_recheck_in_seconds).toBe(0)
		expect(a.cached).toBe(false)
		expect(readRecheckAnswer({ next_recheck_in_seconds: Number.POSITIVE_INFINITY }).next_recheck_in_seconds).toBe(0)
	})
})

describe("recheckRefusal", () => {
	it("a 503 waits the body's retry_after_seconds before the header's", () => {
		const r = recheckRefusal(httpError(503, { success: false, message: "busy now", code: "shuffle_rate_limited", retry_after_seconds: 12 }, { "retry-after": "40" }))
		expect(r).toEqual({ kind: "rate_limited", message: "busy now", retryAfterSeconds: 12 })
	})

	it("a 503 without the body's wait takes the Retry-After header, and the fixed text without a message", () => {
		const r = recheckRefusal(httpError(503, { success: false, code: "shuffle_rate_limited" }, { "retry-after": "40" }))
		expect(r).toEqual({ kind: "rate_limited", message: CREDENTIALS_RATE_LIMITED_TEXT, retryAfterSeconds: 40 })
		expect(recheckRefusal(httpError(503, {})).retryAfterSeconds).toBe(30)
	})

	it("a shared organization's 409 is SB-1's text", () => {
		expect(recheckRefusal(sharedRefusal())).toEqual({ kind: "shared", message: SHARED, retryAfterSeconds: null })
	})

	it("any other failure reads `message` before `detail`, then `detail`, then the fallback", () => {
		// the server answered: it remembers the failure for its 30 s window, so the control waits that long
		expect(recheckRefusal(httpError(502, { message: "the message", detail: "the detail" }))).toEqual({ kind: "error", message: "the message", retryAfterSeconds: 30 })
		// no answer at all (a dropped connection, a timeout): nothing is remembered, no wait
		expect(recheckRefusal(new Error("network")).retryAfterSeconds).toBeNull()
		expect(recheckRefusal(Object.assign(new Error("t"), { code: "ECONNABORTED" })).retryAfterSeconds).toBeNull()
		expect(recheckRefusal(httpError(502, { detail: "the detail" })).message).toBe("the detail")
		expect(recheckRefusal(httpError(500, {})).message).toBe(RECHECK_FAILED_TEXT)
		expect(recheckRefusal(new Error("network")).message).toBe(RECHECK_FAILED_TEXT)
		expect(recheckErrorText(Object.assign(new Error("t"), { code: "ECONNABORTED" }), "x")).toBe("The re-check timed out")
	})
})
