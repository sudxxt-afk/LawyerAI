// Анкета договора: один вопрос на экран, прогресс-бар, валидация.
// После последнего вопроса — переход к предпросмотру.
import React, { useEffect, useState } from 'react';
import {
  Alert,
  ScrollView,
  StyleSheet,
  Switch,
  Text,
  TouchableOpacity,
  View,
} from 'react-native';
import { RouteProp, useNavigation, useRoute } from '@react-navigation/native';
import { NativeStackNavigationProp } from '@react-navigation/native-stack';
import * as api from '../api';
import { ApiError, ContractTemplate, TemplateField } from '../api';
import { colors, spacing } from '../theme';
import { Button, ErrorView, Field, LoadingView, ProgressBar } from '../components/ui';
import { RootStackParamList } from '../navigation';

type Route = RouteProp<RootStackParamList, 'Questionnaire'>;
type Nav = NativeStackNavigationProp<RootStackParamList>;

function optionsOf(field: TemplateField): { value: string; label: string }[] {
  if (!field.options) return [];
  return field.options.map((o) => (typeof o === 'string' ? { value: o, label: o } : o));
}

export default function QuestionnaireScreen() {
  const route = useRoute<Route>();
  const navigation = useNavigation<Nav>();
  const { slug } = route.params;

  const [template, setTemplate] = useState<ContractTemplate | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [step, setStep] = useState(0);
  const [answers, setAnswers] = useState<Record<string, string | boolean>>({});
  const [fieldError, setFieldError] = useState('');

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

  if (loading) return <LoadingView text="Загружаем анкету…" />;
  if (error || !template) return <ErrorView message={error || 'Шаблон не найден.'} onRetry={() => navigation.goBack()} />;

  const fields = template.fields || [];
  if (fields.length === 0) {
    return (
      <ErrorView
        message="У этого шаблона пока нет вопросов. Попробуйте другой договор."
        onRetry={() => navigation.goBack()}
      />
    );
  }

  const field = fields[Math.min(step, fields.length - 1)];
  const value = answers[field.key];
  const isLast = step === fields.length - 1;
  const progress = (step + 1) / fields.length;

  const setValue = (v: string | boolean) => {
    setAnswers((prev) => ({ ...prev, [field.key]: v }));
    setFieldError('');
  };

  const validate = (): boolean => {
    if (!field.required) return true;
    if (field.type === 'boolean') return true;
    if (value === undefined || value === '' || (typeof value === 'string' && !value.trim())) {
      setFieldError('Это поле обязательно для заполнения.');
      return false;
    }
    if (field.type === 'number' && typeof value === 'string' && Number.isNaN(Number(value.replace(',', '.')))) {
      setFieldError('Введите число.');
      return false;
    }
    return true;
  };

  const next = () => {
    if (!validate()) return;
    if (isLast) {
      navigation.navigate('ContractPreview', {
        slug: template.slug,
        title: template.title,
        answers: answers as Record<string, string | boolean>,
      });
    } else {
      setStep(step + 1);
    }
  };

  const renderFieldInput = () => {
    switch (field.type) {
      case 'textarea':
        return (
          <Field
            placeholder={field.placeholder || 'Введите текст'}
            value={typeof value === 'string' ? value : ''}
            onChangeText={(t) => setValue(t)}
            multiline
            numberOfLines={5}
            style={{ minHeight: 120, textAlignVertical: 'top' }}
          />
        );
      case 'number':
        return (
          <Field
            placeholder={field.placeholder || '0'}
            value={typeof value === 'string' ? value : ''}
            onChangeText={(t) => setValue(t)}
            keyboardType="decimal-pad"
          />
        );
      case 'date':
        return (
          <Field
            placeholder={field.placeholder || 'ДД.ММ.ГГГГ'}
            value={typeof value === 'string' ? value : ''}
            onChangeText={(t) => setValue(t)}
            keyboardType="numbers-and-punctuation"
          />
        );
      case 'select':
        return (
          <View style={styles.options}>
            {optionsOf(field).map((o) => (
              <TouchableOpacity
                key={o.value}
                style={[styles.option, value === o.value && styles.optionSelected]}
                onPress={() => setValue(o.value)}>
                <Text style={[styles.optionText, value === o.value && styles.optionTextSelected]}>{o.label}</Text>
              </TouchableOpacity>
            ))}
            {optionsOf(field).length === 0 ? (
              <Text style={styles.hint}>Варианты для этого поля пока не заданы.</Text>
            ) : null}
          </View>
        );
      case 'boolean':
        return (
          <View style={styles.switchRow}>
            <Text style={styles.switchLabel}>{field.hint || 'Включить'}</Text>
            <Switch
              value={value === true}
              onValueChange={(v) => setValue(v)}
              trackColor={{ false: colors.border, true: colors.accent }}
              thumbColor="#FFFFFF"
            />
          </View>
        );
      default:
        return (
          <Field
            placeholder={field.placeholder || 'Введите значение'}
            value={typeof value === 'string' ? value : ''}
            onChangeText={(t) => setValue(t)}
          />
        );
    }
  };

  return (
    <ScrollView style={styles.root} contentContainerStyle={styles.content} keyboardShouldPersistTaps="handled">
      <Text style={styles.templateTitle}>{template.title}</Text>
      <ProgressBar progress={progress} />
      <Text style={styles.stepLabel}>
        Вопрос {step + 1} из {fields.length}
      </Text>

      <Text style={styles.question}>{field.label}</Text>
      {field.hint ? <Text style={styles.hint}>{field.hint}</Text> : null}
      {renderFieldInput()}
      {fieldError ? <Text style={styles.error}>{fieldError}</Text> : null}

      <View style={styles.buttons}>
        {step > 0 ? (
          <View style={{ flex: 1, marginRight: spacing.sm }}>
            <Button title="Назад" variant="secondary" onPress={() => { setStep(step - 1); setFieldError(''); }} />
          </View>
        ) : null}
        <View style={{ flex: 1 }}>
          <Button
            title={isLast ? 'К предпросмотру' : 'Дальше'}
            onPress={next}
          />
        </View>
      </View>

      {isLast ? (
        <TouchableOpacity
          style={styles.skipAll}
          onPress={() =>
            Alert.alert(
              'Пропустить необязательные поля',
              'Незаполненные необязательные поля останутся пустыми в документе.',
              [
                { text: 'Отмена', style: 'cancel' },
                {
                  text: 'К предпросмотру',
                  onPress: () =>
                    navigation.navigate('ContractPreview', {
                      slug: template.slug,
                      title: template.title,
                      answers: answers as Record<string, string | boolean>,
                    }),
                },
              ],
            )
          }>
          <Text style={styles.skipAllText}>Заполнить позже</Text>
        </TouchableOpacity>
      ) : null}
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: colors.bg },
  content: { padding: spacing.lg, paddingBottom: spacing.xxl },
  templateTitle: { fontSize: 17, fontWeight: '700', color: colors.text, marginBottom: spacing.md },
  stepLabel: { fontSize: 13, color: colors.secondary, marginTop: spacing.sm, marginBottom: spacing.lg },
  question: { fontSize: 20, fontWeight: '700', color: colors.text, marginBottom: spacing.sm, lineHeight: 26 },
  hint: { fontSize: 14, color: colors.secondary, marginBottom: spacing.md, lineHeight: 20 },
  error: { color: colors.danger, fontSize: 14, marginBottom: spacing.md },
  buttons: { flexDirection: 'row', marginTop: spacing.lg },
  options: { gap: spacing.sm },
  option: {
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: 10,
    padding: spacing.md,
    backgroundColor: colors.bg,
  },
  optionSelected: { borderColor: colors.accent, backgroundColor: colors.accentLight },
  optionText: { fontSize: 16, color: colors.text },
  optionTextSelected: { color: colors.accent, fontWeight: '600' },
  switchRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    backgroundColor: colors.bgMuted,
    borderRadius: 10,
    padding: spacing.md,
  },
  switchLabel: { fontSize: 16, color: colors.text, flex: 1, marginRight: spacing.md },
  skipAll: { marginTop: spacing.lg, alignItems: 'center' },
  skipAllText: { color: colors.accent, fontSize: 15, fontWeight: '600' },
});
