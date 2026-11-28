// Настройки: профиль, чаты, документы, уведомления, безопасность,
// данные, внешний вид — по API.md §settings (GET/PUT /api/settings).
import React, { useEffect, useState } from 'react';
import { Alert, ScrollView, StyleSheet, Switch, Text, View } from 'react-native';
import { useNavigation } from '@react-navigation/native';
import { NativeStackNavigationProp } from '@react-navigation/native-stack';
import * as api from '../api';
import { ApiError, Settings } from '../api';
import { useAuth } from '../auth';
import { downloadExportArchive, shareFile } from '../files';
import { colors, spacing } from '../theme';
import { Button, Card, ErrorView, Field, LoadingView } from '../components/ui';
import { RootStackParamList } from '../navigation';

function Row({ label, hint, children }: { label: string; hint?: string; children: React.ReactNode }) {
  return (
    <View style={styles.row}>
      <View style={{ flex: 1, marginRight: spacing.md }}>
        <Text style={styles.rowLabel}>{label}</Text>
        {hint ? <Text style={styles.rowHint}>{hint}</Text> : null}
      </View>
      {children}
    </View>
  );
}

export default function SettingsScreen() {
  const { user, signOut } = useAuth();
  const navigation = useNavigation<NativeStackNavigationProp<RootStackParamList>>();
  const [settings, setSettings] = useState<Settings | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const [name, setName] = useState('');
  const [sessions, setSessions] = useState<api.AuthSession[]>([]);
  const [exporting, setExporting] = useState(false);

  const load = async () => {
    setLoading(true);
    setError('');
    try {
      const s = await api.getSettings();
      setSettings(s);
      setName(s.profile?.name || '');
      try {
        setSessions(await api.getSessions());
      } catch {
        setSessions([]);
      }
    } catch (e) {
      setError(e instanceof ApiError ? e.message : 'Не удалось загрузить настройки.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void load();
  }, []);

  const update = (patch: Partial<Settings>) => {
    setSettings((prev) => ({ ...(prev || {}), ...patch }));
  };

  const save = async () => {
    if (!settings) return;
    setSaving(true);
    try {
      const saved = await api.updateSettings({ ...settings, profile: { ...settings.profile, name: name.trim() } });
      setSettings(saved);
      Alert.alert('Сохранено', 'Настройки обновлены.');
    } catch (e) {
      Alert.alert('Не удалось сохранить', e instanceof ApiError ? e.message : 'Попробуйте снова.');
    } finally {
      setSaving(false);
    }
  };

  const exportData = async () => {
    // POST /api/export отдаёт ZIP-архив: скачиваем его и открываем
    // системный шаринг (сохранить/отправить), а не обещаем письмо.
    setExporting(true);
    try {
      const uri = await downloadExportArchive(`lawyerai-export-${new Date().toISOString().slice(0, 10)}.zip`);
      await shareFile(uri);
    } catch (e) {
      Alert.alert('Ошибка', e instanceof Error ? e.message : 'Не удалось скачать архив.');
    } finally {
      setExporting(false);
    }
  };

  const deleteAccount = () => {
    Alert.alert(
      'Удалить аккаунт?',
      'Аккаунт, чаты и документы будут удалены без возможности восстановления.',
      [
        { text: 'Отмена', style: 'cancel' },
        {
          text: 'Удалить',
          style: 'destructive',
          onPress: async () => {
            try {
              await api.deleteAccount();
              // Аккаунта больше нет — сразу выходим, а не оставляем
              // приложение в залогиненном состоянии с мёртвым токеном.
              await signOut();
            } catch (e) {
              Alert.alert('Ошибка', e instanceof ApiError ? e.message : 'Не удалось удалить аккаунт.');
            }
          },
        },
      ],
    );
  };

  /** Завершение сессий: бэкенд при DELETE /auth/sessions/{id} отзывает
   * ВСЕ сессии пользователя, включая текущую, и не помечает current.
   * Поэтому честно: завершаем всё и сразу выходим из аккаунта. */
  const revokeAllSessions = () => {
    Alert.alert(
      'Завершить все сессии?',
      'Выход будет выполнен на всех устройствах, включая это. Потребуется войти снова.',
      [
        { text: 'Отмена', style: 'cancel' },
        {
          text: 'Завершить',
          onPress: async () => {
            try {
              if (sessions.length > 0) {
                await api.deleteSession(sessions[0].id);
              }
              await signOut();
            } catch (e) {
              Alert.alert('Ошибка', e instanceof ApiError ? e.message : 'Не удалось завершить сессии.');
            }
          },
        },
      ],
    );
  };

  if (loading) return <LoadingView text="Загружаем настройки…" />;
  if (error || !settings) return <ErrorView message={error || 'Настройки недоступны.'} onRetry={() => void load()} />;

  const chats = settings.chats || {};
  const docs = settings.documents || {};
  const notif = settings.notifications || {};
  const appearance = settings.appearance || {};

  return (
    <ScrollView style={styles.root} contentContainerStyle={styles.content}>
      <Card>
        <Text style={styles.section}>Профиль</Text>
        <Field label="Имя" value={name} onChangeText={setName} placeholder="Как к вам обращаться" />
        <Text style={styles.meta}>Email: {settings.profile?.email || '—'}</Text>
      </Card>

      <Card>
        <Text style={styles.section}>Чаты</Text>
        <Row label="Чат юриста по умолчанию" hint="Новые чаты будут открываться в режиме юриста">
          <Switch
            value={chats.default_mode === 'lawyer'}
            onValueChange={(v) => update({ chats: { ...chats, default_mode: v ? 'lawyer' : 'general' } })}
            trackColor={{ false: colors.border, true: colors.accent }}
            thumbColor="#FFFFFF"
          />
        </Row>
        <Row label="Сохранять историю чатов" hint="Отключение удаляет историю при выходе">
          <Switch
            value={chats.save_history !== false}
            onValueChange={(v) => update({ chats: { ...chats, save_history: v } })}
            trackColor={{ false: colors.border, true: colors.accent }}
            thumbColor="#FFFFFF"
          />
        </Row>
      </Card>

      <Card>
        <Text style={styles.section}>Документы</Text>
        <Row label="Формат по умолчанию — PDF" hint="Иначе будет DOCX">
          <Switch
            value={(docs.default_format || 'docx') === 'pdf'}
            onValueChange={(v) => update({ documents: { ...docs, default_format: v ? 'pdf' : 'docx' } })}
            trackColor={{ false: colors.border, true: colors.accent }}
            thumbColor="#FFFFFF"
          />
        </Row>
      </Card>

      <Card>
        <Text style={styles.section}>Уведомления</Text>
        <Row label="Уведомления на email">
          <Switch
            value={notif.email !== false}
            onValueChange={(v) => update({ notifications: { ...notif, email: v } })}
            trackColor={{ false: colors.border, true: colors.accent }}
            thumbColor="#FFFFFF"
          />
        </Row>
        <Row label="Предупреждения о лимитах" hint="Письмо, когда запросы тарифа заканчиваются">
          <Switch
            value={notif.limits !== false}
            onValueChange={(v) => update({ notifications: { ...notif, limits: v } })}
            trackColor={{ false: colors.border, true: colors.accent }}
            thumbColor="#FFFFFF"
          />
        </Row>
      </Card>

      <Card>
        <Text style={styles.section}>Безопасность</Text>
        <Row label="Двухфакторная защита" hint={user?.totp_enabled ? 'Включена' : 'Выключена'}>
          <Button
            title={user?.totp_enabled ? 'Настроить' : 'Включить'}
            variant="secondary"
            onPress={() => navigation.navigate('TwoFactor')}
          />
        </Row>
        <Text style={styles.meta}>Активные сессии: {sessions.length || '—'}</Text>
        {sessions.map((s) => (
          <View key={s.id} style={styles.session}>
            <Text style={styles.sessionText}>{s.device || 'Устройство'}</Text>
            <Text style={styles.sessionMeta}>
              {s.ip || ''} {s.created_at ? `· ${new Date(s.created_at).toLocaleDateString('ru-RU')}` : ''}
            </Text>
          </View>
        ))}
        {sessions.length > 0 ? (
          <Button title="Завершить все сессии" variant="ghost" onPress={revokeAllSessions} />
        ) : null}
        <Text style={styles.rowHint}>
          Сервер не отмечает, какая сессия — текущая, поэтому завершаются все сразу, включая это устройство.
        </Text>
      </Card>

      <Card>
        <Text style={styles.section}>Внешний вид</Text>
        <Row label="Крупный шрифт" hint="Увеличивает текст в чатах и документах">
          <Switch
            value={appearance.font_size === 'large'}
            onValueChange={(v) => update({ appearance: { ...appearance, font_size: v ? 'large' : 'normal' } })}
            trackColor={{ false: colors.border, true: colors.accent }}
            thumbColor="#FFFFFF"
          />
        </Row>
      </Card>

      <Card>
        <Text style={styles.section}>Данные</Text>
        <Button
          title="Скачать архив моих данных"
          variant="secondary"
          onPress={() => void exportData()}
          loading={exporting}
        />
        <View style={{ height: spacing.sm }} />
        <Button title="Удалить аккаунт" variant="danger" onPress={deleteAccount} />
      </Card>

      <Button title="Сохранить настройки" onPress={() => void save()} loading={saving} />
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: colors.bgMuted },
  content: { padding: spacing.lg, paddingBottom: spacing.xxl },
  section: { fontSize: 16, fontWeight: '700', color: colors.text, marginBottom: spacing.md },
  meta: { fontSize: 14, color: colors.secondary, marginTop: 4 },
  row: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    paddingVertical: spacing.sm,
    borderTopWidth: 1,
    borderTopColor: colors.border,
  },
  rowLabel: { fontSize: 15, color: colors.text },
  rowHint: { fontSize: 13, color: colors.secondary, marginTop: 2, lineHeight: 18 },
  session: { paddingVertical: spacing.sm, borderTopWidth: 1, borderTopColor: colors.border },
  sessionText: { fontSize: 15, color: colors.text },
  sessionMeta: { fontSize: 13, color: colors.secondary, marginTop: 2 },
});
