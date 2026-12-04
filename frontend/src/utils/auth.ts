import type { RouteLocationNormalized } from "vue-router"
import type { JWTRole, RouteMetaAuth } from "@/types/auth"
import { decodeJwt } from "jose"
import _castArray from "lodash/castArray"
import _toNumber from "lodash/toNumber"
import { useAuthStore } from "@/stores/auth"
import { AuthUserRole } from "@/types/auth"
import { LOGIN_REDIRECT_PARAM, loginUrl, safeRedirect } from "@/utils/login-redirect"

export function isDebounceTimeOver(lastCheck: Date | null) {
	const debounceTime = useAuthStore().tokenDebounceTime
	return !lastCheck || lastCheck.getTime() + _toNumber(debounceTime) * 1000 < Date.now()
}

/**
 * @param token jwt token
 * @param threshold in seconds
 */
export function isJwtExpiring(token: string, threshold: number): boolean {
	try {
		// NOTE: decodeJwt is intentionally used here without signature verification.
		// This is a client-side SPA — we only read the `exp` claim to trigger a
		// proactive refresh before the token expires. All cryptographic validation
		// (signature, audience, issuer) is enforced server-side on every API call.
		// This usage is by design and not a security vulnerability. // noqa: CWE-347
		const { exp } = decodeJwt(token) || {}
		return exp ? Date.now() / 1000 > exp - threshold : true
	} catch {
		return false
	}
}

export function authCheck(route: RouteLocationNormalized) {
	const { checkAuth, authRedirect, auth, roles }: RouteMetaAuth = route.meta
	const authStore = useAuthStore()

	// Logout handling
	if (route?.redirectedFrom?.name === "Logout") authStore.setLogout()

	// Not signed in: the login page, which returns here once signed in (a notification's link, say).
	if (auth && !authStore.isLogged) {
		const loginPath = loginUrl(route.fullPath)
		window.location.replace(loginPath)
		return loginPath
	}

	// Role not granted
	if (auth && roles && !authStore.isRoleGranted(roles)) {
		const loginPath = `/login${window.location.search}`
		window.location.replace(loginPath)
		return loginPath
	}

	// Already signed in on the login page: where it would have returned to.
	if (checkAuth && authStore.isLogged) {
		return roles && !authStore.isRoleGranted(roles)
			? route.path
			: safeRedirect(route.query[LOGIN_REDIRECT_PARAM]) || authRedirect || "/"
	}
}

const JWT_ROLES: Record<JWTRole, AuthUserRole> = {
	admin: AuthUserRole.Admin,
	analyst: AuthUserRole.Analyst,
	responder: AuthUserRole.Responder
}

/** The role is the token's first scope; a responder's token also carries "analyst" after it. */
export function jwtRoleToUserRole(scope: JWTRole | JWTRole[]): AuthUserRole {
	const role = _castArray(scope)[0]?.toLowerCase() as JWTRole
	return JWT_ROLES[role] ?? AuthUserRole.Unknown
}

/** A role is granted what the roles it extends are granted: a responder is an analyst who may also respond. */
export const ROLE_EXTENDS: Partial<Record<AuthUserRole, AuthUserRole[]>> = {
	[AuthUserRole.Responder]: [AuthUserRole.Analyst]
}
