// Каталог договоров: поиск по названию, категории чипами
// (GET /api/templates/categories), сортировка: популярные / новые / по названию.
// Запрос: GET /api/templates?q=&category=&sort=
// Каталог рассчитан на 30+ шаблонов (цель — 80).
import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  FlatList,
  RefreshControl,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  TouchableOpacity,
  View,
} from 'react-native';
import { useNavigation } from '@react-navigation/native';
import { NativeStackNavigationProp } from '@react-navigation/native-stack';
import * as api from '../api';
import { ApiError, ContractTemplate, TemplateCategory, TemplateSort } from '../api';
import { colors, radius, spacing } from '../theme';
import { Chip, EmptyState, ErrorView, LoadingView } from '../components/ui';
import { RootStackParamList } from '../navigation';

type Nav = NativeStackNavigationProp<RootStackParamList>;

const SORTS: { value: TemplateSort; label: string }[] = [
  { value: 'popular', label: 'Популярные' },
  { value: 'new', label: 'Новые' },
  { value: 'name', label: 'По названию' },
];

// Русские названия категорий из исследования (54 проверенных шаблона, 10 категорий).
// Используются как запасной вариант, если сервер не вернул свои названия.
export const CATEGORY_LABELS: Record<string, string> = {
  business: 'Бизнес',
  work: 'Работа',
  private: 'Частные',
  real_estate: 'Недвижимость',
  family: 'Семья',
  inheritance: 'Наследство',
  claims: 'Претензии',
  applications: 'Заявления',
  lawsuits: 'Иски',
  money: 'Деньги и займы',
  finance: 'Финансы',
};

function categoryTitle(cat: TemplateCategory): string {
  // Бэкенд GET /templates/categories отдаёт {id, name, count}.
  return cat.name || CATEGORY_LABELS[cat.id] || cat.id;
}

export default function ContractsScreen() {
  const navigation = useNavigation<Nav>();
  const [templates, setTemplates] = useState<ContractTemplate[]>([]);
  const [categories, setCategories] = useState<TemplateCategory[]>([]);
  const [query, setQuery] = useState('');
  const [category, setCategory] = useState<string>('');
  const [sort, setSort] = useState<TemplateSort>('popular');
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState('');
  const [debouncedQuery, setDebouncedQuery] = useState('');

  // Дебаунс поиска: запрос на сервер не чаще раза в 400 мс.
  useEffect(() => {
    const t = setTimeout(() => setDebouncedQuery(query.trim()), 400);
    return () => clearTimeout(t);
  }, [query]);

  const loadCategories = useCallback(async () => {
    try {
      const cats = await api.listTemplateCategories();
      if (cats.length > 0) setCategories(cats);
    } catch {
      // Категории необязательны: покажем запасной список.
    }
  }, []);

  const loadTemplates = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const list = await api.listTemplates({ q: debouncedQuery || undefined, category: category || undefined, sort });
      setTemplates(sortClient(list, sort));
    } catch (e) {
      setError(e instanceof ApiError ? e.message : 'Не удалось загрузить каталог.');
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, [debouncedQuery, category, sort]);

  useEffect(() => {
    void loadCategories();
  }, [loadCategories]);

  useEffect(() => {
    void loadTemplates();
  }, [loadTemplates]);

  const fallbackCategories = useMemo<TemplateCategory[]>(
    () => Object.entries(CATEGORY_LABELS).map(([id, name]) => ({ id, name })),
    [],
  );
  const shownCategories = categories.length > 0 ? categories : fallbackCategories;

  const total = templates.length;

  if (loading && templates.length === 0) return <LoadingView text="Загружаем каталог…" />;
  if (error && templates.length === 0) return <ErrorView message={error} onRetry={() => void loadTemplates()} />;

  return (
    <View style={styles.root}>
      <TextInput
        style={styles.search}
        placeholder="Поиск по названию договора"
        placeholderTextColor={colors.placeholder}
        value={query}
        onChangeText={setQuery}
        returnKeyType="search"
      />

      <ScrollView horizontal showsHorizontalScrollIndicator={false} style={styles.chipsRow}>
        <Chip label="Все" selected={category === ''} onPress={() => setCategory('')} />
        {shownCategories.map((c) => (
          <Chip
            key={c.id}
            label={c.count ? `${categoryTitle(c)} · ${c.count}` : categoryTitle(c)}
            selected={category === c.id}
            onPress={() => setCategory(category === c.id ? '' : c.id)}
          />
        ))}
      </ScrollView>

      <View style={styles.sortRow}>
        <Text style={styles.count}>{total} {plural(total, 'договор', 'договора', 'договоров')}</Text>
        <ScrollView horizontal showsHorizontalScrollIndicator={false}>
          {SORTS.map((s) => (
            <TouchableOpacity key={s.value} onPress={() => setSort(s.value)} hitSlop={8}>
              <Text style={[styles.sortLabel, sort === s.value && styles.sortLabelActive]}>{s.label}</Text>
            </TouchableOpacity>
          ))}
        </ScrollView>
      </View>

      {loading ? (
        <LoadingView text="Обновляем список…" />
      ) : (
        <FlatList
          data={templates}
          keyExtractor={(item) => item.slug}
          refreshControl={
            <RefreshControl refreshing={refreshing} onRefresh={() => { setRefreshing(true); void loadTemplates(); }} colors={[colors.accent]} />
          }
          ListEmptyComponent={
            <EmptyState
              title={debouncedQuery || category ? 'Ничего не найдено' : 'Каталог пуст'}
              subtitle={
                debouncedQuery || category
                  ? 'Попробуйте другой запрос или снимите фильтр по категории.'
                  : 'Шаблоны появятся здесь после загрузки на сервер.'
              }
              actionTitle={debouncedQuery || category ? 'Сбросить фильтры' : undefined}
              onAction={
                debouncedQuery || category
                  ? () => {
                      setQuery('');
                      setCategory('');
                    }
                  : undefined
              }
            />
          }
          renderItem={({ item }) => (
            <TouchableOpacity
              style={styles.card}
              onPress={() => navigation.navigate('Questionnaire', { slug: item.slug, title: item.title })}
              activeOpacity={0.85}>
              <View style={styles.cardIcon}>
                <Text style={styles.cardIconText}>📄</Text>
              </View>
              <View style={styles.cardBody}>
                <Text style={styles.cardTitle} numberOfLines={2}>
                  {item.title}
                </Text>
                {item.description ? (
                  <Text style={styles.cardDesc} numberOfLines={2}>
                    {item.description}
                  </Text>
                ) : null}
                <View style={styles.cardMeta}>
                  <Text style={styles.cardCategory}>{item.category_name || CATEGORY_LABELS[item.category] || item.category}</Text>
                  {item.version ? <Text style={styles.cardVersion}>v{item.version}</Text> : null}
                </View>
              </View>
              <Text style={styles.chevron}>›</Text>
            </TouchableOpacity>
          )}
        />
      )}
    </View>
  );
}

/** Клиентская досортировка на случай, если сервер вернул неотсортированный список. */
function sortClient(list: ContractTemplate[], sort: TemplateSort): ContractTemplate[] {
  const copy = [...list];
  if (sort === 'name') copy.sort((a, b) => a.title.localeCompare(b.title, 'ru'));
  else if (sort === 'new')
    copy.sort((a, b) => (b.created_at || '').localeCompare(a.created_at || ''));
  else copy.sort((a, b) => (b.popularity || 0) - (a.popularity || 0));
  return copy;
}

function plural(n: number, one: string, few: string, many: string): string {
  const m = Math.abs(n) % 100;
  const d = m % 10;
  if (m > 10 && m < 20) return many;
  if (d > 1 && d < 5) return few;
  if (d === 1) return one;
  return many;
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: colors.bgMuted, padding: spacing.lg },
  search: {
    backgroundColor: colors.bg,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radius.md,
    paddingHorizontal: 14,
    paddingVertical: 11,
    fontSize: 16,
    color: colors.text,
    marginBottom: spacing.md,
  },
  chipsRow: { flexGrow: 0, marginBottom: spacing.sm },
  sortRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', marginBottom: spacing.sm },
  count: { fontSize: 14, color: colors.secondary, marginRight: spacing.md },
  sortLabel: { fontSize: 14, color: colors.secondary, marginLeft: spacing.md, fontWeight: '500' },
  sortLabelActive: { color: colors.accent, fontWeight: '700' },
  card: {
    flexDirection: 'row',
    backgroundColor: colors.bg,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radius.lg,
    padding: spacing.md,
    marginBottom: spacing.sm,
    alignItems: 'center',
  },
  cardIcon: {
    width: 48,
    height: 48,
    borderRadius: radius.md,
    backgroundColor: colors.accentLight,
    alignItems: 'center',
    justifyContent: 'center',
    marginRight: spacing.md,
  },
  cardIconText: { fontSize: 22 },
  cardBody: { flex: 1 },
  cardTitle: { fontSize: 16, fontWeight: '600', color: colors.text },
  cardDesc: { fontSize: 14, color: colors.secondary, marginTop: 2, lineHeight: 19 },
  cardMeta: { flexDirection: 'row', alignItems: 'center', marginTop: 6, gap: 8 },
  cardCategory: { fontSize: 13, color: colors.accent, fontWeight: '600' },
  cardVersion: { fontSize: 12, color: colors.secondary },
  badgeNew: {
    fontSize: 12,
    color: '#FFFFFF',
    backgroundColor: colors.accent,
    borderRadius: radius.sm,
    paddingHorizontal: 6,
    paddingVertical: 2,
    overflow: 'hidden',
    fontWeight: '700',
  },
  chevron: { fontSize: 22, color: colors.secondary, marginLeft: spacing.sm },
});
