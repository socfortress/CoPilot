import type { TOTPValidateRequest } from "@/api/endpoints/totp"
import type { AuthUser, JWTPayload, LoginPayload, RouteMetaAuthRole } from "@/types/auth"
import type { ApiError } from "@/types/common"
import * as jose from "jose"
import _castArray from "lodash/castArray"
import _toLower from "lodash/toLower"
import _toNumber from "lodash/toNumber"
import { acceptHMRUpdate, defineStore } from "pinia"
import Api from "@/api"
import { resetCustomerReads } from "@/components/incidentManagement/alerts/card/customer"
import { resetTalonActions } from "@/components/talonChat/v2/actionCards"
import { resetAnnouncements } from "@/composables/useAnnouncements"
import { resetCustomerOptions } from "@/composables/useCustomerOptions"
import { resetOpenCustomerQuestions } from "@/composables/useOpenCustomerQuestions"
import { loginWithPasskey as performPasskeyLogin } from "@/composables/usePasskey"
import { resetTalonApprovals } from "@/composables/useTalonApprovals"
import { resetTalonV2Availability } from "@/composables/useTalonV2Availability"
import { useCustomerFilterStore } from "@/stores/customer-filter"
import { AuthUserRole, RouteRole } from "@/types/auth"
import { getAvatar, getNameInitials } from "@/utils"
import { jwtRoleToUserRole, ROLE_EXTENDS } from "@/utils/auth"
import { piniaStorage, removePersistentSessionKey } from "@/utils/secure-storage"

export const useAuthStore = defineStore("auth", {
	state: () => ({
		user: {
			access_token: "",
			username: "",
			email: "",
			role: AuthUserRole.Unknown
		} as AuthUser,
		tokenDebounceTime: _toNumber(import.meta.env.VITE_TOKEN_DEBOUNCE_TIME) // seconds
	}),
	actions: {
		setLogged(token: string) {
			// NOTE: decodeJwt is intentionally used without signature verification.
			// The token was just issued by our own backend (POST /auth/token or /auth/refresh)
			// over HTTPS. We read `sub` and `scopes` solely to populate the UI state.
			// All cryptographic validation is enforced server-side on every API call.
			// This is by design and not a security vulnerability. // noqa: CWE-347
			const jwtPayload = jose.decodeJwt<JWTPayload>(token)
			const scopes = jwtPayload.scopes

			this.user = {
				access_token: token,
				username: jwtPayload.sub || "",
				email: "",
				role: jwtRoleToUserRole(scopes)
			}
		},
		setToken(token: string) {
			this.user.access_token = token
		},
		setLogout() {
			this.user = {
				access_token: "",
				username: "",
				email: "",
				role: AuthUserRole.Unknown
			}

			useCustomerFilterStore().clear()
			resetTalonV2Availability()
			resetTalonApprovals()
			resetTalonActions()
			resetCustomerOptions()
			resetCustomerReads()
			resetAnnouncements()
			resetOpenCustomerQuestions()
			removePersistentSessionKey()
		},
		async login(payload: LoginPayload) {
			try {
				const response = await Api.auth.login(payload)

				// If 2FA is required, don't set the temp token as logged-in state
				if (response.data.requires_2fa) {
					return response.data
				}

				if (response.data.access_token) {
					this.setLogged(response.data.access_token)
					this.getEmail()
				}

				return response.data
			} catch (err) {
				const error = err as ApiError
				throw error.response?.data
			}
		},
		async loginWithPasskey(username?: string) {
			try {
				const data = await performPasskeyLogin(username)

				if (data.requires_2fa) {
					return data
				}

				if (data.access_token) {
					this.setLogged(data.access_token)
					this.getEmail()
				}

				return data
			} catch (err) {
				const error = err as ApiError
				throw error.response?.data
			}
		},
		async verify2fa(payload: TOTPValidateRequest) {
			try {
				const response = await Api.totp.validate(payload)

				if (response.data.access_token) {
					this.setLogged(response.data.access_token)
					this.getEmail()
				}

				return response.data
			} catch (err) {
				const error = err as ApiError
				throw error.response?.data
			}
		},
		getEmail() {
			Api.users.getUsers({}).then(res => {
				if (res.data.users) {
					const user = res.data.users.find(o => o.username === this.userName)
					this.user.email = user?.email || ""
				}
			})
		},
		refreshToken() {
			return new Promise((resolve, reject) => {
				Api.auth
					.refresh()
					.then(res => {
						if (res.data.access_token) {
							this.setToken(res.data.access_token)
							resolve(res.data)
						} else {
							reject(res.data)
						}
					})
					.catch(err => {
						reject(err.response?.data)
					})
			})
		}
	},
	getters: {
		isLogged(state): boolean {
			return !!state.user?.access_token
		},
		userToken(state): string | null {
			return state.user?.access_token || null
		},
		userName(state): string {
			return state.user?.username
		},
		userEmail(state): string {
			return state.user?.email
		},
		userRole(state): AuthUserRole {
			return state.user?.role
		},
		userRoleName(state): string {
			return AuthUserRole[(state.user?.role ?? 0) as number] ?? ""
		},
		userPic(): string {
			const initial = getNameInitials(this.userName)

			return getAvatar({ seed: initial, text: initial, size: 64 })
		},
		isAdmin(): boolean {
			return _toLower(this.userRoleName) === "admin"
		},
		isResponder(): boolean {
			return this.userRole === AuthUserRole.Responder
		},
		/** May run response actions (quarantine, Velociraptor commands, CoPilot Actions, Sysmon deploy) (#1219). */
		canRespond(): boolean {
			return this.isAdmin || this.isResponder
		},
		isRoleGranted() {
			return (roles?: RouteMetaAuthRole | RouteMetaAuthRole[]) => {
				if (!roles) {
					return true
				}
				if (!this.userRole) {
					return false
				}

				const arrRoles: RouteMetaAuthRole[] = _castArray(roles)

				if (arrRoles.includes(RouteRole.All)) {
					return true
				}

				return [this.userRole, ...(ROLE_EXTENDS[this.userRole] ?? [])].some(role => arrRoles.includes(role))
			}
		}
	},
	persist: {
		storage: piniaStorage({ session: true }),
		pick: ["user"]
	}
})

if (import.meta.hot) {
	import.meta.hot.accept(acceptHMRUpdate(useAuthStore, import.meta.hot))
}
