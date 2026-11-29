// Экран чата: сообщения, потоковый ответ, стоп/повтор, копирование,
// оценка, источники (режим юриста) — шторка снизу, статус веб-поиска.
// Вложения: PDF/DOCX/TXT через системный выбор файлов; сервер читает
// файл и учитывает его в ответе. Фото не принимаются — бэкенд берёт
// только документы (PDF/DOCX/TXT), поэтому кнопки «фото» нет.
import { useCallback, useEffect, useRef, useState } from 'react';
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
import { RouteProp, useRoute } from '@react-navigation/native';
import * as api from '../api';
import { ApiError, ChatAttachment, ChatMessage, Source, WebSearchMeta } from '../api';
import { colors, radius, spacing } from '../theme';
import { Button, EmptyState, ErrorView, LoadingView } from '../components/ui';
import { RootStackParamList } from '../navigation';

type Route = RouteProp<RootStackParamList, 'Chat'>;

function formatTime(iso?: string): string {
  if (!iso) return '';
  return new Date(iso).toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit' });
}

function formatWebSearch(ws?: WebSearchMeta): string | null {
  if (!ws) return null;
  if (ws.used) {
    return `Поиск в интернете: использован (${ws.provider}, источников: ${ws.results_count}${ws.cached ? ', из кэша' : ''})`;
  }
  return `Поиск в интернете: недоступен${ws.reason ? ` — ${ws.reason}` : ''}`;
}

function sourceTitle(s: Source): string {
  // Веб-источники без act/article: заголовок — title или URL, иначе пусто не показываем.
  if (s.act || s.article) {
    return `${s.act} ${s.article ? `ст. ${s.article}` : ''}${s.part ? `, ч. ${s.part}` : ''}`.trim();
  }
  return s.title || s.url || 'Источник';
}

export default function ChatScreen() {
  const route = useRoute<Route>();
  const { chatId, mode } = route.params;
  const isLawyer = mode === 'lawyer';

  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  // M-M3: пагинация истории — бэкенд отдаёт has_more/next_before_id,
  // старше 100 сообщений раньше было не достать вообще.
  const [hasMore, setHasMore] = useState(false);
  const [nextBeforeId, setNextBeforeId] = useState<string | null>(null);
  const [loadingOlder, setLoadingOlder] = useState(false);
  const [olderError, setOlderError] = useState('');
  const [input, setInput] = useState('');
  const [streaming, setStreaming] = useState(false);
  const [streamText, setStreamText] = useState('');
  const [streamSources, setStreamSources] = useState<Source[]>([]);
  const [streamWebSearch, setStreamWebSearch] = useState<WebSearchMeta | undefined>(undefined);
  const [sourcesOpen, setSourcesOpen] = useState(false);
  const [sourcesFor, setSourcesFor] = useState<Source[]>([]);
  // Pending attachments: uploaded to this chat, sent with the next
  // message (at most 5). They survive a reload — loaded with history.
  const [pending, setPending] = useState<ChatAttachment[]>([]);
  const [uploading, setUploading] = useState(false);

  const streamRef = useRef<{ stop: () => void } | null>(null);
  const listRef = useRef<FlatList>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const page = await api.listMessagesPage(chatId);
      setMessages(page.messages);
      setHasMore(page.has_more);
      setNextBeforeId(page.next_before_id);
      try {
        setPending(await api.listAttachments(chatId));
      } catch {
        // History loads even if the pending list does not.
        setPending([]);
      }
    } catch (e) {
      setError(e instanceof ApiError ? e.message : 'Не удалось загрузить сообщения.');
    } finally {
      setLoading(false);
    }
  }, [chatId]);

  const loadOlder = useCallback(async () => {
    if (!hasMore || !nextBeforeId || loadingOlder) return;
    setLoadingOlder(true);
    setOlderError('');
    try {
      const page = await api.listMessagesPage(chatId, nextBeforeId);
      // Страницы приходят в хронологическом порядке внутри себя:
      // более ранние — в начало списка, порядок не ломается.
      setMessages((prev) => [...page.messages, ...prev]);
      setHasMore(page.has_more);
      setNextBeforeId(page.next_before_id);
    } catch (e) {
      setOlderError(e instanceof ApiError ? e.message : 'Не удалось загрузить более ранние сообщения.');
    } finally {
      setLoadingOlder(false);
    }
  }, [chatId, hasMore, nextBeforeId, loadingOlder]);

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
        {
          id: `msg-${Date.now()}`,
          role: 'assistant',
          content: streamText,
          sources: streamSources,
          web_search: streamWebSearch,
        },
      ]);
    }
    setStreaming(false);
    setStreamText('');
    setStreamSources([]);
    setStreamWebSearch(undefined);
  };

  const send = () => {
    const text = input.trim();
    if (!text || streaming) return;
    setInput('');
    const sentAttachments = pending;
    const userMsg: ChatMessage = { id: `u-${Date.now()}`, role: 'user', content: text, attachments: sentAttachments.length ? sentAttachments : undefined };
    setMessages((prev) => [...prev, userMsg]);
    setStreaming(true);
    setStreamText('');
    setStreamSources([]);
    setStreamWebSearch(undefined);
    streamRef.current = api.sendMessageStream(chatId, text, {
      onToken: (full, sources, webSearch) => {
        setStreamText(full);
        setStreamSources(sources);
        setStreamWebSearch(webSearch);
      },
      onDone: (message) => {
        setStreaming(false);
        setStreamText('');
        setStreamSources([]);
        setStreamWebSearch(undefined);
        // Sent: the files are now linked to the user message.
        setPending([]);
        setMessages((prev) => [...prev, message]);
      },
      onError: (err) => {
        setStreaming(false);
        // Pending files stay pending — the message was never sent, so
        // the user can retry with them.
        if (streamText.trim()) {
          setMessages((prev) => [
            ...prev,
            {
              id: `msg-${Date.now()}`,
              role: 'assistant',
              content: streamText,
              sources: streamSources,
              web_search: streamWebSearch,
            },
          ]);
          setStreamText('');
          setStreamSources([]);
          setStreamWebSearch(undefined);
        }
        Alert.alert('Не удалось получить ответ', err.message, [
          { text: 'OK' },
          { text: 'Повторить', onPress: () => retryLast() },
        ]);
      },
    }, sentAttachments.map((a) => a.id));
  };

  // Pick PDF/DOCX/TXT files with the system picker (copyToCacheDirectory
  // so the upload can read them right away) and upload each one.
  // A failed file shows the server's error (wrong type, over the tariff
  // cap) and the rest still go. At most 5 pending files per message.
  const pickFiles = async () => {
    if (pending.length >= 5) {
      Alert.alert('Лимит', 'Не больше 5 файлов в одном сообщении.');
      return;
    }
    try {
      const res = await DocumentPicker.getDocumentAsync({
        type: [
          'application/pdf',
          'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
          'text/plain',
        ],
        multiple: true,
        copyToCacheDirectory: true,
      });
      if (res.canceled || !res.assets) return;
      setUploading(true);
      let count = pending.length;
      for (const asset of res.assets) {
        if (count >= 5) break;
        try {
          const att = await api.uploadAttachment(chatId, {
            uri: asset.uri,
            name: asset.name,
            mimeType: asset.mimeType ?? 'application/octet-stream',
          });
          count += 1;
          setPending((prev) => [...prev, att]);
        } catch (e) {
          Alert.alert('Не удалось загрузить файл', e instanceof ApiError ? e.message : 'Попробуйте ещё раз.');
        }
      }
    } finally {
      setUploading(false);
    }
  };

  const removePending = async (att: ChatAttachment) => {
    try {
      await api.deleteAttachment(chatId, att.id);
    } catch {
      // The file is already sent or gone — drop the chip either way.
    }
    setPending((prev) => prev.filter((a) => a.id !== att.id));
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
      // Снятие оценки — null: бэкенд принимает только 1 / -1 / null, 0 даёт 400.
      await api.rateMessage(chatId, message.id, message.rating === rating ? null : rating);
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

  const openSources = (sources: Source[]) => {
    setSourcesFor(sources);
    setSourcesOpen(true);
  };

  const renderMessage = ({ item }: { item: ChatMessage }) => {
    const isUser = item.role === 'user';
    const wsLabel = formatWebSearch(item.web_search);
    return (
      <View style={[styles.msgRow, isUser ? styles.msgRowUser : styles.msgRowAssistant]}>
        <View style={[styles.bubble, isUser ? styles.bubbleUser : styles.bubbleAssistant]}>
          {item.attachments && item.attachments.length > 0 ? (
            <View style={styles.attachChips}>
              {item.attachments.map((a) => (
                <Text key={a.id} style={[styles.attachChip, isUser ? styles.attachChipUser : styles.attachChipAssistant]}>
                  📎 {a.filename}
                </Text>
              ))}
            </View>
          ) : null}
          <Text style={[styles.msgText, isUser ? styles.msgTextUser : styles.msgTextAssistant]}>{item.content}</Text>
          {!isUser && wsLabel ? <Text style={styles.webSearch}>{wsLabel}</Text> : null}
          {!isUser && (item.model || item.tokens !== undefined) ? (
            <Text style={styles.msgMeta}>
              {item.model || ''}
              {item.model && item.tokens !== undefined ? ' · ' : ''}
              {item.tokens !== undefined ? `${item.tokens} ток.` : ''}
            </Text>
          ) : null}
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
        ListHeaderComponent={
          messages.length > 0 ? (
            <View style={styles.historyHeader}>
              {hasMore ? (
                <TouchableOpacity onPress={() => void loadOlder()} disabled={loadingOlder} hitSlop={8}>
                  <Text style={styles.historyMore}>
                    {loadingOlder ? 'Загружаем…' : 'Показать более ранние сообщения'}
                  </Text>
                </TouchableOpacity>
              ) : (
                <Text style={styles.historyStart}>Начало переписки</Text>
              )}
              {olderError ? <Text style={styles.historyError}>{olderError}</Text> : null}
            </View>
          ) : undefined
        }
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
                {formatWebSearch(streamWebSearch) ? (
                  <Text style={styles.webSearch}>{formatWebSearch(streamWebSearch)}</Text>
                ) : null}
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

      {pending.length > 0 ? (
        <View style={styles.pendingRow}>
          {pending.map((a) => (
            <TouchableOpacity key={a.id} style={styles.pendingChip} onPress={() => void removePending(a)} accessibilityLabel={`Убрать файл ${a.filename}`}>
              <Text style={styles.pendingChipText}>📎 {a.filename} ✕</Text>
            </TouchableOpacity>
          ))}
        </View>
      ) : null}
      <View style={styles.composer}>
        <TouchableOpacity
          style={[styles.attachBtn, (uploading || pending.length >= 5) && styles.attachBtnDisabled]}
          onPress={() => void pickFiles()}
          disabled={uploading || pending.length >= 5}
          accessibilityLabel="Прикрепить файл"
          accessibilityHint="PDF, DOCX или TXT — не больше 5 файлов в одном сообщении">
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
                <View key={`${sourceTitle(s)}-${i}`} style={styles.sourceItem}>
                  <Text style={styles.sourceTitle}>{sourceTitle(s)}</Text>
                  {s.snippet ? <Text style={styles.sourceText}>{s.snippet}</Text> : null}
                  {s.aggregator ? (
                    <Text style={styles.sourceText}>Агрегатор — проверьте первоисточник перед использованием.</Text>
                  ) : null}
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
  msgMeta: { fontSize: 11, color: colors.secondary, marginTop: 4 },
  historyHeader: { alignItems: 'center', paddingVertical: spacing.sm },
  historyMore: { fontSize: 14, color: colors.accent, fontWeight: '600' },
  historyStart: { fontSize: 13, color: colors.secondary },
  historyError: { fontSize: 13, color: colors.danger, marginTop: 4 },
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
  webSearch: { fontSize: 13, color: colors.secondary, marginTop: spacing.sm, fontStyle: 'italic' },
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
  attachBtnDisabled: { opacity: 0.4 },
  attachBtnText: { fontSize: 18 },
  pendingRow: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: spacing.xs,
    paddingHorizontal: spacing.md,
    paddingTop: spacing.sm,
  },
  pendingChip: {
    backgroundColor: colors.bgMuted,
    borderRadius: radius.sm,
    paddingVertical: 4,
    paddingHorizontal: 8,
  },
  pendingChipText: { fontSize: 13, color: colors.text },
  attachChips: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: 4,
    marginBottom: 4,
  },
  attachChip: { fontSize: 13 },
  attachChipUser: { color: colors.bubbleUserText },
  attachChipAssistant: { color: colors.text },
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
