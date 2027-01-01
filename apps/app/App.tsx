import { useCallback, useEffect, useState } from 'react';
import { ActivityIndicator, SafeAreaView, ScrollView, View } from 'react-native';
import { StatusBar } from 'expo-status-bar';
import { Connection, Me, isAdmin, readMe, setSignedOutHandler } from './src/api';
import { clearTokens, loadTokens } from './src/storage';
import { ConnectionsScreen } from './src/screens/Connections';
import { HealthScreen } from './src/screens/HealthReport';
import { MoveScreen } from './src/screens/Move';
import { TeamScreen } from './src/screens/Team';
import { DevicesScreen } from './src/screens/Devices';
import { MovesScreen } from './src/screens/Moves';
import { UploadScreen } from './src/screens/Upload';
import { PasswordScreen } from './src/screens/Password';
import { SignInScreen, link } from './src/screens/SignIn';
import { completeWebSignIn } from './src/googleSignIn';
import { colors } from './src/theme';
import { Button, ErrorText } from './src/ui';

type Route = { name: 'loading' } | { name: 'signin' } | { name: 'accounts' } | { name: 'health'; connection: Connection } | { name: 'move'; connection: Connection } | { name: 'team' } | { name: 'upload' } | { name: 'moves' } | { name: 'devices' } | { name: 'password' };

export default function App() {
  const [route, setRoute] = useState<Route>({ name: 'loading' });
  const [notice, setNotice] = useState<string | null>(null);

  const [me, setMe] = useState<Me | null>(null);
  const [meError, setMeError] = useState<string | null>(null);

  const signOut = useCallback(async () => { await clearTokens(); setMe(null); setRoute({ name: 'signin' }); }, []);
  useEffect(() => {
    setSignedOutHandler(() => { setMe(null); setRoute({ name: 'signin' }); });
    completeWebSignIn().then(async (back) => {
      if (back?.ok) return setRoute({ name: 'accounts' });
      if (back) setNotice(back.message);
      setRoute(!link.reset && (await loadTokens()) ? { name: 'accounts' } : { name: 'signin' });
    });
  }, []);

  // Read again on every return to the first screen, so a changed role shows without signing out.
  const loadMe = useCallback(() => {
    setMeError(null);
    readMe().then(setMe).catch((e) => setMeError(e instanceof Error ? e.message : 'Could not load your account'));
  }, []);
  useEffect(() => { if (route.name === 'accounts') loadMe(); }, [route.name, loadMe]);

  return (
    <SafeAreaView style={{ flex: 1, backgroundColor: colors.ground }}>
      <StatusBar style="dark" />
      <ScrollView contentContainerStyle={{ padding: 20, paddingTop: 32, alignItems: 'center' }} keyboardShouldPersistTaps="handled">
        <View style={{ width: '100%', maxWidth: 560 }}>
          {route.name === 'loading' && <ActivityIndicator color={colors.primary} />}
          {route.name === 'signin' && <SignInScreen notice={notice} onDone={() => setRoute({ name: 'accounts' })} />}
          {route.name === 'accounts' && !me && (meError
            ? <View style={{ gap: 16 }}><ErrorText message={meError} /><Button label="Try again" onPress={loadMe} /><Button kind="secondary" label="Sign out" onPress={signOut} /></View>
            : <ActivityIndicator color={colors.primary} />)}
          {route.name === 'accounts' && me?.role === 'auditor' && <MovesScreen readOnly onPassword={() => setRoute({ name: 'password' })} onSignOut={signOut} />}
          {route.name === 'accounts' && me && me.role !== 'auditor' && <ConnectionsScreen onPassword={() => setRoute({ name: 'password' })} admin={isAdmin(me.role)} onDevices={() => setRoute({ name: 'devices' })} onMoves={() => setRoute({ name: 'moves' })} onUpload={() => setRoute({ name: 'upload' })} onTeam={() => setRoute({ name: 'team' })} onCheck={(c) => setRoute({ name: 'health', connection: c })} onSignOut={signOut} />}
          {route.name === 'health' && <HealthScreen connection={route.connection} onBack={() => setRoute({ name: 'accounts' })} onMove={() => setRoute({ name: 'move', connection: route.connection })} />}
          {route.name === 'devices' && <DevicesScreen onBack={() => setRoute({ name: 'accounts' })} />}
          {route.name === 'password' && <PasswordScreen onBack={() => setRoute({ name: 'accounts' })} />}
          {route.name === 'moves' && <MovesScreen onBack={() => setRoute({ name: 'accounts' })} />}
          {route.name === 'upload' && <UploadScreen onBack={() => setRoute({ name: 'accounts' })} />}
          {route.name === 'team' && <TeamScreen onBack={() => setRoute({ name: 'accounts' })} />}
          {route.name === 'move' && <MoveScreen source={route.connection} onBack={() => setRoute({ name: 'accounts' })} />}
        </View>
      </ScrollView>
    </SafeAreaView>
  );
}
