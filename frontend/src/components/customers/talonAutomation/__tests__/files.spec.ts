/**
 * Level 2's single files (talon-analyst plan AP-6f, SPEC D107): the words and the form behind
 * `TalonAutomationFiles`.
 * - `globProblem` agrees with CoPilot's `talon_file_paths.valid_glob` on every glob of the shared path
 *   vectors, and says what is wrong in words;
 * - the form's globs are the box's lines and the refused globs still stored, and reading a policy and
 *   saving it back changes nothing;
 * - an edit open while another admin saves is applied to what they saved, and never undoes it;
 * - a file runs in the stricter of its mode and what level 2 runs as;
 * - a Decisions row says where a file collection is.
 */
import type { TalonAutomationFileOs, TalonAutomationMode, TalonAutomationPolicy } from "@/api/endpoints/talonAutomation"
import { readFileSync } from "node:fs"
import { join } from "node:path"
import { describe, expect, it } from "vitest"
import { AUTOMATION_MODES, FILE_OSES } from "@/api/endpoints/talonAutomation"
import {
	fileRunsAs,
	filesChanged,
	filesForm,
	fileStateText,
	filesValid,
	formGlobs,
	GLOB_EXAMPLE,
	globErrors,
	globProblem,
	keptInvalid,
	MAX_GLOBS,
	rebaseFiles,
	runsAsText
} from "../files"

const DOWNLOADS = "C:\\Users\\*\\Downloads\\**"
const TEMP = "C:\\Windows\\Temp\\*"
/** Two lines in one stored glob: CoPilot never matches it, and each line alone would be a glob that does. */
const TWO_LINES = "C:\\Users\\*\nC:\\**"

function policy(over: Partial<TalonAutomationPolicy> = {}) {
	return {
		level_2_mode: "off",
		file_mode: "off",
		file_effective_mode: "off",
		file_allow_globs: null,
		file_invalid_globs: {},
		...over
	} as TalonAutomationPolicy
}

function form(of: TalonAutomationPolicy) {
	const read = filesForm(of)
	if (!read) throw new Error("the policy has no file mode")
	return read
}

describe("the check of a glob typed", () => {
	const vectors: { id: string; os: TalonAutomationFileOs; glob: string; valid: boolean }[] = JSON.parse(
		readFileSync(join(__dirname, "../../../../../../backend/tests/fixtures/talon_file_path_vectors.json"), "utf8")
	).globs

	it("takes and refuses every glob of the shared path vectors as CoPilot does", () => {
		expect(vectors.length).toBeGreaterThanOrEqual(64)
		const wrong = vectors.filter(({ os, glob, valid }) => (globProblem(os, glob) === null) !== valid)
		expect(wrong.map(({ id }) => id)).toEqual([])
	})

	it("takes the example each box shows", () => {
		for (const os of FILE_OSES) expect(globProblem(os, GLOB_EXAMPLE[os])).toBeNull()
	})

	it("says what is wrong, as the words after the line", () => {
		expect(globProblem("windows", "\\\\server\\share\\*")).toBe("must start with a drive, like C:\\")
		expect(globProblem("windows", "%TEMP%\\*")).toBe("must start with a drive, like C:\\")
		expect(globProblem("linux", "~/Downloads/*")).toBe("must start with /")
		expect(globProblem("windows", "C:\\Temp\\*\u202Etxt.exe")).toBe("has an invisible or look-alike character")
		expect(globProblem("windows", "C:\\Temp\\*, C:\\Users\\*")).toContain("one glob per line")
		expect(globProblem("windows", "C:\\Temp\\*.{exe,dll}")).toContain("one glob per line")
		expect(globProblem("linux", "/tmp/[ab]*")).toContain("the wildcards are *, ** and ?")
		expect(globProblem("windows", "C:\\Temp\\")).toContain("add a file name, * or **")
		expect(globProblem("windows", "C:\\Temp\\**.exe")).toContain("** stands for whole folders")
		expect(globProblem("windows", "C:\\PROGRA~1\\*")).toContain("write the full name")
	})
})

describe("the files form", () => {
	it("is absent for a CoPilot that answers no file mode", () => {
		expect(filesForm(policy({ file_mode: undefined }))).toBeNull()
	})

	it("reads a policy and gives back the same globs: nothing changed, nothing to fix", () => {
		for (const read of [
			policy(),
			policy({ file_allow_globs: {} }),
			policy({ file_allow_globs: { windows: [], linux: [] } }),
			policy({ file_allow_globs: { windows: [TEMP, DOWNLOADS], linux: ["/opt/*"] } }),
			// White space CoPilot stored is part of its glob.
			policy({ file_allow_globs: { windows: ["C:\\Temp\\a "] } }),
			policy({
				file_allow_globs: { windows: [DOWNLOADS, TWO_LINES] },
				file_invalid_globs: { windows: [TWO_LINES] }
			})
		]) {
			expect(filesChanged(read, form(read))).toBe(false)
			expect(filesValid(read, form(read))).toBe(true)
		}
	})

	it("takes one glob per line: white space around one and empty lines dropped, each once, sorted", () => {
		const read = policy()
		const edited = { ...form(read), text: { windows: `  ${TEMP}\r\n\n${DOWNLOADS}\t\n${TEMP}\n`, linux: "" } }
		expect(formGlobs(read, edited)).toEqual({ windows: [DOWNLOADS, TEMP], linux: [] })
		expect(filesChanged(read, edited)).toBe(true)
		expect(filesValid(read, edited)).toBe(true)
	})

	it("names each wrong line by its number in the box, and can't be saved", () => {
		const read = policy({ file_allow_globs: { windows: [DOWNLOADS] } })
		const edited = { ...form(read), text: { windows: `${DOWNLOADS}\n\nTemp\\*\nC:\\a[1]`, linux: "" } }
		expect(globErrors(read, edited, "windows")).toEqual([
			{ line: 3, glob: "Temp\\*", problem: "must start with a drive, like C:\\" },
			{ line: 4, glob: "C:\\a[1]", problem: "has a bracket or a brace: the wildcards are *, ** and ?" }
		])
		expect(globErrors(read, edited, "linux")).toEqual([])
		expect(filesValid(read, edited)).toBe(false)
	})

	it("keeps a refused glob out of the box, sends it back as stored, and takes it off when asked", () => {
		const read = policy({
			file_allow_globs: { windows: [DOWNLOADS, TWO_LINES] },
			file_invalid_globs: { windows: [TWO_LINES] }
		})
		const untouched = form(read)
		expect(untouched.text.windows).toBe(DOWNLOADS)
		expect(keptInvalid(read, untouched, "windows")).toEqual([TWO_LINES])
		// Another edit leaves it stored, as one glob.
		const added = { ...untouched, text: { ...untouched.text, windows: `${DOWNLOADS}\n${TEMP}` } }
		expect(formGlobs(read, added).windows).toEqual([DOWNLOADS, TEMP, TWO_LINES].sort())
		expect(filesValid(read, added)).toBe(true)

		const removed = { ...untouched, removed: { windows: [TWO_LINES], linux: [] } }
		expect(keptInvalid(read, removed, "windows")).toEqual([])
		expect(formGlobs(read, removed).windows).toEqual([DOWNLOADS])
		expect(filesChanged(read, removed)).toBe(true)
	})

	it(`stores at most ${MAX_GLOBS} per system, the refused ones counted`, () => {
		const lines = (count: number) => Array.from({ length: count }, (_, n) => `C:\\Temp\\${n}`).join("\n")
		const read = policy({
			file_allow_globs: { windows: [TWO_LINES] },
			file_invalid_globs: { windows: [TWO_LINES] }
		})
		const full = { ...form(read), text: { windows: lines(MAX_GLOBS - 1), linux: "" } }
		expect(filesValid(read, full)).toBe(true)
		expect(filesValid(read, { ...full, text: { ...full.text, windows: lines(MAX_GLOBS) } })).toBe(false)
	})

	it("an edited mode alone is a change", () => {
		const read = policy()
		expect(filesChanged(read, { ...form(read), mode: "shadow" })).toBe(true)
	})
})

describe("an edit open while another admin saves", () => {
	const PROGRAMS = "C:\\ProgramData\\*.exe"
	const before = policy({ file_mode: "auto", file_allow_globs: { windows: [DOWNLOADS, TEMP] } })
	const typed = (windows: string) => ({ ...form(before), text: { windows, linux: "" } })

	it("takes what they saved where this admin changed nothing", () => {
		const after = policy({ file_mode: "off", file_allow_globs: { windows: [TEMP] } })
		const rebased = rebaseFiles(before, form(before), after)
		expect(rebased).toEqual(form(after))
		expect(rebased && filesChanged(after, rebased)).toBe(false)
	})

	it("applies this admin's own globs to theirs, and never brings back one they took off", () => {
		// They took TEMP off and added D:\\*; this admin takes DOWNLOADS off and adds PROGRAMS.
		const after = policy({ file_mode: "off", file_allow_globs: { windows: [DOWNLOADS, "D:\\*"] } })
		const rebased = rebaseFiles(before, typed(`${TEMP}\n${PROGRAMS}`), after)
		expect(rebased?.text.windows).toBe(`${PROGRAMS}\nD:\\*`)
		expect(rebased?.mode).toBe("off")
	})

	it("keeps the mode this admin chose, and their box as typed while its stored globs are the same", () => {
		const after = policy({ file_mode: "off", file_allow_globs: { windows: [TEMP, DOWNLOADS], linux: ["/opt/*"] } })
		const rebased = rebaseFiles(before, { ...typed(`${DOWNLOADS}\n\nC:\\Pro`), mode: "shadow" }, after)
		expect(rebased).toMatchObject({
			mode: "shadow",
			text: { windows: `${DOWNLOADS}\n\nC:\\Pro`, linux: "/opt/*" }
		})
	})

	it("keeps a refused glob off once this admin took it off", () => {
		const refused = { file_invalid_globs: { windows: [TWO_LINES] } }
		const read = policy({ file_allow_globs: { windows: [TWO_LINES] }, ...refused })
		const after = policy({ file_allow_globs: { windows: [TEMP, TWO_LINES] }, ...refused })
		const rebased = rebaseFiles(read, { ...form(read), removed: { windows: [TWO_LINES], linux: [] } }, after)
		expect(rebased && formGlobs(after, rebased).windows).toEqual([TEMP])
		expect(rebaseFiles(read, form(read), after)).toEqual(form(after))
	})

	it("starts from what is stored when there was no form, and has none without a file mode", () => {
		expect(rebaseFiles(null, null, before)).toEqual(form(before))
		expect(rebaseFiles(before, form(before), policy({ file_mode: undefined }))).toBeNull()
	})
})

describe("the mode a file runs in", () => {
	const level2 = (
		target: TalonAutomationMode,
		effective: TalonAutomationMode,
		file: Partial<TalonAutomationPolicy>
	) =>
		policy({
			level_2_mode: target,
			level_gates: [{ level: 2, effective_mode: effective }] as TalonAutomationPolicy["level_gates"],
			...file
		})

	it("is CoPilot's answer while neither choice is edited", () => {
		const saved = level2("auto", "propose", { file_mode: "auto", file_effective_mode: "propose" })
		expect(fileRunsAs(saved, "auto", "auto")).toBe("propose")
		expect(runsAsText("auto", "propose")).toBe(
			"Runs as propose: level 2 runs as propose, and a file runs in the stricter of the two modes."
		)
	})

	it("is the stricter of the file mode chosen and what level 2 runs as", () => {
		const earned = level2("auto", "auto", { file_mode: "off", file_effective_mode: "off" })
		for (const mode of AUTOMATION_MODES) expect(fileRunsAs(earned, "auto", mode)).toBe(mode)
		const demoted = level2("auto", "propose", { file_mode: "off", file_effective_mode: "off" })
		expect(fileRunsAs(demoted, "auto", "auto")).toBe("propose")
		expect(fileRunsAs(demoted, "auto", "shadow")).toBe("shadow")
	})

	it("counts level 2's own unsaved choice, whose auto runs as propose until the gate gives it", () => {
		const saved = level2("off", "off", { file_mode: "auto", file_effective_mode: "off" })
		expect(fileRunsAs(saved, "off", "auto")).toBe("off")
		expect(fileRunsAs(saved, "shadow", "auto")).toBe("shadow")
		expect(fileRunsAs(saved, "auto", "auto")).toBe("propose")
	})

	it("says nothing when a file runs in the mode chosen, and why nothing happens while level 2 is off", () => {
		expect(runsAsText("shadow", "shadow")).toBeNull()
		expect(runsAsText("off", "off")).toBeNull()
		expect(runsAsText("auto", "off")).toBe("Level 2 is off, so no file is collected or recorded.")
	})
})

describe("where a file collection is", () => {
	const state = (
		file_state: string | null | undefined,
		code: string | null = null,
		file_sha256: string | null = null
	) => fileStateText({ file_state, code, file_sha256 })

	it("says nothing for a dry run, or a start that never started", () => {
		expect(state(null)).toBeNull()
		expect(state(undefined)).toBeNull()
	})

	it("says each of CoPilot's states in words, with the code where there is more than one", () => {
		expect(state("pending")).toBe("Being collected")
		expect(state("finishing")).toBe("Being collected")
		expect(state("collected", null, "ab")).toBe("Collected into the host's data store")
		expect(state("not_found", "FILE_NOT_FOUND")).toBe("Not collected: no such file on the host")
		expect(state("too_large", "FILE_TOO_LARGE")).toBe("Not collected: larger than 50 MB")
		expect(state("mismatch", "FILE_SIZE_MISMATCH")).toBe(
			"Discarded: what Velociraptor collected wasn't exactly this file (FILE_SIZE_MISMATCH)"
		)
		expect(state("failed", "FILE_TIMED_OUT")).toBe("Not collected: the collection failed (FILE_TIMED_OUT)")
		expect(state("failed", "FILE_STOPPED")).toBe("Not collected: stopped, the settings no longer allowed it")
		expect(state("a_later_state")).toBe("a_later_state")
	})

	it("after 30 days, says a kept file was deleted, and nothing was for one that wasn't kept", () => {
		expect(state("deleted", null, "ab")).toBe("Deleted after 30 days")
		expect(state("deleted", "FILE_NOT_FOUND")).toBe("Not collected (FILE_NOT_FOUND)")
	})
})
