// RB-33: the words that tell repeated Configure rows apart for assistive tech. A row's own label (an argument's name, a
// Format slot's "{{1}}") is untrusted or ambiguous on its own, so its accessible name starts with the row's kind: a hidden
// span holding one of these words is referenced first in aria-labelledby ("Argument url", "Slot 1 {{1}}"). Pure: no Vue.

/** A Shuffle action's argument row. */
export const ARGUMENT_WORD = "Argument"
/** An artifact's or a CoPilot Action's parameter row. */
export const PARAMETER_WORD = "Parameter"
/** Follows an input's label to name its source switch (Run input | Block output | Current item | Value). */
export const VALUE_SOURCE_WORD = "value source"
/** Follows an input's label to name the box that picks a field of the current item. */
export const ITEM_FIELD_WORD = "item field"
/** Starts the name of an outgoing connection's branch select (its label is "→ <target>"). */
export const CONNECTION_WORD = "Branch of the connection"
/** A Format block's numbered value slot. */
export const FORMAT_SLOT_WORD = "Slot"

const FORMAT_VALUE = /^value([1-9]\d*)$/

/** The row word that starts an input's name, or null: Format's value1..6 (labelled "{{1}}".."{{6}}") are "Slot N". */
export function fieldNamePrefix(nodeType: string, inputName: string): string | null {
	if (nodeType !== "format") return null
	const m = FORMAT_VALUE.exec(inputName)
	return m ? `${FORMAT_SLOT_WORD} ${m[1]}` : null
}
