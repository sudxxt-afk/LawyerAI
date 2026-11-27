// LawyerAI — мобильное приложение (Expo React Native).
import React, { useEffect, useState } from 'react';
import { NavigationContainer } from '@react-navigation/native';
import { StatusBar } from 'expo-status-bar';
import { View } from 'react-native';
import { AuthProvider, useAuth } from './src/auth';
import { RootNavigator } from './src/navigation';
import { wasOnboardingSeen } from './src/storage';
import { LoadingView } from './src/components/ui';
import { colors } from './src/theme';

function AppShell() {
  const { user, loading } = useAuth();
  const [onboardingSeen, setOnboardingSeen] = useState<boolean | null>(null);

  useEffect(() => {
    void wasOnboardingSeen().then(setOnboardingSeen);
  }, []);

  if (loading || onboardingSeen === null) {
    return (
      <View style={{ flex: 1, backgroundColor: colors.bg }}>
        <LoadingView text="LawyerAI" />
      </View>
    );
  }

  return (
    <RootNavigator
      showOnboarding={!onboardingSeen}
      onOnboardingDone={() => setOnboardingSeen(true)}
      signedIn={user !== null}
    />
  );
}

export default function App() {
  return (
    <AuthProvider>
      <NavigationContainer>
        <StatusBar style="dark" />
        <AppShell />
      </NavigationContainer>
    </AuthProvider>
  );
}
