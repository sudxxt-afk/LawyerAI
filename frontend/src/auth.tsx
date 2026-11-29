import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from 'react'
import { api, setRefreshToken, setToken, SESSION_EXPIRED_EVENT, type User } from './api'

interface AuthState {
  user: User | null
  loading: boolean
  login: (email: string, password: string, totp_code?: string) => Promise<void>
  register: (body: { email: string; password: string; name: string; user_type: string; consent?: boolean }) => Promise<void>
  logout: () => void
  refreshUser: () => Promise<void>
}

const Ctx = createContext<AuthState | null>(null)

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null)
  const [loading, setLoading] = useState(true)

  const refreshUser = async () => {
    // Login state comes from the HttpOnly cookie via /auth/me (C-03).
    try {
      const me = await api.me()
      setUser(me)
    } catch {
      setUser(null)
      setToken(null)
      setRefreshToken(null)
    } finally {
      setLoading(false)
    }
  }

  const logout = useCallback(() => {
    void api.logout()
    setToken(null)
    setRefreshToken(null)
    setUser(null)
  }, [])

  // A dead session is discovered by api.ts (401 after a failed refresh,
  // or no refresh token to try): it fires SESSION_EXPIRED_EVENT, and the
  // sign-out here lets RequireAuth redirect to /login instead of leaving
  // the user stuck inside /app with every action failing. The guard
  // matters: a guest's /auth/me 401 fires the same event, and must not
  // trigger a logout request. Registered before the refreshUser effect
  // below so the listener is active for the initial /auth/me call.
  const userRef = useRef<User | null>(null)
  userRef.current = user
  useEffect(() => {
    const onExpired = () => { if (userRef.current) logout() }
    window.addEventListener(SESSION_EXPIRED_EVENT, onExpired)
    return () => window.removeEventListener(SESSION_EXPIRED_EVENT, onExpired)
  }, [logout])

  useEffect(() => { refreshUser() }, [])

  const login = async (email: string, password: string, totp_code?: string) => {
    const res = await api.login(email, password, totp_code)
    // Cookie is set by the server; access_token is only kept in dev memory.
    // The refresh token has no cookie — keep it in module memory so the
    // session can be refreshed when the 15-min access token expires.
    setToken(res.access_token)
    if (res.refresh_token) setRefreshToken(res.refresh_token)
    setUser(res.user)
  }
  const register = async (body: { email: string; password: string; name: string; user_type: string; consent?: boolean }) => {
    const res = await api.register(body)
    setToken(res.access_token)
    if (res.refresh_token) setRefreshToken(res.refresh_token)
    setUser(res.user)
  }

  return <Ctx.Provider value={{ user, loading, login, register, logout, refreshUser }}>{children}</Ctx.Provider>
}

export function useAuth(): AuthState {
  const ctx = useContext(Ctx)
  if (!ctx) throw new Error('useAuth вне AuthProvider')
  return ctx
}
