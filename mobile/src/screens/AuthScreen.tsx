// Вход / регистрация: email + пароль, тип пользователя.
import React, { useState } from 'react';
import {
  Alert,
  Image,
  KeyboardAvoidingView,
  Platform,
  ScrollView,
  StyleSheet,
  Switch,
  Text,
  TouchableOpacity,
  View,
} from 'react-native';
import { ApiError, UserType } from '../api';
import { useAuth } from '../auth';
import { colors, radius, spacing } from '../theme';
import { Button, Chip, Field } from '../components/ui';

const USER_TYPES: { value: UserType; label: string }[] = [
  { value: 'individual', label: 'Физ. лицо' },
  { value: 'ip', label: 'ИП' },
  { value: 'company', label: 'Компания' },
  { value: 'lawyer', label: 'Юрист' },
];

export default function AuthScreen() {
  const { signIn, signUp } = useAuth();
  const [mode, setMode] = useState<'login' | 'register'>('login');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [name, setName] = useState('');
  const [userType, setUserType] = useState<UserType>('individual');
  const [consent, setConsent] = useState(false);
  const [totpCode, setTotpCode] = useState('');
  const [needsTotp, setNeedsTotp] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const submit = async () => {
    setError('');
    if (!email.includes('@')) {
      setError('Введите корректный email.');
      return;
    }
    if (password.length < 8) {
      setError('Пароль — минимум 8 символов.');
      return;
    }
    if (mode === 'register' && !name.trim()) {
      setError('Введите ваше имя.');
      return;
    }
    if (mode === 'register' && !consent) {
      setError('Для регистрации нужно согласиться с обработкой персональных данных.');
      return;
    }
    if (needsTotp && totpCode.trim().length < 6) {
      setError('Введите 6-значный код из приложения-аутентификатора (или резервный код).');
      return;
    }
    setBusy(true);
    try {
      if (mode === 'login') {
        await signIn(email.trim(), password, needsTotp ? totpCode.trim() : undefined);
      } else {
        await signUp({ email: email.trim(), password, name: name.trim(), user_type: userType, consent });
      }
    } catch (e) {
      if (e instanceof ApiError && e.code === 'totp_required') {
        // На аккаунте включена 2FA — просим код, а не показываем «сессия истекла».
        setNeedsTotp(true);
        setError('Включена двухфакторная защита. Введите код из приложения-аутентификатора.');
      } else {
        // Показываем исходный текст ошибки: для недоступного SecureStore это
        // понятное объяснение, а не generic «не удалось войти».
        setError(e instanceof Error ? e.message : 'Не удалось войти. Проверьте данные и попробуйте снова.');
      }
    } finally {
      setBusy(false);
    }
  };

  return (
    <KeyboardAvoidingView
      style={{ flex: 1, backgroundColor: colors.bg }}
      behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
      <ScrollView contentContainerStyle={styles.root} keyboardShouldPersistTaps="handled">
        <Image source={require('../../assets/logo.webp')} style={styles.logo} resizeMode="contain" />
        <Text style={styles.brand}>LawyerAI</Text>
        <Text style={styles.subtitle}>
          {mode === 'login' ? 'Войдите, чтобы продолжить' : 'Создайте аккаунт — это займёт минуту'}
        </Text>

        <View style={styles.tabs}>
          <TouchableOpacity
            style={[styles.tab, mode === 'login' && styles.tabActive]}
            onPress={() => setMode('login')}>
            <Text style={[styles.tabText, mode === 'login' && styles.tabTextActive]}>Вход</Text>
          </TouchableOpacity>
          <TouchableOpacity
            style={[styles.tab, mode === 'register' && styles.tabActive]}
            onPress={() => setMode('register')}>
            <Text style={[styles.tabText, mode === 'register' && styles.tabTextActive]}>Регистрация</Text>
          </TouchableOpacity>
        </View>

        {mode === 'register' ? (
          <>
            <Field label="Имя" placeholder="Как к вам обращаться" value={name} onChangeText={setName} autoCapitalize="words" />
            <Text style={styles.label}>Кто вы</Text>
            <View style={styles.chips}>
              {USER_TYPES.map((t) => (
                <Chip key={t.value} label={t.label} selected={userType === t.value} onPress={() => setUserType(t.value)} />
              ))}
            </View>
            <View style={styles.consentRow}>
              <Switch
                value={consent}
                onValueChange={setConsent}
                trackColor={{ false: colors.border, true: colors.accent }}
                thumbColor="#FFFFFF"
              />
              <Text style={styles.consentText}>Соглашаюсь с обработкой персональных данных (152-ФЗ)</Text>
            </View>
          </>
        ) : null}

        <Field
          label="Email"
          placeholder="you@example.com"
          value={email}
          onChangeText={setEmail}
          keyboardType="email-address"
          autoCapitalize="none"
          autoCorrect={false}
        />
        <Field
          label="Пароль"
          placeholder="Минимум 8 символов"
          value={password}
          onChangeText={setPassword}
          secureTextEntry
        />

        {mode === 'login' && needsTotp ? (
          <Field
            label="Код 2FA"
            placeholder="6 цифр из приложения-аутентификатора"
            value={totpCode}
            onChangeText={setTotpCode}
            keyboardType="number-pad"
            maxLength={16}
          />
        ) : null}

        {error ? <Text style={styles.error}>{error}</Text> : null}

        <Button
          title={mode === 'login' ? 'Войти' : 'Зарегистрироваться'}
          onPress={submit}
          loading={busy}
        />

        {mode === 'login' ? (
          <TouchableOpacity
            style={styles.forgot}
            onPress={() =>
              // Честно: отправка писем (SMTP) на бэкенде не подключена,
              // поэтому обещать «ссылка придёт на почту» нельзя.
              // Эндпоинт /auth/forgot здесь не вызывается намеренно.
              Alert.alert(
                'Восстановление пароля',
                'Восстановление по почте временно недоступно: отправка писем ещё не подключена. Напишите в поддержку — вам помогут сбросить пароль.',
              )
            }>
            <Text style={styles.forgotText}>Забыли пароль?</Text>
          </TouchableOpacity>
        ) : null}
      </ScrollView>
    </KeyboardAvoidingView>
  );
}

const styles = StyleSheet.create({
  root: { flexGrow: 1, padding: spacing.xl, paddingTop: 72, backgroundColor: colors.bg },
  logo: { width: 72, height: 72, borderRadius: radius.lg, alignSelf: 'center' },
  brand: { fontSize: 28, fontWeight: '700', color: colors.text, textAlign: 'center', marginTop: spacing.md },
  subtitle: { fontSize: 15, color: colors.secondary, textAlign: 'center', marginTop: 6, marginBottom: spacing.xl },
  tabs: {
    flexDirection: 'row',
    backgroundColor: colors.bgMuted,
    borderRadius: radius.md,
    padding: 4,
    marginBottom: spacing.lg,
  },
  tab: { flex: 1, paddingVertical: 10, alignItems: 'center', borderRadius: radius.sm },
  tabActive: { backgroundColor: colors.bg, borderWidth: 1, borderColor: colors.border },
  tabText: { fontSize: 15, fontWeight: '600', color: colors.secondary },
  tabTextActive: { color: colors.text },
  label: { fontSize: 14, fontWeight: '600', color: colors.text, marginBottom: 6 },
  chips: { flexDirection: 'row', marginBottom: spacing.md },
  consentRow: { flexDirection: 'row', alignItems: 'center', marginBottom: spacing.md, gap: 10 },
  consentText: { flex: 1, fontSize: 14, color: colors.secondary, lineHeight: 20 },
  error: { color: colors.danger, fontSize: 14, marginBottom: spacing.md, textAlign: 'center' },
  forgot: { marginTop: spacing.lg, alignItems: 'center' },
  forgotText: { color: colors.accent, fontSize: 15, fontWeight: '600' },
});
