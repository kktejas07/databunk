import { ReactNode, useEffect, useState } from 'react';
import { Linking, Platform, SafeAreaView, ScrollView, Text, View } from 'react-native';
import { inviteOnly, register, resetPassword, signIn } from '../api';
import { continueWithGoogle } from '../googleSignIn';
import { BrandMark } from '../BrandMark';
import { Icon } from '../Icon';
import { colors, fonts } from '../theme';
import { Body, Button, ErrorText, Field, H1, TextButton, useWide } from '../ui';

// The public site with the privacy and terms pages, for example https://databunk.example. Links show only when it is set.
const SITE = process.env.EXPO_PUBLIC_SITE_URL?.replace(/\/$/, '');
const SiteLink = ({ path, label }: { path: string; label: string }) => (
  <Text accessibilityRole="link" onPress={() => Linking.openURL(`${SITE}${path}`)} style={{ color: colors.primary }}>{label}</Text>
);

/** The code in an invitation link (https://…/#invite=CODE). After "#", so it is never sent to the web server. */
const codeIn = (text: string) => /#invite=([\w-]+)/.exec(text)?.[1];
const hash = Platform.OS === 'web' ? window.location.hash : '';
/** What the opened link carried: an invitation, or a code to set a new password (https://…/#reset=CODE). Forgotten once used. */
export const link = { invite: codeIn(hash), reset: /#reset=([\w-]+)/.exec(hash)?.[1] };
function clearLink() {
  link.invite = link.reset = undefined;
  if (Platform.OS === 'web') window.history.replaceState({}, '', window.location.pathname);
}
const CONTACT = process.env.EXPO_PUBLIC_CONTACT;
export const SHORT = 'Use 10 or more characters for the password.';

export function SignInScreen({ onDone, notice }: { onDone: () => void; notice?: string | null }) {
  const [mode, setMode] = useState<'in' | 'up' | 'reset'>(link.reset ? 'reset' : link.invite ? 'up' : 'in');
  const [forgot, setForgot] = useState(false);
  const [invite, setInvite] = useState(link.invite ?? '');
  const [closed, setClosed] = useState(!!link.invite);   // workspaces need an invitation for now
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [name, setName] = useState('');
  const [org, setOrg] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(notice ?? null);

  useEffect(() => { inviteOnly().then(setClosed).catch(() => undefined); }, []);

  async function submit() {
    if (mode !== 'in' && password.length < 10) { setError(SHORT); return; }
    setBusy(true); setError(null);
    try {
      if (mode === 'in') await signIn(email.trim(), password);
      else if (mode === 'reset') await resetPassword(link.reset!, password);
      else await register({ email: email.trim(), password, name: name.trim(), org_name: org.trim(), ...(closed && { invite: codeIn(invite) ?? invite.trim() }) });
      if (mode !== 'in') clearLink();
      onDone();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not sign in');
    } finally { setBusy(false); }
  }

  async function google() {
    setBusy(true); setError(null);
    const r = await continueWithGoogle();
    setBusy(false);
    if (r.ok) onDone(); else setError(r.message);
  }

  return (
    <Welcome>
      <H1>{mode === 'in' ? 'Welcome back' : mode === 'reset' ? 'Set a new password' : 'Create your workspace'}</H1>
      {mode === 'in' && <Body muted>Sign in to check and move your files.</Body>}
      {mode === 'in' && (
        <>
          <Button kind="secondary" label="Continue with Google" onPress={google} busy={busy} />
          <Body muted style={{ fontSize: 13 }}>Google only confirms who you are. It does not give us access to your Drive. Your admin needs to have added your email first.</Body>
          <Body muted style={{ textAlign: 'center' }}>or use your email</Body>
        </>
      )}
      {mode === 'up' && closed && !link.invite && <Body muted>Databunk is open to invited people for now. Paste the link from your invitation email.</Body>}
      {mode === 'up' && closed && !link.invite && <Field label="Invitation link" value={invite} onChangeText={setInvite} />}
      {mode === 'up' && <Field label="Your name" value={name} onChangeText={setName} autoCapitalize="words" />}
      {mode === 'up' && <Field label="Organisation" value={org} onChangeText={setOrg} autoCapitalize="words" />}
      {mode !== 'reset' && <Field label={mode === 'up' && closed ? 'Email the invitation was sent to' : 'Email'} value={email} onChangeText={setEmail} keyboardType="email-address" autoComplete="email" />}
      <Field label={mode === 'in' ? 'Password' : mode === 'reset' ? 'New password (10 or more characters)' : 'Password (10 or more characters)'} value={password} onChangeText={setPassword} secureTextEntry autoComplete={mode === 'in' ? 'current-password' : 'new-password'} onSubmitEditing={submit} />
      {mode === 'up' && !!SITE && <Body muted style={{ fontSize: 13 }}>By creating a workspace you accept the <SiteLink path="/terms" label="terms of use" /> and the <SiteLink path="/privacy" label="privacy policy" />.</Body>}
      <ErrorText message={error} />
      <Button label={mode === 'in' ? 'Sign in' : mode === 'reset' ? 'Save and sign in' : 'Create workspace'} onPress={submit} busy={busy} disabled={(mode !== 'reset' && !email) || !password || (mode === 'up' && closed && !invite)} />
      {mode === 'in' && <TextButton label="Forgot your password?" onPress={() => setForgot(!forgot)} />}
      {mode === 'in' && forgot && <Body muted>{CONTACT ? `Write to ${CONTACT}` : 'Reply to your invitation email'} from the address you sign in with, and we will send you a link to set a new one. If that address is a Google account, you can use Continue with Google right away.</Body>}
      <TextButton label={mode === 'in' ? 'New here? Create a workspace' : mode === 'reset' ? 'Sign in instead' : 'I already have an account'}
        onPress={() => { if (mode === 'reset') clearLink(); setMode(mode === 'in' ? 'up' : 'in'); setPassword(''); setError(null); }} />
    </Welcome>
  );
}

const PROMISES = ['Your source files are never changed or deleted.', 'You see the plan, and approve it, before anything moves.', 'Every copied file is checked after it arrives.'];

/** The form, with what Databunk does beside it on a computer. */
function Welcome({ children }: { children: ReactNode }) {
  const wide = useWide();
  return (
    <SafeAreaView style={{ flex: 1, flexDirection: 'row', backgroundColor: colors.ground }}>
      {wide && (
        <View style={{ width: '42%', backgroundColor: colors.ink, padding: 48, gap: 40, justifyContent: 'center' }}>
          <View style={{ flexDirection: 'row', alignItems: 'center', gap: 12 }}><BrandMark size={44} /><Text style={{ fontFamily: fonts.heading, fontSize: 22, fontWeight: '700', color: colors.white }}>Databunk</Text></View>
          <Text style={{ fontFamily: fonts.heading, fontSize: 34, lineHeight: 42, fontWeight: '700', color: colors.white }}>Move your files between clouds, safely.</Text>
          <View style={{ gap: 16 }}>
            {PROMISES.map((p) => <View key={p} style={{ flexDirection: 'row', gap: 12 }}><Icon name="check" color={colors.periwinkle} /><Body style={{ color: colors.onInkMuted, flex: 1 }}>{p}</Body></View>)}
          </View>
        </View>
      )}
      <ScrollView style={{ flex: 1 }} contentContainerStyle={{ flexGrow: 1, padding: wide ? 48 : 20, paddingTop: wide ? 48 : 40, alignItems: 'center', justifyContent: wide ? 'center' : 'flex-start' }} keyboardShouldPersistTaps="handled">
        <View role="main" style={{ width: '100%', maxWidth: 440, gap: 16 }}>
          {!wide && <BrandMark size={44} />}
          {children}
        </View>
      </ScrollView>
    </SafeAreaView>
  );
}
