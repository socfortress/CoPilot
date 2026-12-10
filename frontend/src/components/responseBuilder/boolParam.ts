// D32: a Velociraptor artifact's bool parameter as the block's configuration shows it, pure so the specs pin it
// without mounting. An unset parameter is collected with the artifact's own default, so the control reads that
// default ("On (default)") instead of a switch that says Off while the collection runs with it on. Three choices:
// Default leaves the parameter unset, On writes 'true' and Off writes 'false', exactly as the switch wrote them.

/** What each choice writes into the block's `parameters` (an empty value is dropped there, so Default stays unset). */
export const BOOL_CHOICE_VALUE = { default: "", on: "true", off: "false" } as const

export type BoolChoice = keyof typeof BOOL_CHOICE_VALUE

const TRUE_WORDS: ReadonlySet<string> = new Set(["true", "y", "yes", "1"])
const FALSE_WORDS: ReadonlySet<string> = new Set(["false", "n", "no", "0"])

/** A bool as Velociraptor spells it: `true`, or 'true' / 'y' / 'yes' / '1' in any case; false likewise; else null. */
export function parseBoolWord(v: unknown): boolean | null {
	if (v === true) return true
	if (v === false) return false
	if (typeof v !== "string") return null
	const w = v.trim().toLowerCase()
	if (TRUE_WORDS.has(w)) return true
	if (FALSE_WORDS.has(w)) return false
	return null
}

export interface BoolParamView {
	/** The choice pressed: `default` while unset, `on` / `off` for an explicit value, null for one that is neither. */
	choice: BoolChoice | null
	/** Whether the collection runs with the parameter on. */
	on: boolean
	/** What the artifact's default reads as (null when it declares none, or one that isn't a bool word). */
	defaultOn: boolean | null
	/** The Default choice's label, naming what it means: "Default (On)", "Default (Off)" or "Default". */
	defaultLabel: string
	/** The state line under the choices. */
	stateText: string
	/** An explicit value that is neither On nor Off, shown as it is (never coerced). */
	custom: string | null
}

/** The bool parameter's view from its current value (as `paramValue` reads it: '' when unset) and the artifact's default. */
export function boolParamView(value: string | null | undefined, def: unknown): BoolParamView {
	const defaultOn = parseBoolWord(def)
	const declared = def !== null && def !== undefined && !(typeof def === "string" && !def.trim())
	const defaultLabel = defaultOn === true ? "Default (On)" : defaultOn === false ? "Default (Off)" : "Default"
	const raw = typeof value === "string" ? value : ""
	if (!raw.trim()) {
		let stateText = "Off (not set)"
		if (defaultOn === true) stateText = "On (default)"
		else if (defaultOn === false) stateText = "Off (default)"
		else if (declared) stateText = `Default: ${String(def)}`
		return { choice: "default", on: defaultOn === true, defaultOn, defaultLabel, stateText, custom: null }
	}
	const explicit = parseBoolWord(raw)
	if (explicit === true) return { choice: "on", on: true, defaultOn, defaultLabel, stateText: "On", custom: null }
	if (explicit === false) return { choice: "off", on: false, defaultOn, defaultLabel, stateText: "Off", custom: null }
	return { choice: null, on: false, defaultOn, defaultLabel, stateText: `Set to “${raw}”, not On or Off`, custom: raw }
}
