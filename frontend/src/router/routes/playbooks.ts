import type { RouteRecordRaw } from "vue-router"
import { AuthUserRole } from "@/types/auth"

// Playbooks: the analyst-driven response-playbook builder (graph canvas → launch → results). Admin/analyst;
// endpoint-action nodes carry their own responder gate at run time. The route keeps its internal name
// "ResponseBuilder"; the page was called "Response Builder" before, so its old address redirects here.
export const playbooksRoutes: RouteRecordRaw[] = [
	{
		path: "/playbooks",
		name: "ResponseBuilder",
		component: () => import("@/views/responseBuilder/ResponseBuilder.vue"),
		meta: { title: "Playbooks", auth: true, roles: [AuthUserRole.Admin, AuthUserRole.Analyst] }
	},
	{
		path: "/response-builder",
		redirect: to => ({ path: "/playbooks", query: to.query, hash: to.hash })
	}
]
