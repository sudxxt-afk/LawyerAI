// Навигация: React Navigation (выбор по заданию: Expo Router или React
// Navigation — выбран React Navigation: проще, без file-based роутинга).
// Корневой стек: онбординг → вход → вкладки → экраны второго уровня.
import React from 'react';
import { Text } from 'react-native';
import { createNativeStackNavigator } from '@react-navigation/native-stack';
import { createBottomTabNavigator } from '@react-navigation/bottom-tabs';
import { ChatMode } from './api';
import { colors } from './theme';
import OnboardingScreen from './screens/OnboardingScreen';
import AuthScreen from './screens/AuthScreen';
import ChatsScreen from './screens/ChatsScreen';
import ChatScreen from './screens/ChatScreen';
import ContractsScreen from './screens/ContractsScreen';
import QuestionnaireScreen from './screens/QuestionnaireScreen';
import ContractPreviewScreen from './screens/ContractPreviewScreen';
import DocumentsScreen from './screens/DocumentsScreen';
import DocumentDetailScreen from './screens/DocumentDetailScreen';
import ProfileScreen from './screens/ProfileScreen';
import SettingsScreen from './screens/SettingsScreen';
import TwoFactorScreen from './screens/TwoFactorScreen';
import BillingScreen from './screens/BillingScreen';

export type MainTabParamList = {
  Chats: undefined;
  Contracts: undefined;
  Documents: undefined;
  Profile: undefined;
};

export type RootStackParamList = {
  Onboarding: { onDone: () => void };
  Auth: undefined;
  Main: { screen?: keyof MainTabParamList };
  Chat: { chatId: string; mode: ChatMode; title: string };
  Questionnaire: { slug: string; title: string };
  ContractPreview: {
    slug: string;
    title: string;
    answers: Record<string, string | boolean>;
  };
  DocumentDetail: { documentId: string; title: string };
  Settings: undefined;
  TwoFactor: undefined;
  Billing: undefined;
};

const Stack = createNativeStackNavigator<RootStackParamList>();
const Tab = createBottomTabNavigator<MainTabParamList>();

const TAB_ICONS: Record<keyof MainTabParamList, string> = {
  Chats: '💬',
  Contracts: '📄',
  Documents: '🗂',
  Profile: '👤',
};

function MainTabs() {
  return (
    <Tab.Navigator
      screenOptions={({ route }) => ({
        headerShown: false,
        tabBarActiveTintColor: colors.accent,
        tabBarInactiveTintColor: colors.secondary,
        tabBarStyle: { backgroundColor: colors.bg, borderTopColor: colors.border },
        tabBarIcon: ({ focused }) => (
          <Text style={{ fontSize: 22, opacity: focused ? 1 : 0.6 }}>{TAB_ICONS[route.name]}</Text>
        ),
      })}>
      <Tab.Screen name="Chats" component={ChatsScreen} options={{ title: 'Чаты' }} />
      <Tab.Screen name="Contracts" component={ContractsScreen} options={{ title: 'Договоры' }} />
      <Tab.Screen name="Documents" component={DocumentsScreen} options={{ title: 'Документы' }} />
      <Tab.Screen name="Profile" component={ProfileScreen} options={{ title: 'Профиль' }} />
    </Tab.Navigator>
  );
}

export function RootNavigator({
  showOnboarding,
  onOnboardingDone,
  signedIn,
}: {
  showOnboarding: boolean;
  onOnboardingDone: () => void;
  signedIn: boolean;
}) {
  return (
    <Stack.Navigator
      screenOptions={{
        headerStyle: { backgroundColor: colors.bg },
        headerTintColor: colors.text,
        headerTitleStyle: { fontWeight: '700' },
        headerShadowVisible: false,
      }}>
      {showOnboarding ? (
        <Stack.Screen name="Onboarding" options={{ headerShown: false }}>
          {() => <OnboardingScreen onDone={onOnboardingDone} />}
        </Stack.Screen>
      ) : !signedIn ? (
        <Stack.Screen name="Auth" component={AuthScreen} options={{ headerShown: false }} />
      ) : (
        <>
          <Stack.Screen name="Main" component={MainTabs} options={{ headerShown: false }} />
          <Stack.Screen
            name="Chat"
            component={ChatScreen}
            options={({ route }) => ({ title: route.params.title || 'Чат' })}
          />
          <Stack.Screen name="Questionnaire" component={QuestionnaireScreen} options={{ title: 'Анкета договора' }} />
          <Stack.Screen
            name="ContractPreview"
            component={ContractPreviewScreen}
            options={{ title: 'Предпросмотр договора' }}
          />
          <Stack.Screen
            name="DocumentDetail"
            component={DocumentDetailScreen}
            options={({ route }) => ({ title: route.params.title || 'Документ' })}
          />
          <Stack.Screen name="Settings" component={SettingsScreen} options={{ title: 'Настройки' }} />
          <Stack.Screen name="TwoFactor" component={TwoFactorScreen} options={{ title: 'Двухфакторная защита' }} />
          <Stack.Screen name="Billing" component={BillingScreen} options={{ title: 'Оплата и тарифы' }} />
        </>
      )}
    </Stack.Navigator>
  );
}
