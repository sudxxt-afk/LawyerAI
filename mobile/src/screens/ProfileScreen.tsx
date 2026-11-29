// Профиль: данные пользователя, тариф и лимиты, переход к настройкам и оплате.
import { useCallback, useEffect, useState } from 'react';
import { Alert, ScrollView, StyleSheet, Text, View } from 'react-native';
import { useFocusEffect, useNavigation } from '@react-navigation/native';
import { NativeStackNavigationProp } from '@react-navigation/native-stack';
import * as api from '../api';
import { ApiError, Tariff, Usage } from '../api';
import { useAuth } from '../auth';
import { colors, spacing } from '../theme';
import { Button, Card, ErrorView, LoadingView } from '../components/ui';
import { RootStackParamList } from '../navigation';

type Nav = NativeStackNavigationProp<RootStackParamList>;

const TARIFF_LABELS: Record<string, string> = {
  free: 'Бесплатный',
  standard: 'Стандарт',
  pro: 'Про',
  team: 'Команда',
};

const USER_TYPE_LABELS: Record<string, string> = {
  individual: 'Физическое лицо',
  ip: 'ИП',
  company: 'Компания',
  lawyer: 'Юрист',
};

/** Строка лимита. Порядок важен: `limit === -1` («без лимита») надо
 * проверять ДО `limit <= 0`, иначе ветка «без лимита» недостижима. */
function usageBar(used: number | undefined, limit: number | undefined): string {
  if (limit === -1) return used !== undefined ? `${used} / ∞` : 'без лимита';
  if (limit === undefined || limit <= 0) {
    return used !== undefined ? `${used}` : '—';
  }
  if (used === undefined) return `до ${limit}`;
  return `${used} / ${limit}`;
}

export default function ProfileScreen() {
  const { user, signOut } = useAuth();
  const navigation = useNavigation<Nav>();
  const [tariffs, setTariffs] = useState<Tariff[]>([]);
  const [usage, setUsage] = useState<Usage>({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const load = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const [t, u] = await Promise.all([api.getTariffs(), api.getUsage()]);
      setTariffs(t);
      setUsage(u);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : 'Не удалось загрузить профиль.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  useFocusEffect(
    useCallback(() => {
      void load();
    }, [load]),
  );

  const tariffId = usage.tariff?.id || user?.tariff;
  const currentTariff =
    tariffs.find((t) => t.id === tariffId) || null;

  // Лимиты — из объекта tariff в ответе /billing/usage, запасной
  // вариант — список тарифов; использовано — из usage.used.
  const lawyerLimit = usage.tariff?.lawyer_per_day ?? currentTariff?.lawyer_per_day;
  const generalLimit = usage.tariff?.general_per_day ?? currentTariff?.general_per_day;
  const docsLimit = usage.tariff?.docs_per_month ?? currentTariff?.docs_per_month;
  const lawyerUsed = usage.used?.lawyer_today;
  const generalUsed = usage.used?.general_today;
  const docsUsed = usage.used?.docs_this_month;

  const logout = () => {
    Alert.alert('Выйти из аккаунта?', undefined, [
      { text: 'Отмена', style: 'cancel' },
      { text: 'Выйти', style: 'destructive', onPress: () => void signOut() },
    ]);
  };

  if (loading) return <LoadingView text="Загружаем профиль…" />;
  if (error && !user) return <ErrorView message={error} onRetry={() => void load()} />;

  return (
    <ScrollView style={styles.root} contentContainerStyle={styles.content}>
      <Card>
        <Text style={styles.name}>{user?.name || 'Пользователь'}</Text>
        <Text style={styles.email}>{user?.email || ''}</Text>
        {user?.user_type ? (
          <Text style={styles.meta}>
            {USER_TYPE_LABELS[user.user_type] || user.user_type}
          </Text>
        ) : null}
      </Card>

      <Card>
        <Text style={styles.cardTitle}>Тариф</Text>
        <Text style={styles.tariffName}>
          {currentTariff ? currentTariff.name : usage.tariff?.name || TARIFF_LABELS[tariffId || 'free'] || 'Бесплатный'}
        </Text>
        <View style={styles.usageRow}>
          <Text style={styles.usageLabel}>Запросы юристу сегодня</Text>
          <Text style={styles.usageValue}>{usageBar(lawyerUsed, lawyerLimit)}</Text>
        </View>
        <View style={styles.usageRow}>
          <Text style={styles.usageLabel}>Обычные запросы сегодня</Text>
          <Text style={styles.usageValue}>{usageBar(generalUsed, generalLimit)}</Text>
        </View>
        <View style={styles.usageRow}>
          <Text style={styles.usageLabel}>Документы в этом месяце</Text>
          <Text style={styles.usageValue}>{usageBar(docsUsed, docsLimit)}</Text>
        </View>
        {error ? <Text style={styles.warn}>{error}</Text> : null}
        <View style={{ marginTop: spacing.md }}>
          <Button title="Сменить тариф" variant="secondary" onPress={() => navigation.navigate('Billing')} />
        </View>
      </Card>

      <Button title="Настройки" variant="secondary" onPress={() => navigation.navigate('Settings')} />
      <View style={{ height: spacing.sm }} />
      <Button title="Оплата и счета" variant="secondary" onPress={() => navigation.navigate('Billing')} />
      <View style={{ height: spacing.sm }} />
      <Button title="Выйти" variant="danger" onPress={logout} />
      <Text style={styles.version}>LawyerAI · версия 1.0.0</Text>
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: colors.bgMuted },
  content: { padding: spacing.lg, paddingBottom: spacing.xxl },
  name: { fontSize: 20, fontWeight: '700', color: colors.text },
  email: { fontSize: 15, color: colors.secondary, marginTop: 4 },
  meta: { fontSize: 14, color: colors.secondary, marginTop: 4 },
  cardTitle: { fontSize: 14, fontWeight: '700', color: colors.secondary, marginBottom: 6 },
  tariffName: { fontSize: 18, fontWeight: '700', color: colors.accent, marginBottom: spacing.md },
  usageRow: { flexDirection: 'row', justifyContent: 'space-between', paddingVertical: 6 },
  usageLabel: { fontSize: 15, color: colors.text },
  usageValue: { fontSize: 15, fontWeight: '600', color: colors.text },
  warn: { fontSize: 13, color: colors.warning, marginTop: spacing.sm },
  version: { fontSize: 13, color: colors.secondary, textAlign: 'center', marginTop: spacing.xl },
});
