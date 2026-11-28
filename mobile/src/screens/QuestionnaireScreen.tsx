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

// --- Валидация как на бэкенде (app/validation.py) и в вебе (Constructor) ---
// Правило берётся из field.validation или field.type — бэкенд делает так же.

function digitsOnly(v: string): string {
  return v.replace(/\D/g, '');
}

function validatePassport(v: string): boolean {
  const head = v.split(/выдан[ао]?/i)[0].replace(/серия|№|номер/gi, ' ');
  const run = head.match(/(\d[\d\s-]*\d)/);
  return !!run && digitsOnly(run[1]).length >= 10;
}

function validatePhone(v: string): boolean {
  const d = digitsOnly(v);
  return d.length === 11 && (d[0] === '7' || d[0] === '8');
}

function validateEmail(v: string): boolean {
  return /^[^@\s]+@[^@\s]+\.[^@\s]{2,}$/.test(v.trim());
}

function validateInn(v: string): boolean {
  const s = digitsOnly(v);
  if (s.length === 10) {
    const w = [2, 4, 10, 3, 5, 9, 4, 6, 8];
    const check = w.reduce((acc, x, i) => acc + Number(s[i]) * x, 0) % 11 % 10;
    return check === Number(s[9]);
  }
  if (s.length === 12) {
    const w1 = [7, 2, 4, 10, 3, 5, 9, 4, 6, 8];
    const c1 = w1.reduce((acc, x, i) => acc + Number(s[i]) * x, 0) % 11 % 10;
    if (c1 !== Number(s[10])) return false;
    const w2 = [3, 7, 2, 4, 10, 3, 5, 9, 4, 6, 8];
    const c2 = w2.reduce((acc, x, i) => acc + Number(s[i]) * x, 0) % 11 % 10;
    return c2 === Number(s[11]);
  }
  return false;
}

function validateSum(v: string): boolean {
  const n = Number(v.replace(',', '.'));
  return Number.isFinite(n) && n > 0 && n < 1e12 && /^\d+([.,]\d{1,2})?$/.test(v.trim());
}

/** ДД.ММ.ГГГГ или ГГГГ-ММ-ДД -> ГГГГ-ММ-ДД; null, если не дата. */
function normalizeDate(v: string): string | null {
  const s = v.trim();
  let m = s.match(/^(\d{4})-(\d{2})-(\d{2})$/);
  if (m) {
    const d = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
    return d.getFullYear() === Number(m[1]) && d.getMonth() === Number(m[2]) - 1 && d.getDate() === Number(m[3])
      ? s
      : null;
  }
  m = s.match(/^(\d{2})\.(\d{2})\.(\d{4})$/);
  if (!m) return null;
  const d = new Date(Number(m[3]), Number(m[2]) - 1, Number(m[1]));
  if (d.getFullYear() !== Number(m[3]) || d.getMonth() !== Number(m[2]) - 1 || d.getDate() !== Number(m[1])) {
    return null;
  }
  return `${m[3]}-${m[2]}-${m[1]}`;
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
    const str = typeof value === 'string' ? value.trim() : '';
    if (field.required && field.type !== 'boolean' && field.type !== 'checkbox') {
      if (value === undefined || str === '') {
        setFieldError('Это поле обязательно для заполнения.');
        return false;
      }
    }
    if (!str) return true;
    const rule = field.validation || field.type;
    if (field.type === 'number' && Number.isNaN(Number(str.replace(',', '.')))) {
      setFieldError('Введите число.');
      return false;
    }
    if (rule === 'date' && !normalizeDate(str)) {
      setFieldError('Введите дату: ДД.ММ.ГГГГ.');
      return false;
    }
    if (rule === 'passport' && !validatePassport(str)) {
      setFieldError('Паспорт: серия 4 цифры + номер 6 цифр.');
      return false;
    }
    if (rule === 'phone' && !validatePhone(str)) {
      setFieldError('Телефон: +7 XXX XXX-XX-XX.');
      return false;
    }
    if (rule === 'email' && !validateEmail(str)) {
      setFieldError('Введите корректный e-mail.');
      return false;
    }
    if (rule === 'inn' && !validateInn(str)) {
      setFieldError('Некорректный ИНН: 10 или 12 цифр с контрольной суммой.');
      return false;
    }
    if (rule === 'sum' && !validateSum(str)) {
      setFieldError('Введите сумму больше нуля, максимум 2 знака после запятой.');
      return false;
    }
    return true;
  };

  /** Все даты анкеты — в ISO, иначе бэкенд и DOCX ждут ГГГГ-ММ-ДД. */
  const normalizedAnswers = (src: Record<string, string | boolean>) => {
    const out = { ...src };
    for (const f of fields) {
      if ((f.validation || f.type) === 'date' && typeof out[f.key] === 'string') {
        const iso = normalizeDate(out[f.key] as string);
        if (iso) out[f.key] = iso;
      }
    }
    return out;
  };

  const next = () => {
    if (!validate()) return;
    if (isLast) {
      navigation.navigate('ContractPreview', {
        slug: template.slug,
        title: template.title,
        answers: normalizedAnswers(answers) as Record<string, string | boolean>,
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
      case 'checkbox':
      case 'boolean':
        return (
          <View style={styles.switchRow}>
            <Text style={styles.switchLabel}>{field.hint || field.label}</Text>
            <Switch
              value={value === true}
              onValueChange={(v) => setValue(v)}
              trackColor={{ false: colors.border, true: colors.accent }}
              thumbColor="#FFFFFF"
            />
          </View>
        );
      case 'phone':
        return (
          <Field
            placeholder={field.placeholder || '+7 XXX XXX-XX-XX'}
            value={typeof value === 'string' ? value : ''}
            onChangeText={(t) => setValue(t)}
            keyboardType="phone-pad"
          />
        );
      case 'passport':
        return (
          <Field
            placeholder={field.placeholder || '0000 000000'}
            value={typeof value === 'string' ? value : ''}
            onChangeText={(t) => setValue(t)}
            keyboardType="numbers-and-punctuation"
          />
        );
      case 'email':
        return (
          <Field
            placeholder={field.placeholder || 'you@example.com'}
            value={typeof value === 'string' ? value : ''}
            onChangeText={(t) => setValue(t)}
            keyboardType="email-address"
            autoCapitalize="none"
            autoCorrect={false}
          />
        );
      case 'inn':
        return (
          <Field
            placeholder={field.placeholder || '10 или 12 цифр'}
            value={typeof value === 'string' ? value : ''}
            onChangeText={(t) => setValue(t)}
            keyboardType="number-pad"
          />
        );
      case 'sum':
        return (
          <Field
            placeholder={field.placeholder || '0.00'}
            value={typeof value === 'string' ? value : ''}
            onChangeText={(t) => setValue(t)}
            keyboardType="decimal-pad"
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
                      answers: normalizedAnswers(answers) as Record<string, string | boolean>,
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
