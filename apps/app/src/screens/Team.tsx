import { useCallback, useEffect, useState } from 'react';
import { View } from 'react-native';
import { Me, Member, Role, addMember, changeRole, listTeam, removeMember } from '../api';
import { roleName } from '../Shell';
import { Body, Button, Card, Columns, Confirm, ErrorText, Field, H1, H2, Loading, Option, Row, Tag, TextButton } from '../ui';

type Assignable = Exclude<Role, 'owner'>;
const ROLES: { id: Assignable; label: string; hint: string }[] = [
  { id: 'admin', label: 'Admin', hint: 'Manages people, accounts and policy, and approves sensitive files.' },
  { id: 'operator', label: 'Operator', hint: 'Checks and moves files between the accounts your admins connected, and sees their file names. Cannot connect accounts or manage people.' },
  { id: 'auditor', label: 'Auditor', hint: 'Read-only. Sees every move and its report.' },
  { id: 'user', label: 'User', hint: 'The same as Operator for now.' },
];
/** Only the owner can make someone an admin; the server refuses anyone else. */
const rolesFor = (me: Me) => ROLES.filter((r) => r.id !== 'admin' || me.role === 'owner');
const msg = (e: unknown) => (e instanceof Error ? e.message : 'Something went wrong');

export function TeamScreen({ me }: { me: Me }) {
  const [team, setTeam] = useState<Member[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [changing, setChanging] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);

  const load = useCallback(async () => {
    try { setTeam(await listTeam()); setError(null); } catch (e) { setError(msg(e)); }
  }, []);
  useEffect(() => { void load(); }, [load]);

  async function setRole(m: Member, role: Assignable) {
    setChanging(null);
    if (m.role === role) return;
    setBusy(m.id); setError(null);
    try { await changeRole(m.id, role); await load(); } catch (e) { setError(msg(e)); } finally { setBusy(null); }
  }
  async function remove(m: Member) {
    setBusy(m.id); setError(null);
    try { await removeMember(m.id); await load(); } catch (e) { setError(msg(e)); } finally { setBusy(null); }
  }

  return (
    <View style={{ gap: 16 }}>
      <H1>Team</H1>
      <Body muted>Role changes apply on the person’s next action. Every change is written to the audit log.</Body>
      <ErrorText message={error} />
      {adding ? <AddForm me={me} onDone={() => { setAdding(false); void load(); }} onCancel={() => setAdding(false)} onError={setError} /> : <Button label="Add a person" onPress={() => setAdding(true)} />}
      {!team && !error && <Loading />}
      <Columns>{team?.map((m) => {
        // The server refuses these changes: nobody changes the owner, and only the owner changes an admin.
        const fixed = m.role === 'owner' || (m.role === 'admin' && me.role !== 'owner');
        return (
          <Card key={m.id}>
            <Row left={<H2>{m.name ?? m.email}</H2>} right={<Tag label={roleName(m.role)} />} />
            <Body muted>{m.email} · signs in with {m.sign_in.length ? m.sign_in.join(' and ') : 'Google (not used yet)'}</Body>
            {!fixed && (changing === m.id ? (
              <>
                {rolesFor(me).map((r) => <Option key={r.id} title={r.label} hint={r.hint} on={m.role === r.id} onPress={() => setRole(m, r.id)} />)}
                <TextButton label="Cancel" onPress={() => setChanging(null)} />
              </>
            ) : (
              <View style={{ flexDirection: 'row', flexWrap: 'wrap', columnGap: 24 }}>
                <TextButton label="Change role" onPress={() => setChanging(m.id)} busy={busy === m.id} />
                <Confirm label="Remove" question={`Remove ${m.name ?? m.email}? They are signed out at once.`} yes="Remove" onYes={() => remove(m)} busy={busy === m.id} />
              </View>
            ))}
          </Card>
        );
      })}</Columns>
    </View>
  );
}

function AddForm({ me, onDone, onCancel, onError }: { me: Me; onDone: () => void; onCancel: () => void; onError: (m: string | null) => void }) {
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
      <H2>Add a person</H2>
      <Field label="Name" value={name} onChangeText={setName} />
      <Field label="Email" value={email} onChangeText={setEmail} keyboardType="email-address" />
      {rolesFor(me).map((r) => <Option key={r.id} title={r.label} hint={r.hint} on={role === r.id} onPress={() => setRole(r.id)} />)}
      <Field label="Password (optional, 10 or more characters)" value={password} onChangeText={setPassword} secureTextEntry />
      <Body muted style={{ fontSize: 13 }}>Leave the password empty if they will sign in with Google. They must use this same email address.</Body>
      <Button label="Add" onPress={save} busy={busy} disabled={!email.trim() || !name.trim() || (password.length > 0 && password.length < 10)} />
      <Button kind="secondary" label="Cancel" onPress={onCancel} />
    </Card>
  );
}
