// Хранение данных.
// ВАЖНО (аудит безопасности, C-03/M-09): токен авторизации хранится ТОЛЬКО
// в expo-secure-store (iOS Keychain / Android Keystore).
// AsyncStorage — НЕбезопасное хранилище, токен туда НЕ пишется никогда:
// никакого fallback для токена. Если SecureStore недоступен (например,
// веб-версия Expo Go), вход завершается понятной ошибкой, а не тихой
// записью токена в AsyncStorage.
// AsyncStorage используется только для нечувствительных настроек:
// флаг онбординга, тема, язык.
import * as SecureStore from 'expo-secure-store';
import AsyncStorage from '@react-native-async-storage/async-storage';

const TOKEN_KEY = 'lawyerai_token';
const REFRESH_TOKEN_KEY = 'lawyerai_refresh_token';
const ONBOARDING_KEY = 'lawyerai_onboarding_seen';
const SETTING_THEME_KEY = 'lawyerai_setting_theme';
const SETTING_LANGUAGE_KEY = 'lawyerai_setting_language';

export const SECURE_STORE_UNAVAILABLE_MESSAGE =
  'Не удалось безопасно сохранить сессию на этом устройстве. ' +
  'Войдите через приложение на телефоне (Expo Go для Android/iOS) — ' +
  'в веб-версии безопасное хранилище недоступно.';

/** Сохранить токен ТОЛЬКО в SecureStore. Бросает ошибку, если недоступно. */
export async function saveToken(token: string): Promise<void> {
  try {
    await SecureStore.setItemAsync(TOKEN_KEY, token);
  } catch {
    throw new Error(SECURE_STORE_UNAVAILABLE_MESSAGE);
  }
}

/** Прочитать токен ТОЛЬКО из SecureStore. */
export async function loadToken(): Promise<string | null> {
  try {
    return await SecureStore.getItemAsync(TOKEN_KEY);
  } catch {
    // SecureStore недоступен — токена нет, тихого fallback нет.
    return null;
  }
}

/** Удалить токен из SecureStore и заодно подчистить возможный
 *  устаревший токен из AsyncStorage (если он туда попал раньше). */
export async function clearToken(): Promise<void> {
  try {
    await SecureStore.deleteItemAsync(TOKEN_KEY);
  } catch {
    // ignore — хранилище недоступно, удалять нечего
  }
  try {
    await SecureStore.deleteItemAsync(REFRESH_TOKEN_KEY);
  } catch {
    // ignore
  }
  // Чистка наследия: токен в AsyncStorage не должен существовать.
  await AsyncStorage.removeItem(TOKEN_KEY);
}

/** Сохранить refresh-токен ТОЛЬКО в SecureStore (тот же режим, что и access). */
export async function saveRefreshToken(token: string): Promise<void> {
  try {
    await SecureStore.setItemAsync(REFRESH_TOKEN_KEY, token);
  } catch {
    throw new Error(SECURE_STORE_UNAVAILABLE_MESSAGE);
  }
}

/** Прочитать refresh-токен ТОЛЬКО из SecureStore. */
export async function loadRefreshToken(): Promise<string | null> {
  try {
    return await SecureStore.getItemAsync(REFRESH_TOKEN_KEY);
  } catch {
    return null;
  }
}

/** Удалить refresh-токен из SecureStore. */
export async function clearRefreshToken(): Promise<void> {
  try {
    await SecureStore.deleteItemAsync(REFRESH_TOKEN_KEY);
  } catch {
    // ignore
  }
}

// ---------- Нечувствительные настройки (AsyncStorage — можно) ----------

export async function markOnboardingSeen(): Promise<void> {
  await AsyncStorage.setItem(ONBOARDING_KEY, '1');
}

export async function wasOnboardingSeen(): Promise<boolean> {
  return (await AsyncStorage.getItem(ONBOARDING_KEY)) === '1';
}

export async function setThemePreference(theme: 'light' | 'dark' | 'system'): Promise<void> {
  await AsyncStorage.setItem(SETTING_THEME_KEY, theme);
}

export async function getThemePreference(): Promise<string | null> {
  return AsyncStorage.getItem(SETTING_THEME_KEY);
}

export async function setLanguagePreference(language: string): Promise<void> {
  await AsyncStorage.setItem(SETTING_LANGUAGE_KEY, language);
}

export async function getLanguagePreference(): Promise<string | null> {
  return AsyncStorage.getItem(SETTING_LANGUAGE_KEY);
}
