/**
 * The backend's own source, read so a spec compares the builder's copies of its fixed texts with the originals (never a
 * hand-made copy that could drift): domain/shuffle.py, domain/validate.py and services/shuffle_client.py for the Shuffle
 * specs, and (RB-29D) result_bounds.py's cut notes and executor.py's prompt-answer 503 texts.
 */
import { readFileSync } from "node:fs"
import { join } from "node:path"

const PLAYBOOKS = join(__dirname, "../../../../../../backend/app/playbooks")
export const SHUFFLE_PY = readFileSync(join(PLAYBOOKS, "domain/shuffle.py"), "utf8").replace(/\r\n/g, "\n")
export const VALIDATE_PY = readFileSync(join(PLAYBOOKS, "domain/validate.py"), "utf8").replace(/\r\n/g, "\n")
export const CLIENT_PY = readFileSync(join(PLAYBOOKS, "services/shuffle_client.py"), "utf8").replace(/\r\n/g, "\n")
export const RESULT_BOUNDS_PY = readFileSync(join(PLAYBOOKS, "domain/result_bounds.py"), "utf8").replace(/\r\n/g, "\n")
export const EXECUTOR_PY = readFileSync(join(PLAYBOOKS, "services/executor.py"), "utf8").replace(/\r\n/g, "\n")
/** PB-5: domain/prompt_expiry.py, the expired prompt's fixed texts. */
export const PROMPT_EXPIRY_PY = readFileSync(join(PLAYBOOKS, "domain/prompt_expiry.py"), "utf8").replace(/\r\n/g, "\n")

/** The right-hand side of `NAME = ...` (a parenthesised block up to its closing line, else the rest of the line). */
function rhs(src: string, name: string): string {
	const m = new RegExp(String.raw`^${name}(?:\s*:[^=\n]*)?\s*=\s*(.*)$`, "m").exec(src)
	if (!m) throw new Error(`${name} not found`)
	if (m[1].trim() !== "(") return m[1]
	const start = (m.index ?? 0) + m[0].length
	const end = src.indexOf("\n)", start)
	if (end < 0) throw new Error(`${name}: no closing parenthesis`)
	return src.substring(start, end)
}

/**
 * The text of a top-level string constant `NAME = "..."` or `NAME = ("..." "...")` (implicit concatenation, unescaped),
 * read from `src` (domain/shuffle.py by default). Throws when it is gone.
 */
export function pyText(name: string, src: string = SHUFFLE_PY): string {
	const text = rhs(src, name)
	const parts = [...text.matchAll(/"((?:[^"\\]|\\.)*)"/g)].map(m => m[1].replace(/\\(.)/g, "$1"))
	if (!parts.length) throw new Error(`${name}: no string`)
	return parts.join("")
}

/** The value of a top-level one-line `NAME = "text"` assignment, or null when there is none. */
export function constant(source: string, name: string): string | null {
	const m = source.match(new RegExp(String.raw`^${name}\s*=\s*"([^"\n]*)"`, "m"))
	return m ? m[1] : null
}

/** RB-29D: result_bounds.py `TEXT_CUT_NOTE`, what a cut summary or error ends with. */
export const BACKEND_TEXT_CUT_NOTE = pyText("TEXT_CUT_NOTE", RESULT_BOUNDS_PY)
/** RB-29D: result_bounds.py `RESULT_CUT_NOTE`. */
export const BACKEND_RESULT_CUT_NOTE = pyText("RESULT_CUT_NOTE", RESULT_BOUNDS_PY)
/** RB-29D: result_bounds.py `RESULT_UNSTORABLE_NOTE`. */
export const BACKEND_RESULT_UNSTORABLE_NOTE = pyText("RESULT_UNSTORABLE_NOTE", RESULT_BOUNDS_PY)
/** RB-29D: executor.py `PROMPT_NOT_SAVED`: a 503, the claim released, the prompt still waiting. */
export const BACKEND_PROMPT_NOT_SAVED = pyText("PROMPT_NOT_SAVED", EXECUTOR_PY)
/** RB-29D: executor.py `PROMPT_MAYBE_NOT_SAVED`: a 503, the claim not released (the row stays running). */
export const BACKEND_PROMPT_MAYBE_NOT_SAVED = pyText("PROMPT_MAYBE_NOT_SAVED", EXECUTOR_PY)
