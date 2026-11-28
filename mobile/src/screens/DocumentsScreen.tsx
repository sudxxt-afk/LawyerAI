// Список документов: фильтры (все / корзина), поиск, pull-to-refresh.
import React, { useCallback, useEffect, useState } from 'react';
import {
  Alert,
  FlatList,
  RefreshControl,
  StyleSheet,
  Text,
  TextInput,
  TouchableOpacity,
  View,
} from 'react-native';
import { useFocusEffect, useNavigation } from '@react-navigation/native';
import { NativeStackNavigationProp } from '@react-navigation/native-stack';
import * as api from '../api';
import { ApiError, DocumentItem } from '../api';
import { colors, radius, spacing } from '../theme';
import { EmptyState, ErrorView, LoadingView } from '../components/ui';
import { RootStackParamList } from '../navigation';

type Nav = NativeStackNavigationProp<RootStackParamList>;

function formatDate(iso?: string): string {
  if (!iso) return '';
  return new Date(iso).toLocaleDateString('ru-RU', { day: '2-digit', month: '2-digit', year: 'numeric' });
}

export default function DocumentsScreen() {
  const navigation = useNavigation<Nav>();
  const [docs, setDocs] = useState<DocumentItem[]>([]);
  const [query, setQuery] = useState('');
  const [showTrash, setShowTrash] = useState(false);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState('');

  const load = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      setDocs(await api.listDocuments({ status: showTrash ? 'trash' : 'active' }));
    } catch (e) {
      setError(e instanceof ApiError ? e.message : 'Не удалось загрузить документы.');
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, [showTrash]);

  useEffect(() => {
    void load();
  }, [load]);

  useFocusEffect(
    useCallback(() => {
      void load();
    }, [load]),
  );

  const filtered = docs.filter((d) =>
    query.trim() ? d.title.toLowerCase().includes(query.trim().toLowerCase()) : true,
  );

  if (loading) return <LoadingView text="Загружаем документы…" />;
  if (error && docs.length === 0) return <ErrorView message={error} onRetry={() => void load()} />;

  return (
    <View style={styles.root}>
      <View style={styles.tabs}>
        <TouchableOpacity style={[styles.tab, !showTrash && styles.tabActive]} onPress={() => setShowTrash(false)}>
          <Text style={[styles.tabText, !showTrash && styles.tabTextActive]}>Все</Text>
        </TouchableOpacity>
        <TouchableOpacity style={[styles.tab, showTrash && styles.tabActive]} onPress={() => setShowTrash(true)}>
          <Text style={[styles.tabText, showTrash && styles.tabTextActive]}>Корзина</Text>
        </TouchableOpacity>
      </View>

      <TextInput
        style={styles.search}
        placeholder="Поиск по документам"
        placeholderTextColor={colors.placeholder}
        value={query}
        onChangeText={setQuery}
      />

      <FlatList
        data={filtered}
        keyExtractor={(item) => item.id}
        refreshControl={<RefreshControl refreshing={refreshing} onRefresh={() => { setRefreshing(true); void load(); }} colors={[colors.accent]} />}
        ListEmptyComponent={
          <EmptyState
            title={showTrash ? 'Корзина пуста' : query ? 'Ничего не найдено' : 'Пока нет документов'}
            subtitle={
              showTrash
                ? 'Удалённые документы появятся здесь.'
                : query
                  ? 'Попробуйте изменить запрос.'
                  : 'Создайте первый договор в разделе «Договоры».'
            }
            actionTitle={showTrash || query ? undefined : 'К каталогу договоров'}
            onAction={
              showTrash || query
                ? undefined
                : () => navigation.navigate('Main', { screen: 'Contracts' })
            }
          />
        }
        renderItem={({ item }) => (
          <TouchableOpacity
            style={styles.item}
            onPress={() => navigation.navigate('DocumentDetail', { documentId: item.id, title: item.title })}>
            <View style={styles.icon}>
              <Text style={styles.iconText}>📄</Text>
            </View>
            <View style={styles.body}>
              <Text style={styles.title} numberOfLines={2}>
                {item.title}
              </Text>
              <Text style={styles.meta}>
                {item.template_title || item.template_slug || ''}
                {item.version ? ` · версия ${item.version}` : ''}
              </Text>
              <Text style={styles.meta}>{formatDate(item.updated_at || item.created_at)}</Text>
            </View>
            <Text style={styles.chevron}>›</Text>
          </TouchableOpacity>
        )}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: colors.bgMuted, padding: spacing.lg },
  tabs: {
    flexDirection: 'row',
    backgroundColor: colors.bg,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radius.md,
    padding: 4,
    marginBottom: spacing.md,
  },
  tab: { flex: 1, paddingVertical: 10, alignItems: 'center', borderRadius: radius.sm },
  tabActive: { backgroundColor: colors.accent },
  tabText: { fontSize: 15, fontWeight: '600', color: colors.secondary },
  tabTextActive: { color: '#FFFFFF' },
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
  item: {
    flexDirection: 'row',
    backgroundColor: colors.bg,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radius.lg,
    padding: spacing.md,
    marginBottom: spacing.sm,
    alignItems: 'center',
  },
  icon: {
    width: 44,
    height: 44,
    borderRadius: radius.md,
    backgroundColor: colors.accentLight,
    alignItems: 'center',
    justifyContent: 'center',
    marginRight: spacing.md,
  },
  iconText: { fontSize: 20 },
  body: { flex: 1 },
  title: { fontSize: 16, fontWeight: '600', color: colors.text },
  meta: { fontSize: 13, color: colors.secondary, marginTop: 2 },
  chevron: { fontSize: 22, color: colors.secondary, marginLeft: spacing.sm },
});
