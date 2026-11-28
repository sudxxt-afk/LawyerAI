import { createContext, useContext, useEffect, useState, type ReactNode } from 'react'
import { api, setToken, type User } from './api'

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
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => { refreshUser() }, [])

  const login = async (email: string, password: string, totp_code?: string) => {
    const res = await api.login(email, password, totp_code)
    // Cookie is set by the server; access_token is only kept in dev memory.
    setToken(res.access_token)
    setUser(res.user)
  }
  const register = async (body: { email: string; password: string; name: string; user_type: string; consent?: boolean }) => {
    const res = await api.register(body)
    setToken(res.access_token)
    setUser(res.user)
  }
  const logout = () => { void api.logout(); setToken(null); setUser(null) }

  return <Ctx.Provider value={{ user, loading, login, register, logout, refreshUser }}>{children}</Ctx.Provider>
}

export function useAuth(): AuthState {
  const ctx = useContext(Ctx)
  if (!ctx) throw new Error('useAuth вне AuthProvider')
  return ctx
}
