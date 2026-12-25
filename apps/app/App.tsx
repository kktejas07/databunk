import { useCallback, useEffect, useState } from 'react';
import { ActivityIndicator, SafeAreaView, ScrollView, View } from 'react-native';
import { StatusBar } from 'expo-status-bar';
import { Connection, setSignedOutHandler } from './src/api';
import { clearTokens, loadTokens } from './src/storage';
import { ConnectionsScreen } from './src/screens/Connections';
import { HealthScreen } from './src/screens/HealthReport';
import { MoveScreen } from './src/screens/Move';
import { TeamScreen } from './src/screens/Team';
import { DevicesScreen } from './src/screens/Devices';
import { MovesScreen } from './src/screens/Moves';
import { UploadScreen } from './src/screens/Upload';
import { SignInScreen } from './src/screens/SignIn';
import { completeWebSignIn } from './src/googleSignIn';
import { colors } from './src/theme';

type Route = { name: 'loading' } | { name: 'signin' } | { name: 'accounts' } | { name: 'health'; connection: Connection } | { name: 'move'; connection: Connection } | { name: 'team' } | { name: 'upload' } | { name: 'moves' } | { name: 'devices' };

export default function App() {
  const [route, setRoute] = useState<Route>({ name: 'loading' });
  const [notice, setNotice] = useState<string | null>(null);

  const signOut = useCallback(async () => { await clearTokens(); setRoute({ name: 'signin' }); }, []);
  useEffect(() => {
    setSignedOutHandler(() => setRoute({ name: 'signin' }));
    completeWebSignIn().then(async (back) => {
      if (back?.ok) return setRoute({ name: 'accounts' });
      if (back) setNotice(back.message);
      setRoute((await loadTokens()) ? { name: 'accounts' } : { name: 'signin' });
    });
  }, []);

  return (
    <SafeAreaView style={{ flex: 1, backgroundColor: colors.ground }}>
      <StatusBar style="dark" />
      <ScrollView contentContainerStyle={{ padding: 20, paddingTop: 32, alignItems: 'center' }} keyboardShouldPersistTaps="handled">
        <View style={{ width: '100%', maxWidth: 560 }}>
          {route.name === 'loading' && <ActivityIndicator color={colors.primary} />}
          {route.name === 'signin' && <SignInScreen notice={notice} onDone={() => setRoute({ name: 'accounts' })} />}
          {route.name === 'accounts' && <ConnectionsScreen onDevices={() => setRoute({ name: 'devices' })} onMoves={() => setRoute({ name: 'moves' })} onUpload={() => setRoute({ name: 'upload' })} onTeam={() => setRoute({ name: 'team' })} onCheck={(c) => setRoute({ name: 'health', connection: c })} onSignOut={signOut} />}
          {route.name === 'health' && <HealthScreen connection={route.connection} onBack={() => setRoute({ name: 'accounts' })} onMove={() => setRoute({ name: 'move', connection: route.connection })} />}
          {route.name === 'devices' && <DevicesScreen onBack={() => setRoute({ name: 'accounts' })} />}
          {route.name === 'moves' && <MovesScreen onBack={() => setRoute({ name: 'accounts' })} />}
          {route.name === 'upload' && <UploadScreen onBack={() => setRoute({ name: 'accounts' })} />}
          {route.name === 'team' && <TeamScreen onBack={() => setRoute({ name: 'accounts' })} />}
          {route.name === 'move' && <MoveScreen source={route.connection} onBack={() => setRoute({ name: 'accounts' })} />}
        </View>
      </ScrollView>
    </SafeAreaView>
  );
}
