import { useCallback, useEffect, useRef, useState } from 'react';
import { ActivityIndicator, SafeAreaView, View } from 'react-native';
import { StatusBar } from 'expo-status-bar';
import { Connection, Me, isAdmin, listConnections, readMe, setSignedOutHandler } from './src/api';
import { Connected, completeWebConnect } from './src/connectAccount';
import { completeWebSignIn } from './src/googleSignIn';
import { HOME, Route, useRouter } from './src/router';
import { AccountScreen } from './src/screens/Account';
import { ConnectionsScreen } from './src/screens/Connections';
import { DevicesScreen } from './src/screens/Devices';
import { HealthScreen, forgetChecks } from './src/screens/HealthReport';
import { MoveScreen, PlanScreen } from './src/screens/Move';
import { MovesScreen } from './src/screens/Moves';
import { PasswordScreen } from './src/screens/Password';
import { SignInScreen, link } from './src/screens/SignIn';
import { TeamScreen } from './src/screens/Team';
import { UploadScreen } from './src/screens/Upload';
import { Shell, allowed, menuOf } from './src/Shell';
import { clearTokens, loadTokens } from './src/storage';
import { colors } from './src/theme';
import { Button, ErrorText, Loading } from './src/ui';

export default function App() {
  const [session, setSession] = useState<'loading' | 'out' | 'in'>('loading');
  const [signInNotice, setSignInNotice] = useState<string | null>(null);
  const [connected, setConnected] = useState<Connected | null>(null);
  const [me, setMe] = useState<Me | null>(null);
  const [meError, setMeError] = useState<string | null>(null);
  const [uploading, setUploading] = useState<string | null>(null);      // how far, in the menu's words
  const [uploadJob, setUploadJob] = useState<string | null>(null);      // the job whose files are being sent right now
  const [held, setHeld] = useState<string | null>(null);                // the job open on the upload screen
  const [resume, setResume] = useState<string | null>(null);            // the earlier upload to go on with
  const { route, go, reset } = useRouter();
  const onUpload = useCallback((text: string | null, jobId: string | null) => { setUploading(text); setHeld(text === 'done' ? null : jobId); }, []);
  // An upload that is open stays as it is. Otherwise the address says which one to show.
  const asked = route.name === 'upload' ? ('id' in route ? route.id : null) : undefined;
  const open = useRef(false);
  open.current = uploading !== null && uploading !== 'done';
  useEffect(() => { if (asked !== undefined && !open.current) setResume(asked); }, [asked]);

  const signedOut = useCallback(() => {
    forgetChecks(); setMe(null); setConnected(null); setUploading(null); setUploadJob(null); setHeld(null); setResume(null); reset(); setSession('out');
  }, [reset]);
  const signOut = useCallback(async () => { await clearTokens(); signedOut(); }, [signedOut]);
  useEffect(() => {
    setSignedOutHandler(signedOut);
    completeWebSignIn().then(async (back) => {
      if (back?.ok) return setSession('in');
      if (back) setSignInNotice(back.message);
      const result = await completeWebConnect();
      setSession(!link.reset && (await loadTokens()) ? 'in' : 'out');
      setConnected(result);
    });
  }, [signedOut]);

  // Read again on every screen change, so a changed role shows without signing out.
  const loadMe = useCallback(() => {
    setMeError(null);
    readMe().then(setMe).catch((e) => setMeError(e instanceof Error ? e.message : 'Could not load your account'));
  }, []);
  useEffect(() => { if (session === 'in') loadMe(); }, [session, route.name, loadMe]);

  if (session === 'out') return <><StatusBar style="dark" /><SignInScreen notice={signInNotice} onDone={() => { setSignInNotice(null); setSession('in'); }} /></>;
  if (session === 'loading' || !me) {
    return (
      <SafeAreaView style={{ flex: 1, backgroundColor: colors.ground, justifyContent: 'center', alignItems: 'center' }}>
        {meError
          ? <View style={{ gap: 16, padding: 20, width: '100%', maxWidth: 480 }}><ErrorText message={meError} /><Button label="Try again" onPress={loadMe} /><Button kind="secondary" label="Sign out" onPress={signOut} /></View>
          : <ActivityIndicator color={colors.primary} accessibilityLabel="Loading" />}
      </SafeAreaView>
    );
  }

  const can = allowed(me);
  const shown: Route = can.includes(menuOf(route)) && !(route.name === 'plan' && me.role === 'auditor') ? route : { name: can[0] };
  const home = () => go(HOME);
  return (
    <>
      <StatusBar style="dark" />
      <Shell me={me} route={shown} go={go} uploading={uploading}>
        {shown.name === 'accounts' && <ConnectionsScreen admin={isAdmin(me.role)} notice={connected} onNotice={setConnected} go={go} />}
        {shown.name === 'check' && <WithAccount key={shown.id} id={shown.id} onMissing={home}>{(c) => <HealthScreen connection={c} onBack={home} onMove={() => go({ name: 'move', id: c._id })} />}</WithAccount>}
        {shown.name === 'move' && <WithAccount key={shown.id} id={shown.id} onMissing={home}>{(c) => <MoveScreen source={c} admin={isAdmin(me.role)} go={go} />}</WithAccount>}
        {shown.name === 'plan' && <PlanScreen key={shown.id} id={shown.id} admin={isAdmin(me.role)} go={go} />}
        {/* An upload in progress stays alive while the person looks at other screens. */}
        {can.includes('upload') && (shown.name === 'upload' || uploading !== null) && (
          <View style={{ display: shown.name === 'upload' ? 'flex' : 'none' }}><UploadScreen key={resume ?? 'new'} resume={resume} admin={isAdmin(me.role)} onState={onUpload} onSending={setUploadJob} onFresh={() => { setResume(null); go({ name: 'upload' }); }} go={go} /></View>
        )}
        {shown.name === 'moves' && <MovesScreen sending={uploadJob} held={held} readOnly={me.role === 'auditor'} go={go} />}
        {shown.name === 'devices' && <DevicesScreen />}
        {shown.name === 'team' && <TeamScreen me={me} />}
        {shown.name === 'account' && <AccountScreen uploading={uploading !== null && uploading !== 'done'} me={me} go={go} onSignOut={signOut} />}
        {shown.name === 'password' && <PasswordScreen onBack={() => go({ name: 'account' })} />}
      </Shell>
    </>
  );
}

/** The address holds only the account's id, so the account itself is read first. */
function WithAccount({ id, onMissing, children }: { id: string; onMissing: () => void; children: (c: Connection) => React.ReactNode }) {
  const [account, setAccount] = useState<Connection | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    listConnections()
      .then((all) => { const c = all.find((x) => x._id === id); if (c) setAccount(c); else setError('This account is not connected any more.'); })
      .catch((e) => setError(e instanceof Error ? e.message : 'Could not load the account'));
  }, [id]);
  if (error) return <View style={{ gap: 16 }}><ErrorText message={error} /><Button label="Go to cloud accounts" onPress={onMissing} /></View>;
  return account ? <>{children(account)}</> : <Loading />;
}
