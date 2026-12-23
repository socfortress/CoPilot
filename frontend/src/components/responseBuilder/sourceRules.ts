/**
 * PB-11: the inputs whose value must be typed or an alert entity, never another block's output or the current item, and
 * the sentence the inspector shows under such an input's source switch. The server refuses the others at Validate, Dry
 * run and Launch, so the builder never offers them. Pure.
 *
 * Mirrors backend/app/playbooks/domain/validate.py (pinned by sourceRules-drift-pb11.spec.ts):
 * - LITERAL_OR_ENTITY_INPUTS: a Prompt's question and options (and a Shuffle datastore block's category, which
 *   shuffleDatastore.ts:literalOrEntityOnly already says) -> `literal_or_entity_only`;
 * - CHANGE_TARGET_INPUTS: the host or IP a change action acts on -> `change_target_binding`.
 */
import { LITERAL_OR_ENTITY_HINT, literalOrEntityOnly } from "./shuffleDatastore"

/** The Prompt inputs in validate.py LITERAL_OR_ENTITY_INPUTS (`("prompt", "question")`, `("prompt", "options")`). */
export const PROMPT_LITERAL_INPUTS: readonly string[] = ["question", "options"]
/** validate.py CHANGE_TARGET_INPUTS: a change action's target inputs. */
export const CHANGE_TARGET_INPUTS: readonly string[] = ["hostname", "ip"]

/** Why a Prompt's question or options take no block's output or current item. */
export const PROMPT_SOURCE_HINT =
	"Only a typed value or an alert entity: a Prompt's question and options never take a block's output or the current item, so fetched data never writes what the analyst is asked"
/** Why a quarantine's reason takes no block's output or current item. */
export const REASON_SOURCE_HINT =
	"Only a typed value or an alert entity: the reason is an analyst's own words to whoever approves, never text a block fetched"
/** Why a change action's host or IP take no block's output or current item. */
export const CHANGE_TARGET_HINT =
	"Only a typed value or an alert entity: the host or IP a change action acts on never takes a block's output or the current item, so fetched data never chooses the target"

/** PB-11: the short tag on each closed block row of the datapath picker (the reason is said once, above the rows). */
export const CLOSED_ROW_TAG = "Not allowed for this input"

/**
 * The sentence that closes "Block output" and "Current item" for this input, or null when both stay open. `risk` is the
 * block type's (only a "change" block's target is closed).
 */
export function closedSourceHint(nodeType: unknown, risk: unknown, inputName: unknown): string | null {
	if (literalOrEntityOnly(nodeType, inputName)) return LITERAL_OR_ENTITY_HINT
	if (typeof inputName !== "string") return null
	if (nodeType === "prompt" && PROMPT_LITERAL_INPUTS.includes(inputName)) return PROMPT_SOURCE_HINT
	if (nodeType === "velociraptor_quarantine" && inputName === "reason") return REASON_SOURCE_HINT
	if (risk === "change" && CHANGE_TARGET_INPUTS.includes(inputName)) return CHANGE_TARGET_HINT
	return null
}
