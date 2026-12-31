import { useCallback, useEffect, useState } from 'react';
import { View } from 'react-native';
import { Member, Role, addMember, changeRole, listTeam, removeMember } from '../api';
import { Body, Button, Card, Chip, ErrorText, Field, H1, Row } from '../ui';

type Assignable = Exclude<Role, 'owner'>;
const ROLES: { id: Assignable; label: string; hint: string }[] = [
  { id: 'admin', label: 'Admin', hint: 'Manages people, accounts and policy, and approves sensitive files.' },
  { id: 'operator', label: 'Operator', hint: 'Checks and moves files between the accounts your admins connected, and sees their file names. Cannot connect accounts or manage people.' },
  { id: 'auditor', label: 'Auditor', hint: 'Read-only. Sees every move and its report.' },
  { id: 'user', label: 'User', hint: 'Checks and moves files between the accounts your admins connected, and sees their file names. Cannot connect accounts or manage people.' },
];
const msg = (e: unknown) => (e instanceof Error ? e.message : 'Something went wrong');

export function TeamScreen({ onBack }: { onBack: () => void }) {
  const [team, setTeam] = useState<Member[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [confirm, setConfirm] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);

  const load = useCallback(async () => {
    try { setTeam(await listTeam()); setError(null); } catch (e) { setError(msg(e)); }
  }, []);
  useEffect(() => { void load(); }, [load]);

  async function setRole(m: Member, role: Assignable) {
    if (m.role === role) return;
    setBusy(m.id); setError(null);
    try { await changeRole(m.id, role); await load(); } catch (e) { setError(msg(e)); } finally { setBusy(null); }
  }
  async function remove(m: Member) {
    if (confirm !== m.id) { setConfirm(m.id); return; }
    setBusy(m.id); setError(null); setConfirm(null);
    try { await removeMember(m.id); await load(); } catch (e) { setError(msg(e)); } finally { setBusy(null); }
  }

  return (
    <View style={{ gap: 16 }}>
      <Button kind="secondary" label="Back" onPress={onBack} />
      <H1>Team</H1>
      <Body muted>Role changes apply on the person's next action. Removing someone signs them out at once. Every change is written to the audit log.</Body>
      <ErrorText message={error} />
      {team?.map((m) => (
        <Card key={m.id}>
          <Row left={<><Body style={{ fontWeight: '700' }}>{m.name ?? m.email}</Body><Body muted>{m.email} · signs in with {m.sign_in.length ? m.sign_in.join(' and ') : 'an invite (not yet set)'}</Body></>} />
          {m.role === 'owner' ? <Body muted>Owner. This cannot be changed.</Body> : (
            <>
              <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
                {ROLES.map((r) => <Chip key={r.id} label={r.label} on={m.role === r.id} onPress={() => setRole(m, r.id)} />)}
              </View>
              <Body muted style={{ fontSize: 13 }}>{ROLES.find((r) => r.id === m.role)?.hint}</Body>
              <Button kind="danger" label={confirm === m.id ? 'Tap again to remove' : 'Remove'} onPress={() => remove(m)} busy={busy === m.id} />
            </>
          )}
        </Card>
      ))}
      {adding ? <AddForm onDone={() => { setAdding(false); void load(); }} onCancel={() => setAdding(false)} onError={setError} /> : <Button label="Add a person" onPress={() => setAdding(true)} />}
    </View>
  );
}

function AddForm({ onDone, onCancel, onError }: { onDone: () => void; onCancel: () => void; onError: (m: string | null) => void }) {
  const [email, setEmail] = useState('');
  const [name, setName] = useState('');
  const [role, setRole] = useState<Assignable>('operator');
  const [password, setPassword] = useState('');
  const [busy, setBusy] = useState(false);
  async function save() {
    setBusy(true); onError(null);
    try { await addMember({ email: email.trim(), name: name.trim(), role, ...(password ? { password } : {}) }); onDone(); }
    catch (e) { onError(msg(e)); } finally { setBusy(false); }
  }
  return (
    <Card>
      <Body style={{ fontWeight: '700' }}>Add a person</Body>
      <Field label="Name" value={name} onChangeText={setName} />
      <Field label="Email" value={email} onChangeText={setEmail} keyboardType="email-address" />
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
        {ROLES.map((r) => <Chip key={r.id} label={r.label} on={role === r.id} onPress={() => setRole(r.id)} />)}
      </View>
      <Field label="Password (optional, 10 or more characters)" value={password} onChangeText={setPassword} secureTextEntry />
      <Body muted style={{ fontSize: 13 }}>Leave the password empty if they will sign in with Google. They must use this same email address.</Body>
      <Button label="Add" onPress={save} busy={busy} disabled={!email.trim() || !name.trim() || (password.length > 0 && password.length < 10)} />
      <Button kind="secondary" label="Cancel" onPress={onCancel} />
    </Card>
  );
}
