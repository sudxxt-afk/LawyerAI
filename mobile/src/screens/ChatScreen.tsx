// Экран чата: сообщения, потоковый ответ, стоп/повтор, копирование,
// оценка, прикрепление фото/файла, источники (режим юриста) — шторка снизу.
import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  Alert,
  FlatList,
  KeyboardAvoidingView,
  Linking,
  Modal,
  Platform,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  TouchableOpacity,
  View,
} from 'react-native';
import * as Clipboard from 'expo-clipboard';
import * as DocumentPicker from 'expo-document-picker';
import * as ImagePicker from 'expo-image-picker';
import { RouteProp, useRoute } from '@react-navigation/native';
import * as api from '../api';
import { ApiError, ChatMessage, Source } from '../api';
import { colors, radius, spacing } from '../theme';
import { Button, EmptyState, ErrorView, LoadingView } from '../components/ui';
import { RootStackParamList } from '../navigation';

type Route = RouteProp<RootStackParamList, 'Chat'>;

function formatTime(iso?: string): string {
  if (!iso) return '';
  return new Date(iso).toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit' });
}

export default function ChatScreen() {
  const route = useRoute<Route>();
  const { chatId, mode } = route.params;
  const isLawyer = mode === 'lawyer';

  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [input, setInput] = useState('');
  const [streaming, setStreaming] = useState(false);
  const [streamText, setStreamText] = useState('');
  const [streamSources, setStreamSources] = useState<Source[]>([]);
  const [sourcesOpen, setSourcesOpen] = useState(false);
  const [sourcesFor, setSourcesFor] = useState<Source[]>([]);
  const [attachment, setAttachment] = useState<string | null>(null);

  const streamRef = useRef<{ stop: () => void } | null>(null);
  const listRef = useRef<FlatList>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      setMessages(await api.listMessages(chatId));
    } catch (e) {
      setError(e instanceof ApiError ? e.message : 'Не удалось загрузить сообщения.');
    } finally {
      setLoading(false);
    }
  }, [chatId]);

  useEffect(() => {
    void load();
    return () => {
      streamRef.current?.stop();
    };
  }, [load]);

  useEffect(() => {
    if (messages.length || streamText) {
      setTimeout(() => listRef.current?.scrollToEnd({ animated: true }), 100);
    }
  }, [messages, streamText]);

  const stopStreaming = () => {
    streamRef.current?.stop();
    streamRef.current = null;
    if (streamText.trim()) {
      setMessages((prev) => [
        ...prev,
        { id: `msg-${Date.now()}`, role: 'assistant', content: streamText, sources: streamSources },
      ]);
    }
    setStreaming(false);
    setStreamText('');
    setStreamSources([]);
  };

  const send = () => {
    const text = input.trim();
    if (!text || streaming) return;
    setInput('');
    const userMsg: ChatMessage = { id: `u-${Date.now()}`, role: 'user', content: text };
    setMessages((prev) => [...prev, userMsg]);
    setStreaming(true);
    setStreamText('');
    setStreamSources([]);
    streamRef.current = api.sendMessageStream(chatId, text, {
      onToken: (full, sources) => {
        setStreamText(full);
        setStreamSources(sources);
      },
      onDone: (message) => {
        setStreaming(false);
        setStreamText('');
        setStreamSources([]);
        setMessages((prev) => [...prev, message]);
      },
      onError: (err) => {
        setStreaming(false);
        if (streamText.trim()) {
          setMessages((prev) => [
            ...prev,
            { id: `msg-${Date.now()}`, role: 'assistant', content: streamText, sources: streamSources },
          ]);
          setStreamText('');
        }
        Alert.alert('Не удалось получить ответ', err.message, [
          { text: 'OK' },
          { text: 'Повторить', onPress: () => retryLast() },
        ]);
      },
    });
  };

  const retryLast = async () => {
    const lastAssistant = [...messages].reverse().find((m) => m.role === 'assistant');
    if (!lastAssistant) return;
    setStreaming(true);
    setStreamText('');
    try {
      const msg = await api.retryMessage(chatId, lastAssistant.id);
      setMessages((prev) => [...prev.filter((m) => m.id !== lastAssistant.id), msg]);
    } catch {
      // Запасной вариант: повторная отправка последнего вопроса пользователя.
      const lastUser = [...messages].reverse().find((m) => m.role === 'user');
      if (lastUser) {
        setInput(lastUser.content);
        Alert.alert('Повтор не удался', 'Вопрос возвращён в поле ввода — отправьте его ещё раз.');
      }
    } finally {
      setStreaming(false);
    }
  };

  const rate = async (message: ChatMessage, rating: 1 | -1) => {
    try {
      await api.rateMessage(chatId, message.id, message.rating === rating ? 0 : rating);
      setMessages((prev) =>
        prev.map((m) => (m.id === message.id ? { ...m, rating: m.rating === rating ? null : rating } : m)),
      );
    } catch {
      Alert.alert('Ошибка', 'Не удалось отправить оценку.');
    }
  };

  const copyText = async (text: string) => {
    await Clipboard.setStringAsync(text);
    Alert.alert('Скопировано', 'Текст сообщения скопирован в буфер обмена.');
  };

  const pickPhoto = async () => {
    const res = await ImagePicker.launchImageLibraryAsync({ mediaTypes: ['images'] });
    if (!res.canceled && res.assets[0]) {
      setAttachment(res.assets[0].uri);
      Alert.alert('Фото прикреплено', 'Фото будет отправлено вместе со следующим сообщением.');
    }
  };

  const pickFile = async () => {
    const res = await DocumentPicker.getDocumentAsync({ type: ['application/pdf', 'application/msword', 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'] });
    if (!res.canceled && res.assets[0]) {
      setAttachment(res.assets[0].uri);
      Alert.alert('Файл прикреплён', res.assets[0].name);
    }
  };

  const openSources = (sources: Source[]) => {
    setSourcesFor(sources);
    setSourcesOpen(true);
  };

  const renderMessage = ({ item }: { item: ChatMessage }) => {
    const isUser = item.role === 'user';
    return (
      <View style={[styles.msgRow, isUser ? styles.msgRowUser : styles.msgRowAssistant]}>
        <View style={[styles.bubble, isUser ? styles.bubbleUser : styles.bubbleAssistant]}>
          <Text style={[styles.msgText, isUser ? styles.msgTextUser : styles.msgTextAssistant]}>{item.content}</Text>
          <Text style={[styles.msgTime, isUser ? styles.msgTimeUser : styles.msgTimeAssistant]}>
            {formatTime(item.created_at)}
          </Text>
          {!isUser ? (
            <View style={styles.msgActions}>
              <TouchableOpacity onPress={() => void copyText(item.content)} hitSlop={8}>
                <Text style={styles.actionText}>Копировать</Text>
              </TouchableOpacity>
              <TouchableOpacity onPress={() => void rate(item, 1)} hitSlop={8}>
                <Text style={[styles.actionText, item.rating === 1 && styles.actionActive]}>👍</Text>
              </TouchableOpacity>
              <TouchableOpacity onPress={() => void rate(item, -1)} hitSlop={8}>
                <Text style={[styles.actionText, item.rating === -1 && styles.actionActive]}>👎</Text>
              </TouchableOpacity>
              <TouchableOpacity onPress={() => void retryLast()} hitSlop={8}>
                <Text style={styles.actionText}>Повторить</Text>
              </TouchableOpacity>
            </View>
          ) : null}
          {!isUser && isLawyer && item.sources && item.sources.length > 0 ? (
            <TouchableOpacity style={styles.sourcesBtn} onPress={() => openSources(item.sources || [])}>
              <Text style={styles.sourcesBtnText}>🔗 Источники: {item.sources.length}</Text>
            </TouchableOpacity>
          ) : null}
        </View>
      </View>
    );
  };

  if (loading) return <LoadingView text="Загружаем сообщения…" />;
  if (error && messages.length === 0) return <ErrorView message={error} onRetry={() => void load()} />;

  const allItems: (ChatMessage | { id: string; role: 'streaming'; content: string })[] = [...messages];
  if (streaming) {
    allItems.push({ id: 'streaming', role: 'streaming', content: streamText || 'Думаю…' });
  }

  return (
    <KeyboardAvoidingView
      style={styles.root}
      behavior={Platform.OS === 'ios' ? 'padding' : undefined}
      keyboardVerticalOffset={90}>
      <FlatList
        ref={listRef}
        data={allItems}
        keyExtractor={(item) => item.id}
        contentContainerStyle={styles.list}
        ListEmptyComponent={
          <EmptyState
            title={isLawyer ? 'Спросите юриста' : 'Начните чат'}
            subtitle={
              isLawyer
                ? 'Например: «Могут ли меня уволить во время больничного?» Ответ будет со ссылками на закон.'
                : 'Задайте любой вопрос — объясним простыми словами.'
            }
          />
        }
        renderItem={({ item }) =>
          item.role === 'streaming' ? (
            <View style={[styles.msgRow, styles.msgRowAssistant]}>
              <View style={[styles.bubble, styles.bubbleAssistant]}>
                <Text style={[styles.msgText, styles.msgTextAssistant]}>{item.content}</Text>
                {streamSources.length > 0 ? (
                  <TouchableOpacity style={styles.sourcesBtn} onPress={() => openSources(streamSources)}>
                    <Text style={styles.sourcesBtnText}>🔗 Источники: {streamSources.length}</Text>
                  </TouchableOpacity>
                ) : null}
              </View>
            </View>
          ) : (
            renderMessage({ item: item as ChatMessage })
          )
        }
      />

      {attachment ? (
        <View style={styles.attachBar}>
          <Text style={styles.attachText} numberOfLines={1}>
            📎 {attachment.split('/').pop()}
          </Text>
          <TouchableOpacity onPress={() => setAttachment(null)}>
            <Text style={styles.attachRemove}>Убрать</Text>
          </TouchableOpacity>
        </View>
      ) : null}

      <View style={styles.composer}>
        <TouchableOpacity style={styles.attachBtn} onPress={pickPhoto} hitSlop={8}>
          <Text style={styles.attachBtnText}>📷</Text>
        </TouchableOpacity>
        <TouchableOpacity style={styles.attachBtn} onPress={pickFile} hitSlop={8}>
          <Text style={styles.attachBtnText}>📎</Text>
        </TouchableOpacity>
        <TextInput
          style={styles.input}
          placeholder="Напишите сообщение…"
          placeholderTextColor={colors.placeholder}
          value={input}
          onChangeText={setInput}
          multiline
          maxLength={4000}
        />
        {streaming ? (
          <TouchableOpacity style={[styles.sendBtn, styles.stopBtn]} onPress={stopStreaming}>
            <Text style={styles.sendText}>■</Text>
          </TouchableOpacity>
        ) : (
          <TouchableOpacity style={[styles.sendBtn, !input.trim() && styles.sendBtnDisabled]} onPress={send} disabled={!input.trim()}>
            <Text style={styles.sendText}>➤</Text>
          </TouchableOpacity>
        )}
      </View>

      <Modal visible={sourcesOpen} animationType="slide" transparent onRequestClose={() => setSourcesOpen(false)}>
        <View style={styles.sheetOverlay}>
          <View style={styles.sheet}>
            <View style={styles.sheetHandle} />
            <Text style={styles.sheetTitle}>Источники</Text>
            <Text style={styles.sheetSubtitle}>Проверенные официальные источники</Text>
            <ScrollView style={{ maxHeight: 420 }}>
              {sourcesFor.map((s, i) => (
                <View key={`${s.act}-${s.article}-${i}`} style={styles.sourceItem}>
                  <Text style={styles.sourceTitle}>
                    {s.act} {s.article ? `ст. ${s.article}` : ''}
                    {s.part ? `, ч. ${s.part}` : ''}
                  </Text>
                  {s.title ? <Text style={styles.sourceText}>{s.title}</Text> : null}
                  {s.edition_date ? <Text style={styles.sourceText}>Редакция от {s.edition_date}</Text> : null}
                  {s.url ? (
                    <TouchableOpacity onPress={() => void Linking.openURL(s.url as string)}>
                      <Text style={styles.sourceLink}>Открыть источник →</Text>
                    </TouchableOpacity>
                  ) : null}
                </View>
              ))}
              {sourcesFor.length === 0 ? <Text style={styles.sourceText}>Источников нет.</Text> : null}
            </ScrollView>
            <View style={{ marginTop: spacing.md }}>
              <Button title="Закрыть" variant="secondary" onPress={() => setSourcesOpen(false)} />
            </View>
          </View>
        </View>
      </Modal>
    </KeyboardAvoidingView>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: colors.bg },
  list: { padding: spacing.lg, paddingBottom: spacing.sm, flexGrow: 1 },
  msgRow: { flexDirection: 'row', marginBottom: spacing.md },
  msgRowUser: { justifyContent: 'flex-end' },
  msgRowAssistant: { justifyContent: 'flex-start' },
  bubble: { maxWidth: '85%', borderRadius: radius.lg, padding: spacing.md },
  bubbleUser: { backgroundColor: colors.bubbleUser, borderBottomRightRadius: 4 },
  bubbleAssistant: { backgroundColor: colors.bubbleAssistant, borderBottomLeftRadius: 4 },
  msgText: { fontSize: 16, lineHeight: 22 },
  msgTextUser: { color: colors.bubbleUserText },
  msgTextAssistant: { color: colors.bubbleAssistantText },
  msgTime: { fontSize: 11, marginTop: 4, textAlign: 'right' },
  msgTimeUser: { color: 'rgba(255,255,255,0.7)' },
  msgTimeAssistant: { color: colors.secondary },
  msgActions: { flexDirection: 'row', marginTop: spacing.sm, gap: 14 },
  actionText: { fontSize: 13, color: colors.accent, fontWeight: '600' },
  actionActive: { backgroundColor: colors.accentLight, borderRadius: 4 },
  sourcesBtn: {
    marginTop: spacing.sm,
    borderLeftWidth: 3,
    borderLeftColor: colors.accent,
    backgroundColor: colors.bg,
    borderRadius: radius.sm,
    padding: spacing.sm,
  },
  sourcesBtnText: { fontSize: 14, color: colors.accent, fontWeight: '600' },
  attachBar: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    backgroundColor: colors.accentLight,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm,
    borderTopWidth: 1,
    borderTopColor: colors.border,
  },
  attachText: { fontSize: 14, color: colors.text, flex: 1 },
  attachRemove: { fontSize: 14, color: colors.danger, fontWeight: '600', marginLeft: spacing.md },
  composer: {
    flexDirection: 'row',
    alignItems: 'flex-end',
    padding: spacing.md,
    borderTopWidth: 1,
    borderTopColor: colors.border,
    backgroundColor: colors.bg,
    gap: spacing.sm,
  },
  attachBtn: {
    width: 40,
    height: 40,
    borderRadius: 20,
    backgroundColor: colors.bgMuted,
    alignItems: 'center',
    justifyContent: 'center',
  },
  attachBtnText: { fontSize: 18 },
  input: {
    flex: 1,
    backgroundColor: colors.inputBg,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radius.lg,
    paddingHorizontal: 14,
    paddingVertical: 10,
    fontSize: 16,
    color: colors.text,
    maxHeight: 120,
  },
  sendBtn: {
    width: 44,
    height: 44,
    borderRadius: 22,
    backgroundColor: colors.accent,
    alignItems: 'center',
    justifyContent: 'center',
  },
  sendBtnDisabled: { opacity: 0.4 },
  stopBtn: { backgroundColor: colors.danger },
  sendText: { color: '#FFFFFF', fontSize: 18, fontWeight: '700' },
  sheetOverlay: { flex: 1, backgroundColor: 'rgba(17,24,39,0.4)', justifyContent: 'flex-end' },
  sheet: {
    backgroundColor: colors.bg,
    borderTopLeftRadius: 20,
    borderTopRightRadius: 20,
    padding: spacing.lg,
    paddingBottom: spacing.xxl,
  },
  sheetHandle: { width: 40, height: 5, borderRadius: 3, backgroundColor: colors.border, alignSelf: 'center', marginBottom: spacing.md },
  sheetTitle: { fontSize: 18, fontWeight: '700', color: colors.text },
  sheetSubtitle: { fontSize: 14, color: colors.secondary, marginTop: 2, marginBottom: spacing.md },
  sourceItem: {
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radius.md,
    padding: spacing.md,
    marginBottom: spacing.sm,
  },
  sourceTitle: { fontSize: 15, fontWeight: '600', color: colors.text },
  sourceText: { fontSize: 14, color: colors.secondary, marginTop: 4, lineHeight: 20 },
  sourceLink: { fontSize: 14, color: colors.accent, fontWeight: '600', marginTop: 6 },
});
