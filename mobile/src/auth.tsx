// Контекст авторизации: пользователь, токен, вход/выход.
import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import * as api from './api';
import { clearToken, loadToken, saveToken } from './storage';

interface AuthState {
  user: api.User | null;
  loading: boolean;
  signIn: (email: string, password: string) => Promise<void>;
  signUp: (data: { email: string; password: string; name?: string; user_type?: api.UserType }) => Promise<void>;
  signOut: () => Promise<void>;
  refreshUser: () => Promise<void>;
}

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<api.User | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    (async () => {
      const token = await loadToken();
      if (token) {
        api.setAuthToken(token);
        try {
          setUser(await api.getMe());
        } catch {
          // Токен протух — чистим, пользователь войдёт заново.
          await clearToken();
          api.setAuthToken(null);
        }
      }
      setLoading(false);
    })();
  }, []);

  const applySession = useCallback(async (token: string) => {
    try {
      // saveToken пишет ТОЛЬКО в SecureStore. Если хранилище недоступно —
      // бросает понятную ошибку, сессия не создаётся, токен в память не кладём.
      await saveToken(token);
    } catch (e) {
      api.setAuthToken(null);
      throw e;
    }
    api.setAuthToken(token);
    try {
      setUser(await api.getMe());
    } catch {
      setUser(null);
    }
  }, []);

  const signIn = useCallback(
    async (email: string, password: string) => {
      const res = await api.login({ email, password });
      await applySession(res.access_token);
      if (res.user) setUser(res.user);
    },
    [applySession],
  );

  const signUp = useCallback(
    async (data: { email: string; password: string; name?: string; user_type?: api.UserType }) => {
      const res = await api.register(data);
      await applySession(res.access_token);
      if (res.user) setUser(res.user);
    },
    [applySession],
  );

  const signOut = useCallback(async () => {
    await clearToken();
    api.setAuthToken(null);
    setUser(null);
  }, []);

  const refreshUser = useCallback(async () => {
    try {
      setUser(await api.getMe());
    } catch {
      // ignore — пользователь остаётся как есть
    }
  }, []);

  const value = useMemo(
    () => ({ user, loading, signIn, signUp, signOut, refreshUser }),
    [user, loading, signIn, signUp, signOut, refreshUser],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth используется вне AuthProvider');
  return ctx;
}
