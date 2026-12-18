import { useState } from 'react';
import { View } from 'react-native';
import { register, signIn } from '../api';
import { continueWithGoogle } from '../googleSignIn';
import { Body, Button, ErrorText, Field, H1 } from '../ui';

export function SignInScreen({ onDone, notice }: { onDone: () => void; notice?: string | null }) {
  const [mode, setMode] = useState<'in' | 'up'>('in');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [name, setName] = useState('');
  const [org, setOrg] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(notice ?? null);

  async function submit() {
    setBusy(true); setError(null);
    try {
      if (mode === 'in') await signIn(email.trim(), password);
      else await register({ email: email.trim(), password, name: name.trim(), org_name: org.trim() });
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
      {mode === 'up' && <Field label="Your name" value={name} onChangeText={setName} autoCapitalize="words" />}
      {mode === 'up' && <Field label="Organisation" value={org} onChangeText={setOrg} autoCapitalize="words" />}
      <Field label="Email" value={email} onChangeText={setEmail} keyboardType="email-address" autoComplete="email" />
      <Field label={mode === 'up' ? 'Password (10 or more characters)' : 'Password'} value={password} onChangeText={setPassword} secureTextEntry autoComplete="password" onSubmitEditing={submit} />
      <ErrorText message={error} />
      <Button label={mode === 'in' ? 'Sign in' : 'Create workspace'} onPress={submit} busy={busy} disabled={!email || !password} />
      <Button kind="secondary" label={mode === 'in' ? 'New here? Create a workspace' : 'I already have an account'} onPress={() => { setMode(mode === 'in' ? 'up' : 'in'); setError(null); }} />
    </View>
  );
}
