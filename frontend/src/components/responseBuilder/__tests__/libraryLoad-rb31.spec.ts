/**
 * RB-31: what the playbook library's read left, as the Library drawer and the sub-playbook picker show it: a failure
 * with nothing held says why (the server's message, hidden characters marked) and is never an empty list; a failed
 * re-read over a list held says it couldn't refresh; a read in flight with nothing held is "loading"; only a held
 * answer can be empty; and no state at all (an older context) reads exactly as before.
 */
import { describe, expect, it } from "vitest"
import {
	asSentence,
	LIBRARY_LOAD_FAILED,
	LIBRARY_READ_FALLBACK,
	LIBRARY_REFRESH_FAILED,
	LIBRARY_STALE_NOTE,
	libraryLoadLine,
	libraryLoadView
} from "../libraryLoad"

describe("libraryLoadView (RB-31)", () => {
	it("reads as answered with no state (an older builder context)", () => {
		expect(libraryLoadView(undefined)).toEqual({ loadingFirst: false, error: null, stale: null, answered: true, retrying: false })
		expect(libraryLoadView(null)).toEqual({ loadingFirst: false, error: null, stale: null, answered: true, retrying: false })
	})

	it("is loading while the first read is in flight and nothing is held", () => {
		expect(libraryLoadView({ held: false, loading: true, error: null })).toEqual({
			loadingFirst: true,
			error: null,
			stale: null,
			answered: false,
			retrying: false
		})
	})

	it("keeps the failure (and its Retry, retrying) while a Retry is in flight, never a bare loading line", () => {
		const v = libraryLoadView({ held: false, loading: true, error: "DB down" })
		expect(v.error).toBe(`${LIBRARY_LOAD_FAILED}: DB down`)
		expect(v.loadingFirst).toBe(false)
		expect(v.retrying).toBe(true)
		expect(libraryLoadView({ held: false, loading: false, error: "DB down" }).retrying).toBe(false)
	})

	it("says why with the server's message when the read failed and nothing is held, never answered", () => {
		const v = libraryLoadView({ held: false, loading: false, error: "Database unavailable" })
		expect(v.error).toBe(`${LIBRARY_LOAD_FAILED}: Database unavailable`)
		expect(v.answered).toBe(false)
		expect(v.stale).toBeNull()
	})

	it("marks hidden characters in the server's message", () => {
		const v = libraryLoadView({ held: false, loading: false, error: "bad‮txt.exe" })
		expect(v.error).toBe(`${LIBRARY_LOAD_FAILED}: bad⟨U+202E⟩txt.exe`)
	})

	it("says the prefix alone when the reason is only the fixed fallback (or empty)", () => {
		expect(libraryLoadView({ held: false, loading: false, error: LIBRARY_READ_FALLBACK }).error).toBe(`${LIBRARY_LOAD_FAILED}.`)
		expect(libraryLoadLine(LIBRARY_LOAD_FAILED, "   ")).toBe(`${LIBRARY_LOAD_FAILED}.`)
	})

	it("says it couldn't refresh when a list is held and the re-read failed, never the error", () => {
		const v = libraryLoadView({ held: true, loading: false, error: "Timed out after 60 s" })
		expect(v.error).toBeNull()
		// the server's reason is closed with a full stop, so it never runs into the next sentence
		expect(v.stale).toBe("Couldn't refresh the playbook library: Timed out after 60 s. The list shown is from the last successful read.")
		expect(v.stale).toBe(`${LIBRARY_REFRESH_FAILED}: Timed out after 60 s. ${LIBRARY_STALE_NOTE}`)
		expect(v.answered).toBe(true)
		// while the re-read is in flight the note stays, its Retry retrying
		const inFlight = libraryLoadView({ held: true, loading: true, error: "Timed out after 60 s" })
		expect(inFlight.stale).toBe(v.stale)
		expect(inFlight.retrying).toBe(true)
	})

	it("never doubles the server's own closing punctuation, and the fallback reads as one sentence", () => {
		expect(libraryLoadView({ held: true, loading: false, error: "Failed to list playbooks." }).stale).toBe(
			`${LIBRARY_REFRESH_FAILED}: Failed to list playbooks. ${LIBRARY_STALE_NOTE}`
		)
		expect(libraryLoadView({ held: true, loading: false, error: "Is the server up?" }).stale).toBe(
			`${LIBRARY_REFRESH_FAILED}: Is the server up? ${LIBRARY_STALE_NOTE}`
		)
		expect(libraryLoadView({ held: true, loading: false, error: LIBRARY_READ_FALLBACK }).stale).toBe(`${LIBRARY_REFRESH_FAILED}. ${LIBRARY_STALE_NOTE}`)
		expect(asSentence("a")).toBe("a.")
		expect(asSentence("a!")).toBe("a!")
	})

	it("is answered without any line for a successful answer", () => {
		expect(libraryLoadView({ held: true, loading: false, error: null })).toEqual({
			loadingFirst: false,
			error: null,
			stale: null,
			answered: true,
			retrying: false
		})
	})

	it("neither answered nor failing when never asked", () => {
		expect(libraryLoadView({ held: false, loading: false, error: null })).toEqual({
			loadingFirst: false,
			error: null,
			stale: null,
			answered: false,
			retrying: false
		})
	})
})
