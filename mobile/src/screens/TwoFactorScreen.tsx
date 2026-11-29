// Двухфакторная защита (TOTP): настройка, включение, отключение.
// Бэкенд: POST /auth/2fa/setup {password} -> {secret, otpauth_url},
// POST /auth/2fa/enable {code} -> {ok, backup_codes},
// POST /auth/2fa/disable {code} -> {ok}.
// Внимание: включение и отключение 2FA отзывают ВСЕ сессии пользователя,
// включая текущую, — после успеха выходим из аккаунта и ведём на вход.
import { useState } from 'react';
import { Alert, ScrollView, StyleSheet, Text, TouchableOpacity, View } from 'react-native';
import * as Clipboard from 'expo-clipboard';
import * as api from '../api';
import { ApiError } from '../api';
import { useAuth } from '../auth';
import { colors, spacing } from '../theme';
import { Button, Card, Field } from '../components/ui';

export default function TwoFactorScreen() {
  const { user, signOut, refreshUser } = useAuth();
  const [secret, setSecret] = useState('');
  const [code, setCode] = useState('');
  const [password, setPassword] = useState('');
  const [backupCodes, setBackupCodes] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const enabled = !!user?.totp_enabled;

  const startSetup = async () => {
    // M-S3 (step-up): бэкенд требует текущий пароль — ответ setup
    // содержит TOTP-секрет, украденная сессия одна его получить не должна.
    if (!password) {
      setError('Введите текущий пароль, чтобы начать настройку 2FA.');
      return;
    }
    setError('');
    setBusy(true);
    try {
      const res = await api.setup2fa(password);
      setSecret(res.secret);
      setPassword('');
    } catch (e) {
      setError(e instanceof ApiError ? e.message : 'Не удалось начать настройку 2FA.');
    } finally {
      setBusy(false);
    }
  };

  const copySecret = async () => {
    await Clipboard.setStringAsync(secret);
    Alert.alert('Скопировано', 'Секретный ключ скопирован. Вставьте его в приложение-аутентификатор.');
  };

  const finishEnable = async () => {
    if (code.trim().length < 6) {
      setError('Введите 6-значный код из приложения-аутентификатора.');
      return;
    }
    setError('');
    setBusy(true);
    try {
      const res = await api.enable2fa(code.trim());
      setBackupCodes(res.backup_codes || []);
      await refreshUser();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : 'Не удалось включить 2FA. Проверьте код.');
    } finally {
      setBusy(false);
    }
  };

  const disable = async () => {
    if (code.trim().length < 6) {
      setError('Введите 6-значный код из приложения-аутентификатора.');
      return;
    }
    setError('');
    setBusy(true);
    try {
      await api.disable2fa(code.trim());
      Alert.alert(
        '2FA отключена',
        'Все сессии завершены, включая текущую. Войдите снова.',
        [{ text: 'OK', onPress: () => void signOut() }],
      );
    } catch (e) {
      setError(e instanceof ApiError ? e.message : 'Не удалось отключить 2FA. Проверьте код.');
    } finally {
      setBusy(false);
    }
  };

  // После включения показываем резервные коды один раз — до выхода.
  if (backupCodes.length > 0) {
    return (
      <ScrollView style={styles.root} contentContainerStyle={styles.content}>
        <Card>
          <Text style={styles.title}>2FA включена</Text>
          <Text style={styles.text}>
            Сохраните резервные коды в надёжном месте. Каждый работает один раз — они помогут войти, если потеряете
            доступ к приложению-аутентификатору. Больше эти коды нигде не покажутся.
          </Text>
          {backupCodes.map((c) => (
            <Text key={c} style={styles.code}>
              {c}
            </Text>
          ))}
          <View style={{ height: spacing.md }} />
          <Button
            title="Скопировать коды"
            variant="secondary"
            onPress={() => void Clipboard.setStringAsync(backupCodes.join('\n'))}
          />
        </Card>
        <Text style={styles.hint}>
          Включение 2FA завершило все сессии, включая текущую. Войдите снова — теперь с кодом из приложения.
        </Text>
        <Button title="Понял, выйти из аккаунта" onPress={() => void signOut()} />
      </ScrollView>
    );
  }

  return (
    <ScrollView style={styles.root} contentContainerStyle={styles.content}>
      <Card>
        <Text style={styles.title}>Двухфакторная защита</Text>
        <Text style={styles.text}>
          {enabled
            ? '2FA включена: при входе дополнительно спрашивается код из приложения-аутентификатора (Google Authenticator, Яндекс Ключ и подобные).'
            : 'При входе дополнительно будет спрашиваться код из приложения-аутентификатора. Если потеряете доступ к приложению, помогут резервные коды.'}
        </Text>
      </Card>

      {!enabled && !secret ? (
        <>
          <Field
            label="Текущий пароль — подтверждение для настройки 2FA"
            placeholder="Текущий пароль"
            value={password}
            onChangeText={setPassword}
            secureTextEntry
            autoCapitalize="none"
            autoCorrect={false}
          />
          <Button title="Настроить 2FA" onPress={() => void startSetup()} loading={busy} />
        </>
      ) : null}

      {!enabled && secret ? (
        <Card>
          <Text style={styles.section}>1. Добавьте ключ в приложение-аутентификатор</Text>
          <Text style={styles.text}>
            Откройте приложение-аутентификатор, добавьте аккаунт вручную и введите этот секретный ключ:
          </Text>
          <TouchableOpacity onPress={() => void copySecret()}>
            <Text style={styles.secret}>{secret}</Text>
          </TouchableOpacity>
          <Text style={styles.hint}>Нажмите на ключ, чтобы скопировать его.</Text>
          <Text style={styles.section}>2. Введите код из приложения</Text>
          <Field
            label="Код из приложения"
            placeholder="6 цифр"
            value={code}
            onChangeText={setCode}
            keyboardType="number-pad"
            maxLength={6}
          />
          <Button title="Включить 2FA" onPress={() => void finishEnable()} loading={busy} />
        </Card>
      ) : null}

      {enabled ? (
        <Card>
          <Text style={styles.section}>Отключить 2FA</Text>
          <Text style={styles.text}>Для отключения введите текущий код из приложения-аутентификатора.</Text>
          <Field
            label="Код из приложения"
            placeholder="6 цифр"
            value={code}
            onChangeText={setCode}
            keyboardType="number-pad"
            maxLength={6}
          />
          <Button title="Отключить 2FA" variant="danger" onPress={() => void disable()} loading={busy} />
        </Card>
      ) : null}

      {error ? <Text style={styles.error}>{error}</Text> : null}
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: colors.bgMuted },
  content: { padding: spacing.lg, paddingBottom: spacing.xxl },
  title: { fontSize: 18, fontWeight: '700', color: colors.text, marginBottom: spacing.sm },
  section: { fontSize: 16, fontWeight: '700', color: colors.text, marginBottom: spacing.sm },
  text: { fontSize: 15, color: colors.text, lineHeight: 22 },
  hint: { fontSize: 14, color: colors.secondary, marginTop: spacing.sm, lineHeight: 20 },
  error: { fontSize: 14, color: colors.danger, marginTop: spacing.md },
  secret: {
    fontSize: 16,
    fontWeight: '700',
    color: colors.accent,
    letterSpacing: 1,
    marginVertical: spacing.md,
  },
  code: {
    fontSize: 16,
    fontFamily: 'monospace',
    color: colors.text,
    paddingVertical: 2,
  },
});
