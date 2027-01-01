import { useState } from 'react';
import { View } from 'react-native';
import { changePassword } from '../api';
import { Body, Button, ErrorText, Field, H1, Note, TextButton } from '../ui';
import { SHORT } from './SignIn';

export function PasswordScreen({ onBack }: { onBack: () => void }) {
  const [current, setCurrent] = useState('');
  const [next, setNext] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);

  async function save() {
    if (next.length < 10) { setError(SHORT); return; }
    setBusy(true); setError(null);
    try { await changePassword(current, next); setDone(true); }
    catch (e) { setError(e instanceof Error ? e.message : 'Could not change the password'); }
    finally { setBusy(false); }
  }

  return (
    <View style={{ gap: 16, maxWidth: 480 }}>
      <TextButton icon="back" label="Your account" onPress={onBack} />
      <H1>Change your password</H1>
      {done ? <Note tone="good">Your password is changed. You were signed out everywhere else.</Note> : (
        <>
          <Body muted>This signs you out on every other device.</Body>
          <Field label="Current password" value={current} onChangeText={setCurrent} secureTextEntry autoComplete="current-password" />
          <Field label="New password (10 or more characters)" value={next} onChangeText={setNext} secureTextEntry autoComplete="new-password" onSubmitEditing={save} />
          <ErrorText message={error} />
          <Button label="Change password" onPress={save} busy={busy} disabled={!current || !next} />
        </>
      )}
    </View>
  );
}
