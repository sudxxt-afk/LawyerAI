// Детали документа: текст (если сервер вернул), скачивание DOCX/PDF,
// отправка, новая версия, дублирование, удаление/восстановление.
import React, { useCallback, useEffect, useState } from 'react';
import { Alert, ScrollView, StyleSheet, Text, View } from 'react-native';
import { RouteProp, useNavigation, useRoute } from '@react-navigation/native';
import { NativeStackNavigationProp } from '@react-navigation/native-stack';
import * as api from '../api';
import { ApiError, DocumentItem } from '../api';
import { colors, radius, spacing } from '../theme';
import { Button, ErrorView, LoadingView } from '../components/ui';
import { downloadAndShare, downloadDocument } from '../files';
import { RootStackParamList } from '../navigation';

type Route = RouteProp<RootStackParamList, 'DocumentDetail'>;
type Nav = NativeStackNavigationProp<RootStackParamList>;

export default function DocumentDetailScreen() {
  const route = useRoute<Route>();
  const navigation = useNavigation<Nav>();
  const { documentId } = route.params;

  const [doc, setDoc] = useState<(DocumentItem & { text?: string; content?: string }) | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      setDoc(await api.getDocument(documentId));
    } catch (e) {
      setError(e instanceof ApiError ? e.message : 'Не удалось загрузить документ.');
    } finally {
      setLoading(false);
    }
  }, [documentId]);

  useEffect(() => {
    void load();
  }, [load]);

  const download = async (format: 'docx' | 'pdf', share: boolean) => {
    if (!doc) return;
    const ext = format;
    const fileName = `${doc.title.replace(/[^\wа-яА-ЯёЁ-]+/g, '_').slice(0, 40)}-v${doc.version || 1}.${ext}`;
    try {
      setBusy(true);
      if (share) {
        await downloadAndShare(doc.id, format, fileName);
      } else {
        await downloadDocument(doc.id, format, fileName);
        Alert.alert('Скачано', `Файл сохранён: ${fileName}`);
      }
    } catch (e) {
      Alert.alert('Не удалось скачать', e instanceof Error ? e.message : 'Попробуйте снова.');
    } finally {
      setBusy(false);
    }
  };

  const newVersion = async () => {
    if (!doc) return;
    Alert.alert('Новая версия', 'Будет создана новая версия документа. Продолжить?', [
      { text: 'Отмена', style: 'cancel' },
      {
        text: 'Создать',
        onPress: async () => {
          try {
            setBusy(true);
            const updated = await api.updateDocument(doc.id, { title: doc.title });
            setDoc(updated as typeof doc);
            Alert.alert('Готово', `Создана версия ${updated.version || ''}.`);
          } catch (e) {
            Alert.alert('Ошибка', e instanceof ApiError ? e.message : 'Не удалось создать версию.');
          } finally {
            setBusy(false);
          }
        },
      },
    ]);
  };

  const duplicate = async () => {
    if (!doc) return;
    try {
      setBusy(true);
      const copy = await api.duplicateDocument(doc.id);
      Alert.alert('Готово', 'Копия документа создана.', [
        { text: 'OK' },
        { text: 'Открыть копию', onPress: () => navigation.replace('DocumentDetail', { documentId: copy.id, title: copy.title }) },
      ]);
    } catch (e) {
      Alert.alert('Ошибка', e instanceof ApiError ? e.message : 'Не удалось продублировать.');
    } finally {
      setBusy(false);
    }
  };

  const remove = async () => {
    if (!doc) return;
    Alert.alert('Удалить документ?', 'Документ попадёт в корзину, его можно будет восстановить.', [
      { text: 'Отмена', style: 'cancel' },
      {
        text: 'Удалить',
        style: 'destructive',
        onPress: async () => {
          try {
            await api.deleteDocument(doc.id);
            navigation.goBack();
          } catch (e) {
            Alert.alert('Ошибка', e instanceof ApiError ? e.message : 'Не удалось удалить.');
          }
        },
      },
    ]);
  };

  const restore = async () => {
    if (!doc) return;
    try {
      setBusy(true);
      await api.restoreDocument(doc.id);
      await load();
      Alert.alert('Готово', 'Документ восстановлен из корзины.');
    } catch (e) {
      Alert.alert('Ошибка', e instanceof ApiError ? e.message : 'Не удалось восстановить.');
    } finally {
      setBusy(false);
    }
  };

  if (loading) return <LoadingView text="Загружаем документ…" />;
  if (error || !doc) return <ErrorView message={error || 'Документ не найден.'} onRetry={() => void load()} />;

  const bodyText = doc.text || doc.content || '';

  return (
    <ScrollView style={styles.root} contentContainerStyle={styles.content}>
      <Text style={styles.title}>{doc.title}</Text>
      <Text style={styles.meta}>
        {doc.template_title || doc.template_slug || ''}
        {doc.version ? ` · версия ${doc.version}` : ''}
      </Text>
      {doc.created_at ? (
        <Text style={styles.meta}>
          Создан {new Date(doc.created_at).toLocaleDateString('ru-RU')}
        </Text>
      ) : null}

      {bodyText ? (
        <View style={styles.paper}>
          <Text style={styles.paperText}>{bodyText}</Text>
        </View>
      ) : (
        <View style={styles.paper}>
          <Text style={styles.paperNote}>
            Предпросмотр PDF в приложении недоступен — скачайте файл, чтобы посмотреть документ.
          </Text>
        </View>
      )}

      <Button title="Скачать PDF" onPress={() => void download('pdf', false)} loading={busy} />
      <View style={{ height: spacing.sm }} />
      <Button title="Скачать DOCX" variant="secondary" onPress={() => void download('docx', false)} loading={busy} />
      <View style={{ height: spacing.sm }} />
      <Button title="Поделиться" variant="secondary" onPress={() => void download('pdf', true)} loading={busy} />
      <View style={{ height: spacing.sm }} />
      <Button title="Новая версия" variant="ghost" onPress={() => void newVersion()} loading={busy} />
      <View style={{ height: spacing.sm }} />
      <Button title="Дублировать" variant="ghost" onPress={() => void duplicate()} loading={busy} />
      <View style={{ height: spacing.sm }} />
      {doc.status === 'trash' ? (
        <Button title="Восстановить из корзины" onPress={() => void restore()} loading={busy} />
      ) : (
        <Button title="Удалить в корзину" variant="danger" onPress={() => void remove()} />
      )}
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: colors.bgMuted },
  content: { padding: spacing.lg, paddingBottom: spacing.xxl },
  title: { fontSize: 20, fontWeight: '700', color: colors.text },
  meta: { fontSize: 14, color: colors.secondary, marginTop: 4 },
  paper: {
    backgroundColor: colors.bg,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radius.lg,
    padding: spacing.lg,
    marginVertical: spacing.lg,
  },
  paperText: { fontSize: 15, color: colors.text, lineHeight: 22 },
  paperNote: { fontSize: 15, color: colors.secondary, lineHeight: 22 },
});
