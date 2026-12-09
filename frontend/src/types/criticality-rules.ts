import type { AssetCriticality, AssetTag } from "./agents"

/** Whose agents a rule covers: every customer's, or only, or all but, those of the customers it names. */
export type CustomerScope = "all" | "only" | "except"

/** A criticality rule (#1434) as a save sends it, whole: agents with one of its tags get its level. */
export interface RuleBody {
	/** Shown on the agents it sets. */
	name: string
	level: AssetCriticality
	/** Automatic, or added by a person. A tag without a value counts whatever its value. */
	tags: AssetTag[]
	/** Leaves out workstations. */
	servers_only: boolean
	/** An automatic tag counts only when its software listens on the network. */
	listening_only: boolean
	customer_scope: CustomerScope
	customer_codes: string[]
	enabled: boolean
}

export interface CriticalityRule extends RuleBody {
	id: number
	/** Goes along with a change, which is refused when someone changed the rule since. */
	version: number
	updated_at: string | null
	/** Null for a rule that came with CoPilot and nobody has changed. */
	updated_by: string | null
	/** Agents it matches, switched on or not. */
	matching: number
	/** Agents whose level it gives now. */
	setting: number
}

/** A change to make: `rule_id` and `version` are null for a new rule, `rule` is null to delete one. */
export interface RuleChange {
	rule_id: number | null
	version: number | null
	rule: RuleBody | null
}

/** Agents the same thing would happen to. */
export interface RuleReviewGroup {
	/** Set by hand, so each keeps the level it has (in `shown`). */
	by_hand: boolean
	/** The level now, and the rule that gave it. */
	criticality: AssetCriticality | null
	rule: string | null
	/** The level after, the same when nothing changes, and the rule that gives it. */
	new_criticality: AssetCriticality | null
	new_rule: string | null
	agents: number
	/** The first 50 by host name. */
	shown: { agent_id: string; hostname: string; customer_code: string | null; criticality: AssetCriticality | null }[]
}

/** What a change would do. */
export interface RuleReview {
	/** Agents the rule matches, switched on or not. */
	matching: number
	/** Agents whose level would change. */
	changing: number
	groups: RuleReviewGroup[]
	/** Open alerts that would get a higher, or a lower, priority. */
	alerts_up: number
	alerts_down: number
	/** Sent back to make exactly this change. */
	review: string
}
