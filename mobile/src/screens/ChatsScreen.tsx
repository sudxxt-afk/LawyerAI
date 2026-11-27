// Список чатов: табы Юрист / Обычный, поиск, долгое нажатие — меню
// (закрепить, переименовать, удалить).
import React, { useCallback, useEffect, useState } from 'react';
import {
  ActionSheetIOS,
  Alert,
  FlatList,
  Modal,
  Platform,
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
import { ApiError, Chat, ChatMode } from '../api';
import { colors, radius, spacing } from '../theme';
import { Button, EmptyState, ErrorView, LoadingView } from '../components/ui';
import { RootStackParamList } from '../navigation';

type Nav = NativeStackNavigationProp<RootStackParamList>;

function formatDate(iso?: string): string {
  if (!iso) return '';
  const d = new Date(iso);
  return d.toLocaleDateString('ru-RU', { day: '2-digit', month: '2-digit', year: 'numeric' });
}

export default function ChatsScreen() {
  const navigation = useNavigation<Nav>();
  const [mode, setMode] = useState<ChatMode>('lawyer');
  const [chats, setChats] = useState<Chat[]>([]);
  const [query, setQuery] = useState('');
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState('');
  const [renameTarget, setRenameTarget] = useState<Chat | null>(null);
  const [renameText, setRenameText] = useState('');

  const load = useCallback(
    async (showSpinner = true) => {
      if (showSpinner) setLoading(true);
      setError('');
      try {
        const list = await api.listChats(mode);
        const sorted = [...list].sort((a, b) => {
          if (!!b.pinned !== !!a.pinned) return b.pinned ? 1 : -1;
          return (b.updated_at || b.created_at || '').localeCompare(a.updated_at || a.created_at || '');
        });
        setChats(sorted);
      } catch (e) {
        setError(e instanceof ApiError ? e.message : 'Не удалось загрузить чаты.');
      } finally {
        setLoading(false);
        setRefreshing(false);
      }
    },
    [mode],
  );

  useEffect(() => {
    void load();
  }, [load]);

  useFocusEffect(
    useCallback(() => {
      void load(false);
    }, [load]),
  );

  const filtered = chats.filter((c) =>
    query.trim() ? c.title.toLowerCase().includes(query.trim().toLowerCase()) : true,
  );

  const newChat = async () => {
    try {
      const chat = await api.createChat(mode);
      navigation.navigate('Chat', { chatId: chat.id, mode, title: chat.title });
    } catch (e) {
      Alert.alert('Не удалось создать чат', e instanceof ApiError ? e.message : 'Попробуйте снова.');
    }
  };

  // Переименование — через модальное окно: Alert.prompt есть только на iOS.
  const renameChat = (chat: Chat) => {
    setRenameTarget(chat);
    setRenameText(chat.title);
  };

  const saveRename = async () => {
    if (!renameTarget) return;
    const title = renameText.trim();
    if (!title) return;
    try {
      await api.updateChat(renameTarget.id, { title });
      setRenameTarget(null);
      void load(false);
    } catch (e) {
      Alert.alert('Ошибка', e instanceof ApiError ? e.message : 'Не удалось переименовать.');
    }
  };

  const showActions = (chat: Chat) => {
    const doDelete = () => {
      Alert.alert('Удалить чат?', 'Сообщения чата будут удалены без возможности восстановления.', [
        { text: 'Отмена', style: 'cancel' },
        {
          text: 'Удалить',
          style: 'destructive',
          onPress: async () => {
            try {
              await api.deleteChat(chat.id);
              void load(false);
            } catch (e) {
              Alert.alert('Ошибка', e instanceof ApiError ? e.message : 'Не удалось удалить чат.');
            }
          },
        },
      ]);
    };
    const doPin = async () => {
      try {
        await api.pinChat(chat.id, !chat.pinned);
        void load(false);
      } catch (e) {
        Alert.alert('Ошибка', e instanceof ApiError ? e.message : 'Не удалось закрепить чат.');
      }
    };
    if (Platform.OS === 'ios') {
      ActionSheetIOS.showActionSheetWithOptions(
        {
          options: ['Отмена', chat.pinned ? 'Открепить' : 'Закрепить', 'Переименовать', 'Удалить'],
          destructiveButtonIndex: 3,
          cancelButtonIndex: 0,
        },
        (idx) => {
          if (idx === 1) void doPin();
          if (idx === 2) renameChat(chat);
          if (idx === 3) doDelete();
        },
      );
    } else {
      Alert.alert(chat.title, undefined, [
        { text: chat.pinned ? 'Открепить' : 'Закрепить', onPress: () => void doPin() },
        { text: 'Переименовать', onPress: () => renameChat(chat) },
        { text: 'Удалить', style: 'destructive', onPress: doDelete },
        { text: 'Отмена', style: 'cancel' },
      ]);
    }
  };

  if (loading) return <LoadingView text="Загружаем чаты…" />;
  if (error && chats.length === 0) return <ErrorView message={error} onRetry={() => void load()} />;

  return (
    <View style={styles.root}>
      <View style={styles.tabs}>
        {(
          [
            { value: 'lawyer', label: 'Юрист' },
            { value: 'general', label: 'Обычный' },
          ] as { value: ChatMode; label: string }[]
        ).map((t) => (
          <TouchableOpacity
            key={t.value}
            style={[styles.tab, mode === t.value && styles.tabActive]}
            onPress={() => setMode(t.value)}>
            <Text style={[styles.tabText, mode === t.value && styles.tabTextActive]}>{t.label}</Text>
          </TouchableOpacity>
        ))}
      </View>

      <TextInput
        style={styles.search}
        placeholder="Поиск по чатам"
        placeholderTextColor={colors.placeholder}
        value={query}
        onChangeText={setQuery}
      />

      <FlatList
        data={filtered}
        keyExtractor={(item) => item.id}
        refreshControl={<RefreshControl refreshing={refreshing} onRefresh={() => { setRefreshing(true); void load(false); }} colors={[colors.accent]} />}
        ListEmptyComponent={
          <EmptyState
            title={query ? 'Ничего не найдено' : 'Пока нет чатов'}
            subtitle={
              query
                ? 'Попробуйте изменить запрос.'
                : mode === 'lawyer'
                  ? 'Задайте первый вопрос юристу — ответ будет со ссылками на закон.'
                  : 'Начните обычный чат для быстрого вопроса.'
            }
            actionTitle="Новый чат"
            onAction={newChat}
          />
        }
        renderItem={({ item }) => (
          <TouchableOpacity
            style={styles.item}
            onPress={() => navigation.navigate('Chat', { chatId: item.id, mode: item.mode, title: item.title })}
            onLongPress={() => showActions(item)}>
            <View style={[styles.avatar, item.mode === 'lawyer' ? styles.avatarLawyer : styles.avatarGeneral]}>
              <Text style={styles.avatarText}>{item.mode === 'lawyer' ? '§' : '💬'}</Text>
            </View>
            <View style={styles.itemBody}>
              <View style={styles.itemRow}>
                <Text style={styles.itemTitle} numberOfLines={1}>
                  {item.pinned ? '📌 ' : ''}
                  {item.title}
                </Text>
                <Text style={styles.itemDate}>{formatDate(item.updated_at || item.created_at)}</Text>
              </View>
              {item.last_message ? (
                <Text style={styles.itemPreview} numberOfLines={1}>
                  {item.last_message}
                </Text>
              ) : (
                <Text style={styles.itemPreview}>Новый чат</Text>
              )}
            </View>
          </TouchableOpacity>
        )}
      />

      <TouchableOpacity style={styles.fab} onPress={newChat} activeOpacity={0.85}>
        <Text style={styles.fabText}>+ Новый чат</Text>
      </TouchableOpacity>

      <Modal visible={renameTarget !== null} animationType="fade" transparent onRequestClose={() => setRenameTarget(null)}>
        <View style={styles.modalOverlay}>
          <View style={styles.modalBox}>
            <Text style={styles.modalTitle}>Переименовать чат</Text>
            <TextInput
              style={styles.modalInput}
              value={renameText}
              onChangeText={setRenameText}
              placeholder="Название чата"
              placeholderTextColor={colors.placeholder}
              autoFocus
              maxLength={100}
            />
            <View style={styles.modalButtons}>
              <View style={{ flex: 1, marginRight: spacing.sm }}>
                <Button title="Отмена" variant="secondary" onPress={() => setRenameTarget(null)} />
              </View>
              <View style={{ flex: 1 }}>
                <Button title="Сохранить" onPress={() => void saveRename()} />
              </View>
            </View>
          </View>
        </View>
      </Modal>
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
  avatar: {
    width: 44,
    height: 44,
    borderRadius: 22,
    alignItems: 'center',
    justifyContent: 'center',
    marginRight: spacing.md,
  },
  avatarLawyer: { backgroundColor: colors.accentLight },
  avatarGeneral: { backgroundColor: colors.bgMuted, borderWidth: 1, borderColor: colors.border },
  avatarText: { fontSize: 20, color: colors.accent, fontWeight: '700' },
  itemBody: { flex: 1 },
  itemRow: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' },
  itemTitle: { fontSize: 16, fontWeight: '600', color: colors.text, flex: 1, marginRight: spacing.sm },
  itemDate: { fontSize: 12, color: colors.secondary },
  itemPreview: { fontSize: 14, color: colors.secondary, marginTop: 2 },
  fab: {
    backgroundColor: colors.accent,
    borderRadius: radius.md,
    paddingVertical: 14,
    alignItems: 'center',
    marginTop: spacing.sm,
  },
  fabText: { color: '#FFFFFF', fontSize: 16, fontWeight: '600' },
  modalOverlay: { flex: 1, backgroundColor: 'rgba(17,24,39,0.4)', justifyContent: 'center', padding: spacing.xl },
  modalBox: { backgroundColor: colors.bg, borderRadius: radius.lg, padding: spacing.lg },
  modalTitle: { fontSize: 18, fontWeight: '700', color: colors.text, marginBottom: spacing.md },
  modalInput: {
    backgroundColor: colors.bg,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radius.md,
    paddingHorizontal: 14,
    paddingVertical: 12,
    fontSize: 16,
    color: colors.text,
    marginBottom: spacing.md,
  },
  modalButtons: { flexDirection: 'row' },
});
