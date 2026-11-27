// Оплата: список тарифов, текущий тариф, оформление (mock-провайдер),
// счета, отмена автопродления.
import React, { useEffect, useState } from 'react';
import { Alert, ScrollView, StyleSheet, Text, View } from 'react-native';
import * as api from '../api';
import { ApiError, Invoice, Tariff } from '../api';
import { colors, radius, spacing } from '../theme';
import { Button, Card, ErrorView, LoadingView } from '../components/ui';

function formatPrice(t: Tariff): string {
  if (!t.price) return 'Бесплатно';
  return `${t.price.toLocaleString('ru-RU')} ₽${t.period ? ` / ${t.period}` : ''}`;
}

export default function BillingScreen() {
  const [tariffs, setTariffs] = useState<Tariff[]>([]);
  const [invoices, setInvoices] = useState<Invoice[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [busySlug, setBusySlug] = useState<string | null>(null);

  const load = async () => {
    setLoading(true);
    setError('');
    try {
      const [t, inv] = await Promise.all([api.getTariffs(), api.listInvoices()]);
      setTariffs(t);
      setInvoices(inv);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : 'Не удалось загрузить тарифы.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void load();
  }, []);

  const subscribe = async (tariff: Tariff) => {
    setBusySlug(tariff.slug);
    try {
      const res = await api.subscribe(tariff.slug);
      if (res.url) {
        Alert.alert('Оплата', 'Откроется страница оплаты. После оплаты тариф активируется автоматически.');
      } else {
        Alert.alert('Готово', `Тариф «${tariff.title}» оформлен.`);
      }
      await load();
    } catch (e) {
      Alert.alert('Не удалось оформить тариф', e instanceof ApiError ? e.message : 'Попробуйте снова.');
    } finally {
      setBusySlug(null);
    }
  };

  const cancel = () => {
    Alert.alert('Отменить автопродление?', 'Текущий тариф будет действовать до конца оплаченного периода.', [
      { text: 'Назад', style: 'cancel' },
      {
        text: 'Отменить',
        style: 'destructive',
        onPress: async () => {
          try {
            await api.cancelAutorenew();
            Alert.alert('Готово', 'Автопродление отменено.');
          } catch (e) {
            Alert.alert('Ошибка', e instanceof ApiError ? e.message : 'Попробуйте снова.');
          }
        },
      },
    ]);
  };

  if (loading) return <LoadingView text="Загружаем тарифы…" />;
  if (error && tariffs.length === 0) return <ErrorView message={error} onRetry={() => void load()} />;

  return (
    <ScrollView style={styles.root} contentContainerStyle={styles.content}>
      {tariffs.map((t) => (
        <Card key={t.slug}>
          <View style={styles.head}>
            <Text style={styles.title}>{t.title}</Text>
            {t.current ? <Text style={styles.currentBadge}>Текущий</Text> : null}
          </View>
          <Text style={styles.price}>{formatPrice(t)}</Text>
          {t.lawyer_per_day !== undefined ? (
            <Text style={styles.feature}>Запросы юристу: {t.lawyer_per_day} в день</Text>
          ) : null}
          {t.general_per_day !== undefined ? (
            <Text style={styles.feature}>Обычные запросы: {t.general_per_day} в день</Text>
          ) : null}
          {t.docs_per_month !== undefined ? (
            <Text style={styles.feature}>Документы: {t.docs_per_month} в месяц</Text>
          ) : null}
          {t.max_file_mb !== undefined ? (
            <Text style={styles.feature}>Файлы до {t.max_file_mb} МБ</Text>
          ) : null}
          {t.review ? <Text style={styles.feature}>Проверка договоров</Text> : null}
          {(t.features || []).map((f) => (
            <Text key={f} style={styles.feature}>
              • {f}
            </Text>
          ))}
          {!t.current ? (
            <View style={{ marginTop: spacing.md }}>
              <Button
                title={t.price ? 'Оформить' : 'Перейти на бесплатный'}
                onPress={() => void subscribe(t)}
                loading={busySlug === t.slug}
              />
            </View>
          ) : null}
        </Card>
      ))}

      <Text style={styles.sectionTitle}>Счета</Text>
      {invoices.length === 0 ? (
        <Text style={styles.empty}>Счетов пока нет.</Text>
      ) : (
        invoices.map((inv) => (
          <View key={inv.id} style={styles.invoice}>
            <Text style={styles.invoiceTitle}>
              {inv.tariff || 'Счёт'} · {inv.amount ? `${inv.amount.toLocaleString('ru-RU')} ₽` : ''}
            </Text>
            <Text style={styles.invoiceMeta}>
              {inv.date ? new Date(inv.date).toLocaleDateString('ru-RU') : ''} {inv.status ? `· ${inv.status}` : ''}
            </Text>
          </View>
        ))
      )}

      <View style={{ marginTop: spacing.lg }}>
        <Button title="Отменить автопродление" variant="ghost" onPress={cancel} />
      </View>
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: colors.bgMuted },
  content: { padding: spacing.lg, paddingBottom: spacing.xxl },
  head: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  title: { fontSize: 18, fontWeight: '700', color: colors.text },
  currentBadge: {
    fontSize: 12,
    fontWeight: '700',
    color: '#FFFFFF',
    backgroundColor: colors.accent,
    borderRadius: radius.sm,
    paddingHorizontal: 8,
    paddingVertical: 3,
    overflow: 'hidden',
  },
  price: { fontSize: 16, fontWeight: '600', color: colors.accent, marginTop: 6, marginBottom: spacing.sm },
  feature: { fontSize: 14, color: colors.secondary, lineHeight: 21 },
  sectionTitle: { fontSize: 17, fontWeight: '700', color: colors.text, marginVertical: spacing.md },
  empty: { fontSize: 14, color: colors.secondary },
  invoice: {
    backgroundColor: colors.bg,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radius.lg,
    padding: spacing.md,
    marginBottom: spacing.sm,
  },
  invoiceTitle: { fontSize: 15, fontWeight: '600', color: colors.text },
  invoiceMeta: { fontSize: 13, color: colors.secondary, marginTop: 2 },
});
