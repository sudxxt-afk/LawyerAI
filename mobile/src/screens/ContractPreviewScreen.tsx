// Предпросмотр договора: текст документа с подставленными ответами,
// генерация (POST /api/documents) → скачивание / отправка DOCX или PDF.
import React, { useEffect, useState } from 'react';
import { Alert, ScrollView, StyleSheet, Text, View } from 'react-native';
import { RouteProp, useNavigation, useRoute } from '@react-navigation/native';
import { NativeStackNavigationProp } from '@react-navigation/native-stack';
import * as api from '../api';
import { ApiError, ContractTemplate } from '../api';
import { colors, radius, spacing } from '../theme';
import { Button, ErrorView, LoadingView } from '../components/ui';
import { downloadAndShare, downloadDocument } from '../files';
import { RootStackParamList } from '../navigation';

type Route = RouteProp<RootStackParamList, 'ContractPreview'>;
type Nav = NativeStackNavigationProp<RootStackParamList>;

/** Подстановка {{переменная}} в текст пункта. */
function substitute(text: string, answers: Record<string, string | boolean>): string {
  return text.replace(/\{\{\s*([a-zA-Z0-9_]+)\s*\}\}/g, (_m, key: string) => {
    const v = answers[key];
    if (v === undefined || v === '') return '________';
    if (typeof v === 'boolean') return v ? 'да' : 'нет';
    return String(v);
  });
}

export default function ContractPreviewScreen() {
  const route = useRoute<Route>();
  const navigation = useNavigation<Nav>();
  const { slug, title, answers } = route.params;

  const [template, setTemplate] = useState<ContractTemplate | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [createdId, setCreatedId] = useState<string | null>(null);

  useEffect(() => {
    (async () => {
      try {
        setTemplate(await api.getTemplate(slug));
      } catch (e) {
        setError(e instanceof ApiError ? e.message : 'Не удалось загрузить шаблон.');
      } finally {
        setLoading(false);
      }
    })();
  }, [slug]);

  const generate = async () => {
    setBusy(true);
    try {
      const doc = await api.createDocument({ template_slug: slug, answers: answers as Record<string, unknown>, title });
      setCreatedId(doc.id);
      Alert.alert('Документ создан', 'Договор сохранён в разделе «Документы».');
    } catch (e) {
      Alert.alert('Не удалось создать документ', e instanceof ApiError ? e.message : 'Попробуйте снова.');
    } finally {
      setBusy(false);
    }
  };

  const download = async (format: 'docx' | 'pdf', share: boolean) => {
    let id = createdId;
    if (!id) {
      setBusy(true);
      try {
        const doc = await api.createDocument({ template_slug: slug, answers: answers as Record<string, unknown>, title });
        id = doc.id;
        setCreatedId(id);
      } catch (e) {
        setBusy(false);
        Alert.alert('Не удалось создать документ', e instanceof ApiError ? e.message : 'Попробуйте снова.');
        return;
      } finally {
        setBusy(false);
      }
    }
    const ext = format === 'pdf' ? 'pdf' : 'docx';
    const fileName = `${slug}-${Date.now()}.${ext}`;
    try {
      setBusy(true);
      if (share) {
        await downloadAndShare(id, format, fileName);
      } else {
        await downloadDocument(id, format, fileName);
        Alert.alert('Скачано', `Файл сохранён: ${fileName}`);
      }
    } catch (e) {
      Alert.alert('Не удалось скачать', e instanceof Error ? e.message : 'Попробуйте снова.');
    } finally {
      setBusy(false);
    }
  };

  if (loading) return <LoadingView text="Готовим предпросмотр…" />;
  if (error || !template) return <ErrorView message={error || 'Шаблон не найден.'} onRetry={() => navigation.goBack()} />;

  const clauses = template.clauses || [];

  return (
    <ScrollView style={styles.root} contentContainerStyle={styles.content}>
      <Text style={styles.title}>{title}</Text>
      <Text style={styles.subtitle}>Проверьте текст перед генерацией файла.</Text>

      <View style={styles.paper}>
        <Text style={styles.docTitle}>{title}</Text>
        {clauses.length > 0 ? (
          clauses.map((clause) => {
            // Условный пункт: показываем, только если условие выполнено.
            if (clause.condition) {
              const actual = answers[clause.condition.field];
              const expected = clause.condition.equals;
              if (expected !== undefined && String(actual) !== String(expected)) return null;
            }
            return (
              <View key={clause.id} style={styles.clause}>
                <Text style={styles.clauseTitle}>{clause.title}</Text>
                <Text style={styles.clauseText}>{substitute(clause.text, answers)}</Text>
              </View>
            );
          })
        ) : (
          <Text style={styles.clauseText}>
            Текст договора будет сформирован сервером по вашим ответам. Нажмите «Создать документ», чтобы
            сгенерировать файл.
          </Text>
        )}
        <View style={styles.answersBox}>
          <Text style={styles.answersTitle}>Ваши ответы</Text>
          {Object.entries(answers).map(([key, val]) => (
            <Text key={key} style={styles.answerLine}>
              {key}: {typeof val === 'boolean' ? (val ? 'да' : 'нет') : String(val)}
            </Text>
          ))}
        </View>
      </View>

      <Button title={createdId ? 'Документ создан ✓' : 'Создать документ'} onPress={generate} loading={busy} disabled={!!createdId} />
      <View style={{ height: spacing.sm }} />
      <Button title="Скачать PDF" variant="secondary" onPress={() => void download('pdf', false)} loading={busy} />
      <View style={{ height: spacing.sm }} />
      <Button title="Скачать DOCX" variant="secondary" onPress={() => void download('docx', false)} loading={busy} />
      <View style={{ height: spacing.sm }} />
      <Button title="Поделиться файлом" variant="ghost" onPress={() => void download('pdf', true)} loading={busy} />
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: colors.bgMuted },
  content: { padding: spacing.lg, paddingBottom: spacing.xxl },
  title: { fontSize: 20, fontWeight: '700', color: colors.text },
  subtitle: { fontSize: 14, color: colors.secondary, marginTop: 4, marginBottom: spacing.md },
  paper: {
    backgroundColor: colors.bg,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radius.lg,
    padding: spacing.lg,
    marginBottom: spacing.lg,
  },
  docTitle: { fontSize: 18, fontWeight: '700', color: colors.text, textAlign: 'center', marginBottom: spacing.lg },
  clause: { marginBottom: spacing.md },
  clauseTitle: { fontSize: 15, fontWeight: '700', color: colors.text, marginBottom: 4 },
  clauseText: { fontSize: 15, color: colors.text, lineHeight: 22 },
  answersBox: { marginTop: spacing.lg, backgroundColor: colors.bgMuted, borderRadius: radius.md, padding: spacing.md },
  answersTitle: { fontSize: 14, fontWeight: '700', color: colors.text, marginBottom: 6 },
  answerLine: { fontSize: 14, color: colors.secondary, lineHeight: 20 },
});
