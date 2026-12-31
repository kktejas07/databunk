import { useCallback, useEffect, useState } from 'react';
import { Linking, Platform, Pressable, Text, View } from 'react-native';
import * as WebBrowser from 'expo-web-browser';
import {
  Connection, ProviderInfo, connectServer, disconnect, listConnections, listProviders, s3Start, s3Verify, startConnect,
} from '../api';
import { providerName } from '../format';
import { colors } from '../theme';
import { Body, Button, Card, Chip, ErrorText, Field, H1, Row } from '../ui';

/** Where people see and end an app's access themselves. */
const ACCESS_PAGE: Record<string, string> = {
  google_drive: 'https://myaccount.google.com/connections',
  dropbox: 'https://www.dropbox.com/account/connected_apps',
};

type Access = Connection['access'];

export function ConnectionsScreen({ admin, onPassword, onCheck, onSignOut, onTeam, onUpload, onMoves, onDevices }: { admin: boolean; onPassword: () => void; onDevices: () => void; onMoves: () => void; onUpload: () => void; onCheck: (c: Connection) => void; onSignOut: () => void; onTeam: () => void }) {
  const [items, setItems] = useState<Connection[] | null>(null);
  const [providers, setProviders] = useState<ProviderInfo[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [access, setAccess] = useState<Access>('read');
  const [busy, setBusy] = useState<string | null>(null);
  const [unconfirmed, setUnconfirmed] = useState<Connection | null>(null);
  const [picked, setPicked] = useState<ProviderInfo | null>(null);

  const load = useCallback(async () => {
    try { setItems(await listConnections()); setError(null); }
    catch (e) { setError(e instanceof Error ? e.message : 'Could not load your accounts'); }
  }, []);
  useEffect(() => { void load(); if (admin) listProviders().then(setProviders).catch(() => {}); }, [load, admin]);

  async function signIn(p: ProviderInfo) {
    setBusy(p.id); setError(null);
    try {
      const { authorize_url } = await startConnect(p.id as 'google_drive' | 'onedrive' | 'dropbox', access);
      // The provider shows its own sign-in page. We never see the password.
      if (Platform.OS === 'web') await Linking.openURL(authorize_url);
      else await WebBrowser.openBrowserAsync(authorize_url);
      await load();
    } catch (e) { setError(e instanceof Error ? e.message : 'Could not start sign-in'); }
    finally { setBusy(null); }
  }

  async function remove(c: Connection) {
    setBusy(c._id); setUnconfirmed(null);
    try {
      const { revoked } = await disconnect(c._id);
      if (!revoked) setUnconfirmed(c);
      await load();
    }
    catch (e) { setError(e instanceof Error ? e.message : 'Could not disconnect'); }
    finally { setBusy(null); }
  }

  function choose(p: ProviderInfo) {
    setError(null);
    if (!p.available) { setPicked(p); return; }
    if (p.kind === 'oauth') { setPicked(null); void signIn(p); return; }
    setPicked(p);
  }

  return (
    <View style={{ gap: 16 }}>
      <H1>{admin ? 'Your cloud accounts' : 'Cloud accounts'}</H1>
      <Body muted>{admin ? 'Connect an account, then check it before you move anything.' : 'Your admins connect the accounts. Pick one to check it and plan a move.'} A check only reads file details. It never downloads, changes or deletes files.</Body>
      <ErrorText message={error} />
      {unconfirmed && (
        <Card>
          <Body style={{ color: colors.warnText }}>We deleted our access to {unconfirmed.account ?? 'this account'}, but {providerName(unconfirmed.provider)} did not confirm that it ended the access too. Please remove Databunk there yourself.</Body>
          {!!ACCESS_PAGE[unconfirmed.provider] && <Button kind="secondary" label={`Open ${providerName(unconfirmed.provider)} settings`} onPress={() => { void Linking.openURL(ACCESS_PAGE[unconfirmed.provider]!); }} />}
        </Card>
      )}
      {items?.length === 0 && <Body muted>{admin ? 'No accounts yet.' : 'No accounts yet. Ask an admin to connect one.'}</Body>}
      {items?.map((c) => (
        <Card key={c._id}>
          <Row left={<><Body style={{ fontWeight: '700' }}>{providerName(c.provider)}</Body><Body muted>{c.account ?? 'Account'} · {c.access === 'full' ? 'can read and write' : 'read only'}</Body></>} />
          {c.status === 'needs_reconnect' && <Body style={{ color: colors.warnText }}>{admin ? 'Sign-in expired. Connect the same account again below, with the same access. Your moves are kept.' : 'Sign-in expired. Ask an admin to connect it again.'}</Body>}
          {admin && c.status === 'pending' && <Body style={{ color: colors.warnText }}>Setup not finished. Disconnect it and start again, or finish the steps in AWS.</Body>}
          <View style={{ gap: 10 }}>
            <Button label="Check this drive" onPress={() => onCheck(c)} disabled={c.status !== 'connected'} />
            {admin && <Button kind="secondary" label="Disconnect" onPress={() => remove(c)} busy={busy === c._id} />}
          </View>
        </Card>
      ))}
      {admin && <Card>
        <Body style={{ fontWeight: '700' }}>Connect a service</Body>
        <View style={{ flexDirection: 'row', gap: 8, flexWrap: 'wrap' }}>
          <Chip label="Read only" on={access === 'read'} onPress={() => setAccess('read')} />
          <Chip label="Read and write" on={access === 'full'} onPress={() => setAccess('full')} />
        </View>
        <Body muted>{access === 'read' ? 'Enough to check and copy out of this account.' : 'Needed to copy into this account.'}</Body>
        <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 10 }}>
          {providers.map((p) => (
            <Pressable key={p.id} accessibilityRole="button" accessibilityLabel={`Connect ${p.label}`} onPress={() => choose(p)}
              style={{ width: '47%', minHeight: 72, padding: 12, borderRadius: 12, borderWidth: picked?.id === p.id ? 2 : 1,
                borderColor: picked?.id === p.id ? colors.primary : colors.border, opacity: p.available ? 1 : 0.6, justifyContent: 'center' }}>
              <Text style={{ fontWeight: '700', color: colors.text }}>{busy === p.id ? 'Opening…' : p.label}</Text>
              <Text style={{ fontSize: 12, color: colors.muted }}>{p.available ? p.note : p.kind === 'device' ? 'Coming soon' : 'Not set up yet'}</Text>
            </Pressable>
          ))}
        </View>
        {picked && !picked.available && <Body muted>{picked.note}</Body>}
        {picked?.available && picked.kind === 'aws_role' && <S3Form access={access} onDone={() => { setPicked(null); void load(); }} onError={setError} />}
        {picked?.available && picked.kind === 'password' && <ServerForm provider={picked.id as 'sftp' | 'webdav'} access={access} onDone={() => { setPicked(null); void load(); }} onError={setError} />}
        <Button kind="secondary" label="Refresh" onPress={load} />
      </Card>}
      <Button kind="secondary" label="Your devices" onPress={onDevices} />
      <Button kind="secondary" label="Your moves" onPress={onMoves} />
      <Button kind="secondary" label="Upload from this device" onPress={onUpload} />
      {admin && <Button kind="secondary" label="Team and roles" onPress={onTeam} />}
      <Button kind="secondary" label="Change password" onPress={onPassword} />
      <Button kind="secondary" label="Sign out" onPress={onSignOut} />
    </View>
  );
}

const msg = (e: unknown) => (e instanceof Error ? e.message : 'Something went wrong');

/** Amazon S3: no keys are shared. The person creates a role in their own account from a template we write, then pastes its address. */
function S3Form({ access, onDone, onError }: { access: Access; onDone: () => void; onError: (m: string | null) => void }) {
  const [bucket, setBucket] = useState('');
  const [prefix, setPrefix] = useState('');
  const [region, setRegion] = useState('us-east-1');
  const [setup, setSetup] = useState<{ id: string; template: string } | null>(null);
  const [arn, setArn] = useState('');
  const [busy, setBusy] = useState(false);

  async function begin() {
    setBusy(true); onError(null);
    try { const r = await s3Start({ bucket: bucket.trim(), prefix: prefix.trim(), region: region.trim(), access }); setSetup({ id: r.connection_id, template: r.template }); }
    catch (e) { onError(msg(e)); } finally { setBusy(false); }
  }
  async function verify() {
    if (!setup) return;
    setBusy(true); onError(null);
    try { await s3Verify(setup.id, arn.trim()); onDone(); }
    catch (e) { onError(msg(e)); } finally { setBusy(false); }
  }

  if (!setup) {
    return (
      <View style={{ gap: 10 }}>
        <Body muted>No keys are shared. You create a role in your own AWS account that only lets Databunk {access === 'full' ? 'read and write' : 'read'} this one bucket. Delete the role any time to remove all access.</Body>
        <Field label="Bucket name" value={bucket} onChangeText={setBucket} placeholder="my-company-files" />
        <Field label="Folder inside the bucket (optional)" value={prefix} onChangeText={setPrefix} placeholder="projects/2024" />
        <Field label="Region" value={region} onChangeText={setRegion} placeholder="us-east-1" />
        <Button label="Next: get the AWS template" onPress={begin} busy={busy} disabled={bucket.trim().length < 3} />
      </View>
    );
  }
  return (
    <View style={{ gap: 10 }}>
      <Body style={{ fontWeight: '700' }}>1. Create the role in AWS</Body>
      <Body muted>Open CloudFormation in your AWS account, choose Create stack, upload a template file and paste the text below into it. When the stack finishes, copy the RoleArn from its Outputs tab.</Body>
      <Text selectable style={{ fontFamily: Platform.OS === 'web' ? 'monospace' : undefined, fontSize: 11, color: colors.text, backgroundColor: colors.ground, padding: 10, borderRadius: 8 }}>{setup.template}</Text>
      <Body style={{ fontWeight: '700' }}>2. Paste the role address</Body>
      <Field label="RoleArn" value={arn} onChangeText={setArn} placeholder="arn:aws:iam::123456789012:role/DatabunkAccess-…" />
      <Button label="Check and connect" onPress={verify} busy={busy} disabled={arn.trim().length < 20} />
    </View>
  );
}

/** SFTP and WebDAV: an address and a login. The server checks it works before saving, and stores it encrypted. */
function ServerForm({ provider, access, onDone, onError }: { provider: 'sftp' | 'webdav'; access: Access; onDone: () => void; onError: (m: string | null) => void }) {
  const [address, setAddress] = useState('');
  const [port, setPort] = useState('22');
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [basePath, setBasePath] = useState('');
  const [busy, setBusy] = useState(false);
  const sftp = provider === 'sftp';

  async function save() {
    setBusy(true); onError(null);
    try {
      await connectServer({ provider, access, username: username.trim(), password, base_path: basePath.trim(),
        ...(sftp ? { host: address.trim(), port: Number(port) || 22 } : { url: address.trim() }) });
      setPassword(''); onDone();
    } catch (e) { onError(msg(e)); } finally { setBusy(false); }
  }

  return (
    <View style={{ gap: 10 }}>
      <Body muted>Your login is checked now, then stored encrypted on the server. It is never shown again.{sftp ? ' The server\'s identity is remembered, so a different server answering later is refused.' : ' Use an https:// address.'}</Body>
      <Field label={sftp ? 'Server address' : 'WebDAV address'} value={address} onChangeText={setAddress} keyboardType="url" placeholder={sftp ? 'files.example.com' : 'https://cloud.example.com/remote.php/dav/files/me'} />
      {sftp && <Field label="Port" value={port} onChangeText={setPort} keyboardType="number-pad" />}
      <Field label="Username" value={username} onChangeText={setUsername} />
      <Field label="Password" value={password} onChangeText={setPassword} secureTextEntry />
      <Field label="Folder to use (optional)" value={basePath} onChangeText={setBasePath} placeholder="/data" />
      <Button label="Check and connect" onPress={save} busy={busy} disabled={!address.trim() || !username.trim() || !password} />
    </View>
  );
}
