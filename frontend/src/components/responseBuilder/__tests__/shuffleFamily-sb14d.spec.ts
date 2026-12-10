/**
 * SB-14D: the frontend half of SB-14 (an org with sub-organizations counts as shared; an org whose family Shuffle
 * couldn't confirm fails closed, retryably).
 * - The frontend's copy of ORG_FAMILY_UNKNOWN, and the opening it shares with SHARED_ORG_UNCONFIRMED_ALLOWED, stay
 *   equal to domain/shuffle.py (parsed), and the validate issue and the client's 502 carry that text.
 * - isOrgUnconfirmed recognises that text (with a period, padded, or the opt-in one), never a shared org's.
 * - A status `{available: false, reason: ORG_FAMILY_UNKNOWN}` makes the Shuffle app (and every "any tool" app) a
 *   retryable notice in the server's words: never "Not available: ...", never a setup matter or "no Shuffle".
 * - `shared_reason` (the sub-organization texts, the opt-in "couldn't confirm" text) is shown exactly as sent.
 * - The datastore entries say ORG_FAMILY_UNKNOWN under the opt-in "couldn't confirm" state (the server refuses them).
 * - The approval card's shared-org kept text names an admin, not "its own Shuffle organization"; a 409
 *   `shuffle_check_failed` carrying ORG_FAMILY_UNKNOWN is a wait notice with a retry time.
 */
import type { CatalogEntry, CatalogModel } from "../catalog"
import { describe, expect, it } from "vitest"
import { classifyApproveRefusal, readApproveRefusal } from "@/views/responseBuilder/approvals"
import {
	SHUFFLE_CHECK_FAILED_TITLE,
	SHUFFLE_ORG_SHARED_KEPT_TEXT,
	SHUFFLE_WAIT_KEPT_TEXT,
	shuffleKeptText,
	waitNoticeTitle,
	waitShowsTime
} from "../approvalCard"
import { appBucket, buildCatalog, shuffleAppState, shuffleShared } from "../catalog"
import {
	isOrgUnconfirmed,
	isOrgWithSuborgs,
	ORG_FAMILY_UNKNOWN,
	ORG_SUBORGS_OPENING,
	ORG_UNCONFIRMED_OPENING,
	SHARED_ORG_STATUS,
	SHARED_ORG_SUBORGS,
	SHARED_ORG_TEXT,
	SHUFFLE_APP_ID
} from "../shuffle"
import { isCategoryAppId } from "../shuffleCategories"
import { CLIENT_PY, pyText, VALIDATE_PY } from "./fixtures/backendTexts"
import { fixtureSources, loaded } from "./fixtures/catalogSources"
import { CUSTOMER, nodeTypesWithShuffle, SHARED, SHARED_ALLOWED, sharedStatus, shuffleData, shuffleSources, shuffleState, statusAnswer } from "./fixtures/shuffle"
import { datastoreDefs } from "./fixtures/shuffleDatastore"

const SUBORGS = pyText("SHARED_ORG_SUBORGS")
const SUBORGS_ALLOWED = pyText("SHARED_ORG_SUBORGS_ALLOWED")
const UNCONFIRMED_ALLOWED = pyText("SHARED_ORG_UNCONFIRMED_ALLOWED")

/** The unconfirmed org as useCatalog keeps it: the status only, nothing listed. */
function unconfirmedData() {
	return shuffleData(CUSTOMER, { status: statusAnswer(false, ORG_FAMILY_UNKNOWN), catalogue: null, workflows: null, environments: null })
}

function expectRetryableNotice(statusText: string) {
	expect(statusText).toBe(ORG_FAMILY_UNKNOWN)
	for (const word of ["Not available", "not configured", SHARED_ORG_STATUS, "isn't set up", "no Shuffle"]) expect(statusText).not.toContain(word)
}

describe("the mirrors of SB-14's texts (drift)", () => {
	it("oRG_FAMILY_UNKNOWN is domain/shuffle.py's, word for word", () => {
		expect(ORG_FAMILY_UNKNOWN).toBe(pyText("ORG_FAMILY_UNKNOWN"))
	})

	it("the opening is shared by ORG_FAMILY_UNKNOWN and SHARED_ORG_UNCONFIRMED_ALLOWED, and no shared text", () => {
		expect(pyText("ORG_FAMILY_UNKNOWN").startsWith(ORG_UNCONFIRMED_OPENING)).toBe(true)
		expect(UNCONFIRMED_ALLOWED.startsWith(ORG_UNCONFIRMED_OPENING)).toBe(true)
		for (const name of ["SHARED_ORG", "SHARED_ORG_ALLOWED", "SHARED_ORG_SUBORGS", "SHARED_ORG_SUBORGS_ALLOWED"]) {
			expect(pyText(name).startsWith(ORG_UNCONFIRMED_OPENING), name).toBe(false)
		}
		// the fixtures' copies are the server's too
		expect(pyText("SHARED_ORG")).toBe(SHARED)
		expect(pyText("SHARED_ORG_ALLOWED")).toBe(SHARED_ALLOWED)
	})

	it("sHARED_ORG_SUBORGS is domain/shuffle.py's, and its opening is shared by the opt-in text only", () => {
		expect(SHARED_ORG_SUBORGS).toBe(SUBORGS)
		expect(SUBORGS.startsWith(ORG_SUBORGS_OPENING)).toBe(true)
		expect(SUBORGS_ALLOWED.startsWith(ORG_SUBORGS_OPENING)).toBe(true)
		for (const name of ["SHARED_ORG", "SHARED_ORG_ALLOWED", "ORG_FAMILY_UNKNOWN", "SHARED_ORG_UNCONFIRMED_ALLOWED"]) {
			expect(pyText(name).startsWith(ORG_SUBORGS_OPENING), name).toBe(false)
		}
	})

	it("validate's shuffle_org_unconfirmed and the client's family_unknown carry that text", () => {
		expect(VALIDATE_PY).toContain('"shuffle_org_unconfirmed": _shuffle.ORG_FAMILY_UNKNOWN + ".",')
		expect(CLIENT_PY).toContain('"family_unknown": S.ORG_FAMILY_UNKNOWN,')
	})
})

describe("isOrgUnconfirmed", () => {
	it("is true for the text, with a period, padded, and the opt-in one", () => {
		expect(isOrgUnconfirmed(ORG_FAMILY_UNKNOWN)).toBe(true)
		expect(isOrgUnconfirmed(`${ORG_FAMILY_UNKNOWN}.`)).toBe(true)
		expect(isOrgUnconfirmed(`  ${ORG_FAMILY_UNKNOWN}  `)).toBe(true)
		expect(isOrgUnconfirmed(UNCONFIRMED_ALLOWED)).toBe(true)
	})

	it("is false for anything else", () => {
		for (const v of [null, undefined, 42, {}, "", SHARED, SHARED_ALLOWED, SUBORGS, SUBORGS_ALLOWED, "Shuffle didn't answer"]) {
			expect(isOrgUnconfirmed(v)).toBe(false)
		}
	})
})

describe("isOrgWithSuborgs", () => {
	it("is true for both sub-organization texts, padded or with a period; false for anything else", () => {
		for (const v of [SUBORGS, SUBORGS_ALLOWED, `${SUBORGS}.`, `  ${SUBORGS_ALLOWED}  `]) expect(isOrgWithSuborgs(v)).toBe(true)
		for (const v of [null, undefined, 42, "", SHARED, SHARED_ALLOWED, ORG_FAMILY_UNKNOWN, UNCONFIRMED_ALLOWED]) expect(isOrgWithSuborgs(v)).toBe(false)
	})
})

describe("the Shuffle app when Shuffle couldn't confirm the org's family", () => {
	it("is a retryable notice in the server's words, with no shared reason", () => {
		const s = shuffleAppState(shuffleState({ data: unconfirmedData() }))
		expect(s.status).toBe("unknown")
		expectRetryableNotice(s.statusText)
		expect(s.retry).toBe("shuffle")
		expect(s).not.toHaveProperty("sharedReason")
	})

	it("buildCatalog's Shuffle app and every 'any tool' app read the same", () => {
		const model = buildCatalog(shuffleSources({ data: unconfirmedData() }))
		const app = model.apps.find(a => a.id === SHUFFLE_APP_ID)
		expect(app?.status).toBe("unknown")
		expectRetryableNotice(app?.statusText ?? "")
		expect(app?.retry).toBe("shuffle")
		expect(app?.sharedReason).toBeUndefined()
		const anyTool = model.apps.filter(a => isCategoryAppId(a.id))
		expect(anyTool.length).toBeGreaterThan(0)
		for (const a of anyTool) {
			expect(a.status).toBe("unknown")
			expectRetryableNotice(a.statusText)
			expect(a.retry).toBe("shuffle")
		}
	})

	it("any other unavailable reason keeps its own 'Not available: <reason>'", () => {
		const s = shuffleAppState(shuffleState({ data: shuffleData(CUSTOMER, { status: statusAnswer(false, "Shuffle didn't answer"), catalogue: null, workflows: null }) }))
		expect(s.status).toBe("not_configured")
		expect(s.statusText).toBe("Not available: Shuffle didn't answer")
		// SH11: every non-ready app is still under the coarse "Needs setup" tab
		expect(appBucket({ status: "unknown" })).toBe("needs_setup")
	})
})

describe("shared_reason is shown exactly as sent (SB-14's texts)", () => {
	it("a refused org with sub-organizations says the sub-organization text", () => {
		const state = shuffleState({ data: shuffleData(CUSTOMER, { status: sharedStatus(false, SUBORGS), catalogue: null, workflows: null, environments: null }) })
		expect(shuffleShared(state)).toEqual({ text: SUBORGS, usable: false })
		const app = buildCatalog(shuffleSources({ data: state.data })).apps.find(a => a.id === SHUFFLE_APP_ID)
		expect(app?.notes).toContain(SUBORGS)
		expect(app?.sharedReason).toBe(SUBORGS)
		expect(app?.statusText).toBe(SHARED_ORG_STATUS)
	})

	for (const [label, text] of [
		["sub-organizations, opt-in", SUBORGS_ALLOWED],
		["couldn't confirm, opt-in", UNCONFIRMED_ALLOWED]
	] as const) {
		it(`a usable org (${label}) is ready, its note as sent`, () => {
			const state = shuffleState({ data: shuffleData(CUSTOMER, { status: sharedStatus(true, text) }) })
			expect(shuffleShared(state)).toEqual({ text, usable: true })
			const app = buildCatalog(shuffleSources({ data: state.data })).apps.find(a => a.id === SHUFFLE_APP_ID)
			expect(app?.status).toBe("ready")
			expect(app?.notes).toContain(text)
		})
	}
})

describe("the datastore entries (SB-14D)", () => {
	function sources(data: ReturnType<typeof shuffleData>) {
		const nt = nodeTypesWithShuffle()
		nt.node_types = [...nt.node_types, ...datastoreDefs()]
		return fixtureSources({ nodeTypes: loaded(nt), shuffle: shuffleState({ data }) })
	}
	function datastore(model: CatalogModel): CatalogEntry[] {
		const app = model.apps.find(a => a.id === SHUFFLE_APP_ID)
		return (app?.entries ?? []).filter(e => e.groupPath[0] === "Datastore")
	}

	it("opt-in 'couldn't confirm': refused with ORG_FAMILY_UNKNOWN, as the server's validate says", () => {
		const ds = datastore(buildCatalog(sources(shuffleData(CUSTOMER, { status: sharedStatus(true, UNCONFIRMED_ALLOWED) }))))
		expect(ds).toHaveLength(3)
		for (const e of ds) {
			expect(e.available).toBe(false)
			expect(e.unavailableReason).toBe(ORG_FAMILY_UNKNOWN)
		}
	})

	it("opt-in shared: SB-1's text, unchanged", () => {
		for (const e of datastore(buildCatalog(sources(shuffleData(CUSTOMER, { status: sharedStatus(true) }))))) {
			expect(e.unavailableReason).toBe(SHARED_ORG_TEXT)
		}
	})

	it("opt-in sub-organizations: refused with SHARED_ORG_SUBORGS, as the server's validate says (never 'shared with other customers')", () => {
		const ds = datastore(buildCatalog(sources(shuffleData(CUSTOMER, { status: sharedStatus(true, SUBORGS_ALLOWED) }))))
		expect(ds).toHaveLength(3)
		for (const e of ds) {
			expect(e.available).toBe(false)
			expect(e.unavailableReason).toBe(SUBORGS)
			expect(e.unavailableReason).not.toContain("shared with other customers")
		}
	})

	it("a refused org with sub-organizations: the server's text", () => {
		const data = shuffleData(CUSTOMER, { status: sharedStatus(false, SUBORGS), catalogue: null, workflows: null, environments: null })
		for (const e of datastore(buildCatalog(sources(data)))) expect(e.unavailableReason).toBe(SUBORGS)
	})

	it("an unconfirmed status: the server's reason", () => {
		for (const e of datastore(buildCatalog(sources(unconfirmedData())))) expect(e.unavailableReason).toBe(ORG_FAMILY_UNKNOWN)
	})
})

describe("the approval card (SB-14D)", () => {
	it("the shared-org kept text names an admin, never 'its own Shuffle organization', and invites no quick retry", () => {
		expect(shuffleKeptText("shuffle_org_shared")).toBe(SHUFFLE_ORG_SHARED_KEPT_TEXT)
		expect(SHUFFLE_ORG_SHARED_KEPT_TEXT).toContain("an admin fixes this customer's Shuffle organization")
		expect(SHUFFLE_ORG_SHARED_KEPT_TEXT).not.toContain("its own Shuffle organization")
		expect(SHUFFLE_ORG_SHARED_KEPT_TEXT).not.toContain("try again")
		expect(SHUFFLE_ORG_SHARED_KEPT_TEXT).not.toContain("again later")
	})

	it("a 409 shuffle_check_failed carrying ORG_FAMILY_UNKNOWN is a wait notice with a retry time", () => {
		const now = Date.parse("2026-11-30T12:00:00Z")
		const err = Object.assign(new Error("refused"), {
			response: { status: 409, data: { success: false, message: ORG_FAMILY_UNKNOWN, code: "shuffle_check_failed" }, headers: {} }
		})
		const action = classifyApproveRefusal(readApproveRefusal(err), { runId: "r1", nodeId: "q1", selfApprove: false }, now)
		expect(action.kind).toBe("notice")
		if (action.kind !== "notice" || action.notice.kind !== "wait") throw new Error("not a wait notice")
		expect(action.notice.code).toBe("shuffle_check_failed")
		expect(action.notice.message).toBe(ORG_FAMILY_UNKNOWN)
		expect(action.notice.untilMs).toBe(now + 30_000)
		expect(waitNoticeTitle("shuffle_check_failed")).toBe(SHUFFLE_CHECK_FAILED_TITLE)
		expect(waitShowsTime("shuffle_check_failed")).toBe(true)
		expect(shuffleKeptText("shuffle_check_failed")).toBe(SHUFFLE_WAIT_KEPT_TEXT)
	})
})
