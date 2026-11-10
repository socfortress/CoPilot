import type { RouteRecordRaw } from "vue-router"
import { AuthUserRole } from "@/types/auth"

// Correlation engine (#1316): deterministic cross-alert linking + scoring + follow-up hunt on top
// of CoPilot Searches. Read-only surface; admin/analyst like the backend read API. The "Simulate"
// action on the page is admin-only (the backend enforces it); analysts see the runs read-only.
export const correlationRoutes: RouteRecordRaw[] = [
	{
		path: "/correlation",
		name: "Correlation",
		component: () => import("@/views/correlation/CorrelationEngine.vue"),
		meta: { title: "Correlation Engine", auth: true, roles: [AuthUserRole.Admin, AuthUserRole.Analyst] }
	}
]
