/**
 * RB-29D: the builder's copies of the backend's RB-29 texts (a cut result's note, the prompt answer that wasn't saved)
 * follow the backend's own source, and the respond route still answers a failed save with both 503 texts.
 */
import { describe, expect, it } from "vitest"
import { PROMPT_NOT_SAVED_TEXT } from "../promptCard"
import { RESULT_CUT_NOTE } from "../resultShape"
import {
	BACKEND_PROMPT_MAYBE_NOT_SAVED,
	BACKEND_PROMPT_NOT_SAVED,
	BACKEND_RESULT_CUT_NOTE,
	BACKEND_TEXT_CUT_NOTE,
	EXECUTOR_PY,
	RESULT_BOUNDS_PY
} from "./fixtures/backendTexts"

describe("the builder's RB-29 copies follow the backend's texts (RB-29D)", () => {
	it("the result-cut note follows result_bounds.py RESULT_CUT_NOTE", () => {
		expect(RESULT_CUT_NOTE).toBe(BACKEND_RESULT_CUT_NOTE)
	})

	it("the unsaved-answer text follows executor.py PROMPT_NOT_SAVED", () => {
		expect(PROMPT_NOT_SAVED_TEXT).toBe(BACKEND_PROMPT_NOT_SAVED)
	})

	it("the respond route still answers an unsaved answer 503 with PROMPT_NOT_SAVED or PROMPT_MAYBE_NOT_SAVED", () => {
		const line = EXECUTOR_PY.split("\n").find(l => l.includes("status_code=503") && l.includes("PROMPT_NOT_SAVED"))
		expect(line, "the 503 raise in executor.py").toBeDefined()
		expect(line).toContain("PROMPT_MAYBE_NOT_SAVED")
		expect(BACKEND_PROMPT_MAYBE_NOT_SAVED.length).toBeGreaterThan(0)
	})

	it("a cut summary or error still ends with the backend's fixed note, and a cut result still carries result_cut", () => {
		expect(BACKEND_TEXT_CUT_NOTE).toBe(" [cut to its size limit]")
		expect(RESULT_BOUNDS_PY).toMatch(/"note": note, "limit_bytes": cap, "shortened": shortened/)
		expect(RESULT_BOUNDS_PY).toMatch(/list_note = \{"field": list_name, "kept": kept, "of": len\(list_value\)\}/)
	})
})
