// Контекст авторизации: пользователь, токен, вход/выход.
import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import * as api from './api';
import { clearRefreshToken, clearToken, loadRefreshToken, loadToken, saveRefreshToken, saveToken } from './storage';

interface AuthState {
  user: api.User | null;
  loading: boolean;
  signIn: (email: string, password: string, totpCode?: string) => Promise<void>;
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
        api.setRefreshToken(await loadRefreshToken());
        try {
          setUser(await api.getMe());
        } catch {
          // Токен протух и refresh не сработал — чистим, пользователь войдёт заново.
          await clearToken();
          api.setAuthToken(null);
          api.setRefreshToken(null);
        }
      }
      setLoading(false);
    })();
  }, []);

  const applySession = useCallback(async (accessToken: string, refreshToken?: string | null) => {
    try {
      // saveToken пишет ТОЛЬКО в SecureStore. Если хранилище недоступно —
      // бросает понятную ошибку, сессия не создаётся, токен в память не кладём.
      await saveToken(accessToken);
      if (refreshToken) await saveRefreshToken(refreshToken);
    } catch (e) {
      api.setAuthToken(null);
      api.setRefreshToken(null);
      throw e;
    }
    api.setAuthToken(accessToken);
    api.setRefreshToken(refreshToken ?? null);
    try {
      setUser(await api.getMe());
    } catch {
      setUser(null);
    }
  }, []);

  const refreshUser = useCallback(async () => {
    try {
      setUser(await api.getMe());
    } catch {
      // ignore — пользователь остаётся как есть
    }
  }, []);

  const signIn = useCallback(
    async (email: string, password: string, totpCode?: string) => {
      const res = await api.login({ email, password, totp_code: totpCode });
      await applySession(res.access_token, res.refresh_token);
      if (res.user) setUser(res.user);
    },
    [applySession],
  );

  const signUp = useCallback(
    async (data: { email: string; password: string; name?: string; user_type?: api.UserType }) => {
      const res = await api.register(data);
      await applySession(res.access_token, res.refresh_token);
      if (res.user) setUser(res.user);
      // Бэкенд /auth/register НЕ принимает user_type (RegisterIn: только
      // email/password/name/consent) — отправленный тип молча теряется.
      // Сохраняем выбор через PUT /api/settings, иначе «ИП» в форме
      // регистрации ничего не даёт. Ошибка здесь регистрацию не отменяет.
      if (data.user_type && data.user_type !== 'individual') {
        try {
          await api.updateSettings({ profile: { user_type: data.user_type } });
          await refreshUser();
        } catch {
          // ignore — тип можно поменять позже в настройках
        }
      }
    },
    [applySession, refreshUser],
  );

  const signOut = useCallback(async () => {
    // Сначала отзываем сессию на сервере: иначе refresh-токен живёт
    // 7 дней после «выхода» (MOB-13). Ошибка сети выход не блокирует.
    await api.logout();
    await clearToken();
    await clearRefreshToken();
    api.setAuthToken(null);
    api.setRefreshToken(null);
    setUser(null);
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
