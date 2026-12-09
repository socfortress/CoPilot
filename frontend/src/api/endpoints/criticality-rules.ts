import type { AssetTag } from "@/types/agents"
import type { CriticalityRule, RuleChange, RuleReview } from "@/types/criticality-rules"
import type { FlaskBaseResponse } from "@/types/flask"
import { HttpClient } from "../http-client"

// The criticality rules (#1434), for admins. Every change is previewed, then made as the preview showed it.

const base = "/criticality_rules"

type Changed = FlaskBaseResponse & { rule_id: number; changed: number }

export default {
	/** The rules, and every automatic tag there is, on an agent or not. */
	list(signal?: AbortSignal) {
		return HttpClient.get<FlaskBaseResponse & { rules: CriticalityRule[]; automatic_tags: AssetTag[] }>(base, {
			signal
		})
	},
	/** What the change would do; writes nothing. A 409 means someone else changed the rule since it was read. */
	preview(change: RuleChange, signal?: AbortSignal) {
		return HttpClient.post<FlaskBaseResponse & { review: RuleReview }>(`${base}/preview`, change, { signal })
	},
	/** All of what the preview showed, or nothing: a 409 means something changed since, or an agent is in use. */
	apply({ rule_id, rule }: RuleChange, review: string) {
		if (!rule) return HttpClient.delete<Changed>(`${base}/${rule_id}`, { params: { review } })
		if (rule_id === null) return HttpClient.post<Changed>(base, { rule, review })
		return HttpClient.put<Changed>(`${base}/${rule_id}`, { rule, review })
	}
}
