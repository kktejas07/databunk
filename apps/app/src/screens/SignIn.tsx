import { useEffect, useState } from 'react';
import { Linking, Platform, Text, View } from 'react-native';
import { inviteOnly, register, signIn } from '../api';
import { continueWithGoogle } from '../googleSignIn';
import { colors } from '../theme';
import { Body, Button, ErrorText, Field, H1 } from '../ui';

// The public site with the privacy and terms pages, for example https://databunk.example. Links show only when it is set.
const SITE = process.env.EXPO_PUBLIC_SITE_URL?.replace(/\/$/, '');
const SiteLink = ({ path, label }: { path: string; label: string }) => (
  <Text accessibilityRole="link" onPress={() => Linking.openURL(`${SITE}${path}`)} style={{ color: colors.primary }}>{label}</Text>
);

/** The code in an invitation link (https://…/#invite=CODE). After "#", so it is never sent to the web server. */
const codeIn = (text: string) => /#invite=([\w-]+)/.exec(text)?.[1];
const linkCode = Platform.OS === 'web' ? codeIn(window.location.hash) : undefined;

export function SignInScreen({ onDone, notice }: { onDone: () => void; notice?: string | null }) {
  const [mode, setMode] = useState<'in' | 'up'>(linkCode ? 'up' : 'in');
  const [invite, setInvite] = useState(linkCode ?? '');
  const [closed, setClosed] = useState(!!linkCode);   // workspaces need an invitation for now
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [name, setName] = useState('');
  const [org, setOrg] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(notice ?? null);

  useEffect(() => { inviteOnly().then(setClosed).catch(() => undefined); }, []);

  async function submit() {
    setBusy(true); setError(null);
    try {
      if (mode === 'in') await signIn(email.trim(), password);
      else await register({ email: email.trim(), password, name: name.trim(), org_name: org.trim(), ...(closed && { invite: codeIn(invite) ?? invite.trim() }) });
      if (linkCode) window.history.replaceState({}, '', window.location.pathname);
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
    <View style={{ gap: 16 }}>
      <H1>{mode === 'in' ? 'Welcome back' : 'Create your workspace'}</H1>
      <Body muted>Move data between devices and clouds, safely.</Body>
      {mode === 'in' && (
        <>
          <Button kind="secondary" label="Continue with Google" onPress={google} busy={busy} />
          <Body muted style={{ fontSize: 13 }}>Google only confirms who you are. It does not give us access to your Drive. Your admin needs to have added your email first.</Body>
          <Body muted style={{ textAlign: 'center' }}>or use your email</Body>
        </>
      )}
      {mode === 'up' && closed && !linkCode && <Body muted>Databunk is open to invited people for now. Paste the link from your invitation email.</Body>}
      {mode === 'up' && closed && !linkCode && <Field label="Invitation link" value={invite} onChangeText={setInvite} />}
      {mode === 'up' && <Field label="Your name" value={name} onChangeText={setName} autoCapitalize="words" />}
      {mode === 'up' && <Field label="Organisation" value={org} onChangeText={setOrg} autoCapitalize="words" />}
      <Field label={mode === 'up' && closed ? 'Email the invitation was sent to' : 'Email'} value={email} onChangeText={setEmail} keyboardType="email-address" autoComplete="email" />
      <Field label={mode === 'up' ? 'Password (10 or more characters)' : 'Password'} value={password} onChangeText={setPassword} secureTextEntry autoComplete="password" onSubmitEditing={submit} />
      {mode === 'up' && !!SITE && <Body muted style={{ fontSize: 13 }}>By creating a workspace you accept the <SiteLink path="/terms" label="terms of use" /> and the <SiteLink path="/privacy" label="privacy policy" />.</Body>}
      <ErrorText message={error} />
      <Button label={mode === 'in' ? 'Sign in' : 'Create workspace'} onPress={submit} busy={busy} disabled={!email || !password || (mode === 'up' && closed && !invite)} />
      <Button kind="secondary" label={mode === 'in' ? 'New here? Create a workspace' : 'I already have an account'} onPress={() => { setMode(mode === 'in' ? 'up' : 'in'); setError(null); }} />
    </View>
  );
}
